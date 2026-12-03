# Vendored modules

These files are **copied verbatim** from the `youtube-outlier-scraper` project so this
tool has no fragile cross-project imports. Do not edit them here. If upstream changes
and you need the fix, re-copy and note it below.

| File | Source | Copied |
|---|---|---|
| `youtube/api_client.py` | `Scraping Tools/youtube-outlier-scraper/src/youtube/api_client.py` | 2026-06-26 |
| `youtube/channel_stats.py` | `Scraping Tools/youtube-outlier-scraper/src/youtube/channel_stats.py` | 2026-06-26 |
| `youtube/transcript.py` | `Scraping Tools/youtube-outlier-scraper/src/youtube/transcript.py` | 2026-06-26 |
| `youtube/search.py` | `Scraping Tools/youtube-outlier-scraper/src/youtube/search.py` | 2026-06-26 |

They import only stdlib + `yt_dlp` + `youtube_transcript_api`, with no cross-imports back
into the scraper, so they drop in clean. Extend behaviour in `src/`, not here.
