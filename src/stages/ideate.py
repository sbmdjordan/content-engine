"""Stage 3b — Ideate. Takes a Study result and generates 5 concrete video concepts."""

import logging

from ..llm import prompts
from ..llm.client import extract_json

logger = logging.getLogger(__name__)


def run_ideate(topic, study, cfg, llm, types=None):
    model = cfg.get("llm", "ideate_model") or cfg.get("llm", "make_model")

    system = (
        "You generate specific, concrete YouTube video ideas for a B2B content creator. "
        "Return ONLY a valid JSON array of 5 objects, no prose."
    )
    user = prompts.ideate_user(topic.label, study, types)

    try:
        raw = llm.generate(system, user, model=model, max_tokens=2000, temperature=0.8, json_mode=True)
        data = extract_json(raw)
        concepts = data if isinstance(data, list) else data.get("concepts", data.get("ideas", []))
        return [c for c in concepts if isinstance(c, dict)][:5]
    except Exception as e:
        logger.warning(f"Ideate failed ({e}); retrying once")
        try:
            raw = llm.generate(
                system,
                user + "\n\nReturn VALID JSON array only.",
                model=model, max_tokens=2000, temperature=0.7, json_mode=True,
            )
            data = extract_json(raw)
            concepts = data if isinstance(data, list) else data.get("concepts", data.get("ideas", []))
            return [c for c in concepts if isinstance(c, dict)][:5]
        except Exception as e2:
            logger.error(f"Ideate failed after retry: {e2}")
            return []
