"""YouTube search autocomplete - the real phrases people type (free, no API key).

Google's suggest endpoint returns the actual search completions for a stem. This is the
demand signal: what people are searching, alongside outliers (what performs) and creators
(who we trust). Used to (1) expand seeds and (2) feed real search phrases into title writing.
"""

import json
import logging
import re

import requests

logger = logging.getLogger(__name__)

_URL = "https://suggestqueries.google.com/complete/search"
_STOP = {"how", "to", "the", "a", "an", "your", "you", "for", "of", "in", "on", "i", "my",
         "this", "and", "or", "with", "vs", "best", "2024", "2025", "2026"}


def youtube_suggest(query, max_results=10):
    """Return up to max_results real YouTube search completions for a query stem."""
    if not query:
        return []
    try:
        r = requests.get(_URL, params={"client": "firefox", "ds": "yt", "q": query},
                         timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        text = r.text.strip()
        i, j = text.find("["), text.rfind("]")   # tolerate plain JSON or JSONP wrapping
        data = json.loads(text[i:j + 1]) if i != -1 else []
        sugg = data[1] if len(data) > 1 and isinstance(data[1], list) else []
        out = []
        for s in sugg:
            phrase = s[0] if isinstance(s, list) else s
            if phrase:
                out.append(str(phrase))
        return out[:max_results]
    except Exception as e:
        logger.warning(f"autocomplete failed for {query!r}: {e}")
        return []


def stem_from_title(title, n=5):
    """Reduce a video title to a short search stem for autocomplete."""
    words = re.sub(r"[^a-z0-9 ]", " ", (title or "").lower()).split()
    keep = [w for w in words if w not in _STOP]
    return " ".join(keep[:n])


def collect_suggestions(seeds, per_seed=8):
    """Dedup real search phrases harvested from a list of seed stems."""
    seen, out = set(), []
    for seed in seeds:
        for phrase in [seed, *youtube_suggest(seed, max_results=per_seed)]:
            key = phrase.lower().strip()
            if key and key not in seen:
                seen.add(key)
                out.append(phrase)
    return out
