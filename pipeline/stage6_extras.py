import json
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from google import genai
from google.genai import errors, types
from supabase import Client, ClientOptions, create_client

from pipeline.config import GEMINI_API_KEY, GEMINI_CARD_MODEL, SUPABASE_SECRET_KEY, SUPABASE_URL
from pipeline.schemas import DailyQuizResponse, PrelimsQuestion

QUIZ_SYSTEM_PROMPT = """
You are a senior UPSC Civil Services Prelims question-setter.
Given today's curated UPSC news cards, write EXACTLY 5 high-yield UPSC Prelims-style MCQs.

Rules:
- Ground every question strictly in the facts, policies, bodies, laws, species, indices, or concepts in the provided cards.
- Prefer classic UPSC statement-based formats ("Consider the following statements... Which of the statements given above is/are correct?" or "How many of the above statements are correct?"), including all statements clearly in the question stem.
- Provide exactly 4 concise options, with correct_index (0-3) pointing to the single right option.
- Keep explanation to 2 crisp sentences explaining why the correct answer holds.
- Assign the matching gs_paper from ("GS1", "GS2", "GS3", "GS4", "Prelims").
""".strip()

GS_ORDER = ["GS1", "GS2", "GS3", "GS4", "Prelims"]

_LATIN1_REPLACEMENTS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": ",",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2026": "...",
        "\u2022": "*",
        "\u00a0": " ",
        "\u200b": "",
        "\u200c": "",
        "\u200d": "",
        "\ufeff": "",
    }
)


def _sanitize_latin1(text: str) -> str:
    if not text:
        return ""
    cleaned = str(text).translate(_LATIN1_REPLACEMENTS).replace("\u20b9", "Rs. ")
    return cleaned.encode("latin-1", "replace").decode("latin-1")


class UPSCArchivePDF(FPDF):
    def __init__(self, month_label: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.month_label = _sanitize_latin1(month_label)
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(left=15, top=15, right=15)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, f"UPSC Daily Brief  |  {self.month_label} Archive", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(210, 210, 210)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)

    def footer(self) -> None:
        if self.page_no() == 1:
            return
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 6, f"Page {self.page_no()}", align="C")


def _render_monthly_pdf(articles: list[dict], month_label: str, output_path: Path) -> None:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for art in articles:
        grouped[art.get("gs_paper") or "Prelims"].append(art)

    ordered_papers = [p for p in GS_ORDER if p in grouped] + sorted(
        p for p in grouped if p not in GS_ORDER
    )

    pdf = UPSCArchivePDF(month_label=month_label)

    # Title page
    pdf.add_page()
    pdf.ln(35)
    pdf.set_font("Helvetica", "B", 24)
    pdf.set_text_color(20, 45, 90)
    pdf.multi_cell(pdf.epw, 12, "UPSC Daily Brief", align="C")
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(60, 60, 60)
    pdf.multi_cell(pdf.epw, 9, _sanitize_latin1(f"{month_label} Current Affairs Magazine"), align="C")
    pdf.ln(10)

    pdf.set_draw_color(20, 45, 90)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin + 30, pdf.get_y(), pdf.w - pdf.r_margin - 30, pdf.get_y())
    pdf.ln(12)

    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(50, 50, 50)
    generated_str = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %B %Y")
    pdf.multi_cell(
        pdf.epw,
        7,
        _sanitize_latin1(
            f"Total Curated Cards: {len(articles)}\n"
            f"Compiled On: {generated_str} (IST)"
        ),
        align="C",
    )
    pdf.ln(10)

    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 45, 90)
    pdf.multi_cell(pdf.epw, 8, "Section Breakdown", align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(55, 55, 55)
    for paper in ordered_papers:
        pdf.multi_cell(pdf.epw, 6, _sanitize_latin1(f"{paper}: {len(grouped[paper])} cards"), align="C")

    # Content sections grouped by GS Paper
    for paper in ordered_papers:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(20, 45, 90)
        pdf.multi_cell(pdf.epw, 9, _sanitize_latin1(f"{paper} ({len(grouped[paper])} Updates)"))
        pdf.ln(2)

        for idx, card in enumerate(grouped[paper], start=1):
            if pdf.get_y() > pdf.h - 60:
                pdf.add_page()

            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "B", 11.5)
            pdf.set_text_color(15, 25, 45)
            pdf.multi_cell(pdf.epw, 6, _sanitize_latin1(f"{idx}. {card.get('headline', '')}"))

            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "I", 8.5)
            pdf.set_text_color(105, 105, 105)
            meta = (
                f"{card.get('published_date', '')}  |  "
                f"{card.get('micro_topic', '')}  |  "
                f"{card.get('source_name', '')}"
            )
            pdf.multi_cell(pdf.epw, 5, _sanitize_latin1(meta))
            pdf.ln(1)

            sections = [
                ("Actual News: ", card.get("actual_news", "")),
                ("UPSC Explanation: ", card.get("upsc_explanation", "")),
                ("Static Anchor: ", card.get("static_anchor", "")),
                ("Prelims Trigger: ", card.get("prelims_trigger", "")),
                ("Mains Angle: ", card.get("mains_angle", "")),
            ]
            for label, body in sections:
                if not body:
                    continue
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Helvetica", "B", 9.5)
                pdf.set_text_color(35, 55, 95)
                pdf.write(5.2, _sanitize_latin1(label))
                pdf.set_font("Helvetica", "", 9.5)
                pdf.set_text_color(35, 35, 35)
                pdf.multi_cell(pdf.epw, 5.2, _sanitize_latin1(body))

            pdf.ln(2)
            pdf.set_draw_color(225, 225, 225)
            pdf.set_line_width(0.2)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(4)

    pdf.output(str(output_path))


