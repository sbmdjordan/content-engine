"""Content DB schema: explicit per-field types (no name guessing), record builder,
and page-body block builder. Long fields go to the page body, not properties, so we
never hit Notion's per-property rich_text limits.
"""

import re
from datetime import date

# record_field -> Notion property type. Keep in sync with config notion.field_mapping.
RECORD_FIELD_TYPES = {
    "title": "title",
    "status": "select",
    "cluster": "select",
    "source": "select",
    "chosen_format": "rich_text",
    "angle": "rich_text",
    "source_url": "url",
    "outlier": "number",
    "offer_tie": "number",
    "titles": "rich_text",
    "thumbnail_concepts": "rich_text",
    "saturation": "rich_text",
    "missing_angle": "rich_text",
    "date_generated": "date",
}

_CHUNK = 1900   # Notion caps a rich_text text object at 2000 chars


def to_rich_text(text):
    """Split a string into multiple rich_text runs so long values are not truncated."""
    text = str(text or "")
    if not text:
        return []
    return [{"type": "text", "text": {"content": text[i:i + _CHUNK]}}
            for i in range(0, len(text), _CHUNK)]


def _rich_text_with_bold(line):
    runs = []
    for part in re.split(r"(\*\*[^*]+\*\*)", line):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            runs.append({"type": "text", "text": {"content": inner[:_CHUNK]}, "annotations": {"bold": True}})
        else:
            for i in range(0, len(part), _CHUNK):
                runs.append({"type": "text", "text": {"content": part[i:i + _CHUNK]}})
    return runs


def _md_to_blocks(text):
    """Render light markdown (## headings, ---, - bullets, **bold**, <br>) into Notion
    blocks so scripts and drafts read cleanly instead of showing raw symbols."""
    text = str(text or "")
    for tag in ("<br>", "<br/>", "<br />"):
        text = text.replace(tag, "\n")
    blocks = []
    for raw in text.split("\n"):
        s = raw.strip()
        if not s:
            continue
        if s.startswith("### "):
            blocks.append({"object": "block", "type": "heading_3", "heading_3": {"rich_text": to_rich_text(s[4:])}})
        elif s.startswith("## "):
            blocks.append({"object": "block", "type": "heading_3", "heading_3": {"rich_text": to_rich_text(s[3:])}})
        elif s.startswith("# "):
            blocks.append({"object": "block", "type": "heading_2", "heading_2": {"rich_text": to_rich_text(s[2:])}})
        elif len(s) >= 3 and set(s) <= set("-*_ "):
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif s.startswith("- ") or s.startswith("* "):
            blocks.append({"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": _rich_text_with_bold(s[2:])}})
        else:
            blocks.append({"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rich_text_with_bold(s)}})
    return blocks


def build_record(package, topic, study, status_default):
    top = topic.top
    title = package.titles[0] if package.titles else topic.label
    return {
        "title": title,
        "status": status_default,
        "cluster": topic.cluster,
        "source": top.source if top else "",
        "chosen_format": package.chosen_format,
        "angle": package.chosen_angle,
        "source_url": top.url if top else "",
        "outlier": top.outlier_ratio if top else None,
        "offer_tie": topic.offer_tie,
        "titles": "\n".join(package.titles),
        "thumbnail_concepts": "\n\n".join(package.thumbnail_concepts),
        "saturation": study.saturation,
        "missing_angle": study.missing_angle,
        "date_generated": date.today().isoformat(),
    }


# --- page body blocks ---

def _heading(text, level=2):
    key = f"heading_{level}"
    return {"object": "block", "type": key, key: {"rich_text": to_rich_text(text)}}


def _para(text):
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": to_rich_text(text)}}


def _bullet(text):
    return {"object": "block", "type": "bulleted_list_item",
            "bulleted_list_item": {"rich_text": to_rich_text(text)}}


def _paragraph_blocks(text):
    chunks = [p.strip() for p in str(text or "").split("\n\n") if p.strip()]
    return [_para(c) for c in chunks] or ([_para(text.strip())] if str(text).strip() else [])


def build_body_blocks(package, study=None):
    blocks = []

    if package.chosen_angle:
        blocks.append(_heading("Angle"))
        blocks += _paragraph_blocks(package.chosen_angle)

    if package.angle_rationale:
        blocks.append(_heading("Why this angle"))
        blocks += _paragraph_blocks(package.angle_rationale)

    if package.chosen_format or package.recommended_formats:
        blocks.append(_heading("Suggested formats"))
        if study is not None and getattr(study, "formats_observed", ""):
            blocks.append(_para(f"How others cover it: {study.formats_observed}"))
        if package.chosen_format:
            blocks.append(_para(f"Recommended for you: {package.chosen_format}"))
        for f in package.recommended_formats:
            if isinstance(f, dict):
                blocks.append(_bullet(f"{f.get('format', '')} - {f.get('why', '')}"))
            else:
                blocks.append(_bullet(str(f)))

    if package.script_guide:
        blocks.append(_heading("Script guide"))
        blocks += _md_to_blocks(package.script_guide)

    if package.description:
        blocks.append(_heading("Description"))
        blocks += _md_to_blocks(package.description)

    if package.shorts_cuts:
        blocks.append(_heading("Shorts cut-points"))
        for s in package.shorts_cuts:
            if isinstance(s, dict):
                line = f"{s.get('hook', '')} - {s.get('why', '')} (from: {s.get('source_beat', '')})"
            else:
                line = str(s)
            blocks.append(_bullet(line))

    if package.linkedin_posts:
        blocks.append(_heading("LinkedIn drafts"))
        for i, post in enumerate(package.linkedin_posts, 1):
            blocks.append(_heading(f"Draft {i}", level=3))
            blocks += _md_to_blocks(post if isinstance(post, str) else str(post))

    return blocks   # create_package paginates beyond Notion's 100-children create limit
