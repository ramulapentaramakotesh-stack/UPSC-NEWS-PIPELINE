from datetime import datetime
from zoneinfo import ZoneInfo

from pipeline.stage1_ingest import fetch_recent_articles
from pipeline.stage2_filter import filter_and_deduplicate
from pipeline.stage3_triage import triage_candidates
from pipeline.stage4_cards import build_upsc_cards
from pipeline.stage5_publish import publish_to_supabase


def run_pipeline() -> None:
    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    print(f"=== Starting UPSC Daily Brief Pipeline for {today_ist} (IST) ===")

    raw_articles = fetch_recent_articles()
    if not raw_articles:
        print("No recent RSS entries found. Stopping.")
        return

    candidates = filter_and_deduplicate(raw_articles)
    winners = triage_candidates(candidates)
    if not winners:
        print("No articles passed UPSC triage threshold today.")
        return

    cards = build_upsc_cards(winners, published_date=today_ist)
    publish_to_supabase(cards, published_date=today_ist)
    print("=== Pipeline Completed Successfully ===")


if __name__ == "__main__":
    run_pipeline()