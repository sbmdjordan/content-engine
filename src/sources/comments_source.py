"""Comments source: recurring questions from the top videos as ideas (the buyer-pain
signal). Rides the YouTube results already found, so it adds little extra work. No LLM:
questions are picked by simple heuristics, ordered by comment likes.
"""

import logging

from ..comments import fetch_top_comments
from ..models import Candidate
from .base import Source

logger = logging.getLogger(__name__)

_Q_MARKERS = ("how do", "how can", "how would", "what about", "why do", "why does",
              "what's the", "whats the", "what is", "should i", "is it possible", "anyone know")


def _questions(comments):
    out = []
    for text in comments:
        t = (text or "").strip()
        low = t.lower()
        if "?" in t and 12 <= len(t) <= 180 and any(m in low for m in _Q_MARKERS):
            out.append(t)
    return out


class CommentsSource(Source):
    name = "Comments"

    def __init__(self, cfg):
        self.top_videos = cfg.get("sources", "comments", "top_videos", default=3)
        self.per_video = 2
        self.max_comments = cfg.get("study", "max_comments", default=50)

    def fetch_from(self, yt_candidates):
        out = []
        vids = sorted([c for c in yt_candidates if c.video_id],
                      key=lambda c: c.signal_score, reverse=True)[:self.top_videos]
        for c in vids:
            comments = fetch_top_comments(c.video_id, max_comments=self.max_comments)
            for q in _questions(comments)[:self.per_video]:
                out.append(Candidate(
                    title=q, url=c.url, source=self.name, cluster=c.cluster,
                    signal_score=0.5, video_id=c.video_id, channel_title=c.channel_title,
                    published_at=c.published_at,
                    raw={"kind": "comment_question", "from": c.title},
                ))
        logger.info(f"Comments: {len(out)} questions from {len(vids)} videos")
        return out

    def fetch(self, seeds, limit_seeds=None):   # Source interface; not used (rides YouTube)
        return []
