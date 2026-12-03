"""The avatar question bank - an ever-growing, deduped, curated list of the real
questions a B2B SaaS founder asks about doing their own GTM.

Anti-bloat by design: every add goes through a fingerprint dedup,
rejected questions leave a tombstone so they never come back, and growth is bounded
(generation only adds genuinely-new, on-topic questions per run). Persisted to
data/questions.json. Each question is a startable item, like a mined idea.
"""

import hashlib
import json
import os
import re
from datetime import date

# words that should not define a question's identity (so near-duplicates collapse)
_STOP = set(
    "how to do i my the a an for of in on with and or your you can what why is are be "
    "best way ways get make made should would could does any some this that it its as".split()
)


def fingerprint(text):
    words = re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()).split()
    toks = sorted({w for w in words if len(w) > 2 and w not in _STOP})
    return hashlib.md5(" ".join(toks).encode()).hexdigest()


class QuestionBank:
    def __init__(self, path):
        self.path = path
        self.questions = []
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            try:
                self.questions = json.load(open(self.path, encoding="utf-8")).get("questions", [])
            except Exception:
                self.questions = []

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        json.dump({"questions": self.questions}, open(self.path, "w", encoding="utf-8"), indent=2)

    def _known_fps(self):
        # includes rejected tombstones, so rejected questions never re-enter
        return {q.get("fingerprint") for q in self.questions}

    def add(self, text, cluster="", source="manual"):
        """Add a question if it's genuinely new (not a dup, not previously rejected)."""
        text = (text or "").strip()
        if not text:
            return False
        fp = fingerprint(text)
        if fp in self._known_fps():
            return False
        self.questions.append({
            "question": text, "cluster": cluster, "source": source,
            "fingerprint": fp, "status": "new", "first_seen": date.today().isoformat(),
        })
        return True

    def reject(self, fp):
        """Mark a question rejected (or drop a tombstone) so it never comes back."""
        for q in self.questions:
            if q.get("fingerprint") == fp:
                q["status"] = "rejected"
                q["question"] = ""   # tombstone: keep the fp, drop the text
                return True
        self.questions.append({"question": "", "fingerprint": fp, "status": "rejected"})
        return True

    def active(self):
        return [q for q in self.questions if q.get("status") != "rejected"]

    def by_cluster(self):
        out = {}
        for q in self.active():
            out.setdefault(q.get("cluster", "other"), []).append(q)
        return out
