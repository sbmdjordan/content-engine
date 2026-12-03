"""Thumbnail workshop - the read-only AI suggestion shown on the thumbnail page.

Phase 1: AI recommends gap type + gap question (the user confirms or overrides).
Phase 2: AI recommends design decisions steps 3-8 (scroll stoppers through convention check).
The old step-by-step concept-generation + build workshop (15 concepts, image generation)
was dropped - the thumbnail page is reference + manual build now (Higgsfield/Canva/designer).
"""

import logging
from ..llm import prompts
from ..llm.client import extract_json

logger = logging.getLogger(__name__)


def phase1_gap(topic, study, cfg, llm, idea_ctx=None):
    """Recommend gap type + gap question for this video's thumbnail (from the idea, not the niche)."""
    model = cfg.get("llm", "make_model")
    system = prompts.workshop_system()
    user = prompts.workshop_gap_user(topic.label, topic.cluster, study, idea_ctx)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=600, temperature=0.5, json_mode=True))
        return data
    except Exception as e:
        logger.warning(f"Workshop phase 1 failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=600, temperature=0.4, json_mode=True))
            return data
        except Exception as e2:
            logger.error(f"Workshop phase 1 retry failed: {e2}")
            return {}


def phase2_design(topic, gap_type, gap_question, cfg, llm, idea_ctx=None):
    """Recommend the design plan from the gap type + idea (best practices, not the niche)."""
    model = cfg.get("llm", "make_model")
    system = prompts.workshop_system()
    user = prompts.workshop_design_user(topic.label, gap_type, gap_question, idea_ctx)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=1600, temperature=0.5, json_mode=True))
        return data
    except Exception as e:
        logger.warning(f"Workshop phase 2 failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=800, temperature=0.3, json_mode=True))
            return data
        except Exception as e2:
            logger.error(f"Workshop phase 2 retry failed: {e2}")
            return {}
