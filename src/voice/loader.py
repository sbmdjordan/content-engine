"""Load the channel's brand context + writing rules, so the script-writer sounds like
the creator and obeys the writing rules. Both live in config/ and are cached per run.
"""

import functools
import logging
import os

logger = logging.getLogger(__name__)

_FALLBACK_RULES = """# Writing rules (must follow)
- No em-dashes or en-dashes. Use a single hyphen with spaces, a comma, or a full stop.
- No "setup: payoff" colons to introduce an explanation or list.
- Never drop the subject pronoun at the start of a sentence ("Saw you...", "Open to...").
  Write "I saw you...", "Are you open to...".
- Banned words: delve, unleash, elevate, leverage, game-changer, cutting-edge, dive in,
  let's unpack, it's worth noting, in today's world, at the end of the day, "hits different".
- Clarity over cleverness. Short words. Active voice. Lead strong, end strong.
"""


def _read(path, cap=None):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return text[:cap] if cap else text
    except Exception as e:
        logger.warning(f"voice: could not read {path}: {e}")
        return ""


def _section(md, heading_prefix):
    """Return one '## ' section of a markdown doc, by heading prefix."""
    out, capturing = [], False
    for line in md.splitlines():
        if line.startswith("## "):
            if capturing:
                break
            capturing = line.startswith(heading_prefix)
            if capturing:
                out.append(line)
            continue
        if capturing:
            out.append(line)
    return "\n".join(out).strip()


@functools.lru_cache(maxsize=4)
def brand_context(project_root):
    """The channel's positioning, audience and offer, from config/brand.md."""
    context = _read(os.path.join(project_root, "config", "brand.md")).strip()
    if not context:
        logger.warning("voice: no brand context loaded; fill in config/brand.md")
    return context


@functools.lru_cache(maxsize=4)
def writing_rules(project_root=None):
    """Writing rules from config/writing_rules.md, or the built-in defaults."""
    text = ""
    path = os.path.join(project_root, "config", "writing_rules.md") if project_root else ""
    if path and os.path.exists(path):
        text = _read(path).strip()
    return text or _FALLBACK_RULES
