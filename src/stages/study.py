"""Stage 3 - Study. Pull transcripts + top comments for the chosen topic's best
examples, then one cheap LLM call extracts the reusable pattern and the missing angle.
"""

import logging

from vendor.youtube.transcript import TranscriptExtractor

from ..comments import fetch_top_comments
from ..llm import prompts
from ..llm.client import extract_json
from ..models import StudyResult
from ..utils.rate_limit import Pacer

logger = logging.getLogger(__name__)


def run_study(topic, cfg, llm):
    n = cfg.get("study", "examples_per_topic", default=3)
    max_dur = cfg.get("study", "transcript_max_duration", default=3600)
    mine = cfg.get("study", "mine_comments", default=True)
    max_comments = cfg.get("study", "max_comments", default=50)
    comment_videos = cfg.get("study", "comment_videos", default=2)
    gap = cfg.get("rate_limit", "transcript_delay_seconds", default=30)
    study_model = cfg.get("llm", "study_model")
    max_tokens = cfg.get("llm", "max_output_tokens", default=8000)

    extractor = TranscriptExtractor()
    pacer = Pacer(gap)
    members = topic.members[:n]

    examples = []
    comments_all = []
    for i, c in enumerate(members):
        transcript = None
        if c.video_id:
            pacer.wait()   # space transcript fetches (429 safety)
            transcript = extractor.get_transcript(c.video_id, max_duration=max_dur)
        examples.append({
            "title": c.title,
            "url": c.url,
            "channel_title": c.channel_title,
            "outlier_ratio": c.outlier_ratio,
            "transcript": transcript,
            "has_transcript": bool(transcript),
        })
        if mine and i < comment_videos and c.video_id:
            comments_all.extend(fetch_top_comments(c.video_id, max_comments=max_comments))

    n_with_t = sum(1 for e in examples if e["has_transcript"])
    logger.info(f"Study: {len(examples)} examples ({n_with_t} with transcript), {len(comments_all)} comments")

    result = StudyResult(
        examples=[{k: e[k] for k in ("title", "url", "channel_title", "has_transcript")} for e in examples]
    )

    system = prompts.study_system()
    user = prompts.study_user(topic.label, examples, comments_all)
    data = None
    try:
        data = extract_json(llm.generate(system, user, model=study_model,
                                         max_tokens=max_tokens, temperature=0.3, json_mode=True))
    except Exception as e:
        logger.warning(f"Study: first parse failed ({e}); retrying once")
        try:
            data = extract_json(llm.generate(
                system,
                user + "\n\nReturn VALID JSON only. Escape any quotes and newlines inside string values.",
                model=study_model, max_tokens=max_tokens, temperature=0.2, json_mode=True))
        except Exception as e2:
            logger.error(f"Study extraction failed after retry: {e2}")

    if data:
        result.hook_pattern = data.get("hook_pattern", "")
        result.structure = data.get("structure", "")
        result.title_formula = data.get("title_formula", "")
        result.thumbnail_pattern = data.get("thumbnail_pattern", "")
        result.saturation = data.get("saturation", "")
        result.missing_angle = data.get("missing_angle", "")
        result.comment_angles = data.get("comment_angles", []) or []
        result.format_options = data.get("format_options", []) or []
        result.build_ideas = data.get("build_ideas", []) or []

    return result
