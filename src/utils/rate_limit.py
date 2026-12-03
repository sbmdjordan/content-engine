"""Small pacer to enforce a minimum gap between successive calls.

Used to space transcript fetches (youtube-transcript-api 429s easily). The first call
never waits; each call after it is held back to keep at least `min_gap` seconds between.
"""

import logging
import time

logger = logging.getLogger(__name__)


class Pacer:
    def __init__(self, min_gap_seconds):
        self.min_gap = float(min_gap_seconds or 0)
        self._last = 0.0

    def wait(self):
        if self.min_gap <= 0:
            return
        if self._last:
            elapsed = time.time() - self._last
            if elapsed < self.min_gap:
                time.sleep(self.min_gap - elapsed)
        self._last = time.time()
