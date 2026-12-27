"""
High-Converting 16:9 YouTube Thumbnail Generator
================================================
Generates standard 1280x720 (<2 MB) high-CTR landscape thumbnails combining
cinematic, single-focal-subject artwork with mobile-first 0-3 word typography,
three anti-template layouts, dark stroke + drop shadow readability, and
multilingual (EN/HI/GU) font discovery.
"""

import hashlib
import logging
import re
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import config

try:
    from generator.image_generator import ImageGenerator, ImageSafetyScanner
except Exception:  # Allows standalone rendering/tests when API deps are absent
    ImageGenerator = None
    ImageSafetyScanner = None

logger = logging.getLogger("ThumbnailGenerator")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# Official YouTube custom thumbnail spec
THUMB_WIDTH = 1280
THUMB_HEIGHT = 720
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024  # Strictly < 2 MB YouTube upload limit
SAFE_TARGET_BYTES = int(1.92 * 1024 * 1024)

SUPPORTED_LAYOUTS = ("split_contrast", "spotlight_minimal", "editorial_band")

# Phrases injected by legacy prompts or speaker templates that should never appear
# on faceless/cinematic thumbnails.
_FORBIDDEN_PROMPT_PHRASES = (
    r"actively speaking directly into camera with mouth open in mid-speech",
    r"mouth open in mid-speech",
    r"mouth open",
    r"open[- ]mouth",
    r"engaging vocal delivery",
    r"making clear authoritative physical signs and gestures",
    r"talking speaker",
    r"shocked face",
)

_STOP_WORDS = {
    "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is", "are",
    "with", "your", "you", "my", "i", "this", "that", "it", "how", "what", "why",
    "about", "from", "into", "over", "when", "who",
}

_LAYOUT_PALETTES = {
    "split_contrast": {
        "bg": (10, 14, 22),
        "glow1": (24, 48, 86),
        "glow2": (120, 82, 24),
        "accent": (255, 212, 0),
        "pill_bg": (214, 52, 48, 240),
        "pill_fg": (255, 255, 255),
        "kicker": (255, 212, 0),
    },
    "spotlight_minimal": {
        "bg": (12, 13, 16),
        "glow1": (44, 52, 68),
        "glow2": (96, 78, 48),
        "accent": (255, 215, 64),
        "pill_bg": (245, 197, 24, 238),
        "pill_fg": (14, 14, 18),
        "kicker": (226, 232, 240),
    },
    "editorial_band": {
        "bg": (9, 17, 19),
        "glow1": (18, 66, 62),
        "glow2": (36, 118, 106),
        "accent": (0, 229, 196),
        "pill_bg": (0, 168, 150, 235),
        "pill_fg": (255, 255, 255),
        "kicker": (255, 220, 96),
    },
}

_KICKER_BY_LANG = {
    "en": {
        "stoic": "STOIC PRINCIPLE",
        "science": "THE SCIENCE",
        "nature": "NATURE'S LAW",
        "habit": "DAILY PROTOCOL",
        "default": "CORE INSIGHT",
    },
    "hi": {
        "stoic": "स्टोइक नियम",
        "science": "विज्ञान का सच",
        "nature": "प्रकृति का नियम",
        "habit": "दैनिक अभ्यास",
        "default": "मुख्य सूत्र",
    },
    "gu": {
        "stoic": "સ્ટોઈક નિયમ",
        "science": "વિજ્ઞાનનો સાર",
        "nature": "કુદરતનો નિયમ",
        "habit": "દૈનિક આદત",
        "default": "મુખ્ય સમજ",
    },
}


def _has_indic_script(text: str) -> bool:
    """Returns True if text contains Devanagari or Gujarati code points."""
    return bool(re.search(r"[\u0900-\u097F\u0A80-\u0AFF]", text))


