"""Local thumbnail generator (Phase 1 - no external API, free, instant).

Composites bold text in the channel palette over a brand background into
1280x720 YouTube thumbnails. Three layouts to start from. An
optional face cutout (assets/face.png) is composited if present. Higgsfield AI
backgrounds are Phase 2 - this proves the typography/branding/layout first.

Returns base64 PNG data URIs so the dashboard can embed them with no file serving.
"""

import base64
import io
import logging
import os

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

W, H = 1280, 720

# Channel palette
OCEAN = (0, 16, 38)        # #001026 Deep Ocean Abyss
JUNGLE = (17, 58, 30)      # #113a1e Deep Jungle Greenery
WHITE = (255, 255, 255)
ACCENT = (38, 158, 96)     # brighter green for highlight pops (readable on dark)

# Heavy display fonts, in preference order (standard Windows fonts).
_FONT_CANDIDATES = [
    "C:/Windows/Fonts/ariblk.ttf",   # Arial Black
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/seguibl.ttf",  # Segoe UI Black
    "C:/Windows/Fonts/arialbd.ttf",
]


def _font(size):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _gradient(c1, c2):
    """Vertical gradient background, c1 (top) -> c2 (bottom)."""
    base = Image.new("RGB", (W, H), c1)
    top = Image.new("RGB", (W, H), c2)
    mask = Image.new("L", (W, H))
    md = mask.load()
    for y in range(H):
        v = int(255 * (y / H))
        for x in range(W):
            md[x, y] = v
    base.paste(top, (0, 0), mask)
    return base


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit_lines(draw, text, max_w, max_h, start=150, min_size=54):
    """Pick the largest font size where the wrapped text fits the box."""
    size = start
    while size >= min_size:
        font = _font(size)
        lines = _wrap(draw, text, font, max_w)
        lh = int(size * 1.08)
        if len(lines) * lh <= max_h and len(lines) <= 4:
            return font, lines, lh
        size -= 6
    font = _font(min_size)
    return font, _wrap(draw, text, font, max_w), int(min_size * 1.08)


def _draw_text_block(draw, lines, font, lh, x, y, align="left", shadow=True):
    for i, line in enumerate(lines):
        ly = y + i * lh
        lx = x
        if align == "center":
            lx = x - draw.textlength(line, font=font) / 2
        if shadow:
            draw.text((lx + 4, ly + 5), line, font=font, fill=(0, 0, 0))
        draw.text((lx, ly), line, font=font, fill=WHITE)


def _load_face():
    for p in ("assets/face.png", "assets/face.PNG"):
        if os.path.exists(p):
            try:
                return Image.open(p).convert("RGBA")
            except Exception:
                return None
    return None


def _paste_face(img, side="right", height_frac=0.92):
    face = _load_face()
    if not face:
        return img
    fh = int(H * height_frac)
    fw = int(face.width * (fh / face.height))
    face = face.resize((fw, fh))
    x = W - fw if side == "right" else 0
    img.paste(face, (x, H - fh), face)
    return img


# ── background handling (AI image or gradient) ──────────────────────────────────

def _cover(img, w, h):
    """Resize+crop a PIL image to cover w x h (no distortion)."""
    img = img.convert("RGB")
    scale = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1))
    left = (img.width - w) // 2
    top = (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def _prep_bg(bg_bytes):
    if not bg_bytes:
        return None
    try:
        return _cover(Image.open(io.BytesIO(bg_bytes)), W, H)
    except Exception as e:
        logger.warning(f"AI background load failed: {e}")
        return None


def _h_scrim(opaque_frac, fade_frac, strength):
    """Horizontal darkening mask: opaque on the left, fading to clear. Cheap (1-row + resize)."""
    row = Image.new("L", (W, 1), 0)
    rp = row.load()
    edge = int(W * opaque_frac)
    fade = max(1, int(W * fade_frac))
    for x in range(W):
        if x <= edge:
            rp[x, 0] = strength
        elif x <= edge + fade:
            rp[x, 0] = int(strength * (1 - (x - edge) / fade))
    return row.resize((W, H))


def _apply_scrim(img, mask):
    return Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, mask)


# ── three layouts ─────────────────────────────────────────────────────────────

def _layout_left_bar(text, face=False, bg=None):
    """Left-aligned text, jungle accent bar down the left. AI bg or ocean gradient."""
    img = bg.copy() if bg else _gradient(OCEAN, JUNGLE)
    if bg:
        img = _apply_scrim(img, _h_scrim(0.30, 0.40, 205))   # keep the left readable on any image
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 18, H], fill=ACCENT)
    if face and not bg:
        img = _paste_face(img, "right")
        draw = ImageDraw.Draw(img)
    box_w = int(W * (0.58 if (face and not bg) else (0.62 if bg else 0.86)))
    font, lines, lh = _fit_lines(draw, text.upper(), box_w, int(H * 0.7))
    total = len(lines) * lh
    _draw_text_block(draw, lines, font, lh, 64, (H - total) // 2, "left")
    return img


def _layout_centered(text, face=False, bg=None):
    """Big centered text, dark overlay for contrast. AI bg or jungle gradient."""
    img = bg.copy() if bg else _gradient(JUNGLE, OCEAN)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 120 if bg else 90))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)
    font, lines, lh = _fit_lines(draw, text.upper(), int(W * 0.84), int(H * 0.7))
    total = len(lines) * lh
    _draw_text_block(draw, lines, font, lh, W // 2, (H - total) // 2, "center")
    return img


def _layout_band(text, face=False, bg=None):
    """Bold text on a jungle band across the lower third. AI bg or ocean gradient on top."""
    img = bg.copy() if bg else _gradient(OCEAN, (4, 28, 50))
    draw = ImageDraw.Draw(img)
    if face and not bg:
        img = _paste_face(img, "right")
        draw = ImageDraw.Draw(img)
    band_top = int(H * 0.60)
    band = Image.new("RGBA", (W, H - band_top), JUNGLE + (240,))
    img.paste(Image.alpha_composite(img.crop((0, band_top, W, H)).convert("RGBA"), band).convert("RGB"), (0, band_top))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, band_top, W, band_top + 8], fill=ACCENT)
    box_w = int(W * 0.9)
    font, lines, lh = _fit_lines(draw, text.upper(), box_w, int((H - band_top) * 0.82), start=110)
    total = len(lines) * lh
    _draw_text_block(draw, lines, font, lh, 56, band_top + (H - band_top - total) // 2, "left")
    return img


_LAYOUTS = [_layout_left_bar, _layout_centered, _layout_band]


def _to_data_uri(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def generate_thumbnails(text, bg_bytes=None, limit=None):
    """Render the headline across the layouts. If bg_bytes (an AI-generated image)
    is given, it's the background and Pillow overlays the text; else a brand gradient.
    `limit` caps how many layouts to render (e.g. 1 for a single variant).
    Returns list of base64 PNG data URIs."""
    text = (text or "").strip()
    if not text:
        return []
    bg = _prep_bg(bg_bytes)
    face = _load_face() is not None
    out = []
    for layout in (_LAYOUTS[:limit] if limit else _LAYOUTS):
        try:
            out.append(_to_data_uri(layout(text, face=face, bg=bg)))
        except Exception as e:
            logger.warning(f"Thumbnail layout {layout.__name__} failed: {e}")
    return out
