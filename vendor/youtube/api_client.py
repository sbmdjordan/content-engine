"""yt-dlp wrapper with rate limiting for YouTube data extraction."""

import logging
import random
import time

import yt_dlp

logger = logging.getLogger(__name__)


class YTDLPClient:
    """Wraps yt-dlp for YouTube data extraction with rate limiting."""

    def __init__(self, min_delay=2.0, max_delay=5.0, channel_delay=3.0):
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.channel_delay = channel_delay
        self.request_count = 0
        self._last_request_time = 0

    def _rate_limit(self, extra_delay=0):
        """Wait between requests to avoid throttling."""
        elapsed = time.time() - self._last_request_time
        delay = random.uniform(self.min_delay, self.max_delay) + extra_delay
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self._last_request_time = time.time()

    def _make_ydl(self, flat=False, playlist_end=None):
        """Create a YoutubeDL instance with standard options."""
        opts = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "no_color": True,
            "extract_flat": flat,
        }
        if playlist_end:
            opts["playlistend"] = playlist_end
        return yt_dlp.YoutubeDL(opts)

    def search_videos(self, query, max_results=30):
        """
        Search YouTube for videos by keyword.

        Uses flat extraction — gets video metadata directly from search page
        (view_count, channel_id, thumbnails, etc.) without visiting each video.

        Args:
            query: Search query string
            max_results: Max results to return

        Returns:
            List of entry dicts from yt-dlp, or empty list on error
        """
        self._rate_limit()
        logger.debug(f"Searching: ytsearch{max_results}:{query}")

        try:
            with self._make_ydl(flat=True) as ydl:
                result = ydl.extract_info(
                    f"ytsearch{max_results}:{query}", download=False
                )
                self.request_count += 1

                if not result:
                    return []

                entries = result.get("entries", [])
                return [e for e in entries if e is not None]

        except Exception as e:
            logger.error(f"Search error for '{query}': {e}")
            return []

    def get_video_info(self, video_id):
        """
        Get full info for a single video (non-flat extraction).

        Returns view_count, like_count, channel_follower_count, upload_date, etc.

        Args:
            video_id: YouTube video ID

        Returns:
            Info dict or None on error
        """
        self._rate_limit()
        url = f"https://www.youtube.com/watch?v={video_id}"

        try:
            with self._make_ydl(flat=False) as ydl:
                result = ydl.extract_info(url, download=False)
                self.request_count += 1
                return result

        except Exception as e:
            logger.error(f"Video info error for {video_id}: {e}")
            return None

    def get_channel_videos(self, channel_id, max_results=15):
        """
        Get recent videos from a channel's videos tab (flat extraction).

        Returns entries with id, title, view_count, duration, timestamp.

        Args:
            channel_id: YouTube channel ID (UCxxxx format)
            max_results: Max videos to fetch

        Returns:
            Tuple of (channel_metadata_dict, list_of_video_entries) or (None, [])
        """
        self._rate_limit(extra_delay=self.channel_delay)
        url = f"https://www.youtube.com/channel/{channel_id}/videos"

        try:
            with self._make_ydl(flat=True, playlist_end=max_results) as ydl:
                result = ydl.extract_info(url, download=False)
                self.request_count += 1

                if not result:
                    return None, []

                entries = [e for e in result.get("entries", []) if e is not None]

                # Channel metadata is in the parent result
                channel_meta = {
                    "channel_follower_count": result.get("channel_follower_count", 0),
                    "channel": result.get("channel", result.get("uploader", "")),
                    "channel_id": result.get("channel_id", channel_id),
                }

                return channel_meta, entries

        except Exception as e:
            logger.error(f"Channel videos error for {channel_id}: {e}")
            return None, []
