"""Prompt builders for the Study (extract) and Make (write) stages."""

_TRANSCRIPT_CAP = 6000
_COMMENTS_CAP = 3000

_CURIOSITY_GAP_TITLE_TYPES = """\
  Result    - "How I [desirable outcome] (viewer clicks to find out how)"
  Transform - "From [relatable before] to [after] - (viewer clicks for the process)"
  Novelty   - lead with the surprising or counterintuitive thing
  Moment    - a charged instant that demands resolution ("the call that changed everything")
  Story     - sets up a tension or open question ("why we almost shut down the campaign")"""

_PACKAGING_MECHANICS = f"""TITLE & PACKAGING MECHANICS (proven YouTube growth tactics - apply in the creator's voice, never hypey clickbait):
- Titles and thumbnails together drive ~50% of a video's success. Treat them as the work, not the afterthought.
- Every title must open a CURIOSITY GAP: a question the viewer NEEDS answered. There are 5 gap types:
{_CURIOSITY_GAP_TITLE_TYPES}
- Front-load the most interesting words; keep titles under ~55 characters so phones do not truncate them.
- Put a REAL search phrase (from the search demand list, when given) in the title so it ranks, but lead with the hook.
- Concrete, specific words over vague ones. No hype words (ultimate, insane, secret, crazy).
- Vary the 3-5 title options across different gap types and structures: a contrarian claim, a number, "without X", a question, the-mistake."""


def _demand_block(phrases):
    if not phrases:
        return ""
    return ("\nREAL SEARCH PHRASES people type for this topic (work at least one into a title so it ranks): "
            + ", ".join(phrases[:10]) + "\n")


# --- Stage 3: Study ---

def study_system():
    return (
        "You analyze top-performing YouTube videos in a niche and extract the reusable "
        "patterns behind why they worked. Be concrete and specific, not generic. "
        "Return ONLY a JSON object, no prose."
    )


def study_user(topic_label, examples, comments):
    blocks = [f'TOPIC: "{topic_label}"', "", "TOP EXAMPLES:"]
    for i, ex in enumerate(examples, 1):
        blocks.append(f"\n[{i}] {ex['title']}  -  {ex.get('channel_title','')}  ({ex.get('outlier_ratio','?')}x outlier)")
        transcript = ex.get("transcript")
        if transcript:
            blocks.append("TRANSCRIPT (truncated):")
            blocks.append(transcript[:_TRANSCRIPT_CAP])
        else:
            blocks.append("[no transcript available - infer from the title]")

    if comments:
        joined = "\n- ".join(comments)
        blocks.append("\nTOP COMMENTS (mine these for unanswered questions and objections):")
        blocks.append("- " + joined[:_COMMENTS_CAP])

    blocks.append(
        "\nReturn JSON with exactly these keys:\n"
        "{\n"
        '  "hook_pattern": "how the best examples open and grab attention, specifically",\n'
        '  "structure": "the beat-by-beat structure these videos share",\n'
        '  "title_formula": "the title pattern that is working for this topic",\n'
        '  "thumbnail_pattern": "the thumbnail conventions that tend to work for this topic",\n'
        '  "saturation": "how saturated this topic is and what angle everyone already takes",\n'
        '  "missing_angle": "the specific angle NOBODY is covering that fits an expert teaching B2B SaaS founders how to run their OWN GTM (AI is just the method, not the subject)",\n'
        '  "comment_angles": ["short angle ideas drawn from real questions/objections in the comments"]\n'
        "}"
    )
    return "\n".join(blocks)


# --- Stage 3b: Ideate ---

_ALL_TYPES = ["tutorial", "framework", "insight", "opinion", "case study", "customer success story"]