def _sanitize_visual_prompt(visual_prompt: str, variant_style: str) -> str:
    """Cleans prompt and enforces modest, single-focal-subject framing with negative space."""
    cleaned = visual_prompt or "dramatic mountain ridge at dawn with lone soaring eagle"
    for pat in _FORBIDDEN_PROMPT_PHRASES:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.")

    neg_space_map = {
        "split_contrast": "focal subject clearly framed on the right third with clean dark negative space on the left half",
        "spotlight_minimal": "single striking focal subject illuminated against moody dark backdrop with breathing room on the left",
        "editorial_band": "elevated cinematic focal subject in upper two-thirds with clean dark negative space along lower-left",
    }
    framing = neg_space_map.get(variant_style, neg_space_map["split_contrast"])

    return (
        f"{cleaned}, single clear focal subject, {framing}, high-contrast editorial lighting, "
        "vivid natural color separation, modest attire if any human appears, prefer majestic wildlife, "
        "nature metaphors, or classical marble sculpture, subtle filmic depth of field, "
        "16:9 widescreen composition, crisp photorealistic photography, no text, no watermark, "
        "no logos, no open-mouth poses, strictly all-ages family-friendly"
    )


def _derive_kicker(
    accent_phrase: Optional[str],
    topic: Optional[str],
    headline: str,
    category_label: str,
    lang: str = "en",
) -> str:
    """Derives a clean, non-clickbait 0-3 word Stoic/Science kicker."""
    if accent_phrase and accent_phrase.strip():
        raw = re.sub(r"[#*_\"'▶►]+", "", accent_phrase).strip()
        words = raw.split()
        compact = " ".join(words[:3])
        if compact:
            return compact if (lang != "en" or _has_indic_script(compact)) else compact.upper()

    haystack = f"{topic or ''} {headline} {category_label}".lower()
    table = _KICKER_BY_LANG.get(lang, _KICKER_BY_LANG["en"])
    if any(k in haystack for k in ("stoic", "marcus", "seneca", "epictetus", "calm", "anger", "ego")):
        return table["stoic"]
    if any(k in haystack for k in ("dopamine", "brain", "neuro", "cortisol", "sleep", "science", "focus", "fat", "muscle")):
        return table["science"]
    if any(k in haystack for k in ("eagle", "lion", "wolf", "bamboo", "oak", "nature", "cheetah", "hawk", "ocean")):
        return table["nature"]
    if any(k in haystack for k in ("habit", "morning", "protocol", "rule", "discipline", "routine", "step")):
        return table["habit"]
    return table["default"]


