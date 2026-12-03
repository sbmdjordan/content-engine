"""Stage 4 - Make. One Claude call turns the chosen concept into the full package.
Make works out the video's shape and chooses the format + on-screen approach itself.
"""

import logging

from ..llm import prompts
from ..llm.client import extract_json
from ..models import Package
from ..voice import loader

logger = logging.getLogger(__name__)


def run_make(topic, study, cfg, llm, chosen_concept=None, research=None):
    make_model = cfg.get("llm", "make_model")
    max_tokens = cfg.get("llm", "max_output_tokens", default=8000)
    temperature = cfg.get("llm", "temperature", default=0.7)

    creator = cfg.get("creator", default={}) or {}
    creator_profile = (
        f"Strengths: {str(creator.get('strengths', '')).strip()}\n"
        f"Preferred formats: {creator.get('preferred_formats', '')}\n"
        f"Avoid: {creator.get('avoid_formats', '')}"
    )
    demand_phrases = []
    if cfg.get("demand", "enabled", default=True):
        from ..demand import stem_from_title, youtube_suggest
        demand_phrases = youtube_suggest(stem_from_title(topic.label), max_results=10)
        if demand_phrases:
            logger.info(f"Demand: {len(demand_phrases)} real search phrases for titles")

    system = prompts.make_system(loader.brand_context(cfg.root), loader.writing_rules(cfg.root), creator_profile)
    user = prompts.make_user(topic, study, demand_phrases, chosen_concept, research)

    raw = llm.generate(system, user, model=make_model, max_tokens=max_tokens,
                       temperature=temperature, json_mode=True)
    try:
        data = extract_json(raw)
    except Exception as e:
        logger.warning(f"Make: first parse failed ({e}); retrying once")
        raw = llm.generate(system, user + "\n\nReturn VALID JSON only, no prose.",
                           model=make_model, max_tokens=max_tokens,
                           temperature=temperature, json_mode=True)
        data = extract_json(raw)

    return Package(
        chosen_angle=data.get("chosen_angle", ""),
        angle_rationale=data.get("angle_rationale", ""),
        chosen_format=data.get("chosen_format", ""),
        chosen_build=data.get("chosen_build", ""),
        script_guide=data.get("script_guide", ""),
        titles=data.get("titles", []) or [],
        thumbnail_concepts=data.get("thumbnail_concepts", []) or [],
        description=data.get("description", ""),
        shorts_cuts=data.get("shorts_cuts", []) or [],
        linkedin_posts=data.get("linkedin_posts", []) or [],
    )
