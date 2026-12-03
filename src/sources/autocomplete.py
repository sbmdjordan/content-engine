"""Autocomplete source: real YouTube search phrases as ideas (the demand signal).

Free, no key. Turns each keyword seed's real search completions into candidate ideas.
No performance data, so they carry a modest fixed signal and rank by relevance.
"""

import logging

from ..demand import youtube_suggest
from ..models import Candidate
from .base import Source

logger = logging.getLogger(__name__)


class AutocompleteSource(Source):
    name = "Search"

    def __init__(self, cfg):
        self.per_seed = cfg.get("sources", "autocomplete", "per_seed", default=4)
        self.signal = 0.45

    def fetch(self, keyword_seeds, limit_seeds=None):
        out = []
        for s in keyword_seeds:
            q = s.get("query", "")
            cluster = s.get("cluster", "")
            for phrase in youtube_suggest(q, max_results=self.per_seed + 2):
                p = phrase.strip()
                if not p or p.lower() == q.lower():
                    continue
                out.append(Candidate(
                    title=p,
                    url="https://www.youtube.com/results?search_query=" + p.replace(" ", "+"),
                    source=self.name,
                    cluster=cluster,
                    signal_score=self.signal,
                    raw={"kind": "search_demand", "seed": q},
                ))
        logger.info(f"Search demand: {len(out)} phrases from {len(keyword_seeds)} seeds")
        return out
