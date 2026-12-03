"""Resolve a pasted link into a source: a YouTube channel/handle URL -> {type: channel,
channel_id, note}, or a website URL -> {feed_url}. This is what lets the user add a source
by pasting a link instead of hand-editing config/sources.yaml.

YouTube: yt-dlp flat extraction on the channel/handle URL reads channel_id + title
straight from the page metadata - no separate handle->id lookup needed.

Website: try the URL itself as a feed first (some ARE the feed), then fetch the page
HTML and read its <link type="application/rss+xml"> tag (the method that already works
for this project - see CLAUDE.md), then fall back to common feed suffixes. Each
candidate is verified by actually parsing it with feedparser and requiring entries.
"""

import logging
import re

import feedparser
import requests

logger = logging.getLogger(__name__)

_YT_HOST_RE = re.compile(r"(?:^|\.)youtube\.com$|(?:^|\.)youtu\.be$", re.I)
_UA = "Mozilla/5.0 (compatible; ContentEngineFeedBot/1.0)"


def is_youtube_url(url: str) -> bool:
    from urllib.parse import urlparse
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return False
    return bool(_YT_HOST_RE.search(host))


def resolve_youtube(url: str) -> dict:
    """Return {channel_id, title} for a channel/@handle/user/c URL, or {'error': ...}."""
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "ignoreerrors": True,
            "no_color": True, "extract_flat": True, "playlistend": 1}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        return {"error": f"Could not read that YouTube URL: {e}"}
    if not info:
        return {"error": "Could not read that YouTube URL"}
    channel_id = info.get("channel_id")
    title = info.get("channel") or info.get("uploader") or info.get("title") or ""
    if not channel_id:
        return {"error": "That looks like YouTube but no channel was found (paste a channel or video URL, not a playlist)"}
    return {"channel_id": channel_id, "title": title}


def _verify_feed(feed_url: str):
    try:
        parsed = feedparser.parse(feed_url)
    except Exception:
        return None
    if parsed.entries:
        title = (parsed.feed or {}).get("title", "")
        return {"feed_url": feed_url, "title": title}
    return None


def resolve_website(url: str) -> dict:
    """Return {feed_url, title} for a site's RSS feed, or {'error': ...}."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    direct = _verify_feed(url)
    if direct:
        return direct

    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, timeout=10)
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        return {"error": f"Could not fetch that page: {e}"}

    links = re.findall(
        r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', html, re.I
    )
    from urllib.parse import urljoin
    for tag in links:
        m = re.search(r'href=["\']([^"\']+)["\']', tag, re.I)
        if not m:
            continue
        candidate = urljoin(url, m.group(1))
        found = _verify_feed(candidate)
        if found:
            return found

    for suffix in ("/feed", "/feed/", "/rss.xml", "/rss", "/index.xml", "/atom.xml"):
        candidate = url.rstrip("/") + suffix
        found = _verify_feed(candidate)
        if found:
            return found

    return {"error": "No RSS/Atom feed found on that site (tried the page's own <link> tag and common feed paths)"}


def resolve_source(url: str) -> dict:
    """Detect YouTube vs website and resolve accordingly.
    Returns {kind: 'channel'|'news', ...resolve_* fields} or {'error': ...}."""
    url = (url or "").strip()
    if not url:
        return {"error": "empty URL"}
    if is_youtube_url(url):
        result = resolve_youtube(url)
        if "error" in result:
            return result
        return {"kind": "channel", **result}
    result = resolve_website(url)
    if "error" in result:
        return result
    return {"kind": "news", **result}
