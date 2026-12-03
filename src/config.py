"""Load .env + config.yaml + sources.yaml from the config/ dir."""

import os

import yaml
from dotenv import load_dotenv


class AppConfig:
    def __init__(self, project_root):
        self.root = project_root
        self.config_dir = os.path.join(project_root, "config")

        env_file = os.path.join(self.config_dir, ".env")
        if os.path.exists(env_file):
            load_dotenv(env_file)

        with open(os.path.join(self.config_dir, "config.yaml"), encoding="utf-8") as f:
            self.config = yaml.safe_load(f) or {}

        # sources.yaml is the ONE canonical source list (keywords/channels/news feeds),
        # fully owned by the Sources tab: add/rename/remove there is a real, permanent
        # change to this file (no soft-disable/toggle - a toggle
        # implies "still there", and removal should mean gone). Superseded seeds.yaml +
        # user_sources.yaml, migrated 2026-07-09 (backed up as *.pre-sources-tab-*.bak).
        self.sources_path = os.path.join(self.config_dir, "sources.yaml")
        self.seeds = self._load_sources()

        self.data_dir = os.path.join(project_root, "data")
        self.seen_file = os.path.join(self.data_dir, "seen.json")

    def _load_sources(self):
        with open(self.sources_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        data.setdefault("youtube", [])
        data.setdefault("news", [])
        # manual = sources with no working feed (checked, not just untried) - tracked here
        # for reference/reading only, never mined. Shows in the Sources tab like any other
        # source (rename/remove all work); the mining pipeline never reads this key.
        data.setdefault("manual", [])
        return data

    def _write_sources(self, data):
        with open(self.sources_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
        self.seeds = data

    def add_source(self, kind: str, entry: dict):
        """Append a source (kind='youtube'|'news') and persist it for real."""
        data = self._load_sources()
        data.setdefault(kind, []).append(entry)
        self._write_sources(data)

    def remove_source(self, kind: str, identifier: str):
        """Permanently remove a source by its identifier (query / channel_id / feed_url / url)."""
        data = self._load_sources()
        if kind == "youtube":
            data["youtube"] = [s for s in data.get("youtube", [])
                                if s.get("query") != identifier and s.get("channel_id") != identifier]
        elif kind == "news":
            data["news"] = [f for f in data.get("news", []) if f.get("feed_url") != identifier]
        elif kind == "manual":
            data["manual"] = [m for m in data.get("manual", []) if m.get("url") != identifier]
        self._write_sources(data)

    def rename_source(self, kind: str, identifier: str, label: str):
        """Update a source's display name (the 'note' field)."""
        data = self._load_sources()
        for s in data.get(kind, []):
            sid = s.get("channel_id") or s.get("query") or s.get("feed_url") or s.get("url")
            if sid == identifier:
                s["note"] = label
        self._write_sources(data)

    def env(self, key, default=None):
        return os.getenv(key, default)

    def get(self, *path, default=None):
        """Nested lookup: cfg.get('scoring', 'offer_tie', 'floor', default=0.15)."""
        node = self.config
        for p in path:
            if not isinstance(node, dict) or p not in node:
                return default
            node = node[p]
        return node