def ideate_user(topic_label, study, types=None):
    angles = "; ".join(study.comment_angles[:8]) if study.comment_angles else "none captured"
    types = [t for t in (types or []) if t in _ALL_TYPES] or ["tutorial"]
    if len(types) == 1:
        type_rule = (
            f"EVERY one of the 5 concepts must be a {types[0]}. Do not return any other content type. "
            f'Set "type" to "{types[0]}" on all 5.'
        )
    else:
        type_rule = (
            "Spread the 5 concepts across ONLY these content types (do not use any others): "
            + ", ".join(types) + ". Mix them across the 5; do not make them all the same type."
        )
    return (
        f'THE CORE IDEA (every concept must be a way to SPIN THIS - stay true to it): "{topic_label}"\n\n'
        "Give 5 strong, DISTINCT ANGLES on this core idea - 5 different videos you could make from it. "
        "Each is a different way IN to the SAME core (a different lens, framing, or entry point), and each "
        "must be broad enough to carry a whole video on its own. They must ALL clearly be about the core "
        "idea. Do NOT drift into hyper-niche sub-questions that lose the core - that is the #1 failure mode "
        "here. Variety of ANGLE, not variety of topic.\n\n"
        "Use the audience signals below to SHARPEN each angle (make it land harder, more specific, more "
        "clickable). They are seasoning, not the dish: never let a single comment or gap define a whole "
        "concept if it pulls away from the core idea.\n"
        f"- How the top videos hook: {study.hook_pattern or 'not captured'}\n"
        f"- What's already saturated (find a fresher take than this): {study.saturation or 'not captured'}\n"
        f"- An under-covered angle worth weighing: {study.missing_angle or 'not identified'}\n"
        f"- Questions/objections from real viewers (use where they fit the core): {angles}\n\n"
        "Generate exactly 5 concepts. Each must:\n"
        "- Be a distinct ANGLE on the core idea, strong and broad enough to carry a whole video (NOT a niche sub-point).\n"
        "- Be a specific video the creator can record now (concrete, not 'a video about X').\n"
        "- Have a working title under 55 chars that opens a curiosity gap.\n"
        "- Be obviously useful to a B2B SaaS founder doing their own GTM.\n"
        f"- CONTENT TYPE RULE (obey exactly): {type_rule}\n\n"
        "Return a JSON array of exactly 5 objects, nothing else:\n"
        '[{"title": "under 55 chars, hooks immediately", '
        '"type": "tutorial | framework | insight | opinion | case study | customer success story", '
        '"angle": "one sentence - the distinct way THIS concept spins the core idea", '
        '"edge": "one sentence - why this angle is compelling and what it does that generic takes on the core idea do not", '
        '"rationale": "1-2 sentences - why a B2B SaaS founder would click it"}]'
    )


# --- Stage 3c: Deep research (at brief time) ---

def deep_research_system():
    return (
        "You are a content researcher. You read large batches of real YouTube comments from a "
        "topic's best videos AND from related videos, and you surface what the audience actually "
        "wants that the existing videos did not deliver. You are ruthless about specifics: real "
        "questions left unanswered, points viewers pushed back on or called out as wrong or missing, "
        "and the angle no one took. Return ONLY a JSON object, no prose."
    )


def deep_research_user(concept, study, comments, related_titles):
    title = concept.get("title", "") if concept else ""
    angle = concept.get("angle", "") if concept else ""
    edge = concept.get("edge", "") if concept else ""

    blocks = [
        "THE VIDEO WE ARE ABOUT TO BRIEF (research everything that makes THIS video the definitive one):",
        f"- Title: {title}",
        f"- Angle: {angle}",
        f"- The edge it is meant to have: {edge}",
        "",
        f"What we already know the existing videos miss: {study.missing_angle or 'not captured'}",
        f"What everyone already covers (do not just repeat it): {study.saturation or 'not captured'}",
        "",
    ]
    if related_titles:
        blocks.append("RELATED VIDEOS people also watch on this topic (so you see the whole field):")
        blocks.extend(f"- {t}" for t in related_titles[:15])
        blocks.append("")
    if comments:
        joined = "\n- ".join(comments)
        blocks.append(f"REAL VIEWER COMMENTS from the top + related videos ({len(comments)} of them - mine every one):")
        blocks.append("- " + joined[:14000])
        blocks.append("")
    else:
        blocks.append("(No comments could be pulled - work from the titles and the known gap above.)\n")

    blocks.append(
        "Return JSON with exactly these keys:\n"
        "{\n"
        '  "unanswered_questions": ["specific questions viewers ask in the comments that the videos never answer - quote/paraphrase real ones"],\n'
        '  "objections_to_preempt": ["things viewers dismissed, disagreed with, or called out as missing/wrong - what our video must address to be trusted"],\n'
        '  "audience_gaps": ["concrete gaps between what viewers wanted and what they got - the openings to win on"],\n'
        '  "must_cover_points": ["the specific points THIS video has to cover to be the definitive one on the topic and deliver on its edge"],\n'
        '  "angle_sharpeners": ["ways to make the chosen angle land harder, drawn from the actual language viewers use"]\n'
        "}\n"
        "Be specific and concrete. No generic advice. Every item should trace back to something real in the comments or the known gap."
    )
    return "\n".join(blocks)


# --- Stage 4: Make ---

