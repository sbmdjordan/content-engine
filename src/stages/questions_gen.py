"""Grow the avatar question bank. Generates the REAL questions a B2B SaaS
founder asks about each GTM area, grounded in the avatar (and real signals when given:
comment questions + autocomplete phrases). Every candidate is deduped by the bank, so it
only ever adds genuinely-new, on-topic questions - ever-growing, never bloated.
"""

import logging

from ..llm.client import extract_json

logger = logging.getLogger(__name__)

_AVATAR = (
    "a FOUNDER of a B2B SaaS startup (5-25 staff, roughly 20k-200k MRR, already has "
    "paying customers) who is still doing GTM themselves and wants to get MORE business through "
    "marketing, sales, and customer experience - and would rather learn to do it themselves"
)


def _user(area, area_desc, signals):
    sig = ""
    if signals:
        joined = "; ".join(s for s in signals[:15] if s)
        if joined:
            sig = f"\nReal things people are searching/asking in this area (use as grounding, not filler): {joined}\n"
    return (
        f"AVATAR: {_AVATAR}.\n"
        f"GTM AREA: {area} - {area_desc}.\n"
        f"{sig}\n"
        "List the REAL, specific questions this avatar would type or ask about this area. Rules:\n"
        "- First person and concrete ('how do I...', 'what's the best way to...', 'how do I get my startup to...').\n"
        "- Each must be a distinct, practical question they'd genuinely want answered - NOT vague, NOT a topic, NOT a duplicate phrasing of another.\n"
        "- Tie to running a B2B SaaS startup specifically where it helps.\n"
        "- Quality over quantity: only questions worth a whole video. Up to 8.\n\n"
        'Return a JSON array of question strings, nothing else: ["how do I ...", "..."]'
    )


def expand_questions(bank, cfg, llm, signals_by_area=None, max_per_area=8):
    """Generate + add new questions per GTM cluster. signals_by_area: optional
    {cluster: [real phrases]}. Returns count added."""
    clusters = cfg.get("scoring", "clusters", default={}) or {}
    from .classify import _DESCRIPTIONS
    model = cfg.get("llm", "util_model", default="claude-haiku-4-5-20251001")
    signals_by_area = signals_by_area or {}

    system = (
        "You generate the real questions a specific person asks about a marketing topic. "
        "Specific and practical, never vague or generic. Return ONLY a JSON array of strings."
    )
    added = 0
    for area in clusters:
        if area == "gtm-systems":
            continue   # watch bucket, not a teaching area for the avatar's questions
        desc = _DESCRIPTIONS.get(area, area)
        try:
            raw = llm.generate(system, _user(area, desc, signals_by_area.get(area)),
                               model=model, max_tokens=900, temperature=0.6, json_mode=True)
            data = extract_json(raw)
        except Exception as e:
            logger.warning(f"question gen failed for {area}: {e}")
            continue
        items = data if isinstance(data, list) else data.get("questions", [])
        for q in items[:max_per_area]:
            if isinstance(q, str) and bank.add(q, cluster=area, source="generated"):
                added += 1
    return added
