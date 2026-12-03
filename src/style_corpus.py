"""Append-only corpus of the creator's finalised intros - the raw material for a future
self-improving/personalisation feature. We are NOT learning from it yet; this just
CAPTURES the history now so that whenever the learning is built there is real data
behind it (the thing that otherwise kills a personalisation feature is having none).

One JSONL line per intro-lock event. Each line records:
- the creator's raw box inputs (hook / gap / context / input_bias)
- the AI's original draft (pristine, before their edits)
- their final edited intro (what they locked)
- whether he edited it at all (the strongest style signal is the diff)

Append-only + timestamped + item_id so the full editing trajectory is preserved;
dedupe to latest-per-idea at consumption time if wanted. Nothing reads this yet.
"""

import json
import os
import threading
from datetime import datetime


class StyleCorpusStore:
    _lock = threading.Lock()

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "intro_style_corpus.jsonl")

    def append(self, entry: dict) -> None:
        entry = dict(entry)
        entry.setdefault("logged_at", datetime.now().isoformat())
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def count(self) -> int:
        if not os.path.exists(self.path):
            return 0
        with self._lock:
            with open(self.path, encoding="utf-8") as f:
                return sum(1 for line in f if line.strip())