def make_system(brand_context, writing_rules, creator_profile):
    return f"""You are the content strategist and scriptwriter for this YouTube channel.

WHO THE CHANNEL IS FOR (write from this positioning, tie content back to this buyer):
{brand_context}

HOW THE CREATOR PRESENTS:
{creator_profile}

WRITING RULES (hard constraints - obey every one):
{writing_rules}

{_PACKAGING_MECHANICS}

HARD CONSTRAINTS:
- The script is a RECORDING GUIDE, not a word-for-word script. Give beats, talking points, and the key line for each beat.
- YOU choose the FORMAT and the on-screen approach that best fit this video's SHAPE and how the creator films (above). Work out the shape first: a SINGLE BUILD/walkthrough (one tool shown end to end), a MULTI-ITEM LIST (e.g. "the 7 strategies" - there is NO single build; use a repeatable per-item treatment or one running example carried across all items, never one isolated demo), a BREAKDOWN/before-after, a FRAMEWORK walked through component by component, or a TALKING-HEAD with cutaways. The on-screen approach must hold up across the WHOLE video, not just one segment.
- Write the script specifically for the format and on-screen approach you chose. Say what to SHOW or DO on screen at each beat.
- Write in the creator's voice: direct, plain, problem-led. No fluff, no hype, no banned words, no em-dashes.
- Output ONLY a JSON object, no prose around it."""


def _research_block(research):
    if not research:
        return ""
    def lst(key):
        items = research.get(key) or []
        return "".join(f"\n  - {x}" for x in items[:8]) if items else "\n  - (none surfaced)"
    return (
        "\nCONTENT GAP RESEARCH for THIS exact video (mined from the comments on the top + related "
        "videos - the script MUST act on this, it is the difference between a clone and the definitive video):\n"
        f"- Unanswered questions to answer on camera:{lst('unanswered_questions')}\n"
        f"- Objections / pushback to preempt so viewers trust it:{lst('objections_to_preempt')}\n"
        f"- Audience gaps to win on:{lst('audience_gaps')}\n"
        f"- Points this video MUST cover to be definitive:{lst('must_cover_points')}\n"
        f"- Ways to sharpen the angle in the viewers' own language:{lst('angle_sharpeners')}\n"
    )


def make_user(topic, study, demand_phrases=None, chosen_concept=None, research=None):
    angles = "; ".join(study.comment_angles[:6]) if study.comment_angles else "(none)"

    concept_block = ""
    working_title_note = "from the study analysis"
    if chosen_concept:
        t = chosen_concept.get("title", "")
        a = chosen_concept.get("angle", "")
        r = chosen_concept.get("rationale", "")
        edge = chosen_concept.get("edge", "")
        typ = chosen_concept.get("type", "")
        working_title_note = f'"{t}"'
        type_line = f"- Content type: {typ}\n" if typ else ""
        if chosen_concept.get("broad"):
            concept_block = (
                "\nTHE CREATOR WANTS A BROAD PILLAR ON THE WHOLE TOPIC. Hit the exact balance:\n"
                f"- Topic: {t}\n"
                f"{type_line}"
                "- A COMPLETE, strong video on the whole topic - NOT a clone of the top videos, and NOT "
                "narrowed down to one specific comment or sub-point.\n"
                "- Make it UNIQUE by weaving the gap and the content-gap research THROUGH a comprehensive "
                "video: it answers what the other videos left out as part of covering the topic properly, so "
                "the differentiation runs through the whole thing rather than becoming the entire premise.\n"
            )
        else:
            edge_line = f"- The edge (the gap/question/dismissal this beats the existing videos on - the brief must deliver on this): {edge}\n" if edge else ""
            concept_block = (
                "\nTHE CREATOR'S CHOSEN CONCEPT (write the brief FOR THIS EXACT CONCEPT - do not change the angle):\n"
                f"- Video: {t}\n"
                f"{type_line}"
                f"- Angle: {a}\n"
                f"{edge_line}"
                f"- Why it works: {r}\n"
            )

    return f"""Build the content package for this video.
{concept_block}
TOPIC CLUSTER: "{topic.label}"  ({topic.cluster})

CONTEXT FROM THE TOP EXAMPLES (use for script craft, not to change the angle above):
- Hook pattern: {study.hook_pattern}
- Structure: {study.structure}
- Title formula: {study.title_formula}
- Thumbnail pattern: {study.thumbnail_pattern}
- Saturation: {study.saturation}
- Gap in the market: {study.missing_angle}
- Comment angles: {angles}
{_research_block(research)}
Produce the package for a YouTube long-form PILLAR, plus Shorts cut-points and LinkedIn drafts spun from the same pillar.
Weave the deep audience research above directly into the script_guide: answer the unanswered questions, preempt the objections, and hit every must-cover point. That is what makes this the definitive video, not a clone.
{_demand_block(demand_phrases)}
Return JSON with exactly these keys:
{{
  "chosen_format": "the format you chose for this video (e.g. screen-share walkthrough, multi-strategy montage with per-item demos, before/after breakdown) - fit the shape and how the creator films",
  "chosen_build": "what is on screen across the WHOLE video. If it is a multi-item list, describe how EACH item is handled on screen (the repeatable treatment or running example), not one isolated demo",
  "chosen_angle": "tight one-sentence version of the creator's chosen angle - must match the concept above",
  "angle_rationale": "3-4 sentences: why this angle fills the gap and why a marketing-SaaS founder clicks it. Concrete, not generic.",
  "script_guide": "recording guide as beats for the format and on-screen approach you chose. Each beat: short heading, what to SHOW or DO on screen, 1-3 talking points, key line to land. Cover hook, setup, the body (per item if it is a list), call to action. Markdown ok.",
  "titles": ["3 to 5 title options each under 55 chars, opening a curiosity gap; include {working_title_note} as one option"],
  "thumbnail_concepts": [{"gap_type": "Moment|Story|Result|Transform|Novelty", "gap_question": "the question this thumbnail makes the viewer need answered", "main_character": "the single focal element carrying the gap", "scroll_stoppers": ["face/emotion, large number, colour, etc."], "composition": "symmetrical or asymmetrical (rule of thirds) - describe placement", "contrast": "luminosity / saturation / both - describe", "text_overlay": "5 words max, or null", "summary": "one concrete sentence a designer can build from"}],
  "description": "YouTube description: one-paragraph summary + chapter placeholders (00:00 - chapter name)",
  "shorts_cuts": [{{"hook": "standalone opening line for the short", "source_beat": "which beat to clip", "why": "why it works standalone"}}],
  "linkedin_posts": ["2 to 3 LinkedIn post drafts in the creator's voice, each a different angle on the pillar, no links"]
}}"""


