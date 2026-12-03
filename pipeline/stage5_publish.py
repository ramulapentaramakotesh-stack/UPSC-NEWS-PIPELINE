import asyncio
import socket
import sys
import tempfile
import traceback
from pathlib import Path

import aiohttp
import edge_tts
from mutagen.mp3 import MP3
from supabase import ClientOptions, create_client

from pipeline.config import SUPABASE_SECRET_KEY, SUPABASE_URL, TTS_RATE, TTS_VOICE


def _build_audio_script(cards: list[dict], published_date: str) -> str:
    lines = [
        f"Good morning. Here is your 5-minute UPSC daily brief for {published_date}. "
        f"We have {len(cards)} high-yield updates today."
    ]
    for idx, c in enumerate(cards, start=1):
        lines.append(
            f"Update {idx}, {c['gs_paper']}, {c['micro_topic']}. "
            f"{c['headline']}. "
            f"{c['actual_news']} "
            f"Exam context: {c['upsc_explanation']} "
            f"Prelims trigger: {c['prelims_trigger']}."
        )
    lines.append("That concludes today's brief. Stay consistent.")
    return "\n\n".join(lines)


async def _synthesize_mp3(script: str, output_path: Path) -> int:
    async with aiohttp.TCPConnector(family=socket.AF_INET) as connector:
        communicate = edge_tts.Communicate(
            text=script,
            voice=TTS_VOICE,
            rate=TTS_RATE,
            connector=connector,
            connect_timeout=10,
            receive_timeout=30,
        )
        await communicate.save(str(output_path))
    audio_info = MP3(str(output_path))
    return int(round(audio_info.info.length))


def publish_to_supabase(cards: list[dict], published_date: str) -> None:
    if not cards:
        print("[Stage 5] Error: 0 cards to publish. Exiting with failure.")
        sys.exit(1)

    supabase = create_client(
        SUPABASE_URL,
        SUPABASE_SECRET_KEY,
        options=ClientOptions(postgrest_client_timeout=30, storage_client_timeout=45),
    )

    # 1. Upsert daily news cards (idempotent on UNIQUE source_url)
    print(f"[Stage 5] Upserting {len(cards)} cards into public.daily_news...")
    upsert_res = supabase.table("daily_news").upsert(cards, on_conflict="source_url").execute()
    inserted_count = len(upsert_res.data or [])
    if inserted_count == 0:
        print("[Stage 5] Error: 0 cards were inserted/upserted into public.daily_news.")
        sys.exit(1)
    print(f"[Stage 5] Upserted {inserted_count} cards into public.daily_news.")

    # 2. Generate & upload daily commute MP3 (graceful fallback if edge-tts throttles CI IP)
    mp3_path = Path(tempfile.gettempdir()) / f"upsc_brief_{published_date}.mp3"
    script = _build_audio_script(cards, published_date)

    try:
        print(f"[Stage 5] Synthesizing daily MP3 with edge-tts (45s timeout)...")
        duration_secs = asyncio.run(
            asyncio.wait_for(_synthesize_mp3(script, mp3_path), timeout=45)
        )
        print(f"[Stage 5] Synthesized {duration_secs}s MP3; uploading to daily-audio...")
        storage_path = f"briefs/{published_date}.mp3"

        with open(mp3_path, "rb") as f:
            supabase.storage.from_("daily-audio").upload(
                path=storage_path,
                file=f,
                file_options={
                    "content-type": "audio/mpeg",
                    "cache-control": "3600",
                    "upsert": "true",
                },
            )

        public_url = supabase.storage.from_("daily-audio").get_public_url(storage_path)

        supabase.table("daily_audio_briefs").upsert(
            {
                "published_date": published_date,
                "audio_url": public_url,
                "duration_seconds": duration_secs,
                "article_count": len(cards),
            },
            on_conflict="published_date",
        ).execute()

        print(f"[Stage 5] Uploaded {duration_secs}s MP3 -> {public_url}")
    except TimeoutError:
        print("[Stage 5] Audio synthesis timed out after 45s (text cards still published); continuing.")
    except Exception as exc:
        # Text cards are already live in Supabase; never fail the entire morning run over TTS
        print(f"[Stage 5] Audio generation/upload warning (text cards still published): {exc}")
        traceback.print_exc()
    finally:
        if mp3_path.exists():
            mp3_path.unlink()