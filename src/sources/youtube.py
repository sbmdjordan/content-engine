"""YouTube source: the spine. Runs the vendored scraper over tagged seeds and emits
overperforming videos as Candidates, using the age-adjusted outlier formula.
"""

import logging
import math
from datetime import datetime, timezone

import requests

from vendor.youtube.api_client import YTDLPClient
from vendor.youtube.channel_stats import ChannelAnalyzer
from vendor.youtube.search import VideoSearcher

from ..models import Candidate
from .base import Source

logger = logging.getLogger(__name__)

_YT_API = "https://www.googleapis.com/youtube/v3"


def _age_days(published_str, now):
    if not published_str:
        return 30
    try:
        published = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        return max((now - published).days, 1)
    except (ValueError, TypeError):
        return 30


class YouTubeSource(Source):
    name = "YouTube"

    def __init__(self, cfg, dedup):
        self.cfg = cfg
        self.dedup = dedup

        rl = cfg.get("rate_limit", default={}) or {}
        self.client = YTDLPClient(
            min_delay=rl.get("scraper_min_delay", 2.0),
            max_delay=rl.get("scraper_max_delay", 5.0),
            channel_delay=rl.get("channel_delay", 3.0),
        )
        self.searcher = VideoSearcher(self.client)
        self.analyzer = ChannelAnalyzer(
            self.client,
            config={"channel_videos_to_compare": cfg.get("scoring", "channel_videos_to_compare", default=9)},
        )
        # warm the channel baseline cache from previous runs
        self.analyzer.load_cache(dedup.channel_cache)

        self.threshold = cfg.get("scoring", "outlier_threshold", default=6.0)
        self.channel_threshold = cfg.get("scoring", "channel_outlier_threshold", default=1.5)
        self.norm_cap = cfg.get("scoring", "outlier_norm_cap", default=3.0)
        self.min_views = cfg.get("scoring", "min_views", default=5000)
        self.min_subs = cfg.get("scoring", "min_subscribers", default=1000)
        self.search_max = cfg.get("run", "search_max", default=25)
        self.channel_videos = cfg.get("run", "channel_videos", default=15)
        self.days_lookback = cfg.get("run", "days_lookback", default=120)
        self.api_key = cfg.env("YOUTUBE_API_KEY")

    def fetch(self, seeds, limit_seeds=None):
        yt_seeds = seeds.get("youtube", []) or []
        if limit_seeds:
            yt_seeds = yt_seeds[:limit_seeds]

        candidates = []
        for seed in yt_seeds:
            cluster = seed.get("cluster", "")
            stype = seed.get("type", "keyword")
            try:
                if stype == "keyword":
                    videos = self.searcher.search(
                        seed["query"], max_results=self.search_max, days_lookback=self.days_lookback
                    )
                    label = seed.get("query", "")
                elif stype == "channel":
                    videos = self._channel_videos(seed["channel_id"], channel_title=seed.get("note", ""))
                    label = seed.get("note") or seed.get("channel_id", "")
                else:
                    logger.warning(f"Unknown seed type: {stype}")
                    continue
            except Exception as e:
                logger.warning(f"Seed failed ({seed}): {e}")
                continue

            self._enrich_publish_dates(videos)
            found = self._score_videos(videos, cluster, is_channel=(stype == "channel"))
            logger.info(
                f"Seed '{label}' [{cluster}]: {len(found)} outlier candidates "
                f"from {len(videos)} videos"
            )
            candidates.extend(found)

        # hand the (now warmer) channel cache back to dedup for saving
        self.dedup.channel_cache = self.analyzer.export_cache()
        return candidates

    def _channel_videos(self, channel_id, channel_title=""):
        # Pull from the RSS feed (same source as the baseline): it carries view_count and
        # publish date, which flat channel extraction does not reliably provide.
        rss = self.analyzer._fetch_rss_videos(channel_id) or []
        videos = []
        for v in rss[:self.channel_videos]:
            vid = v.get("video_id")
            if not vid:
                continue
            videos.append({
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": v.get("title", ""),
                "channel_id": channel_id,
                "channel_title": channel_title,
                "published_at": v.get("published_at", ""),
                "thumbnail_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "view_count": v.get("view_count", 0),
            })
        return videos

    def _enrich_publish_dates(self, videos):
        """Fill in the real publish date for videos yt-dlp's flat search returned without
        one (it omits upload date entirely). One videos.list?part=snippet pass, batched in
        50s, over just the ids still missing a date - cheap (1 quota unit per call
        regardless of batch size) and reliable, unlike the channel-RSS-window fallback
        (which only covers a channel's last ~15 uploads, missing older search results)."""
        missing = [v for v in videos if v.get("video_id") and not v.get("published_at")]
        if not missing or not self.api_key:
            return
        by_id = {v["video_id"]: v for v in missing}
        try:
            ids = list(by_id.keys())
            for i in range(0, len(ids), 50):
                batch = ids[i:i + 50]
                r = requests.get(f"{_YT_API}/videos", params={
                    "part": "snippet", "id": ",".join(batch), "key": self.api_key,
                }, timeout=10)
                if r.status_code != 200:
                    continue
                for item in r.json().get("items", []):
                    v = by_id.get(item["id"])
                    if v:
                        v["published_at"] = item.get("snippet", {}).get("publishedAt", "")
        except Exception as e:
            logger.warning(f"Video publish-date enrichment failed: {e}")

    def _score_videos(self, videos, cluster, is_channel=False):
        now = datetime.now(timezone.utc)
        # creator (channel) seeds use a lower bar; their videos are judged vs their own median
        threshold = self.channel_threshold if is_channel else self.threshold
        out = []
        for v in videos:
            url = v.get("url")
            if not url or self.dedup.is_url_seen(url):
                continue
            views = v.get("view_count") or 0
            if is_channel:
                if views <= 0:        # creators: trust the self-outlier test, skip the view floor
                    continue
            elif views < self.min_views:
                continue
            channel_id = v.get("channel_id")
            if not channel_id:
                continue

            baseline = self.analyzer.get_channel_baseline(channel_id, exclude_video_id=v.get("video_id"))
            if not baseline or baseline["subscriber_count"] < self.min_subs:
                continue

            published_str = v.get("published_at") or self.analyzer.get_video_date(
                channel_id, v.get("video_id")
            ) or ""
            video_age_days = _age_days(published_str, now)

            median_views = baseline["median_views"]
            median_age = baseline["median_age_days"]
            if median_views <= 0:
                continue

            raw_ratio = views / median_views
            age_factor = math.sqrt(median_age / max(video_age_days, 1))
            outlier_ratio = raw_ratio * age_factor
            if outlier_ratio < threshold:
                continue

            signal = min(outlier_ratio / (threshold * self.norm_cap), 1.0)
            out.append(Candidate(
                title=v.get("title", ""),
                url=url,
                source=self.name,
                cluster=cluster,
                signal_score=round(signal, 3),
                video_id=v.get("video_id", ""),
                channel_title=v.get("channel_title", ""),
                view_count=v.get("view_count") or 0,
                outlier_ratio=round(outlier_ratio, 2),
                thumbnail_url=v.get("thumbnail_url", ""),
                published_at=published_str,
                raw=v,
            ))
        return out