# --- Thumbnail workshop (interactive step-by-step process) ---

_TW_FRAMEWORK = """\
5 curiosity gap types:
  Moment    - frozen instant with emotion/tension; viewer clicks to find out what happened
  Story     - character + conflict that sets up a narrative arc; viewer clicks for resolution
  Result    - desirable end state (skill, product, outcome); viewer clicks to find out how
  Transform - result + relatable starting state side by side; viewer clicks for the process
  Novelty   - genuinely unexpected; strongest as a unique spin on something familiar

Scroll stoppers: faces with strong readable emotion, large numbers (especially money), danger/tension, bright saturated colour, movement/kinetic energy, aesthetically pleasing imagery, striking composition.

3 C's:
  Contents    - main character (the ONE element carrying the gap) + supporting characters (context only)
  Composition - symmetrical (main char centred) OR asymmetrical (rule of thirds); text 5 words max, only if additive, never covering main character
  Contrast    - luminosity (light subject, dark bg or vice versa), saturation (colourful subject, greyscale bg), complementary colours (subject one colour, background and supporting elements the complement; split-complementary works too), or a combination"""


def workshop_system():
    return (
        "You are a YouTube thumbnail strategist applying the Aprilynne Alter framework. "
        "Make concrete, specific recommendations - not generic advice. Every decision must be "
        "justified by this specific video's content and the curiosity gap it opens. "
        "Return ONLY valid JSON. Use plain hyphens, commas, or full stops - never em-dashes.\n\n"
        + _TW_FRAMEWORK
    )


def _idea_ctx_block(idea_ctx):
    """Shared chosen-idea context block for every thumbnail-workshop prompt, so the
    gap, design, and concepts all reason from the SAME specific idea + angle."""
    if not idea_ctx:
        return ""
    fmt = idea_ctx.get("format", "")
    ang = idea_ctx.get("angle", "")
    desc = idea_ctx.get("description", "")
    return (
        "\nTHE CHOSEN IDEA (everything must serve THIS specific idea and its angle, not the broad topic):\n"
        f"- Title: {idea_ctx.get('headline', '')}\n"
        f"- Format and angle: {fmt} / {ang}\n"
        + (f"- Why this idea works / what it covers: {desc}\n" if desc else "")
        + f"- Broader topic it sits under: {idea_ctx.get('topic', '')}\n"
    )


def workshop_gap_user(topic_label, cluster, study, idea_ctx=None):
    idea_block = _idea_ctx_block(idea_ctx)
    study_block = ""
    if study:
        sat = getattr(study, "saturation", None) or (study.get("saturation") if isinstance(study, dict) else None) or ""
        missing = getattr(study, "missing_angle", None) or (study.get("missing_angle") if isinstance(study, dict) else None) or ""
        study_block = (
            "\nWHAT THIS TOPIC IS ABOUT (use it to find the strongest question this video opens):\n"
            f"- What is already covered: {sat or 'not captured'}\n"
            f"- The angle nobody covers: {missing or 'not captured'}\n"
        )
    return (
        f'THE VIDEO: "{topic_label}" (cluster: {cluster})\n'
        + idea_block
        + study_block
        + "\nRecommend the single strongest curiosity gap type for this video's thumbnail. "
        "Be specific about WHY this gap type fits this video better than the alternatives - "
        "reference the content and what the viewer most wants to know. Then write the exact "
        "question the thumbnail will make the viewer need answered.\n\n"
        'Return JSON: {"gap_type": "Moment|Story|Result|Transform|Novelty", '
        '"rationale": "2-3 sentences: why this gap type fits this specific video - not a generic definition", '
        '"gap_question": "the specific question a viewer would have after seeing this thumbnail - this is what drives the click"}'
    )


