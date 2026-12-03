"""Dedup cache: video URLs, topic fingerprints (with TTL), and the channel baseline
cache (handed to/from the vendored ChannelAnalyzer). One seen.json owns all three.

Extends the job-scanner DedupCache pattern with topic-level fingerprints so the same
TOPIC is not rebuilt every week even when a fresh video surfaces it.
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime

logger = logging.getLogger(__name__)

# Common words that should not define a topic's identity.
_STOPWORDS = set(
    "the a an and or to of for in on with how why what your you our we my i is are be "
    "this that these those best top get got make made do does done using use vs from at "
    "by it its as into about new now 2024 2025 2026 ultimate guide tips tricks ways way "
    "step steps easy simple full complete real free part ep episode".split()
)


class DedupCache:
    def __init__(self, cache_file):
        self.cache_file = cache_file
        self.urls = set()
        self.topic_fingerprints = {}   # fingerprint -> ISO date string
        self.channel_cache = {}        # opaque, owned by ChannelAnalyzer
        self.mine_offset = 0           # rotates which keyword seeds each mine processes
        self._load()

    def _load(self):
        if not os.path.exists(self.cache_file):
            return
        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.urls = set(data.get("urls", []))
            tf = data.get("topic_fingerprints", {})
            # back-compat: tolerate a bare list
            self.topic_fingerprints = tf if isinstance(tf, dict) else {fp: "" for fp in tf}
            self.channel_cache = data.get("channel_cache", {})
            self.mine_offset = data.get("mine_offset", 0)
            logger.info(
                f"Loaded dedup cache: {len(self.urls)} urls, "
                f"{len(self.topic_fingerprints)} topics, {len(self.channel_cache)} channels"
            )
        except Exception as e:
            logger.warning(f"Error loading dedup cache: {e}")

    def save(self):
        os.makedirs(os.path.dirname(self.cache_file), exist_ok=True)
        try:
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump({
                    "last_updated": datetime.now().isoformat(),
                    "urls": list(self.urls),
                    "topic_fingerprints": self.topic_fingerprints,
                    "channel_cache": self.channel_cache,
                    "mine_offset": self.mine_offset,
                }, f, indent=2)
        except Exception as e:
            logger.warning(f"Error saving dedup cache: {e}")

    # --- video URL dedup ---
    def is_url_seen(self, url):
        return url in self.urls

    def mark_url(self, url):
        if url:
            self.urls.add(url)

    # --- topic dedup (TTL so a topic can resurface after a quarter) ---
    @staticmethod
    def topic_fingerprint(title):
        words = re.sub(r"[^a-z0-9 ]", " ", (title or "").lower()).split()
        tokens = sorted({w for w in words if len(w) > 2 and w not in _STOPWORDS})
        return hashlib.md5(" ".join(tokens).encode()).hexdigest()

    def is_topic_seen(self, fingerprint, ttl_days):
        stamp = self.topic_fingerprints.get(fingerprint)
        if stamp is None:
            return False
        if not stamp:
            return True
        try:
            covered = datetime.fromisoformat(stamp)
            return (datetime.now() - covered).days <= ttl_days
        except (ValueError, TypeError):
            return True

    def mark_topic(self, fingerprint):
        self.topic_fingerprints[fingerprint] = datetime.now().isoformat()
