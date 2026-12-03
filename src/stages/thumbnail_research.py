"""Thumbnail research - curate the niche's winning thumbnails with Claude vision.

Raw outlier ratio surfaces plenty of videos that overperformed for reasons other than
thumbnail craft (old viral clips, webcam talks, plain screenshots). This pass shows the
candidate thumbnails to Claude vision, which keeps only the ones DELIBERATELY engineered
to drive clicks, then extracts the pattern behind them + a design spec for the new video.

So the model set is "what actually wins on click design in this niche", not raw outliers.
"""

import base64
import logging
import urllib.request

from ..llm.client import extract_json

logger = logging.getLogger(__name__)

_MAX_IMAGES = 14
_HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _media_type(data):
    """Detect image type from magic bytes - ytimg serves WebP behind .jpg URLs."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _download_b64(url):
    try:
        req = urllib.request.Request(url, headers=_HDR)
        data = urllib.request.urlopen(req, timeout=15).read()
        if len(data) > 4_500_000:   # Anthropic per-image cap ~5MB
            return None
        mt = _media_type(data)
        if not mt:
            return None
        return (mt, base64.b64encode(data).decode())
    except Exception as e:
        logger.warning(f"thumbnail download failed ({url[:60]}): {e}")
        return None


_CURIOSITY_GAP_TYPES = """\
CURIOSITY GAP TYPES - every click-driving thumbnail uses one of these as its primary mechanic:
  Moment    - a frozen instant with strong emotion/tension; viewer clicks to find out what caused it or what happened next.
  Story     - introduces a character + a point of conflict or tension that sets up a narrative arc.
  Result    - shows the desirable end state (skill, product, outcome); viewer clicks to find out how.
  Transform - result + relatable starting state side by side; viewer clicks to understand the process behind the change.
  Novelty   - something genuinely surprising or never-seen-before, strongest when it's a unique spin on something familiar.
SCROLL STOPPERS - things that break the visual scroll: faces with strong readable emotion, large numbers (especially money), danger/tension signals, bright saturated colour, movement/kinetic energy, striking aesthetics.
3 C's FRAMEWORK:
  Contents  - main character (the ONE element carrying the curiosity gap) + supporting characters (context/attention only).
  Composition - symmetrical (main character centred) OR asymmetrical (rule of thirds, main char on left/right third). Leading lines, arrows, or circles can direct the eye to the main character. Text (if used): 5 words max, easy sans-serif font with outline/shadow, never overlapping the main character.
  Contrast   - luminosity (light subject, dark bg or vice versa), saturation (colourful subject, greyscale bg), or both. Goal: make the main character impossible to miss."""


def _system():
    return (
        "You are a YouTube thumbnail strategist. You look at thumbnails from overperforming "
        "videos and separate the ones DELIBERATELY ENGINEERED to drive clicks (bold text overlay, "
        "strong facial expression, graphics, high contrast, a clear visual hook) from the ACCIDENTAL "
        "ones (plain webcam talks, old or low-res clips, bare screenshots, no design). Then you "
        "extract the concrete pattern behind the engineered ones, using this framework:\n\n"
        + _CURIOSITY_GAP_TYPES
        + "\n\nReturn ONLY a JSON object. "
        "In your text use plain hyphens, commas, or full stops, never em-dashes or en-dashes."
    )


def _user(topic_label, n):
    return (
        f"These {n} thumbnails are from overperforming videos in the same niche as our video "
        f"(\"{topic_label}\"). We will later compare OUR finished thumbnail against these to check "
        "ours stands out. We are NOT copying them.\n\n"
        "Step 1 - for EACH image (numbered 1.." + str(n) + "), decide: deliberately ENGINEERED "
        "click-thumbnail, or ACCIDENTAL (webcam/old/low-res/plain screenshot/no design)? Keep only engineered.\n"
        "Step 2 - across the engineered ones, name what they do the SAME (the niche convention), so we "
        "know what our thumbnail must break to stand out.\n\n"
        "Return JSON exactly:\n"
        "{\n"
        '  "keep": [image numbers that are deliberately engineered],\n'
        '  "pattern": "2-3 sentences: the design pattern these winners share - gap type most used, scroll stoppers present, composition approach, contrast method, text style",\n'
        '  "niche_convention": "one sentence: what every winner does the same - the thing our thumbnail should break to stand out"\n'
        "}"
    )


def analyze_winners(candidates, topic_label, cfg, llm):
    """candidates: list of {thumb, title, outlier, channel, url}. Curates the niche's
    deliberately-engineered winners and describes the convention, for the Contrast test.
    Returns {curated: [candidate...], pattern, niche_convention} or a graceful fallback.
    Does NOT prescribe a design - the design comes from the workshop's best-practice steps."""
    if not hasattr(llm, "generate_vision"):
        return {"curated": candidates[:6], "pattern": "", "niche_convention": "", "vision": False}

    pool = candidates[:_MAX_IMAGES]
    images, kept_idx = [], []
    for c in pool:
        got = _download_b64(c.get("thumb", ""))
        if got:
            images.append(got)   # (media_type, base64)
            kept_idx.append(c)
    if not images:
        return {"curated": [], "pattern": "", "niche_convention": "", "vision": False}

    model = cfg.get("llm", "make_model")
    try:
        raw = llm.generate_vision(
            _system(), _user(topic_label, len(images)),
            images, model=model, max_tokens=1200, temperature=0.3, json_mode=True)
        data = extract_json(raw)
    except Exception as e:
        logger.warning(f"Thumbnail vision analysis failed: {e}")
        return {"curated": kept_idx[:6], "pattern": "", "niche_convention": "", "vision": False}

    keep = data.get("keep") or []
    curated = [kept_idx[i - 1] for i in keep if isinstance(i, int) and 1 <= i <= len(kept_idx)]
    if not curated:
        curated = kept_idx[:6]   # vision returned none - show the downloaded set rather than nothing
    logger.info(f"Thumbnail research: kept {len(curated)}/{len(kept_idx)} as engineered models")

    return {
        "curated": curated,
        "pattern": data.get("pattern", ""),
        "niche_convention": data.get("niche_convention", ""),
        "vision": True,
    }
