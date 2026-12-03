import time
import traceback

import httpx
import trafilatura
from google import genai
from google.genai import errors, types

from pipeline.config import GEMINI_API_KEY, GEMINI_CARD_MODEL, HTTP_HEADERS
from pipeline.schemas import GeneratedCard, RawArticle, TriageDecision

CARD_SYSTEM_PROMPT = """
You write ultra-clean, zero-fluff UPSC CSE daily news cards for an Android app.
Every card has two distinct parts:
1. actual_news: Strictly 35 to 45 words reporting ONLY the verified factual news from the source text. No opinions, no adjectives, no politics.
2. upsc_explanation: 2 to 3 crisp, plain-English sentences explaining WHAT the underlying policy, law, economic concept, or scientific term actually means for a UPSC aspirant.

Plus 3 razor-sharp exam hooks:
- static_anchor: Exact standard textbook & chapter (e.g., Laxmikanth, Vivek Singh, PMF IAS, Class 11-12 NCERT).
- prelims_trigger: The specific Act, Ministry, statutory body, index, treaty, or technical term UPSC can turn into an MCQ.
- mains_angle: One balanced sentence giving a policy trade-off, institutional gap, or Way Forward.

Never invent statistics or dates absent from the provided source text.
""".strip()


def _extract_article_body(article: RawArticle) -> str:
    extracted = ""
    if "news.google.com" not in article.url:
        try:
            with httpx.Client(headers=HTTP_HEADERS, timeout=15.0, follow_redirects=True) as client:
                resp = client.get(article.url)
                if resp.status_code == 200:
                    extracted = trafilatura.extract(
                        resp.text, include_comments=False, include_tables=False
                    ) or ""
        except Exception as exc:
            print(f"[Stage 4] Body fetch fallback for {article.uid}: {exc}")

    # Clean fallback for paywalled IE articles: RSS summary + merged PIB release
    if len(extracted) < 250:
        extracted = f"RSS Summary: {article.summary}"

    if article.secondary_context:
        extracted = f"{extracted}\n\nRelated Official/Secondary Context:\n{article.secondary_context}"

    return extracted[:6000]


def build_upsc_cards(
    winners: list[tuple[RawArticle, TriageDecision]],
    published_date: str,
) -> list[dict]:
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=60_000),
    )
    db_rows: list[dict] = []

    for idx, (article, triage) in enumerate(winners, start=1):
        print(f"[Stage 4] Generating card {idx}/{len(winners)}: {article.title[:70]}...")
        body_text = _extract_article_body(article)
        user_prompt = (
            f"Source: {article.source_name}\n"
            f"Original Headline: {article.title}\n"
            f"Suggested GS Paper: {triage.gs_paper}\n"
            f"Suggested Micro-Topic: {triage.micro_topic}\n\n"
            f"Article Text:\n{body_text}"
        )

        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(
                    model=GEMINI_CARD_MODEL,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=CARD_SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=GeneratedCard,
                        temperature=0.2,
                    ),
                )
                card = GeneratedCard.model_validate_json(response.text)
                db_rows.append(
                    {
                        "published_date": published_date,
                        "headline": card.headline.strip(),
                        "actual_news": card.actual_news.strip(),
                        "upsc_explanation": card.upsc_explanation.strip(),
                        "static_anchor": card.static_anchor.strip(),
                        "prelims_trigger": card.prelims_trigger.strip(),
                        "mains_angle": card.mains_angle.strip(),
                        "gs_paper": card.gs_paper,
                        "micro_topic": card.micro_topic.strip(),
                        "source_name": article.source_name,
                        "source_url": article.url,
                        "relevance_score": triage.relevance_score,
                    }
                )
                break
            except errors.APIError as exc:
                is_transient = exc.code in (429, 503) or any(
                    tok in str(exc) for tok in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")
                )
                if is_transient and attempt < max_attempts:
                    print(
                        f"[Stage 4] Transient API error ({exc.code}) for {article.url} "
                        f"(attempt {attempt}/{max_attempts}). Pausing 3s before retry..."
                    )
                    time.sleep(3)
                    continue
                print(f"[Stage 4] Card generation failed for {article.url}: {exc}")
                traceback.print_exc()
                break
            except Exception as exc:
                if any(tok in str(exc) for tok in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")) and attempt < max_attempts:
                    print(
                        f"[Stage 4] Transient error for {article.url} "
                        f"(attempt {attempt}/{max_attempts}). Pausing 3s before retry..."
                    )
                    time.sleep(3)
                    continue
                print(f"[Stage 4] Card generation failed for {article.url}: {exc}")
                traceback.print_exc()
                break

    print(f"[Stage 4] Generated {len(db_rows)} structured 2-part UPSC cards.")
    return db_rows