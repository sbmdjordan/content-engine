"""News source: recent items from RSS feeds as ideas (the trending-now signal).

Free, no key. Recent entries score higher (recency = momentum). Bad/empty feeds are
skipped silently, so a wrong URL just contributes nothing.
"""

import calendar
import logging
from datetime import datetime, timezone

import feedparser

from ..models import Candidate
from .base import Source

logger = logging.getLogger(__name__)


def _entry_date(entry):
    """ISO date string for an entry's ORIGINAL publish time only - never falls back to
    updated_parsed, which is an edit timestamp, not when the piece was first published.
    Returns "" if the feed genuinely doesn't expose a publish date (honest > guessed)."""
    t = entry.get("published_parsed")
    if not t:
        return ""
    try:
        return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc).isoformat()
    except Exception:
        return ""


def _age_days(entry, now):
    # Freshness-window filtering (is this recent enough to surface at all) is more
    # forgiving than display - updated_parsed is an acceptable fallback here.
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return None
    try:
        dt = datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
        return (now - dt).days
    except Exception:
        return None


class NewsSource(Source):
    name = "News"

    def __init__(self, cfg):
        self.days = 14
        self.per_feed = 8

    def fetch(self, feeds, limit_seeds=None):
        out = []
        now = datetime.now(timezone.utc)
        for f in feeds or []:
            url = f.get("feed_url")
            cluster = f.get("cluster", "")
            if not url:
                continue
            try:
                parsed = feedparser.parse(url)
            except Exception as e:
                logger.warning(f"news feed failed {url}: {e}")
                continue
            publisher = (parsed.feed or {}).get("title", "") or f.get("note", "")
            kept = 0
            for e in parsed.entries[:self.per_feed]:
                title = (e.get("title") or "").strip()
                link = e.get("link") or ""
                if not title or not link:
                    continue
                age = _age_days(e, now)
                if age is not None and age > self.days:
                    continue
                signal = 0.6 if (age is not None and age <= 3) else 0.45
                out.append(Candidate(
                    title=title, url=link, source=self.name, cluster=cluster,
                    signal_score=signal, channel_title=publisher,
                    published_at=_entry_date(e), raw={"kind": "news", "age_days": age},
                ))
                kept += 1
            logger.info(f"News {url}: {kept} recent items")
        return out