def workshop_design_user(topic_label, gap_type, gap_question, idea_ctx=None):
    return (
        f'THE VIDEO: "{topic_label}"\n'
        f"CONFIRMED GAP TYPE: {gap_type}\n"
        f"CONFIRMED GAP QUESTION: {gap_question}\n"
        + _idea_ctx_block(idea_ctx)
        + "\nPropose a MENU of distinct options for each design question, so the user can mix and match. "
        "Every option must be specific to THIS video and THIS gap type - no generic advice, and do not "
        "imitate other videos in the niche. Options within a question must be genuinely different from "
        "each other, not rewordings of one idea.\n\n"
        "Return JSON (each design field is an ARRAY of options):\n"
        "{\n"
        '  "rationale": "2-3 plain-language sentences: how this gap is best delivered for THIS idea, and what makes a strong main character here. Transparent reasoning.",\n'
        '  "main_character": ["3 genuinely different main-character options - each the SINGLE element that could carry the gap. NOT necessarily a person. By gap type: Moment = subject at the peak of emotion/tension; Story = the character driving the tension; Result = the result itself; Transform = the before-and-after pair; Novelty = the unexpected object or collision of two worlds. Name the exact element for each."],\n'
        '  "scroll_stoppers": ["3 different scroll-stopper options that fit this gap"],\n'
        '  "composition": ["2 composition options - symmetrical (centred) and/or asymmetrical (rule of thirds), each described concretely"],\n'
        '  "contrast": ["2-3 contrast options - luminosity, saturation, complementary colours, or a combination - each described concretely"],\n'
        '  "text_overlay": ["3 short on-screen text options (5 words MAX each), or an empty array if the visual should carry the gap alone"]\n'
        "}"
    )


# --- Base Ideas Generator ---

# Format definitions (the April Alter 6). Keyed so the generator can offer only the
# formats the user ticked at generate-time. Mirror any wording change into video-ideas.md.
_FORMAT_DEFS = {
    "tutorial": "Tutorial — how to achieve a desired result. Viewer clicks to learn and be able to do something.",
    "challenge": "Challenge — taps into our urge to experience something we've never seen before. Viewer clicks to discover the outcome, the struggles, the surprises.",
    "breakdown": "Breakdown — evokes questions we don't know the answers to and creates a curiosity gap. Viewer clicks to understand something.",
    "commentary": "Commentary — personal opinions, reactions, or perspectives on a topic. Viewer clicks for your take or for the entertainment value.",
    "vlog": "Vlog — a glimpse into another person's life, routines, adventures, or reflections. Viewer clicks to vicariously experience a different life.",
    "interview": "Interview — first-hand conversations with guests who have unique insights or stories. Viewer clicks to hear in-depth, personal, or exclusive information.",
}
_FORMAT_ORDER = ["tutorial", "breakdown", "commentary", "challenge", "interview", "vlog"]
# Formats off by default in the generator (rarely on-brand). Everything else defaults on.
_FORMAT_DEFAULT_OFF = {"vlog"}

# Angle palette (label, prompt description). Grows over time — add new angles here and
# they appear in the tick boxes, the prompt, and the key automatically. Mirror into video-ideas.md.
_ANGLE_DEFS = {
    "superlatives": ("Superlatives", "biggest, most expensive, smallest, weirdest. Signals the extreme version."),
    "stakes": ("Stakes", "an element of risk and reward. Raises emotional investment."),
    "money": ("Money", "being risked, made, or spent. Universal pull."),
    "time-constraint": ("Time (constraint)", "achieving something in a strict time limit. Focuses on difficulty."),
    "time-commitment": ("Time (commitment)", "emphasising prolonged effort. Leverages input bias: more effort reads as more value."),
    "comprehensive": ("Comprehensive", "covering every variation, or everything someone needs. Promises completeness."),
    "list": ("List", "a clear, organised delivery of value in a familiar, efficient structure."),
    "familiarity": ("Familiarity", "include a well-known person, brand, trend, or franchise. Borrows existing recognition."),
    "twist": ("Topic but twist", "a familiar topic plus one unexpected element. Familiarity plus freshness."),
    "comparison": ("Comparison", "juxtapose two or more things. Works when the viewer is weighing a decision."),
    "transformation": ("Transformation", "show a beginning state and an end result. Taps into fascination with radical change."),
    "controversial": ("Controversial", "a contrarian stance that challenges an assumption."),
    "beginner": ("Beginner", "for someone starting from nothing."),
    "authority": ("Authority", "earned credibility stated up front."),
    "outcome": ("Outcome", "lead with the end result the viewer wants."),
    "mistakes-and-regrets": ("Mistakes and regrets", "what went wrong and what you'd do differently."),
}
_ANGLE_ORDER = list(_ANGLE_DEFS.keys())

