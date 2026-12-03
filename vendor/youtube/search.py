"""Video search using yt-dlp."""

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


class VideoSearcher:
    """Searches YouTube for videos by keyword using yt-dlp."""

    def __init__(self, client):
        self.client = client

    def search(self, keyword, max_results=30, days_lookback=90):
        """
        Search for videos matching a keyword.

        Args:
            keyword: Search query (supports multi-word naturally)
            max_results: Maximum videos to return
            days_lookback: Only include videos published within this many days

        Returns:
            List of normalized video dicts
        """
        raw_entries = self.client.search_videos(keyword, max_results=max_results)

        if not raw_entries:
            return []

        cutoff = datetime.now(timezone.utc) - timedelta(days=days_lookback)
        videos = []

        for entry in raw_entries:
            video = self._normalize(entry)
            if not video:
                continue

            # Filter by date if we have one
            if video.get("published_at"):
                try:
                    pub_date = datetime.fromisoformat(video["published_at"].replace("Z", "+00:00"))
                    if pub_date < cutoff:
                        continue
                except (ValueError, TypeError):
                    pass

            videos.append(video)

        logger.info(f"Search '{keyword}': {len(videos)} videos found")
        return videos

    def _normalize(self, entry):
        """Normalize a yt-dlp search result entry into a standard dict."""
        if not entry:
            return None

        video_id = entry.get("id", "")
        if not video_id:
            return None

        # yt-dlp provides view_count directly from search results
        view_count = entry.get("view_count")

        # Get best thumbnail
        thumbnails = entry.get("thumbnails", [])
        thumb_url = ""
        if thumbnails:
            # yt-dlp returns thumbnails sorted, last is usually highest quality
            thumb_url = thumbnails[-1].get("url", "")

        # Parse upload date — yt-dlp gives YYYYMMDD format or timestamp
        published_at = ""
        timestamp = entry.get("timestamp")
        upload_date = entry.get("upload_date", "")

        if timestamp:
            published_at = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
        elif upload_date and len(upload_date) == 8:
            try:
                dt = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
                published_at = dt.isoformat()
            except ValueError:
                pass

        return {
            "video_id": video_id,
            "url": entry.get("url", f"https://www.youtube.com/watch?v={video_id}"),
            "title": entry.get("title", ""),
            "channel_id": entry.get("channel_id", ""),
            "channel_title": entry.get("channel", entry.get("uploader", "")),
            "published_at": published_at,
            "thumbnail_url": thumb_url,
            "description": (entry.get("description") or "")[:500],
            "view_count": view_count,
            "like_count": entry.get("like_count"),
            "duration": entry.get("duration"),
        }
