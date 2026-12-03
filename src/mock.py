"""Canned Study + Package fixtures for --mock-llm, so the Study->Make->Deliver wiring
(and Notion writes) can be tested end to end without any LLM spend.
"""

from .models import Package, StudyResult


def mock_study(topic):
    return StudyResult(
        examples=[
            {"title": c.title, "url": c.url, "channel_title": c.channel_title, "has_transcript": False}
            for c in topic.members[:3]
        ],
        hook_pattern="(mock) opens with a bold contrarian claim in the first 5 seconds",
        structure="(mock) hook, the problem, three steps, proof, call to action",
        title_formula="(mock) How to X without Y",
        thumbnail_pattern="(mock) a face plus three big words",
        saturation="(mock) moderately saturated, everyone teaches the basics",
        missing_angle="(mock) the founder-bottleneck angle nobody covers",
        comment_angles=["(mock) how do you do this at scale", "(mock) what about deliverability"],
    )


def mock_package(topic):
    t = topic.label
    return Package(
        chosen_angle=f"(mock) a founder-first angle on {t}",
        angle_rationale="(mock) the top videos all teach tactics; nobody frames it as a system for founders, and the comments keep asking how to do it at scale.",
        script_guide="Hook\n- open with the contrarian claim\n\nThe problem\n- name the founder bottleneck\n\nThe fix\n- three steps\n\nCTA\n- point them to the system",
        titles=[f"{t}, the founder way", f"How to fix {t} without hiring", f"{t} in one week"],
        thumbnail_concepts=["Concept A: face left, three words right, red accent",
                            "Concept B: before/after split screen"],
        description="A short summary of the pillar.\n\n00:00 - Intro\n01:30 - The real problem\n04:00 - The fix",
        shorts_cuts=[{"hook": "You do not need a bigger team", "source_beat": "The problem",
                      "why": "counterintuitive and short"}],
        linkedin_posts=["(mock) LinkedIn draft one, problem-led.", "(mock) LinkedIn draft two, story-led."],
    )
