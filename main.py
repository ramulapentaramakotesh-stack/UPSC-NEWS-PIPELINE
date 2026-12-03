import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from pipeline.stage1_ingest import fetch_recent_articles
from pipeline.stage2_filter import filter_and_deduplicate
from pipeline.stage3_triage import triage_candidates
from pipeline.stage4_cards import build_upsc_cards
from pipeline.stage5_publish import publish_to_supabase
from pipeline.stage6_extras import run_stage6_extras


def run_pipeline() -> None:
    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    print(f"=== Starting UPSC Daily Brief Pipeline for {today_ist} (IST) ===")

    raw_articles = fetch_recent_articles()
    if not raw_articles:
        print("Error: 0 articles ingested from RSS feeds. Exiting with failure.")
        sys.exit(1)

    candidates = filter_and_deduplicate(raw_articles)
    if not candidates:
        print("Error: 0 candidates survived Stage 2 filtering. Exiting with failure.")
        sys.exit(1)

    winners = triage_candidates(candidates)
    if not winners:
        print("Error: 0 articles survived UPSC triage threshold today. Exiting with failure.")
        sys.exit(1)

    cards = build_upsc_cards(winners, published_date=today_ist)
    if not cards:
        print("Error: 0 UPSC cards generated in Stage 4. Exiting with failure.")
        sys.exit(1)

    publish_to_supabase(cards, published_date=today_ist)
    run_stage6_extras(cards, published_date=today_ist)
    print("=== Pipeline Completed Successfully ===")


if __name__ == "__main__":
    run_pipeline()