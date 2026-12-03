"""Persistent topic-research sessions.

Topic research is the slow step (YouTube Data API search + per-channel baselines).
Workshop state otherwise lives only in the browser, so a reload or server restart
forces the whole search to be re-run. This store persists each workshop's research
+ base-ideas progress, keyed by the inspiration-source id, so reopening restores it.
"""

import json
import os
from datetime import datetime


class ResearchStore:
    """Upsert store for research_sessions.json, keyed by source_id."""

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "research_sessions.json")
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"sessions": {}}, f)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {"sessions": {}}
        if "sessions" not in data or not isinstance(data["sessions"], dict):
            data["sessions"] = {}
        return data

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def save(self, source_id: str, payload: dict) -> dict:
        """Insert or update the session for source_id. Returns the stored record."""
        data = self._read()
        record = {
            "source_id": source_id,
            "topic": payload.get("topic", ""),
            "view_goal": payload.get("view_goal", 0),
            "title": payload.get("title", ""),
            "topic_data": payload.get("topic_data"),
            "base_ideas": payload.get("base_ideas"),
            "formats": payload.get("formats"),
            "angles": payload.get("angles"),
            "updated_at": datetime.now().isoformat(),
        }
        data["sessions"][source_id] = record
        self._write(data)
        return record

    def get(self, source_id: str):
        return self._read()["sessions"].get(source_id)

    def all(self) -> dict:
        return self._read()["sessions"]

    def remove(self, source_id: str) -> bool:
        data = self._read()
        if source_id in data["sessions"]:
            del data["sessions"][source_id]
            self._write(data)
            return True
        return False
