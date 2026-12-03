"""Fetch top YouTube comments for a video via yt-dlp (no API key).

Best-effort and capped: comment extraction is slow and rate-limit-prone, so this only
ever runs on the 1-2 chosen example videos in Stage 3, never in Stage 1.
"""

import logging

import yt_dlp

logger = logging.getLogger(__name__)


def fetch_top_comments(video_id, max_comments=50):
    """Return a list of comment text strings, sorted by likes, or [] on any failure."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    opts = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "skip_download": True,
        "getcomments": True,
        "extractor_args": {
            "youtube": {
                "comment_sort": ["top"],
                "max_comments": [f"{max_comments},all,0,0"],
            }
        },
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        comments = (info or {}).get("comments") or []
        comments.sort(key=lambda c: c.get("like_count") or 0, reverse=True)
        texts = []
        for c in comments[:max_comments]:
            text = (c.get("text") or "").strip().replace("\n", " ")
            if text:
                texts.append(text)
        logger.info(f"Pulled {len(texts)} comments for {video_id}")
        return texts
    except Exception as e:
        logger.warning(f"Comment fetch failed for {video_id}: {e}")
        return []