def _generate_daily_quiz(cards: list[dict]) -> list[PrelimsQuestion]:
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=60_000),
    )
    compact_cards = [
        {
            "gs_paper": c["gs_paper"],
            "micro_topic": c["micro_topic"],
            "headline": c["headline"],
            "actual_news": c["actual_news"],
            "upsc_explanation": c["upsc_explanation"],
            "prelims_trigger": c["prelims_trigger"],
        }
        for c in cards
    ]
    prompt = json.dumps(compact_cards, ensure_ascii=False)

    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            print(
                f"[Stage 6] Generating 5 daily Prelims MCQs with Gemini "
                f"({GEMINI_CARD_MODEL}, attempt {attempt}/{max_attempts})..."
            )
            response = client.models.generate_content(
                model=GEMINI_CARD_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=QUIZ_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=DailyQuizResponse,
                    temperature=0.2,
                ),
            )
            parsed = DailyQuizResponse.model_validate_json(response.text)
            print(f"[Stage 6] Gemini returned {len(parsed.questions)} Prelims MCQs.")
            return parsed.questions[:5]
        except errors.APIError as exc:
            is_transient = exc.code in (429, 503) or any(
                tok in str(exc) for tok in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")
            )
            if is_transient and attempt < max_attempts:
                print(
                    f"[Stage 6] Transient API error ({exc.code}) generating quiz "
                    f"(attempt {attempt}/{max_attempts}). Pausing 3s before retry..."
                )
                time.sleep(3)
                continue
            print(f"[Stage 6] Daily quiz generation failed: {exc}")
            traceback.print_exc()
            raise
        except Exception as exc:
            if (
                any(tok in str(exc) for tok in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE"))
                and attempt < max_attempts
            ):
                print(
                    f"[Stage 6] Transient error generating quiz "
                    f"(attempt {attempt}/{max_attempts}). Pausing 3s before retry..."
                )
                time.sleep(3)
                continue
            print(f"[Stage 6] Daily quiz generation failed: {exc}")
            traceback.print_exc()
            raise

    raise RuntimeError("Daily quiz generation exhausted retries.")


def publish_daily_quiz(supabase: Client, cards: list[dict], published_date: str) -> None:
    if not cards:
        print("[Stage 6] Error: 0 cards provided for daily quiz generation.")
        sys.exit(1)

    questions = _generate_daily_quiz(cards)
    if len(questions) != 5:
        print(f"[Stage 6] Error: Expected 5 quiz questions, got {len(questions)}.")
        sys.exit(1)

    quiz_rows = [
        {
            "published_date": published_date,
            "question": q.question.strip(),
            "options": [opt.strip() for opt in q.options],
            "correct_index": q.correct_index,
            "explanation": q.explanation.strip(),
            "gs_paper": q.gs_paper,
        }
        for q in questions
    ]

    try:
        print(f"[Stage 6] Saving {len(quiz_rows)} MCQs to public.daily_quizzes for {published_date}...")
        supabase.table("daily_quizzes").delete().eq("published_date", published_date).execute()
        insert_res = supabase.table("daily_quizzes").insert(quiz_rows).execute()
        inserted_count = len(insert_res.data or [])
        if inserted_count == 0:
            print("[Stage 6] Error: 0 quiz questions were inserted into public.daily_quizzes.")
            sys.exit(1)
        print(f"[Stage 6] Replaced daily_quizzes for {published_date} with {inserted_count} Prelims MCQs.")
    except Exception as exc:
        print(f"[Stage 6] Failed to save daily_quizzes for {published_date}: {exc}")
        traceback.print_exc()
        raise


def compile_previous_month_pdf(supabase: Client, published_date: str | None = None) -> None:
    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    ref_date = date.fromisoformat(published_date) if published_date else today_ist
    first_of_this_month = ref_date.replace(day=1)
    last_of_prev_month = first_of_this_month - timedelta(days=1)
    first_of_prev_month = last_of_prev_month.replace(day=1)

    month_key = last_of_prev_month.strftime("%Y-%m")
    month_label = last_of_prev_month.strftime("%B %Y")

    try:
        print(f"[Stage 6] Checking monthly_pdfs for {month_label} ({month_key})...")
        existing = (
            supabase.table("monthly_pdfs")
            .select("id, month_key")
            .eq("month_key", month_key)
            .execute()
        )
        if existing.data:
            print(f"[Stage 6] Monthly PDF for {month_label} ({month_key}) already exists. Skipping.")
            return

        print(f"[Stage 6] Querying daily_news rows for {month_label} ({month_key})...")
        news_res = (
            supabase.table("daily_news")
            .select("*")
            .gte("published_date", first_of_prev_month.isoformat())
            .lt("published_date", first_of_this_month.isoformat())
            .order("published_date", desc=False)
            .order("gs_paper", desc=False)
            .limit(1000)
            .execute()
        )
        articles = news_res.data or []
        print(f"[Stage 6] Found {len(articles)} daily_news rows for {month_label} ({month_key}).")
        if not articles:
            print(
                f"[Stage 6] No daily_news rows found for {month_label} ({month_key}). "
                "Skipping PDF compilation."
            )
            return
    except Exception as exc:
        print(f"[Stage 6] Monthly PDF query failed for {month_key}: {exc}")
        traceback.print_exc()
        raise

    pdf_path = Path(tempfile.gettempdir()) / f"upsc_archive_{month_key}.pdf"
    try:
        print(f"[Stage 6] Rendering {month_label} PDF ({len(articles)} cards)...")
        _render_monthly_pdf(articles, month_label, pdf_path)
        storage_path = f"archives/{month_key}.pdf"

        print(f"[Stage 6] Uploading {month_key}.pdf to monthly-pdfs bucket...")
        with open(pdf_path, "rb") as f:
            supabase.storage.from_("monthly-pdfs").upload(
                path=storage_path,
                file=f,
                file_options={
                    "content-type": "application/pdf",
                    "cache-control": "3600",
                    "upsert": "true",
                },
            )

        public_url = supabase.storage.from_("monthly-pdfs").get_public_url(storage_path)

        print(f"[Stage 6] Upserting {month_key} metadata into public.monthly_pdfs...")
        supabase.table("monthly_pdfs").upsert(
            {
                "month_key": month_key,
                "month_label": month_label,
                "pdf_url": public_url,
                "article_count": len(articles),
            },
            on_conflict="month_key",
        ).execute()

        print(f"[Stage 6] Compiled & uploaded {month_label} PDF ({len(articles)} cards) -> {public_url}")
    except Exception as exc:
        print(f"[Stage 6] Monthly PDF compile/upload failed for {month_key}: {exc}")
        traceback.print_exc()
        raise
    finally:
        if pdf_path.exists():
            pdf_path.unlink()


def prune_old_news(supabase: Client, days_to_keep: int = 30) -> None:
    try:
        print(f"[Stage 6] Running prune_old_unsaved_news RPC (days_to_keep={days_to_keep})...")
        res = supabase.rpc("prune_old_unsaved_news", {"days_to_keep": days_to_keep}).execute()
        print(f"[Stage 6] Pruned expired unsaved news rows (days_to_keep={days_to_keep}): {res.data}")
    except Exception as exc:
        print(f"[Stage 6] prune_old_unsaved_news RPC failed: {exc}")
        traceback.print_exc()
        raise


def run_stage6_extras(cards: list[dict], published_date: str) -> None:
    supabase = create_client(
        SUPABASE_URL,
        SUPABASE_SECRET_KEY,
        options=ClientOptions(postgrest_client_timeout=30, storage_client_timeout=45),
    )
    publish_daily_quiz(supabase, cards, published_date)
    compile_previous_month_pdf(supabase, published_date)
    prune_old_news(supabase, days_to_keep=30)
