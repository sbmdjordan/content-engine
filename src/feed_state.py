"""Feed bookkeeping: dismissed items ("delete the rest") + read/unread ("new since last
visit"). Both are lightweight per-visit state, distinct from the mine-run 'new' flag on
ideas.json (which only means "first appeared THIS mine run"). Dismiss hides a fingerprint
from the feed (reversible - not a delete from ideas.json) so it survives future mine runs
re-touching the same topic. Last-visit is a single timestamp: everything first_seen after
it is unread; reading the index page bumps it to now for the next visit.
"""

import json
import os
from datetime import datetime


class FeedStateStore:
    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "feed_state.json")
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"dismissed": [], "last_visit_at": ""}, f)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {}
        data.setdefault("dismissed", [])
        data.setdefault("last_visit_at", "")
        return data

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def dismissed_set(self) -> set:
        return set(self._read()["dismissed"])

    def dismiss(self, fp: str):
        data = self._read()
        if fp not in data["dismissed"]:
            data["dismissed"].append(fp)
            self._write(data)

    def undismiss(self, fp: str):
        data = self._read()
        if fp in data["dismissed"]:
            data["dismissed"].remove(fp)
            self._write(data)

    def get_last_visit(self) -> str:
        return self._read()["last_visit_at"]

    def touch_last_visit(self) -> str:
        """Bump last_visit_at to now, returning the PREVIOUS value (use that to compute
        what was unread for the page about to be rendered, before it's overwritten)."""
        data = self._read()
        previous = data["last_visit_at"]
        data["last_visit_at"] = datetime.now().isoformat()
        self._write(data)
        return previous
