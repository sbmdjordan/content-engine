"""Ideas backlog — persistent store of validated base ideas."""

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class BacklogIdea:
    """A validated base idea ready to develop into a video."""
    id: str  # unique id (uuid or timestamp-based)
    topic: str
    format: str  # tutorial, challenge, breakdown, etc
    angle: str
    view_goal: int
    verified_at: str  # ISO timestamp
    headline: str = ""  # the actual idea name (generated title); falls back to topic if empty
    description: str = ""  # the in-depth notes (why this idea is different / what it covers)
    notion_sent: bool = False
    notion_page_id: Optional[str] = None
    source_id: Optional[str] = None  # idea index or q-fingerprint from inspiration pool
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return BacklogIdea(**d)


class BacklogStore:
    """CRUD for backlog.json."""

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "backlog.json")
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"ideas": []}, f)

    def _read(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def add(self, idea: BacklogIdea) -> BacklogIdea:
        """Add a new idea to backlog."""
        data = self._read()
        data["ideas"].append(idea.to_dict())
        self._write(data)
        return idea

    def remove(self, idea_id: str) -> bool:
        """Remove idea from backlog by id."""
        data = self._read()
        before = len(data["ideas"])
        data["ideas"] = [i for i in data["ideas"] if i.get("id") != idea_id]
        if len(data["ideas"]) < before:
            self._write(data)
            return True
        return False

    def get(self, idea_id: str) -> Optional[BacklogIdea]:
        """Get idea by id."""
        data = self._read()
        for item in data["ideas"]:
            if item.get("id") == idea_id:
                return BacklogIdea.from_dict(item)
        return None

    def list_all(self) -> list:
        """Get all ideas, sorted by created_at descending."""
        data = self._read()
        ideas = [BacklogIdea.from_dict(i) for i in data["ideas"]]
        ideas.sort(key=lambda x: x.created_at, reverse=True)
        return ideas

    def mark_sent_to_notion(self, idea_id: str, page_id: str) -> bool:
        """Mark idea as sent to Notion."""
        data = self._read()
        for item in data["ideas"]:
            if item.get("id") == idea_id:
                item["notion_sent"] = True
                item["notion_page_id"] = page_id
                self._write(data)
                return True
        return False
