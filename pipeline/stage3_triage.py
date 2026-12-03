import json
import traceback
from google import genai
from google.genai import types

from pipeline.config import (
    GEMINI_API_KEY,
    GEMINI_TRIAGE_MODEL,
    MAX_DAILY_CARDS,
    MIN_RELEVANCE_SCORE,
)
from pipeline.schemas import RawArticle, TriageBatchResponse, TriageDecision

TRIAGE_SYSTEM_PROMPT = """
You are a strict UPSC Civil Services (CSE) Current Affairs Curator.
Evaluate each headline + summary against the official UPSC CSE syllabus.

KEEP (keep=true, score 7-10) ONLY if directly relevant to:
- GS1: Heritage/Culture, History, Physical/Economic Geography, Indian Society, Urbanization.
- GS2: Constitution, Parliament/Bills, Supreme Court verdicts, Federalism, Welfare Schemes, Governance, International Relations/Groupings.
- GS3: Macroeconomics/RBI/Budget, Agriculture/MSP/Food Security, Infrastructure, Science & Tech (Space, AI, Biotech, Cyber, Defence), Environment/Climate/Species, Internal Security.
- GS4: Institutional ethics, governance reform, probity case studies.
- Prelims: Important national parks, GI tags, global indices, summits, or statutory bodies.

DROP (keep=false, score 1-6) immediately:
- Party politics, election rhetoric, ministerial praise, routine MoUs/workshops/awards.
- Crime, accidents, bail hearings, sports scores, entertainment, stock tips, private corporate profits.

Return valid JSON strictly matching the response schema for EVERY input uid.
""".strip()


def triage_candidates(
    candidates: list[RawArticle],
) -> list[tuple[RawArticle, TriageDecision]]:
    if not candidates:
        return []

    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=60_000),
    )
    payload = [
        {
            "uid": c.uid,
            "source": f"{c.source_name} ({c.section})",
            "title": c.title,
            "summary": c.summary,
        }
        for c in candidates
    ]

    try:
        print(f"[Stage 3] Sending {len(candidates)} candidates to Gemini ({GEMINI_TRIAGE_MODEL})...")
        response = client.models.generate_content(
            model=GEMINI_TRIAGE_MODEL,
            contents=json.dumps(payload, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=TRIAGE_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=TriageBatchResponse,
                temperature=0.1,
            ),
        )
        parsed = TriageBatchResponse.model_validate_json(response.text)
    except Exception as exc:
        print(f"[Stage 3] Gemini triage failed (model={GEMINI_TRIAGE_MODEL}): {exc}")
        traceback.print_exc()
        raise
    article_by_uid = {c.uid: c for c in candidates}

    winners = [
        (article_by_uid[d.uid], d)
        for d in parsed.decisions
        if d.uid in article_by_uid and d.keep and d.relevance_score >= MIN_RELEVANCE_SCORE
    ]

    # Slow-day safeguard: if fewer than 3 pass >=7, allow top score-6 items so feed isn't blank
    if len(winners) < 3:
        winners = [
            (article_by_uid[d.uid], d)
            for d in parsed.decisions
            if d.uid in article_by_uid and d.relevance_score >= 6
        ]

    winners.sort(key=lambda pair: (pair[1].relevance_score, pair[0].priority), reverse=True)
    selected = winners[:MAX_DAILY_CARDS]
    print(f"[Stage 3] Triage selected {len(selected)} winning UPSC items.")
    return selected