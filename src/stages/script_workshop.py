"""Script workshop - the creator's intro notes -> flowing intro (script only) -> intro
visuals (show don't tell) -> outline. A lighter, separate pass from the full Make
step: no content-gap research, just the confirmed idea shaped into a script.
Not wired into Notion delivery - this is the per-idea development workspace.
"""

import logging
from ..llm import prompts
from ..llm.client import extract_json

logger = logging.getLogger(__name__)


def _no_dashes(s):
    """Hard rule: no em/en dashes (an AI tell). Models violate the prompt
    instruction often enough that we enforce it in code. Em-dash -> ' - ', en-dash
    -> '-' (it usually sits between numbers/times like 0:00-0:05)."""
    if not isinstance(s, str):
        return s
    return s.replace(" — ", " - ").replace("—", " - ").replace("–", "-")


def generate_intro(topic, cfg, llm, inputs=None, idea_ctx=None):
    """Turn the creator's 4 notes (hook, gap, context, input_bias) into ONE flowing,
    script-only intro. No visuals here - those come in generate_intro_visuals."""
    model = cfg.get("llm", "make_model")
    system = prompts.intro_system()
    user = prompts.intro_user(topic.label, inputs, idea_ctx)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=1400, temperature=0.6, json_mode=True))
    except Exception as e:
        logger.warning(f"Intro generation failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=1400, temperature=0.5, json_mode=True))
        except Exception as e2:
            logger.error(f"Intro generation retry failed: {e2}")
            raise
    return {
        "intro_script": _no_dashes((data.get("intro_script") or "").strip()),
        "rationale": _no_dashes(data.get("rationale", "")),
    }


def generate_intro_visuals(topic, intro_script, cfg, llm, idea_ctx=None, thumbnail_ctx=None):
    """Suggest show-don't-tell visuals for a locked intro script."""
    model = cfg.get("llm", "make_model")
    system = prompts.intro_visuals_system()
    user = prompts.intro_visuals_user(topic.label, intro_script, idea_ctx, thumbnail_ctx)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=1600, temperature=0.6, json_mode=True))
    except Exception as e:
        logger.warning(f"Intro visuals generation failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=1600, temperature=0.5, json_mode=True))
        except Exception as e2:
            logger.error(f"Intro visuals retry failed: {e2}")
            raise
    return {
        "visuals": _no_dashes((data.get("visuals") or "").strip()),
        "rationale": _no_dashes(data.get("rationale", "")),
    }


def generate_organize_research(topic, research, cfg, llm):
    """Turn raw research (e.g. pasted from Perplexity) into notes organised under the
    Setup/Progress/Payoff storytelling framework, with every non-obvious term defined -
    replaces the manual ChatGPT round-trip. Feeds the research/ideas box (step 4); the
    output lands there fully editable before scripting, not a separate pipeline."""
    model = cfg.get("llm", "organize_model") or cfg.get("llm", "ideate_model")
    system = prompts.organize_research_system()
    user = prompts.organize_research_user(topic.label, research)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=8000, temperature=0.4, json_mode=True))
    except Exception as e:
        logger.warning(f"Organize-research generation failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=8000, temperature=0.3, json_mode=True))
        except Exception as e2:
            logger.error(f"Organize-research retry failed: {e2}")
            raise
    return {
        "organized": _no_dashes((data.get("organized") or "").strip()),
        "rationale": _no_dashes(data.get("rationale", "")),
    }


def generate_script_from_ideas(topic, intro_script, ideas, cfg, llm):
    """Turn the creator's own research/ideas notes into a script: verbatim locked intro,
    then their notes converted to script prose. Strict conversion, not creative
    generation - low temperature on purpose, see script_from_ideas_system."""
    model = cfg.get("llm", "make_model")
    system = prompts.script_from_ideas_system()
    user = prompts.script_from_ideas_user(topic.label, intro_script, ideas)
    data = {}
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=8000, temperature=0.3, json_mode=True))
    except Exception as e:
        logger.warning(f"Script-from-ideas generation failed ({e}); retrying")
        try:
            data = extract_json(llm.generate(system, user + "\n\nReturn VALID JSON only.",
                                             model=model, max_tokens=8000, temperature=0.2, json_mode=True))
        except Exception as e2:
            logger.error(f"Script-from-ideas retry failed: {e2}")
            raise
    return {
        "outline": _no_dashes(data.get("outline", "")),
        "rationale": _no_dashes(data.get("rationale", "")),
    }
