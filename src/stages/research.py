"""Stage 3c - Deep research (runs at BRIEF time, on the concept the user picked).

Study (Stage 3) is a fast first pass: top 3 videos, comments from 2. That is enough to
generate concept ideas. But the brief is where the video actually gets made, so here we
pull out all the stops for the ONE chosen concept: mine comments across more of the
topic's videos AND across freshly-searched related videos, then one LLM call maps every
unanswered question, objection, and gap so Make can write the definitive video.

Heavier and slower than Study by design (more comment fetches). Caps + a pacer keep it
from hammering YouTube; every fetch degrades gracefully so partial failures still help.
"""

import logging

from vendor.youtube.api_client import YTDLPClient
from vendor.youtube.search import VideoSearcher

from ..comments import fetch_top_comments
from ..demand import stem_from_title
from ..llm import prompts
from ..llm.client import extract_json
from ..utils.rate_limit import Pacer

logger = logging.getLogger(__name__)


def run_deep_research(topic, study, chosen_concept, cfg, llm):
    """Return a dict of deep audience research for the chosen concept, or {} on failure.

    Keys: unanswered_questions, objections_to_preempt, audience_gaps,
          must_cover_points, angle_sharpeners.
    """
    max_videos = cfg.get("research", "deep_comment_videos", default=5)
    related_n = cfg.get("research", "related_videos", default=4)
    related_comment_videos = cfg.get("research", "related_comment_videos", default=2)
    max_comments = cfg.get("research", "max_comments", default=60)
    gap = cfg.get("rate_limit", "transcript_delay_seconds", default=30)
    model = cfg.get("llm", "research_model") or cfg.get("llm", "make_model")   # comment-insight (ChatGPT)
    max_tokens = cfg.get("llm", "max_output_tokens", default=8000)

    pacer = Pacer(gap)
    comments = []
    related_titles = []

    # 1. Wider net on the topic's OWN videos (Study only mined 2; go deeper here).
    own = [c for c in topic.members if getattr(c, "video_id", "")][:max_videos]
    for c in own:
        pacer.wait()
        comments.extend(fetch_top_comments(c.video_id, max_comments=max_comments))

    # 2. Fresh search for RELATED videos on the concept, then mine THEIR comments too.
    concept_title = (chosen_concept or {}).get("title", "") or topic.label
    try:
        client = YTDLPClient(
            min_delay=cfg.get("rate_limit", "scraper_min_delay", default=2.0),
            max_delay=cfg.get("rate_limit", "scraper_max_delay", default=5.0),
        )
        results = VideoSearcher(client).search(
            stem_from_title(concept_title), max_results=related_n + 4,
            days_lookback=cfg.get("run", "days_lookback", default=120),
        )
    except Exception as e:
        logger.warning(f"Deep research: related search failed: {e}")
        results = []

    seen_ids = {getattr(c, "video_id", "") for c in topic.members}
    fresh = [v for v in results if v.get("video_id") and v["video_id"] not in seen_ids][:related_n]
    for i, v in enumerate(fresh):
        related_titles.append(v.get("title", ""))
        if i < related_comment_videos:
            pacer.wait()
            comments.extend(fetch_top_comments(v["video_id"], max_comments=max_comments))

    logger.info(
        f"Deep research: {len(comments)} comments across "
        f"{len(own)} topic videos + {len(fresh)} related videos"
    )

    # 3. One strong LLM call maps the full gap/objection/question landscape.
    system = prompts.deep_research_system()
    user = prompts.deep_research_user(chosen_concept, study, comments, related_titles)
    try:
        data = extract_json(llm.generate(system, user, model=model,
                                         max_tokens=max_tokens, temperature=0.4, json_mode=True))
    except Exception as e:
        logger.warning(f"Deep research: first parse failed ({e}); retrying once")
        try:
            data = extract_json(llm.generate(
                system, user + "\n\nReturn VALID JSON only, no prose.",
                model=model, max_tokens=max_tokens, temperature=0.3, json_mode=True))
        except Exception as e2:
            logger.error(f"Deep research failed after retry: {e2}")
            return {}

    if not isinstance(data, dict):
        return {}
    return {
        "unanswered_questions": data.get("unanswered_questions", []) or [],
        "objections_to_preempt": data.get("objections_to_preempt", []) or [],
        "audience_gaps": data.get("audience_gaps", []) or [],
        "must_cover_points": data.get("must_cover_points", []) or [],
        "angle_sharpeners": data.get("angle_sharpeners", []) or [],
    }
