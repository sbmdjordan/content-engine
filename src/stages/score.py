"""Stage 2 - Score & rank. Group candidates into topics, score by signal x cluster weight,
drop already-covered topics, return all remaining sorted by score.
"""

import logging

from ..models import ScoredTopic
from ..utils.dedup import DedupCache

logger = logging.getLogger(__name__)


def run_score(candidates, cfg, dedup):
    clusters = cfg.get("scoring", "clusters", default={}) or {}
    ttl = cfg.get("dedup", "topic_ttl_days", default=90)

    # group near-duplicate candidates into topics
    groups = {}
    for c in candidates:
        groups.setdefault(DedupCache.topic_fingerprint(c.title), []).append(c)

    topics = []
    for fp, members in groups.items():
        members.sort(key=lambda c: c.signal_score, reverse=True)
        top = members[0]
        weight = clusters.get(top.cluster, 0.6)
        signal = max(c.signal_score for c in members)
        topics.append(ScoredTopic(
            label=top.title,
            fingerprint=fp,
            cluster=top.cluster,
            score=round(signal * weight, 4),
            signal_score=round(signal, 3),
            cluster_weight=weight,
            members=members,
        ))

    topics.sort(key=lambda t: t.score, reverse=True)

    fresh = [t for t in topics if not dedup.is_topic_seen(t.fingerprint, ttl)]
    dropped = len(topics) - len(fresh)
    if dropped:
        logger.info(f"Score: dropped {dropped} already-covered topics")

    logger.info(f"Score: {len(fresh)} ideas ranked")
    return fresh