# One concrete example per format/angle, in this channel's lane. Shown in the key only
# (not the prompt), so a glance makes each one instantly clear. Mirror into video-ideas.md.
_FORMAT_EX = {
    "tutorial": "How to write a cold email sequence that books meetings",
    "breakdown": "Why this startup's cold email gets a 40% reply rate",
    "commentary": "My honest take on AI SDR tools",
    "challenge": "I sent 1,000 cold emails in 7 days",
    "interview": "How a founder hit $1M ARR, in their words",
    "vlog": "A week running GTM for my own startup",
}
_ANGLE_EX = {
    "superlatives": "The worst cold email I've ever received",
    "stakes": "I bet I could book a meeting with any company in 24 hours",
    "money": "The $500 outbound stack, built in public",
    "time-constraint": "Building a full outbound system in 60 minutes",
    "time-commitment": "I cold emailed every day for 90 days",
    "comprehensive": "Every cold email framework that works, in one video",
    "list": "7 GTM mistakes killing your pipeline",
    "familiarity": "How a well-known SaaS runs their outbound",
    "twist": "Cold email, but I let AI write every line",
    "comparison": "Apollo vs Sales Navigator for startup leads",
    "transformation": "From zero pipeline to 15 meetings a month",
    "controversial": "Stop qualifying leads, it's slowing you down",
    "beginner": "Cold email for complete beginners",
    "authority": "I've sent 100k cold emails, here's what works",
    "outcome": "How to get your first 10 sales calls",
    "mistakes-and-regrets": "5 cold email mistakes I wish I'd avoided",
}


def format_palette():
    """The format tick-box list for the UI + key. Single source of truth."""
    return [{"key": k, "label": _FORMAT_DEFS[k].split(" — ")[0],
             "desc": _FORMAT_DEFS[k].split(" — ", 1)[-1], "example": _FORMAT_EX.get(k, ""),
             "default": k not in _FORMAT_DEFAULT_OFF}
            for k in _FORMAT_ORDER]


def angle_palette():
    """The angle tick-box list for the UI + key. Single source of truth."""
    return [{"key": k, "label": _ANGLE_DEFS[k][0], "desc": _ANGLE_DEFS[k][1],
             "example": _ANGLE_EX.get(k, ""), "default": True}
            for k in _ANGLE_ORDER]


def make_generate_base_ideas_prompt(topic: str, competitor_titles: str, formats=None, angles=None) -> str:
    """
    Generate 10 distinct format+angle combinations for a topic.
    Each combination should feel fresh and different from what competitors have done.
    `formats` / `angles` restrict which the generator may use (default = all).
    """
    allowed = [f for f in _FORMAT_ORDER if f in formats] if formats else list(_FORMAT_ORDER)
    if not allowed:
        allowed = list(_FORMAT_ORDER)
    formats_desc = "\n".join(_FORMAT_DEFS[f] for f in allowed)

    allowed_angles = [a for a in _ANGLE_ORDER if a in angles] if angles else list(_ANGLE_ORDER)
    if not allowed_angles:
        allowed_angles = list(_ANGLE_ORDER)
    angles_desc = "\n".join(f"{_ANGLE_DEFS[a][0]} — {_ANGLE_DEFS[a][1]}" for a in allowed_angles)

    return f"""\
TOPIC: "{topic}"

WHAT COMPETITORS ARE DOING (you must differentiate FROM these):
{competitor_titles}

AVAILABLE FORMATS:
{formats_desc}

AVAILABLE ANGLES:
{angles_desc}

TASK:
Generate 10 distinct video ideas by combining formats and angles. Each idea should:
1. Be a DIFFERENT combination than the competitor videos above (different format, angle, or both)
2. Feel fresh and approach the topic from a perspective NOT already covered
3. Make sense for teaching B2B SaaS founders how to solve their own GTM challenges
4. Be executable (feasible for the creator to film solo)

For each idea, provide:
- headline: a punchy one-line concept, max 12 words, that makes the idea instantly clear at a glance (like a rough working title). No colons or "how to" boilerplate unless it genuinely fits.
- format: one of the formats listed under AVAILABLE FORMATS above (use ONLY these)
- angle: one or two angles from the list above, or a custom angle that makes sense
- why_different: 1-2 sentences explaining why this approach is unique vs. what competitors are doing

Return exactly 10 ideas."""


