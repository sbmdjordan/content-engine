"""Generate 10 base video ideas (format + angle combos)."""

import re
from typing import Optional


def _clean_headline(s) -> str:
    """Enforce the no-em-dash rule on generated titles + normalise curly quotes."""
    s = str(s or "")
    s = re.sub(r"\s*[—–]\s*", ", ", s)  # em/en dash -> comma
    s = (s.replace("“", '"').replace("”", '"')
           .replace("‘", "'").replace("’", "'"))
    return re.sub(r"\s+", " ", s).strip().strip('"')


def _angle_str(angle) -> str:
    """The model sometimes returns angle as a list of tags; the UI wants a string."""
    if isinstance(angle, list):
        return ", ".join(str(a) for a in angle)
    return str(angle or "")


def _fmt(format_val) -> str:
    """Normalise format to a lowercase key so the dropdown pre-selects it."""
    return str(format_val or "tutorial").strip().lower()


def run_generate_base_ideas(
    topic: str,
    competitor_videos: list,  # from topic_research
    cfg,
    llm,
    formats=None,  # which formats may be used; None = all six
    angles=None,   # which angles may be used; None = all
) -> list:
    """
    Generate 10 distinct format+angle combinations for a topic.

    Args:
        topic: topic label (e.g. "How to build a cold email list")
        competitor_videos: list of {title, channel, view_count, ...} from topic research
        cfg: config
        llm: LLM client

    Returns:
        List of 10 dicts: {format, angle, description}
    """
    from ..llm.prompts import make_generate_base_ideas_prompt
    from ..llm.client import extract_json

    competitor_titles = "\n".join(
        f"- {v.get('title', '')}" for v in competitor_videos[:10]
    )

    prompt = make_generate_base_ideas_prompt(topic, competitor_titles, formats, angles)

    try:
        raw = llm.generate(
            system="You are a creative video strategist who generates distinct, compelling video ideas. Return ONLY a JSON object with an 'ideas' array of exactly 10 items.",
            user=prompt,
            model=cfg.get("llm", "ideate_model", default="gpt-4o-mini"),
            json_mode=True,
        )
        response = extract_json(raw)
        ideas = response.get("ideas", [])
        # Convert to simpler format for frontend
        return [
            {
                "headline": _clean_headline(i.get("headline", "")),
                "format": _fmt(i.get("format")),
                "angle": _angle_str(i.get("angle", "")),
                "description": i.get("why_different", "")
            }
            for i in ideas
        ]

    except Exception as e:
        raise Exception(f"Base ideas generation failed: {e}")


def run_regenerate_slots(
    topic: str,
    competitor_videos: list,
    locked_ideas: list,  # [0] = format, [1] = angle for locked slots; None for unlocked
    cfg,
    llm,
    formats=None,
    angles=None,
) -> list:
    """Regenerate only the unlocked slots, keeping locked ones."""
    from ..llm.prompts import make_generate_base_ideas_prompt
    from ..llm.client import extract_json

    competitor_titles = "\n".join(
        f"- {v.get('title', '')}" for v in competitor_videos[:10]
    )

    locked_constraint = "\n".join(
        f"- Already locked: {idea[0]} / {idea[1]}"
        for idea in locked_ideas
        if idea is not None
    )

    prompt = (
        make_generate_base_ideas_prompt(topic, competitor_titles, formats, angles)
        + "\n\n"
        + "CONSTRAINTS:\n"
        + locked_constraint
        + "\nDo NOT repeat any locked ideas. Only generate NEW combinations for the unlocked slots."
    )

    try:
        raw = llm.generate(
            system="You are a creative video strategist who generates distinct video ideas. Return ONLY a JSON object with an 'ideas' array of new, different format+angle combinations.",
            user=prompt,
            model=cfg.get("llm", "ideate_model", default="gpt-4o-mini"),
            json_mode=True,
        )
        response = extract_json(raw)
        new_ideas = response.get("ideas", [])

        # Rebuild the full list: locked stay, unlocked replace
        result = []
        new_idx = 0
        for locked in locked_ideas:
            if locked is not None:
                result.append({"format": locked[0], "angle": locked[1], "description": ""})
            else:
                if new_idx < len(new_ideas):
                    idea = new_ideas[new_idx]
                    result.append({
                        "headline": _clean_headline(idea.get("headline", "")),
                        "format": _fmt(idea.get("format")),
                        "angle": _angle_str(idea.get("angle", "")),
                        "description": idea.get("why_different", "")
                    })
                    new_idx += 1

        # Pad to 10 if needed
        while len(result) < 10:
            result.append({"format": "tutorial", "angle": "", "description": ""})

        return result[:10]

    except Exception as e:
        raise Exception(f"Regenerate slots failed: {e}")