def _compact_headline(
    headline: str,
    title: Optional[str] = None,
    lang: str = "en",
    max_words: int = 3,
) -> str:
    """Compacts a headline to a mobile-first 0-3 word punch without duplicating the title."""
    cleaned = re.sub(r"[#*_\"'`~]+", "", headline or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""

    words = cleaned.split()
    if title:
        title_tokens = {
            re.sub(r"[^\w\u0900-\u097F\u0A80-\u0AFF]+", "", w).lower()
            for w in title.split()
        } - _STOP_WORDS - {""}
        non_dup = [
            w for w in words
            if re.sub(r"[^\w\u0900-\u097F\u0A80-\u0AFF]+", "", w).lower() not in title_tokens
        ]
        # Prefer non-duplicate punch words when enough meaningful content remains
        if len(non_dup) >= 1 and (len(non_dup) >= 2 or len(words) <= 2):
            words = non_dup

    selected = words[:max_words]
    text = " ".join(selected).strip(" :-|.,;")
    if lang == "en" and not _has_indic_script(text):
        text = text.upper()
    return text


def _wrap_text(text: str, draw: ImageDraw.ImageDraw, font: ImageFont.ImageFont, max_width: int, stroke_width: int = 0) -> List[str]:
    """
    Wraps text cleanly into lines that fit within max_width pixels.
    Guarantees no empty lines even when a single word exceeds max_width.
    """
    words = (text or "").split()
    if not words:
        return []

    lines: List[str] = []
    cur: List[str] = []
    for word in words:
        candidate = " ".join(cur + [word])
        bbox = draw.textbbox((0, 0), candidate, font=font, stroke_width=stroke_width)
        width = bbox[2] - bbox[0]
        if cur and width > max_width:
            lines.append(" ".join(cur))
            cur = [word]
        else:
            cur.append(word)
    if cur:
        lines.append(" ".join(cur))
    return [ln for ln in lines if ln.strip()]


def _choose_layout(
    variant_style: Optional[str],
    headline: str,
    topic: Optional[str] = None,
) -> str:
    """Selects a valid layout style, rotating deterministically when omitted."""
    if variant_style and variant_style in SUPPORTED_LAYOUTS:
        return variant_style

    cue = f"{topic or ''} {headline}".lower()
    if any(k in cue for k in ("vs", "myth", "fail", "stop", "truth", "lie", "trap")):
        return "split_contrast"
    if any(k in cue for k in ("science", "protocol", "rule", "step", "dopamine", "sleep", "brain")):
        return "editorial_band"
    if any(k in cue for k in ("stoic", "silence", "calm", "lion", "eagle", "oak", "focus")):
        return "spotlight_minimal"

    digest = hashlib.sha1(cue.encode("utf-8")).hexdigest()
    return SUPPORTED_LAYOUTS[int(digest[:4], 16) % len(SUPPORTED_LAYOUTS)]


def _save_jpeg_under_limit(
    image: Image.Image,
    output_path: Path,
    max_bytes: int = SAFE_TARGET_BYTES,
    hard_limit: int = MAX_THUMBNAIL_BYTES,
) -> int:
    """Iteratively compresses RGB JPEG to guarantee strictly < 2 MB YouTube limit."""
    rgb = image.convert("RGB")
    if rgb.size != (THUMB_WIDTH, THUMB_HEIGHT):
        rgb = ImageOps.fit(rgb, (THUMB_WIDTH, THUMB_HEIGHT), method=Image.Resampling.LANCZOS)

    last_size = 0
    for quality in (92, 88, 84, 80, 75, 70, 64, 58, 52, 46, 40):
        rgb.save(output_path, "JPEG", quality=quality, optimize=True, progressive=True)
        last_size = output_path.stat().st_size
        if last_size <= max_bytes:
            return last_size

    # Final safety pass with stronger chroma subsampling & mild soften to break high-freq noise
    softened = rgb.filter(ImageFilter.GaussianBlur(radius=0.6))
    for quality in (38, 32, 26):
        softened.save(output_path, "JPEG", quality=quality, optimize=True, subsampling=2)
        last_size = output_path.stat().st_size
        if last_size < hard_limit:
            return last_size
    return last_size


class ThumbnailGenerator:
    def __init__(self, api_key: Optional[str] = None):
        self.image_gen = ImageGenerator(api_key=api_key) if ImageGenerator is not None else None

    def _get_font(self, size: int, lang: str = "en") -> ImageFont.FreeTypeFont:
        """Finds the best installed bold font for EN, HI, or GU thumbnail typography."""
        lang_key = (lang or "en").lower()[:2]
        candidates: List[Path] = []

        font_map = getattr(config, "CAPTION_FONT_CANDIDATES", {})
        if isinstance(font_map, dict):
            candidates.extend(Path(p) for p in font_map.get(lang_key, []))
            if lang_key != "en":
                candidates.extend(Path(p) for p in font_map.get("en", []))

        candidates.extend([
            Path(config.DEFAULT_FONT_PATH),
            Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ])

        seen = set()
        for p in candidates:
            if not p:
                continue
            sp = str(p)
            if sp in seen:
                continue
            seen.add(sp)
            if p.exists():
                try:
                    return ImageFont.truetype(sp, size)
                except Exception:
                    continue
        return ImageFont.load_default()

    def _render_procedural_bg(self, layout: str) -> Image.Image:
        """Generates a refined 1280x720 moody atmospheric fallback canvas."""
        pal = _LAYOUT_PALETTES[layout]
        base = Image.new("RGB", (THUMB_WIDTH, THUMB_HEIGHT), pal["bg"])
        glow = Image.new("RGB", (THUMB_WIDTH, THUMB_HEIGHT), pal["bg"])
        draw = ImageDraw.Draw(glow)

        # Position primary atmospheric light on the focal subject side (right)
        draw.ellipse([600, -140, 1460, 760], fill=pal["glow1"])
        draw.ellipse([780, 90, 1280, 590], fill=pal["glow2"])
        draw.ellipse([-260, 420, 460, 980], fill=pal["glow1"])
        glow = glow.filter(ImageFilter.GaussianBlur(110))
        img = Image.blend(base, glow, alpha=0.88)

        # Crisp geometric focal silhouette motif so even offline fallback feels editorial
        accent_layer = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
        ad = ImageDraw.Draw(accent_layer)
        r, g, b = pal["accent"]
        ad.ellipse([830, 175, 1170, 515], outline=(r, g, b, 150), width=4)
        ad.ellipse([885, 230, 1115, 460], outline=(255, 255, 255, 90), width=2)
        ad.line([(760, 560), (1240, 140)], fill=(r, g, b, 55), width=2)
        return Image.alpha_composite(img.convert("RGBA"), accent_layer)

    def _fit_headline_lines(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        lang: str,
        max_width: int,
        max_height: int,
        start_size: int = 124,
        min_size: int = 44,
        max_lines: int = 3,
    ) -> Tuple[ImageFont.ImageFont, List[str], int, int]:
        """Dynamically selects largest font size that fits cleanly without clipping/truncation."""
        if not text:
            font = self._get_font(min_size, lang=lang)
            return font, [], 0, 4

        line_gap_factor = 1.24 if (lang != "en" or _has_indic_script(text)) else 1.14
        for size in range(start_size, min_size - 1, -4):
            font = self._get_font(size, lang=lang)
            stroke = max(3, size // 18)
            lines = _wrap_text(text, draw, font, max_width, stroke_width=stroke)
            if not lines or len(lines) > max_lines:
                continue

            max_line_w = 0
            total_h = 0
            for ln in lines:
                bbox = draw.textbbox((0, 0), ln, font=font, stroke_width=stroke)
                max_line_w = max(max_line_w, bbox[2] - bbox[0])
                total_h += int((bbox[3] - bbox[1]) * line_gap_factor)

            if max_line_w <= max_width and total_h <= max_height:
                return font, lines, size, stroke

        # Fallback: guaranteed fit at min_size
        font = self._get_font(min_size, lang=lang)
        stroke = max(2, min_size // 18)
        lines = _wrap_text(text, draw, font, max_width, stroke_width=stroke)
        return font, lines, min_size, stroke

    def _draw_stroked_text(
        self,
        draw: ImageDraw.ImageDraw,
        xy: Tuple[int, int],
        text: str,
        font: ImageFont.ImageFont,
        fill: Tuple[int, int, int],
        stroke_width: int,
    ) -> int:
        """Draws crisp dark-stroked text with soft offset shadow; returns advance height."""
        tx, ty = xy
        shadow_off = max(3, stroke_width)
        draw.text(
            (tx + shadow_off, ty + shadow_off),
            text,
            fill=(0, 0, 0, 225),
            font=font,
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 225),
        )
        draw.text(
            (tx, ty),
            text,
            fill=fill,
            font=font,
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 255),
        )
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
        return max(10, bbox[3] - bbox[1])

    def _draw_pill_badge(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        text: str,
        lang: str,
        bg_rgba: Tuple[int, int, int, int],
        fg_rgb: Tuple[int, int, int],
        font_size: int = 28,
        max_width: int = 560,
    ) -> int:
        """Draws a clean rounded kicker pill badge and returns its bottom Y coordinate."""
        label = text.strip()
        if not label:
            return y
        font = self._get_font(font_size, lang=lang)
        while font_size > 18:
            bbox = draw.textbbox((0, 0), label, font=font)
            if (bbox[2] - bbox[0] + 40) <= max_width:
                break
            font_size -= 2
            font = self._get_font(font_size, lang=lang)

        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        pad_x, pad_y = 20, 10
        draw.rounded_rectangle(
            [(x, y), (x + tw + pad_x * 2, y + th + pad_y * 2)],
            radius=12,
            fill=bg_rgba,
            outline=(255, 255, 255, 160),
            width=2,
        )
        draw.text(
            (x + pad_x - bbox[0], y + pad_y - bbox[1]),
            label,
            fill=fg_rgb,
            font=font,
        )
        return y + th + pad_y * 2

    def _apply_layout(
        self,
        bg_image: Image.Image,
        layout: str,
        headline_text: str,
        kicker_text: str,
        category_label: str,
        lang: str,
    ) -> Image.Image:
        """Composites one of the 3 high-CTR 1280x720 thumbnail layouts."""
        pal = _LAYOUT_PALETTES[layout]
        canvas = ImageOps.fit(bg_image.convert("RGBA"), (THUMB_WIDTH, THUMB_HEIGHT), method=Image.Resampling.LANCZOS)
        overlay = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)

        accent_r, accent_g, accent_b = pal["accent"]
        line_gap_factor = 1.24 if (lang != "en" or _has_indic_script(headline_text)) else 1.14

        if layout == "split_contrast":
            # Deep left gradient panel + crisp vertical accent divider
            for x in range(820):
                p = (820 - x) / 820.0
                alpha = int(238 * (p ** 1.05))
                od.line([(x, 0), (x, THUMB_HEIGHT)], fill=(7, 10, 16, alpha))
            od.line([(652, 56), (652, THUMB_HEIGHT - 56)], fill=(accent_r, accent_g, accent_b, 210), width=4)
            composite = Image.alpha_composite(canvas, overlay)
            draw = ImageDraw.Draw(composite)

            tx = 64
            max_w = 556
            badge_text = category_label.strip()
            if lang == "en" and not _has_indic_script(badge_text):
                badge_text = badge_text.upper()
            badge_words = badge_text.split()[:2]
            next_y = self._draw_pill_badge(
                draw, tx, 106, " ".join(badge_words), lang, pal["pill_bg"], pal["pill_fg"], font_size=26, max_width=max_w
            )
            font, lines, fsize, stroke = self._fit_headline_lines(
                draw, headline_text, lang, max_width=max_w, max_height=340, start_size=118, min_size=46
            )
            cy = next_y + 42
            for idx, ln in enumerate(lines):
                color = pal["accent"] if idx == 0 else (255, 255, 255)
                h = self._draw_stroked_text(draw, (tx, cy), ln, font, color, stroke)
                cy += int(h * line_gap_factor)
            # Clean short bottom kicker with subtle underline bar
            if kicker_text:
                ky = min(THUMB_HEIGHT - 104, cy + 28)
                draw.rectangle([(tx, ky), (tx + 56, ky + 5)], fill=pal["accent"])
                kf = self._get_font(28, lang=lang)
                self._draw_stroked_text(draw, (tx, ky + 16), kicker_text, kf, pal["kicker"], stroke_width=2)
            return composite

        if layout == "spotlight_minimal":
            # Radial-style edge darkening framing a high-contrast focal subject
            for x in range(THUMB_WIDTH):
                dist = abs(x - 810) / 810.0
                alpha = int(min(220, 45 + 185 * (dist ** 1.35)))
                od.line([(x, 0), (x, THUMB_HEIGHT)], fill=(8, 9, 12, alpha))
            for y in range(THUMB_HEIGHT - 210, THUMB_HEIGHT):
                p = (y - (THUMB_HEIGHT - 210)) / 210.0
                od.line([(0, y), (THUMB_WIDTH, y)], fill=(6, 7, 10, int(195 * p)))
            composite = Image.alpha_composite(canvas, overlay)
            draw = ImageDraw.Draw(composite)

            tx = 72
            max_w = 640
            # Minimal floating top accent rule + compact kicker
            draw.rectangle([(tx, 144), (tx + 72, 150)], fill=pal["accent"])
            if kicker_text:
                kf = self._get_font(28, lang=lang)
                self._draw_stroked_text(draw, (tx, 166), kicker_text, kf, pal["kicker"], stroke_width=2)
            font, lines, fsize, stroke = self._fit_headline_lines(
                draw, headline_text, lang, max_width=max_w, max_height=340, start_size=128, min_size=48
            )
            cy = 236
            for idx, ln in enumerate(lines):
                color = (255, 255, 255) if idx == 0 else pal["accent"]
                h = self._draw_stroked_text(draw, (tx, cy), ln, font, color, stroke)
                cy += int(h * line_gap_factor)
            # Subtle small category pill tucked cleanly bottom-left
            badge_text = " ".join(category_label.strip().split()[:2])
            if lang == "en" and not _has_indic_script(badge_text):
                badge_text = badge_text.upper()
            self._draw_pill_badge(
                draw, tx, min(THUMB_HEIGHT - 102, cy + 36), badge_text, lang, pal["pill_bg"], pal["pill_fg"], font_size=24, max_width=400
            )
            return composite

        # Default: "editorial_band" — lower-left dark architectural band + crisp hairline border
        band_top = 340
        for y in range(band_top - 120, THUMB_HEIGHT):
            if y < band_top:
                p = (y - (band_top - 120)) / 120.0
                alpha = int(170 * (p ** 1.2))
            else:
                alpha = 215
            od.line([(0, y), (THUMB_WIDTH, y)], fill=(6, 13, 15, alpha))
        od.line([(56, band_top + 12), (760, band_top + 12)], fill=(accent_r, accent_g, accent_b, 215), width=4)
        od.rectangle([(18, 18), (THUMB_WIDTH - 18, THUMB_HEIGHT - 18)], outline=(255, 255, 255, 55), width=2)
        composite = Image.alpha_composite(canvas, overlay)
        draw = ImageDraw.Draw(composite)

        tx = 64
        max_w = 780
        badge_text = " ".join((kicker_text or category_label).strip().split()[:3])
        if lang == "en" and not _has_indic_script(badge_text):
            badge_text = badge_text.upper()
        self._draw_pill_badge(
            draw, tx, 56, badge_text, lang, pal["pill_bg"], pal["pill_fg"], font_size=26, max_width=480
        )
        font, lines, fsize, stroke = self._fit_headline_lines(
            draw, headline_text, lang, max_width=max_w, max_height=280, start_size=118, min_size=44, max_lines=2
        )
        cy = band_top + 42
        for idx, ln in enumerate(lines):
            color = pal["accent"] if idx == len(lines) - 1 else (255, 255, 255)
            h = self._draw_stroked_text(draw, (tx, cy), ln, font, color, stroke)
            cy += int(h * line_gap_factor)
        return composite

    def generate_thumbnail(
        self,
        headline: str,
        visual_prompt: str,
        output_path: Path,
        category_label: str = "HIGH PERFORMANCE",
        category: Optional[str] = None,
        accent_phrase: Optional[str] = None,
        lang: str = "en",
        variant_style: Optional[str] = None,
        title: Optional[str] = None,
        topic: Optional[str] = None,
    ) -> Path:
        """
        Creates a standard 1280x720 (<2 MB JPEG) high-CTR YouTube thumbnail:
        1. Generates clean 16:9 single-focal-subject artwork (no open-mouth speaker phrases).
        2. Selects one of 3 anti-template layouts (`split_contrast`, `spotlight_minimal`, `editorial_band`).
        3. Renders a mobile-first 0-3 word punch headline + clean non-clickbait kicker with stroke & shadow.
        4. Compresses iteratively to stay strictly below YouTube's 2 MB upload limit.
        """
        output_path = Path(output_path)
        if category:
            category_label = category
        output_path.parent.mkdir(parents=True, exist_ok=True)
        raw_bg_path = output_path.parent / f"raw_thumb_{output_path.name}"

        layout = _choose_layout(variant_style, headline=headline, topic=topic)
        compact_hl = _compact_headline(headline, title=title, lang=lang, max_words=3)
        kicker_text = _derive_kicker(accent_phrase, topic=topic, headline=headline, category_label=category_label, lang=lang)
        prompt = _sanitize_visual_prompt(visual_prompt, variant_style=layout)

        bg_image: Optional[Image.Image] = None
        try:
            if self.image_gen is not None:
                logger.info(f"Generating 16:9 thumbnail artwork ({layout}) for '{compact_hl}'...")
                self.image_gen.generate_scene_image(
                    prompt=prompt,
                    output_path=raw_bg_path,
                    aspect_ratio="16:9",
                    width=THUMB_WIDTH,
                    height=THUMB_HEIGHT,
                )
                if raw_bg_path.exists() and raw_bg_path.stat().st_size > 1000:
                    try:
                        with Image.open(raw_bg_path) as loaded:
                            bg_image = loaded.convert("RGBA")
                    except Exception as e:
                        logger.warning(f"Could not load raw thumbnail background ({e}). Using procedural fallback.")

            if bg_image is None:
                bg_image = self._render_procedural_bg(layout)

            final_canvas = self._apply_layout(
                bg_image=bg_image,
                layout=layout,
                headline_text=compact_hl,
                kicker_text=kicker_text,
                category_label=category_label,
                lang=lang,
            )
            size_bytes = _save_jpeg_under_limit(final_canvas, output_path)
            logger.info(
                f"High-CTR 1280x720 thumbnail saved ({layout}, {size_bytes / 1024:.1f} KB): {output_path.name}"
            )
            return output_path
        finally:
            if raw_bg_path.exists():
                try:
                    raw_bg_path.unlink()
                except Exception:
                    pass