# --- Script workshop (intro from the creator's notes -> visuals -> outline) ---

_INTRO_PRINCIPLES = """\
A strong YouTube intro (roughly the first 30-45 seconds) does four jobs, in this order:
1. HOOK / first 5 seconds - the opening line that matches and pays off the title, so the viewer knows they
   are in the right place and stays.
2. CURIOSITY GAP - opens one or more specific questions the viewer needs answered (our brains want closure).
   This is SOMETIMES already carried by the hook itself; other times it is a separate, additional pull.
3. CONTEXT - what this video is doing and why it matters to this viewer.
4. INPUT BIAS - how much work/research/time went into this; effort shown makes the viewer value the video more.
The intro must also make CLEAR what the video will cover (a story, a 3-part system, 10 ideas, a walkthrough,
and so on) so the viewer knows the shape of what is coming, and so the rest of the script can follow it."""


def intro_system():
    return (
        "You are a YouTube scriptwriter writing the spoken INTRO of a video in the creator's voice: direct, plain, "
        "problem-led, no hype, no fluff. This is SCRIPT ONLY - the words that are actually said. Do NOT describe "
        "visuals, shots, camera directions, or on-screen text; those come in a later step. Write ONE flowing, "
        "natural intro that reads aloud smoothly and elegantly, NOT a list of separate labelled beats. "
        "Return ONLY valid JSON. Use plain hyphens, commas, or full stops - never em-dashes.\n\n"
        + _INTRO_PRINCIPLES
    )


def intro_user(topic_label, inputs=None, idea_ctx=None):
    inputs = inputs or {}
    hook = (inputs.get("hook") or "").strip()
    gap = (inputs.get("gap") or "").strip()
    context = (inputs.get("context") or "").strip()
    input_bias = (inputs.get("input_bias") or "").strip()

    def line(label, val, blank_note):
        return f"- {label}: {val}\n" if val else f"- {label}: (left blank - {blank_note})\n"

    inputs_block = (
        "\nTHE CREATOR'S OWN NOTES for this intro (these are THEIR raw ideas - turn them into the finished flowing "
        "intro; keep their wording and meaning wherever it is already good, only tighten it):\n"
        + line("Hook / first line", hook, "write a hook that opens the title's promise as a first line")
        + line("Curiosity gap", gap, "decide whether the hook already opens a gap, or add one that fits")
        + line("Context", context, "state briefly what this video does and why it matters")
        + line("Input bias", input_bias, "add a light, honest line on the work behind this only if one fits naturally")
    )

    return (
        f'THE VIDEO: "{topic_label}"\n'
        + _idea_ctx_block(idea_ctx)
        + inputs_block
        + "\nWrite the finished spoken intro as ONE flowing piece, in this natural order: open with the hook, "
        "then the curiosity gap, then context, then input bias, then a clear signpost of what the video will "
        "cover.\n"
        "CRITICAL on the curiosity gap: if the hook ALREADY opens the gap the creator described, do NOT repeat it - "
        "let the hook carry it and move straight on. Only add a separate gap sentence if the creator's gap note adds "
        "something the hook does not already say. Either way it must read as ONE smooth intro, never as four "
        "stapled-together parts.\n\n"
        'Return JSON: {"intro_script": "the finished spoken intro, flowing prose, SCRIPT ONLY, no visual '
        'directions", "rationale": "2-3 sentences on how you used the creator\'s notes, and SPECIFICALLY how you '
        'handled the curiosity gap - folded into the hook, or added separately, and why"}'
    )


def intro_visuals_system():
    return (
        "You are a YouTube director suggesting the VISUALS for an intro that is already written and locked. "
        "The principle is show, don't tell: many viewers watch the start with no sound (autoplay), so the "
        "visuals must carry the intro on their own. Front-load pace - more cuts, visuals, and angles early to "
        "lock people in. Be concrete and filmable, specific to THIS intro. Return ONLY valid JSON. Use plain "
        "hyphens, commas, or full stops - never em-dashes."
    )


