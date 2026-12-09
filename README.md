# UPSC Daily Brief Pipeline

Automated Python ETL + AI curation pipeline that collects daily Indian current affairs from trusted UPSC sources, filters and scores them against the UPSC CSE syllabus with Google Gemini, synthesizes structured study cards, a daily audio brief, and 5 Prelims MCQs, compiles completed-month PDF magazines, and publishes everything to Supabase.

---

## Pipeline Stages

Orchestrated by [`main.py`](main.py) in `Asia/Kolkata` (IST) time, failing fast (`sys.exit(1)`) if any critical stage yields zero output:

1. **Stage 1 — RSS Ingestion ([`pipeline/stage1_ingest.py`](pipeline/stage1_ingest.py))**
   - Fetches articles within a **48-hour lookback window** (`LOOKBACK_HOURS = 48`) from:
     - *The Indian Express* — Explained, Editorial, Economy (via Google News `en-IN` RSS)
     - *PIB* — Official Releases (via Google News `en-IN` RSS)
     - *The Hindu* — National (`https://www.thehindu.com/news/national/feeder/default.rss`)
   - Strips Google News source suffixes, deduplicates by URL, and logs per-feed item counts.

2. **Stage 2 — Noise Filter & Deduplication ([`pipeline/stage2_filter.py`](pipeline/stage2_filter.py))**
   - Removes non-UPSC noise (sports, crime, stock tips, party politics, routine greetings) via deterministic regex patterns (`NOISE_PATTERNS`).
   - Merges cross-source duplicates using TF-IDF (1–2 n-grams) + cosine similarity (`DEDUP_SIMILARITY_THRESHOLD = 0.68`), keeping higher-priority sources (`Explained` > `Editorial`/`PIB`/`The Hindu` > `Economy`) while preserving secondary context, and caps candidates to the top 50.

3. **Stage 3 — UPSC Syllabus Triage ([`pipeline/stage3_triage.py`](pipeline/stage3_triage.py))**
   - Runs one batched `google-genai` call (`GEMINI_TRIAGE_MODEL`, defaulting to `gemini-3.5-flash-lite`, 60s HTTP timeout) with strict Pydantic JSON output (`TriageBatchResponse`).
   - Scores every candidate from `1–10` across `GS1`, `GS2`, `GS3`, `GS4`, and `Prelims`, keeping articles with `relevance_score >= 7` (with a slow-day fallback to `>= 6` if fewer than 3 pass) and selecting up to `MAX_DAILY_CARDS = 10`.

4. **Stage 4 — Two-Part Study Card Synthesis ([`pipeline/stage4_cards.py`](pipeline/stage4_cards.py))**
   - Extracts full article text via `httpx` + `trafilatura` (skipping `news.google.com` JS redirects and falling back cleanly to RSS summaries + merged context).
   - Generates structured `GeneratedCard` JSON (`headline`, `actual_news`, `upsc_explanation`, `static_anchor`, `prelims_trigger`, `mains_angle`, `gs_paper`, `micro_topic`) using `GEMINI_CARD_MODEL` (default `gemini-3.5-flash-lite`) with 3-second backoff retries on `429`/`503` errors.

5. **Stage 5 — Supabase Publish & Daily Audio Brief ([`pipeline/stage5_publish.py`](pipeline/stage5_publish.py))**
   - Upserts cards into `public.daily_news` (`on_conflict="source_url"`).
   - Generates a spoken audio brief MP3 via `edge-tts` (IPv4 connector + 45s `asyncio.wait_for` timeout so CI cloud-IP stalls never hang the run), uploads to Supabase Storage (`daily-audio/briefs/{YYYY-MM-DD}.mp3`), and upserts metadata into `public.daily_audio_briefs`.

6. **Stage 6 — Prelims Quiz, Monthly Magazine & Cleanup ([`pipeline/stage6_extras.py`](pipeline/stage6_extras.py))**
   - **Daily 5-Question Prelims Quiz:** Makes one batched Gemini call (`DailyQuizResponse`) to create 5 statement-based UPSC Prelims MCQs with 4 options, `correct_index` (`0–3`), a 2-sentence `explanation`, and `gs_paper`; idempotently replaces rows in `public.daily_quizzes` for `published_date`.
   - **Completed-Month PDF Compiler:** Checks `public.monthly_pdfs` for the previous completed IST calendar month (`YYYY-MM`). If missing and `daily_news` rows exist for that month, compiles an A4 PDF magazine with `fpdf2` (title page + cards grouped by GS paper), uploads to `monthly-pdfs/archives/{YYYY-MM}.pdf`, and upserts into `public.monthly_pdfs`.
   - **Rolling 30-Day Cleanup:** Calls the Supabase RPC `prune_old_unsaved_news` with `{"days_to_keep": 30}`.

