"""Topic research phase — validate a topic has potential."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from vendor.youtube.api_client import YTDLPClient
from vendor.youtube.search import VideoSearcher

logger = logging.getLogger(__name__)

_YT_API = "https://www.googleapis.com/youtube/v3"


def _channel_baselines_via_api(channel_ids: list, api_key: str) -> tuple:
    """
    Fetch each channel's median view count from their last 15 uploads + subscriber count.

    Uses YouTube Data API v3:
      1. channels.list  — batched in 50s to get uploads playlist IDs + subscriber counts
      2. playlistItems  — parallelised, one call per channel
      3. videos.list    — view counts batched in 50s

    Returns: ({channel_id: median_view_count}, {channel_id: subscriber_count})
    """
    if not channel_ids or not api_key:
        return {}, {}

    # Step 1: uploads playlist IDs + subscriber counts — batch by 50 (API max per call)
    uploads = {}
    subscriber_counts = {}
    for i in range(0, len(channel_ids), 50):
        batch = channel_ids[i:i + 50]
        r = requests.get(f"{_YT_API}/channels", params={
            "part": "contentDetails,statistics",
            "id": ",".join(batch),
            "maxResults": 50,
            "key": api_key,
        }, timeout=10)
        if r.status_code != 200:
            continue
        for item in r.json().get("items", []):
            pid = item.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
            if pid:
                uploads[item["id"]] = pid
            sub_count = item.get("statistics", {}).get("subscriberCount")
            if sub_count is not None:
                subscriber_counts[item["id"]] = int(sub_count)

    if not uploads:
        return {}, subscriber_counts

    # Step 2: last 15 video IDs per channel — parallelised
    def fetch_playlist(cid, pid):
        r = requests.get(f"{_YT_API}/playlistItems", params={
            "part": "contentDetails",
            "playlistId": pid,
            "maxResults": 15,
            "key": api_key,
        }, timeout=10)
        if r.status_code != 200:
            return cid, []
        vids = [
            item["contentDetails"]["videoId"]
            for item in r.json().get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        ]
        return cid, vids

    channel_video_ids = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(fetch_playlist, cid, pid): cid for cid, pid in uploads.items()}
        for future in as_completed(futures):
            cid, vids = future.result()
            if vids:
                channel_video_ids[cid] = vids

    if not channel_video_ids:
        return {}

    # Step 3: view counts in batches of 50
    all_ids = [vid for vids in channel_video_ids.values() for vid in vids]
    view_counts = {}
    for i in range(0, len(all_ids), 50):
        batch = all_ids[i:i + 50]
        r = requests.get(f"{_YT_API}/videos", params={
            "part": "statistics",
            "id": ",".join(batch),
            "key": api_key,
        }, timeout=10)
        if r.status_code != 200:
            continue
        for item in r.json().get("items", []):
            vc = item.get("statistics", {}).get("viewCount")
            if vc is not None:
                view_counts[item["id"]] = int(vc)

    # Step 4: median per channel
    baselines = {}
    for cid, vids in channel_video_ids.items():
        views = sorted(view_counts[v] for v in vids if v in view_counts)
        if views:
            mid = len(views) // 2
            median = views[mid] if len(views) % 2 else (views[mid - 1] + views[mid]) // 2
            baselines[cid] = max(median, 1)

    return baselines, subscriber_counts


def run_topic_research(topic_label: str, view_goal: int, cfg, lookback_days=90) -> dict:
    """
    Search YouTube for videos on a topic and gather validation data.

    Outlier = video views / channel's median views across their last 15 uploads,
    fetched via YouTube Data API v3 (reliable, not scraped).
    """
    api_key = cfg.env("YOUTUBE_API_KEY")

    client = YTDLPClient(
        min_delay=cfg.get("rate_limit", "scraper_min_delay", default=2.0),
        max_delay=cfg.get("rate_limit", "scraper_max_delay", default=5.0),
    )
    searcher = VideoSearcher(client)
    results = searcher.search(topic_label, max_results=100, days_lookback=lookback_days)

    videos = []
    hit_goal_count = 0
    seen_channels = {}  # channel_id -> channel_title

    for v in results:
        if not v.get("video_id"):
            continue
        view_count = v.get("view_count") or 0
        channel_id = v.get("channel_id", "")
        channel_title = v.get("channel_title", "")

        videos.append({
            "title": v.get("title", ""),
            "view_count": view_count,
            "channel_id": channel_id,
            "channel_title": channel_title,
            "url": v.get("url", ""),
            "video_id": v.get("video_id", ""),
            "published_at": v.get("published_at", ""),
            "hits_goal": view_count >= view_goal,
        })

        if view_count >= view_goal:
            hit_goal_count += 1

        if channel_id and channel_id not in seen_channels:
            seen_channels[channel_id] = channel_title

    # Enrich every video's snippet via API — yt-dlp flat search omits publish date entirely
    # and sometimes the channel_id. One videos.list?part=snippet pass over ALL ids fills both.
    by_id = {v["video_id"]: v for v in videos if v["video_id"]}
    if by_id and api_key:
        try:
            all_video_ids = list(by_id.keys())
            for i in range(0, len(all_video_ids), 50):
                batch = all_video_ids[i:i + 50]
                r = requests.get(f"{_YT_API}/videos", params={
                    "part": "snippet",
                    "id": ",".join(batch),
                    "key": api_key,
                }, timeout=10)
                if r.status_code == 200:
                    for item in r.json().get("items", []):
                        snip = item.get("snippet", {})
                        v = by_id.get(item["id"])
                        if not v:
                            continue
                        if not v.get("published_at"):
                            v["published_at"] = snip.get("publishedAt", "")
                        if not v["channel_id"]:
                            cid = snip.get("channelId", "")
                            ctitle = snip.get("channelTitle", "")
                            v["channel_id"] = cid
                            v["channel_title"] = v["channel_title"] or ctitle
                            if cid and cid not in seen_channels:
                                seen_channels[cid] = ctitle
        except Exception as e:
            logger.warning(f"Video snippet enrichment failed: {e}")

    # Fetch real channel baselines + subscriber counts via YouTube Data API v3
    channel_ids = [cid for cid in seen_channels if cid]
    try:
        channel_baselines, subscriber_counts = _channel_baselines_via_api(channel_ids, api_key)
        logger.info(f"Got baselines for {len(channel_baselines)}/{len(channel_ids)} channels")
    except Exception as e:
        logger.warning(f"Channel baseline fetch failed: {e}")
        channel_baselines = {}
        subscriber_counts = {}

    outlier_threshold = cfg.get("sources", "topic_research_outlier_threshold", default=2.0)

    outlier_count = 0
    for v in videos:
        baseline = channel_baselines.get(v["channel_id"])
        if baseline:
            ratio = v["view_count"] / baseline
            v["outlier_ratio"] = round(ratio, 1)
            v["is_outlier"] = ratio >= outlier_threshold
            if v["is_outlier"]:
                outlier_count += 1
        else:
            v["outlier_ratio"] = None
            v["is_outlier"] = False
        v["subscriber_count"] = subscriber_counts.get(v.get("channel_id"))

    videos.sort(key=lambda x: (x["is_outlier"], x["outlier_ratio"] or 0, x["view_count"]), reverse=True)

    return {
        "topic": topic_label,
        "view_goal": view_goal,
        "total_videos": len(videos),
        "hit_goal": hit_goal_count,
        "outliers": outlier_count,
        "videos": [
            {
                "title": v["title"],
                "view_count": v["view_count"],
                "channel_title": v["channel_title"],
                "url": v["url"],
                "video_id": v["video_id"],
                "published_at": v.get("published_at", ""),
                "hits_goal": v["hits_goal"],
                "is_outlier": v["is_outlier"],
                "outlier_ratio": v["outlier_ratio"],
                "subscriber_count": v.get("subscriber_count"),
            }
            for v in videos
        ],
    }
