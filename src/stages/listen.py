"""Stage 1 - Listen. Run every enabled source and concatenate their Candidates.

Rotation: creators (channel seeds) run every time (RSS, fast); keyword seeds rotate a
window of `seeds_per_run` per call, so a full mine stays a couple of minutes while still
covering the whole niche over a few runs.
"""

import logging

from ..sources.autocomplete import AutocompleteSource
from ..sources.comments_source import CommentsSource
from ..sources.news import NewsSource
from ..sources.youtube import YouTubeSource

logger = logging.getLogger(__name__)


def _rotate(items, offset, n):
    if not items or n is None or n >= len(items):
        return items, offset
    off = offset % len(items)
    window = [items[(off + i) % len(items)] for i in range(n)]
    return window, (off + n) % len(items)


def run_listen(cfg, dedup, max_keywords=None):
    src = cfg.get("sources", default={}) or {}
    yt_all = cfg.seeds.get("youtube", []) or []
    channels = [s for s in yt_all if s.get("type") == "channel"]
    keywords = [s for s in yt_all if s.get("type") == "keyword"]

    kw_window, dedup.mine_offset = _rotate(keywords, dedup.mine_offset, max_keywords)
    windowed = {**cfg.seeds, "youtube": channels + kw_window}

    candidates, yt_cands = [], []

    if (src.get("youtube") or {}).get("enabled", True):
        yt_cands = YouTubeSource(cfg, dedup).fetch(windowed)
        candidates += yt_cands

    if (src.get("autocomplete") or {}).get("enabled", True):
        candidates += AutocompleteSource(cfg).fetch(kw_window)

    if (src.get("news") or {}).get("enabled", False):
        candidates += NewsSource(cfg).fetch(cfg.seeds.get("news", []))

    if (src.get("comments") or {}).get("enabled", True):
        candidates += CommentsSource(cfg).fetch_from(yt_cands)

    logger.info(f"Listen: {len(candidates)} candidates across enabled sources")
    return candidates