---

## Repository Structure

```text
upsc-news-pipeline/
├── .github/workflows/
│   └── daily_brief.yml        # Scheduled daily GitHub Actions workflow (06:45 AM IST)
├── pipeline/
│   ├── __init__.py
│   ├── config.py              # Env loading, RSS feeds, thresholds, noise regexes
│   ├── schemas.py             # Pydantic models for articles, triage, cards, and quizzes
│   ├── stage1_ingest.py       # RSS ingestion with 48h lookback
│   ├── stage2_filter.py       # Regex noise filter & TF-IDF deduplication
│   ├── stage3_triage.py       # Batched Gemini syllabus scoring
│   ├── stage4_cards.py        # Article extraction & Gemini card generation
│   ├── stage5_publish.py      # Supabase upsert & edge-tts MP3 upload
│   └── stage6_extras.py       # Daily 5-MCQ quiz, monthly PDF compiler & RPC prune
├── .env.example               # Placeholder environment variables template
├── .gitignore
├── main.py                    # Pipeline entrypoint
└── requirements.txt           # Python dependencies
```

---

## Supabase Prerequisites

Before running the pipeline, ensure your Supabase project has:

- **Tables:**
  - `public.daily_news` (with `UNIQUE` constraint on `source_url`)
  - `public.daily_audio_briefs` (with `UNIQUE` constraint on `published_date`)
  - `public.daily_quizzes`
  - `public.monthly_pdfs` (with `UNIQUE` constraint on `month_key`)
- **Storage Buckets:**
  - `daily-audio`
  - `monthly-pdfs`
- **RPC Function:**
  - `prune_old_unsaved_news(days_to_keep integer)`

> **Note:** Use a Supabase **Secret / `service_role` key** (`sb_secret_...`) for `SUPABASE_SECRET_KEY`. A publishable/anon key (`sb_publishable_...`) will be blocked by Row-Level Security (`42501`) during writes.

---

## Local Setup & Usage

Requires **Python 3.13+**.

1. **Clone and create a virtual environment:**

   ```bash
   git clone https://github.com/ramulapentaramakotesh-stack/upsc-news-pipeline.git
   cd upsc-news-pipeline
   python -m venv .venv
   ```

   Activate `.venv` and install dependencies:

   - **Windows (PowerShell):**
     ```powershell
     .\.venv\Scripts\Activate.ps1
     pip install -r requirements.txt
     ```
   - **macOS / Linux:**
     ```bash
     source .venv/bin/activate
     pip install -r requirements.txt
     ```

2. **Configure environment variables:**

   Copy `.env.example` to `.env` and fill in your real keys (never commit `.env`):

   | Variable | Required | Default | Description |
   | :--- | :--- | :--- | :--- |
   | `SUPABASE_URL` | Yes | — | Your Supabase project URL |
   | `SUPABASE_SECRET_KEY` | Yes | — | Supabase Secret / `service_role` key (`sb_secret_...`) |
   | `GEMINI_API_KEY` | Yes | — | Google Gemini API key |
   | `GEMINI_TRIAGE_MODEL` | No | `gemini-3.5-flash-lite` | Model used for Stage 3 headline triage |
   | `GEMINI_CARD_MODEL` | No | `gemini-3.5-flash-lite` | Model used for Stage 4 cards & Stage 6 MCQs |
   | `TTS_VOICE` | No | `en-IN-NeerjaNeural` | `edge-tts` voice for daily audio brief |
   | `TTS_RATE` | No | `+5%` | Speech rate for `edge-tts` |

3. **Run the pipeline:**

   ```bash
   python -u main.py
   ```

---

## GitHub Actions Automation

[`.github/workflows/daily_brief.yml`](.github/workflows/daily_brief.yml) runs `python -u main.py` on `ubuntu-latest` (Python 3.13, 10-minute timeout):
- **Schedule:** `15 1 * * *` (01:15 UTC / **06:45 AM IST** daily)
- **Manual trigger:** `workflow_dispatch` from the GitHub Actions tab

Configure these repository secrets in **Settings → Secrets and variables → Actions**:
- `SUPABASE_URL`
- `SUPABASE_SECRET_KEY`
- `GEMINI_API_KEY`
