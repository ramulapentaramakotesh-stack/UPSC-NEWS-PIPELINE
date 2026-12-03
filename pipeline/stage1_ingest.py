import calendar
import hashlib
import html
import re
import time
from datetime import datetime, timezone

import feedparser
import httpx

from pipeline.config import HTTP_HEADERS, LOOKBACK_HOURS, RSS_FEEDS
from pipeline.schemas import RawArticle

TAG_RE = re.compile(r"<[^>]+>")
GNEWS_SUFFIX_RE = re.compile(
    r"\s*-\s*(?:The Indian Express|(?:www\.)?pib\.gov\.in|Press Information Bureau)\s*$",
    re.IGNORECASE,
)


def _clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_title(text: str) -> str:
    cleaned = GNEWS_SUFFIX_RE.sub("", _clean_text(text)).strip(" -")
    return cleaned


def _parse_timestamp(entry) -> float:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return float(calendar.timegm(parsed))
    return time.time()


def fetch_recent_articles() -> list[RawArticle]:
    cutoff_ts = datetime.now(timezone.utc).timestamp() - (LOOKBACK_HOURS * 3600)
    articles: list[RawArticle] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HTTP_HEADERS, timeout=18.0, follow_redirects=True) as client:
        for feed_cfg in RSS_FEEDS:
            feed_label = f"{feed_cfg['source_name']} - {feed_cfg['section']}"
            try:
                resp = client.get(feed_cfg["url"])
                resp.raise_for_status()
                parsed_feed = feedparser.parse(resp.content)
            except Exception as exc:
                print(f"[Stage 1] Feed skipped ({feed_label}): {exc}")
                continue

            total_entries = len(parsed_feed.entries)
            kept_from_feed = 0

            for entry in parsed_feed.entries:
                url = (entry.get("link") or "").strip()
                title = _clean_title(entry.get("title", ""))
                if not url or not title or url in seen_urls:
                    continue

                pub_ts = _parse_timestamp(entry)
                if pub_ts < cutoff_ts:
                    continue

                summary = _clean_text(entry.get("summary") or entry.get("description") or "")
                uid = hashlib.md5(url.encode("utf-8")).hexdigest()[:10]
                seen_urls.add(url)
                kept_from_feed += 1

                articles.append(
                    RawArticle(
                        uid=uid,
                        title=title,
                        summary=summary[:500],
                        url=url,
                        source_name=feed_cfg["source_name"],
                        section=feed_cfg["section"],
                        priority=feed_cfg["priority"],
                        published_ts=pub_ts,
                    )
                )

            print(
                f"[Stage 1] {feed_label}: returned {total_entries} items "
                f"({kept_from_feed} within {LOOKBACK_HOURS}h)."
            )

    print(f"[Stage 1] Ingested {len(articles)} raw items from RSS feeds.")
    return articles