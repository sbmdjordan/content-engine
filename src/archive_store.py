"""Save/Archive - a personal saved-reading list, SEPARATE from the video backlog.

Backlog (backlog.py) = validated video ideas post-Verify. Archive = anything from the
Learn/Ideas feed worth keeping for reference, independent of whether it ever becomes a
video. Keyed by a STABLE id (the source topic fingerprint, or 'q<fp>' for a question) -
not the positional index used while browsing a single page load, which shifts every
`mine` run as ideas.json re-sorts. Stores a full topic snapshot (same shape as an
ideas.json entry) so an archived item stays explorable even after the source idea
scrolls out of the current ideas.json window.
"""

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ArchivedItem:
    id: str                 # stable: topic fingerprint, or 'q<fp>' for a question
    label: str
    cluster: str
    why: str = ""            # snapshotted "why it surfaced" text
    source_label: str = ""   # video / search / news / comments / question
    url: str = ""
    outlier_ratio: float = 0.0
    topic: Optional[dict] = None   # full ScoredTopic dict (label/fingerprint/cluster/
                                     # score/signal_score/cluster_weight/members) so
                                     # _resolve_topic can rebuild it without re-searching
    saved_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return ArchivedItem(**d)


class ArchiveStore:
    """CRUD for archive.json, keyed by id (add is idempotent - re-saving updates)."""

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "archive.json")
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"items": []}, f)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {"items": []}
        if "items" not in data or not isinstance(data["items"], list):
            data["items"] = []
        return data

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def add(self, item: ArchivedItem) -> ArchivedItem:
        data = self._read()
        data["items"] = [i for i in data["items"] if i.get("id") != item.id]
        data["items"].append(item.to_dict())
        self._write(data)
        return item

    def remove(self, item_id: str) -> bool:
        data = self._read()
        before = len(data["items"])
        data["items"] = [i for i in data["items"] if i.get("id") != item_id]
        if len(data["items"]) < before:
            self._write(data)
            return True
        return False

    def get(self, item_id: str) -> Optional[ArchivedItem]:
        for item in self._read()["items"]:
            if item.get("id") == item_id:
                return ArchivedItem.from_dict(item)
        return None

    def is_saved(self, item_id: str) -> bool:
        return any(i.get("id") == item_id for i in self._read()["items"])

    def list_all(self) -> list:
        items = [ArchivedItem.from_dict(i) for i in self._read()["items"]]
        items.sort(key=lambda x: x.saved_at, reverse=True)
        return items