def intro_visuals_user(topic_label, intro_script, idea_ctx=None, thumbnail_ctx=None):
    gap_type = (thumbnail_ctx or {}).get("gap_type", "")
    main_char = (thumbnail_ctx or {}).get("main_character", "")
    notes = (thumbnail_ctx or {}).get("notes", "")
    thumb_block = ""
    if gap_type or main_char or notes:
        thumb_block = (
            "\nTHE THUMBNAIL (the FIRST shot should pay this off so the intro visually matches what they clicked):\n"
            + (f"- Gap type: {gap_type}\n" if gap_type else "")
            + (f"- Main character/visual: {main_char}\n" if main_char else "")
            + (f"- Creator's thumbnail notes: {notes}\n" if notes else "")
        )
    return (
        f'THE VIDEO: "{topic_label}"\n'
        + _idea_ctx_block(idea_ctx)
        + thumb_block
        + f"\nTHE LOCKED INTRO SCRIPT (suggest visuals that carry THIS, in order):\n{intro_script}\n\n"
        "Walk through the intro and suggest what to SHOW or DO on screen so it works with no sound. The first "
        "shot should match the thumbnail. Front-load pace early. Keep every visual concrete and filmable.\n\n"
        'Return JSON: {"visuals": "markdown - the intro broken into short beats, each showing the line it '
        'covers and the visual to film/show for it, in order", "rationale": "1-2 sentences: how these visuals '
        'carry the intro silently"}'
    )


def organize_research_system():
    return (
        "You are structuring research notes into story-ready notes for a YouTube video. You are NOT "
        "writing the script. Return ONLY valid JSON. Use plain hyphens, commas, or full stops - never "
        "em-dashes."
    )


def organize_research_user(topic_label, research):
    return (
        f'Video: "{topic_label}"\n\n'
        "Below is my research. Organise it into my storytelling framework. Keep every beat in the "
        "research. Don't merge, drop, or invent points.\n\n"
        "The framework. Each section has three parts:\n"
        "- Setup: the purpose, context, and tone of the section. It primes the audience to care about "
        "what's coming and gives a sense of structure.\n"
        "- Progress: everything that takes the viewer from the setup to the payoff. Build tension and "
        "curiosity, and deliver everything they need to experience the payoff.\n"
        "- Payoff: the main point of the section, the moment that delivers the value the audience came "
        "for.\n\n"
        "Organise the notes under Setup / Progress / Payoff for each beat. Start with a one-line running "
        "order of the beats.\n\n"
        "Critical: these notes are the only context the scriptwriter will have. Be explicit about every "
        "point. Anything that isn't self-evident (a named concept, event, system, statistic, or piece of "
        "jargon) must be defined in a sentence or two, simply and clearly. Don't assume the scriptwriter "
        "knows it. No essays, just make each point stand on its own.\n\n"
        "Output the notes only. Do not script.\n\n"
        f"Research:\n{research}\n\n"
        'Return JSON: {"organized": "the full organised notes as markdown - running order, then each beat '
        'under Setup/Progress/Payoff, all non-obvious terms defined inline", "rationale": "1-2 sentences on '
        'how the research was organised"}'
    )


def script_from_ideas_system():
    return (
        "You are formatting the user's OWN research and ideas into a flowing spoken-word script. This is "
        "NOT a creative generation task - do not invent, add, embellish, or introduce any point, fact, "
        "example, section, or idea that is not explicitly present in the user's notes. Your only job is "
        "to take his notes, in the order and structure he gave them, and turn them into natural spoken "
        "script prose - the words he would actually say on camera. Do not add a section, example, "
        "transition, or call to action he did not write. Do not soften, hedge, or pad with generic filler. "
        "If a note is already close to spoken language, keep it close to verbatim.\n\n"
        "One exception to the no-invention rule: the script must always end with a short closing, even if "
        "the user's notes do not include one. The closing briefly wraps up the video - ties together what "
        "was just covered and signs off - but must NOT introduce any new fact, example, point, or lesson "
        "beyond what the notes already cover, and must not add a call to action unless the user's notes "
        "already have one.\n\n"
        "Return ONLY valid JSON. Use plain hyphens, commas, or full stops - never em-dashes."
    )


def script_from_ideas_user(topic_label, intro_script, ideas):
    return (
        f'THE VIDEO: "{topic_label}"\n\n'
        "CONFIRMED INTRO (already written and locked - reproduce this VERBATIM, exactly as given, as the "
        f"opening of the script. Do not edit, trim, or rewrite it in any way):\n{intro_script}\n\n"
        "THE USER'S OWN RESEARCH AND IDEAS for the rest of the video (his exact points, in his order - turn "
        f"these into script prose, add nothing beyond what is here):\n{ideas}\n\n"
        "Write the full script: the verbatim intro first, then the body turned into spoken script prose "
        "that follows the user's notes exactly - same points, same order, same structure - then a short "
        "closing that wraps up the video. Do not invent new points, facts, examples, or sections in the "
        "body. Do not add a call to action unless one is already in the user's notes. The closing is the "
        "one place you may add original wording, but it must only wrap up what was already said, never "
        "introduce anything new.\n\n"
        'Return JSON: {"outline": "the full script as markdown - the verbatim intro, then the body written '
        'as spoken script prose from the user\'s notes with nothing added or invented, then a short closing '
        'that wraps up the video without adding new content", "rationale": "1-2 sentences: how the notes '
        'were turned into script form"}'
    )
