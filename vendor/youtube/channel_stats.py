"""Channel analysis: subscriber count + baseline for outlier scoring.

Uses YouTube RSS feeds for video dates/views (fast, ~1s per channel)
and yt-dlp flat extraction for subscriber count.
"""

import logging
import statistics as stats_module
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# XML namespaces used by YouTube RSS feeds
RSS_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


class ChannelAnalyzer:
    """Analyzes a YouTube channel's typical video performance for outlier detection."""

    def __init__(self, client, config=None):
        config = config or {}
        self.client = client
        self.videos_to_compare = config.get("channel_videos_to_compare", 9)
        # In-memory cache: channel_id -> baseline dict
        self._cache = {}
        # RSS cache: channel_id -> list of video dicts (avoids re-fetching)
        self._rss_cache = {}

    def _fetch_rss_videos(self, channel_id):
        """
        Fetch recent videos from a channel's RSS feed.

        Fast (~1s), returns up to 15 videos with video_id, title,
        published_at, and view_count.

        Returns:
            List of dicts with video_id, published_at, view_count, title
        """
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                xml_data = resp.read()
        except Exception as e:
            logger.warning(f"RSS feed error for {channel_id}: {e}")
            return []

        try:
            root = ET.fromstring(xml_data)
        except ET.ParseError as e:
            logger.warning(f"RSS parse error for {channel_id}: {e}")
            return []

        videos = []
        for entry in root.findall("atom:entry", RSS_NS):
            vid_id_el = entry.find("yt:videoId", RSS_NS)
            title_el = entry.find("atom:title", RSS_NS)
            pub_el = entry.find("atom:published", RSS_NS)
            stats_el = entry.find("media:group/media:community/media:statistics", RSS_NS)

            if vid_id_el is None or pub_el is None:
                continue

            view_count = 0
            if stats_el is not None:
                try:
                    view_count = int(stats_el.get("views", "0"))
                except (ValueError, TypeError):
                    pass

            videos.append({
                "video_id": vid_id_el.text,
                "title": title_el.text if title_el is not None else "",
                "published_at": pub_el.text,
                "view_count": view_count,
            })

        return videos

    def _get_subscriber_count(self, channel_id):
        """Get subscriber count using yt-dlp flat extraction of channel page."""
        channel_meta, _ = self.client.get_channel_videos(channel_id, max_results=1)
        if channel_meta:
            return channel_meta.get("channel_follower_count", 0) or 0
        return 0

    def get_channel_baseline(self, channel_id, exclude_video_id=None):
        """
        Get a channel's baseline metrics for outlier comparison.

        Uses RSS feed for video dates/views (~1s) and yt-dlp for subscriber count.

        Args:
            channel_id: YouTube channel ID
            exclude_video_id: Video ID to exclude from baseline (the candidate)

        Returns:
            {
                "subscriber_count": int,
                "median_views": float,
                "median_age_days": float,
                "videos_analyzed": int,
            }
            or None if channel data unavailable
        """
        if channel_id in self._cache:
            return self._cache[channel_id]

        try:
            # Step 1: Get recent videos from RSS feed (fast, ~1s, cached)
            if channel_id in self._rss_cache:
                rss_videos = self._rss_cache[channel_id]
            else:
                rss_videos = self._fetch_rss_videos(channel_id)
                self._rss_cache[channel_id] = rss_videos
            if not rss_videos:
                logger.warning(f"No RSS videos for {channel_id}")
                return None

            # Step 2: Get subscriber count (yt-dlp, cached via flat extraction)
            subscriber_count = self._get_subscriber_count(channel_id)

            # Step 3: Calculate baseline from RSS videos
            now = datetime.now(timezone.utc)
            view_counts = []
            age_days_list = []

            for video in rss_videos:
                if video["video_id"] == exclude_video_id:
                    continue

                views = video["view_count"]
                published_str = video.get("published_at", "")

                if published_str:
                    try:
                        published = datetime.fromisoformat(published_str)
                        if published.tzinfo is None:
                            published = published.replace(tzinfo=timezone.utc)
                        age_days = max((now - published).days, 1)
                    except (ValueError, TypeError):
                        age_days = 30
                else:
                    age_days = 30

                view_counts.append(views)
                age_days_list.append(age_days)

                if len(view_counts) >= self.videos_to_compare:
                    break

            if not view_counts:
                logger.warning(f"No usable videos for channel {channel_id}")
                return None

            median_views = stats_module.median(view_counts)
            median_age = stats_module.median(age_days_list)

            baseline = {
                "subscriber_count": subscriber_count,
                "median_views": median_views,
                "median_age_days": median_age,
                "videos_analyzed": len(view_counts),
            }

            self._cache[channel_id] = baseline
            logger.debug(
                f"Channel {channel_id}: {subscriber_count:,} subs, "
                f"median {median_views:,.0f} views (age {median_age:.0f}d), "
                f"{len(view_counts)} videos analyzed"
            )
            return baseline

        except Exception as e:
            logger.error(f"Error analyzing channel {channel_id}: {e}")
            return None

    def get_video_date(self, channel_id, video_id):
        """
        Get a video's publish date from the channel's RSS feed (cached).

        Returns ISO date string or None.
        """
        if channel_id in self._rss_cache:
            rss_videos = self._rss_cache[channel_id]
        else:
            rss_videos = self._fetch_rss_videos(channel_id)
            self._rss_cache[channel_id] = rss_videos
        for video in rss_videos:
            if video["video_id"] == video_id:
                return video.get("published_at")
        return None

    @property
    def cache_size(self):
        return len(self._cache)

    def load_cache(self, channel_cache_data):
        """Load channel cache from seen.json data (for cross-run caching)."""
        if not channel_cache_data:
            return

        now = datetime.now(timezone.utc)
        loaded = 0
        for channel_id, data in channel_cache_data.items():
            cached_at_str = data.get("cached_at", "")
            if cached_at_str:
                try:
                    cached_at = datetime.fromisoformat(cached_at_str)
                    if (now - cached_at).days > 7:
                        continue
                except (ValueError, TypeError):
                    continue

            self._cache[channel_id] = {
                "subscriber_count": data.get("subscriber_count", 0),
                "median_views": data.get("median_views", 0),
                "median_age_days": data.get("median_age_days", 30),
                "videos_analyzed": data.get("videos_analyzed", 0),
            }
            loaded += 1

        if loaded:
            logger.info(f"Loaded {loaded} channels from cache")

    def export_cache(self):
        """Export channel cache for saving to seen.json."""
        now = datetime.now(timezone.utc).isoformat()
        export = {}
        for channel_id, baseline in self._cache.items():
            export[channel_id] = {
                **baseline,
                "cached_at": now,
            }
        return export
