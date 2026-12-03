"""Persistent per-idea development workspace.

The Develop flow (thumbnail notes, intro, script outline) otherwise lives only in the
browser tab, so a reload or server restart loses it. This store persists everything
written for one idea, keyed by item_id ('b<uuid>' from the backlog, or a numeric/'q<fp>'
id from the Explore flow), so reopening the same idea restores it. This is the "database
for the idea" - a growing per-idea record, not yet wired to Notion.
"""

import json
import os
import threading
from datetime import datetime


class DevWorkspaceStore:
    """Upsert store for dev_workspace.json, keyed by item_id.

    The dev flow fires several near-simultaneous saves (fire-and-forget autosaves
    plus server-side saves inside the intro/visuals/outline endpoints). Flask serves
    these on separate threads, so an unguarded read-modify-write on the shared JSON
    file races and silently clobbers fields. A process-wide lock serialises every
    read-modify-write so concurrent partial-field updates all survive.
    """

    _lock = threading.Lock()

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "dev_workspace.json")
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"items": {}}, f)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {"items": {}}
        if "items" not in data or not isinstance(data["items"], dict):
            data["items"] = {}
        return data

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def get(self, item_id: str) -> dict:
        with self._lock:
            return self._read()["items"].get(item_id, {})

    def update(self, item_id: str, patch: dict) -> dict:
        """Shallow-merge patch into the stored record for item_id. Returns the full record.
        The whole read-modify-write is under the class lock so concurrent updates to
        different fields of the same item all persist instead of clobbering each other."""
        with self._lock:
            data = self._read()
            record = data["items"].get(item_id, {})
            record.update(patch)
            record["updated_at"] = datetime.now().isoformat()
            data["items"][item_id] = record
            self._write(data)
            return record
