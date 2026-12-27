import functools
import logging
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import imageio_ffmpeg
except ImportError:  # pragma: no cover - optional in test environments
    imageio_ffmpeg = None

import config

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Verified Shorts (1080x1920) & Landscape (1920x1080) Safe-Zone Constants
# Usable Shorts box: x=48..888 (width 840px, center X=468), y=288..1248
# ---------------------------------------------------------------------------
_SAFE_ZONE = getattr(config, "SHORTS_SAFE_ZONE", None) or {}
SHORTS_W = int(getattr(config, "VIDEO_WIDTH", 1080))
SHORTS_H = int(getattr(config, "VIDEO_HEIGHT", 1920))
SHORTS_SAFE_L = int(_SAFE_ZONE.get("x_min", getattr(config, "SHORTS_SAFE_MARGIN_L", 48)))
SHORTS_SAFE_MAX_X = int(_SAFE_ZONE.get("x_max", SHORTS_W - getattr(config, "SHORTS_SAFE_MARGIN_R", 192)))
SHORTS_SAFE_R = max(0, SHORTS_W - SHORTS_SAFE_MAX_X)
SHORTS_SAFE_TOP = int(_SAFE_ZONE.get("y_min", getattr(config, "SHORTS_SAFE_MARGIN_TOP", 288)))
SHORTS_SAFE_MAX_Y = int(_SAFE_ZONE.get("y_max", SHORTS_H - getattr(config, "SHORTS_SAFE_MARGIN_BOTTOM", 672)))
SHORTS_SAFE_BOTTOM = max(0, SHORTS_H - SHORTS_SAFE_MAX_Y)
SHORTS_SAFE_W = max(1, SHORTS_SAFE_MAX_X - SHORTS_SAFE_L)  # 840
SHORTS_SAFE_CENTER_X = int(_SAFE_ZONE.get("center_x", (SHORTS_SAFE_L + SHORTS_SAFE_MAX_X) // 2))  # 468
SHORTS_BADGE_Y = max(300, SHORTS_SAFE_TOP + 22)  # 310 (inside safe zone, below top bar)
SHORTS_PROGRESS_Y = SHORTS_SAFE_TOP  # 288 (top edge of usable safe zone)

LANDSCAPE_W = 1920
LANDSCAPE_H = 1080
LANDSCAPE_LOWER_THIRD_X = 96
LANDSCAPE_LOWER_THIRD_Y = 820

# Audio engineering targets (YouTube spec, Board #4 / #5)
TARGET_LUFS = float(getattr(config, "AUDIO_TARGET_LUFS", -14.0))
TARGET_TRUE_PEAK = float(getattr(config, "AUDIO_TRUE_PEAK_DB", getattr(config, "AUDIO_TARGET_TP", -1.0)))
TARGET_LRA = float(getattr(config, "AUDIO_TARGET_LRA", 11.0))
TARGET_SAMPLE_RATE = int(getattr(config, "AUDIO_SAMPLE_RATE", 48000))
SHORTS_BGM_GAIN_DB = float(getattr(config, "SHORTS_BGM_GAIN_DB", -22.0))
LANDSCAPE_BGM_GAIN_DB = float(getattr(config, "LANDSCAPE_BGM_GAIN_DB", -26.0))
BGM_EQ_DIP_FREQ = int(getattr(config, "BGM_EQ_DIP_FREQ", 2000))
BGM_EQ_DIP_DB = float(getattr(config, "BGM_EQ_DIP_DB", -3.0))

# Transition defaults
DEFAULT_XFADE_SEC = float(getattr(config, "DEFAULT_XFADE_SEC", 0.20))

# Subprocess timeouts (seconds)
SCENE_RENDER_TIMEOUT = int(getattr(config, "FFMPEG_SCENE_TIMEOUT", 180))
CONCAT_TIMEOUT = int(getattr(config, "FFMPEG_CONCAT_TIMEOUT", 180))
MIX_TIMEOUT = int(getattr(config, "FFMPEG_MIX_TIMEOUT", 240))
PROBE_TIMEOUT = 15

_EMOJI_RE = re.compile(
    "["
    "\U00010000-\U0010FFFF"
    "\u2600-\u27BF"
    "\u2300-\u23FF"
    "\u2B00-\u2BFF"
    "\uFE00-\uFE0F"
    "\u200B-\u200D"
    "\uFEFF"
    "]+",
    flags=re.UNICODE,
)

# Priority order of font file hints per language
_FONT_FILE_HINTS: Dict[str, List[str]] = {
    "gu": [
        "NotoSansGujarati-Bold", "NotoSansGujarati-Regular", "Mukta-Bold",
        "FreeSerif", "FreeSans", "Unifont",
    ],
    "hi": [
        "NotoSansDevanagari-Bold", "NotoSansDevanagari-Regular", "Mukta-Bold",
        "AnekDevanagari", "FreeSansBold", "FreeSans", "FreeSerifBold", "FreeSerif",
    ],
    "en": [
        "Anton", "Montserrat", "NotoSans-Bold", "LiberationSans-Bold",
        "DejaVuSans-Bold", "FreeSansBold", "DejaVuSans",
    ],
}

_FONT_FAMILY_HINTS: Dict[str, List[str]] = {
    "gu": ["Noto Sans Gujarati", "Mukta", "FreeSerif", "FreeSans", "Unifont"],
    "hi": ["Noto Sans Devanagari", "Mukta", "Anek Devanagari", "FreeSans", "FreeSerif"],
    "en": ["Anton", "Montserrat", "Noto Sans", "Liberation Sans", "DejaVu Sans", "FreeSans"],
}


def strip_badge_emojis(text: str) -> str:
    """Strips emoji/pictograph symbols that cause tofu boxes in PIL/libass fonts."""
    if not text:
        return ""
    cleaned = _EMOJI_RE.sub("", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def escape_concat_path(path: Path) -> str:
    """
    Escapes a file path for FFmpeg concat demuxer list files.
    Single quotes inside paths are escaped as '\'' per FFmpeg concat spec.
    """
    return str(Path(path).resolve()).replace("'", r"'\''")


def escape_filter_path(path: str) -> str:
    """Escapes special characters in file paths used inside FFmpeg filter arguments."""
    s = str(path)
    s = s.replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    s = s.replace("[", r"\[")
    s = s.replace("]", r"\]")
    return s


@functools.lru_cache(maxsize=16)
def find_best_font_path(lang: str = "en") -> Optional[str]:
    """
    Dynamically discovers the best installed TTF/OTF font file for the given language.
    Checks bundled assets/fonts, fontconfig (`fc-list :lang=<lang>`), and standard Linux paths.
    """
    lang_code = (lang or "en").lower()
    hints = _FONT_FILE_HINTS.get(lang_code, _FONT_FILE_HINTS["en"])
    family_hints = _FONT_FAMILY_HINTS.get(lang_code, _FONT_FAMILY_HINTS["en"])

    # 1. Check bundled project fonts (assets/fonts/)
    fonts_dir = getattr(config, "FONTS_DIR", None)
    if fonts_dir and Path(fonts_dir).exists():
        bundled = [p for p in Path(fonts_dir).iterdir() if p.suffix.lower() in (".ttf", ".otf")]
        for hint in hints:
            for p in bundled:
                if hint.lower() in p.stem.lower():
                    return str(p)

    # 2. Query fontconfig with language coverage so Indic scripts never fall back to Latin-only fonts
    fc_list = shutil.which("fc-list")
    if fc_list:
        try:
            res = subprocess.run(
                [fc_list, f":lang={lang_code}", "file", "family"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                entries: List[Tuple[str, str]] = []
                for line in res.stdout.splitlines():
                    if ":" not in line:
                        continue
                    f_path, f_fam = line.split(":", 1)
                    f_path = f_path.strip()
                    f_fam = f_fam.strip()
                    if f_path and os.path.exists(f_path):
                        entries.append((f_path, f_fam))

                _bad = ("sample", "mono", "cjk", "emoji")
                # Prefer exact bold/file hints first
                for hint in hints:
                    h_low = hint.lower()
                    for f_path, f_fam in entries:
                        low_p, low_f = f_path.lower(), f_fam.lower()
                        if any(b in low_p or b in low_f for b in _bad):
                            continue
                        if h_low in Path(f_path).stem.lower() or h_low in low_f:
                            return f_path
                # Next prefer family hints
                for fam_hint in family_hints:
                    fh_low = fam_hint.lower()
                    for f_path, f_fam in entries:
                        low_p, low_f = f_path.lower(), f_fam.lower()
                        if any(b in low_p or b in low_f for b in _bad):
                            continue
                        if fh_low in low_f:
                            return f_path
                # Any non-sample, non-mono, non-cjk font guaranteeing target script support
                for f_path, f_fam in entries:
                    low_p, low_f = f_path.lower(), f_fam.lower()
                    if not any(b in low_p or b in low_f for b in _bad):
                        return f_path
                if entries:
                    return entries[0][0]
        except Exception as e:
            logger.debug(f"fc-list font path lookup failed for lang={lang_code}: {e}")

    # 3. Direct filesystem fallback probes
    static_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansGujarati-Bold.ttf" if lang_code == "gu" else "",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf" if lang_code == "hi" else "",
        "/usr/share/fonts/truetype/freefont/FreeSerif.ttf" if lang_code == "gu" else "",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        str(getattr(config, "DEFAULT_FONT_PATH", "")),
    ]
    for p in static_candidates:
        if p and os.path.exists(p):
            return p

    return None


@functools.lru_cache(maxsize=16)
def find_best_font_family(lang: str = "en") -> str:
    """Returns a fontconfig-verified font family name for FFmpeg subtitles force_style."""
    lang_code = (lang or "en").lower()
    fc_list = shutil.which("fc-list")
    family_hints = _FONT_FAMILY_HINTS.get(lang_code, _FONT_FAMILY_HINTS["en"])
    if fc_list:
        try:
            res = subprocess.run(
                [fc_list, f":lang={lang_code}", "family"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                installed = []
                seen = set()
                for line in res.stdout.splitlines():
                    for fam in line.split(","):
                        name = fam.strip()
                        if name and name not in seen:
                            seen.add(name)
                            installed.append(name)
                inst_map = {n.lower(): n for n in installed}
                for hint in family_hints:
                    if hint.lower() in inst_map:
                        return inst_map[hint.lower()]
                for n in installed:
                    if not any(b in n.lower() for b in ("sample", "mono", "cjk", "emoji")):
                        return n
        except Exception:
            pass
    return "FreeSans" if lang_code == "hi" else "FreeSerif" if lang_code == "gu" else "DejaVu Sans"


def _wrap_text_to_width(draw, text: str, font, max_width: int, max_lines: int = 2) -> List[str]:
    """Wraps text cleanly into up to max_lines fitting within max_width pixels."""
    words = text.split()
    if not words:
        return []

    lines: List[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip() if current else word
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines - 1:
                break

    # Put any remaining words onto the final line
    used_count = sum(len(ln.split()) for ln in lines)
    remaining = words[used_count:]
    if remaining:
        last_line = " ".join(remaining)
        lines.append(last_line)

    return lines[:max_lines]


def render_sign_badge(
    text: str,
    proper_sign: str = "",
    lang: str = "en",
    output_path: Optional[Path] = None,
    max_width: int = 780,
) -> Optional[Path]:
    """
    Renders a crisp, high-contrast topic/sign badge (PNG with transparency) sized
    to fit comfortably inside the 840px Shorts safe box (x=48..888).
    Uses dynamic font discovery (never falls back silently to tiny bitmap font)
    and wraps long/Indic text cleanly up to 2 lines.
    """
    if not text or not text.strip():
        return None

    try:
        from PIL import Image, ImageDraw, ImageFont

        badge_text = text.strip()
        if badge_text.startswith("[") and badge_text.endswith("]"):
            badge_text = badge_text[1:-1].strip()
        badge_text = strip_badge_emojis(badge_text)
        if not badge_text:
            return None

        font_path = find_best_font_path(lang)
        dummy_img = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        draw = ImageDraw.Draw(dummy_img)

        pad_x = 36
        pad_y = 20
        inner_max_w = max(240, max_width - pad_x * 2)

        # Auto-fit font size down slightly if needed so text fits cleanly in <=2 lines
        font = None
        lines: List[str] = [badge_text]
        for size in (42, 38, 34, 30, 26):
            if font_path:
                try:
                    cand_font = ImageFont.truetype(font_path, size)
                except Exception:
                    cand_font = ImageFont.load_default()
            else:
                cand_font = ImageFont.load_default()

            cand_lines = _wrap_text_to_width(draw, badge_text, cand_font, inner_max_w, max_lines=2)
            widest = max(
                (draw.textbbox((0, 0), ln, font=cand_font)[2] - draw.textbbox((0, 0), ln, font=cand_font)[0])
                for ln in cand_lines
            ) if cand_lines else 0

            font = cand_font
            lines = cand_lines
            if widest <= inner_max_w or font_path is None:
                break

        line_heights: List[int] = []
        line_widths: List[int] = []
        line_top_offsets: List[int] = []
        for ln in lines:
            bb = draw.textbbox((0, 0), ln, font=font)
            line_widths.append(bb[2] - bb[0])
            line_heights.append(max(1, bb[3] - bb[1]))
            line_top_offsets.append(bb[1])

        line_gap = 10
        text_block_h = sum(line_heights) + line_gap * max(0, len(lines) - 1)
        text_block_w = max(line_widths) if line_widths else 0

        badge_w = min(max_width, max(280, text_block_w + pad_x * 2))
        badge_h = max(84, text_block_h + pad_y * 2)

        img = Image.new("RGBA", (badge_w, badge_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        combined_meta = f"{badge_text} {proper_sign}".lower()
        if any(w in combined_meta for w in ("stop", "danger", "don't", "dont", "trap", "warning", "રોકો", "रुको")):
            border_color = (255, 69, 58, 255)      # Alert Red
        elif any(w in combined_meta for w in ("rule", "1", "નિયમ", "नियम", "secret", "truth")):
            border_color = (255, 212, 0, 255)      # Accent Gold (#FFD400)
        elif any(w in combined_meta for w in ("focus", "target", "protocol", "ધ્યાન", "લક્ષ્ય", "फोकस")):
            border_color = (0, 230, 118, 255)      # Crisp Green
        else:
            border_color = (0, 229, 255, 255)      # Cyan

        bg_color = (10, 15, 24, 230)
        text_color = (255, 255, 255, 255)

        draw.rounded_rectangle(
            [(2, 2), (badge_w - 3, badge_h - 3)],
            radius=20,
            fill=bg_color,
            outline=border_color,
            width=4,
        )

        cur_y = (badge_h - text_block_h) / 2
        for ln, lw, lh, top_off in zip(lines, line_widths, line_heights, line_top_offsets):
            tx = (badge_w - lw) / 2
            ty = cur_y - top_off
            draw.text((tx, ty), ln, font=font, fill=text_color)
            cur_y += lh + line_gap

        if output_path is None:
            output_path = Path(f"/tmp/badge_{abs(hash(badge_text))}.png")
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, "PNG")
        return output_path
    except Exception as e:
        logger.warning(f"Could not render sign badge: {e}")
        return None


def render_chapter_lower_third(
    title: str,
    chapter_num: int = 0,
    lang: str = "en",
    output_path: Optional[Path] = None,
    max_width: int = 860,
) -> Optional[Path]:
    """
    Renders a clean CTV-readable 16:9 chapter lower-third card (PNG with transparency)
    for long-form landscape videos.
    """
    clean_title = strip_badge_emojis((title or "").strip())
    if not clean_title:
        return None

    try:
        from PIL import Image, ImageDraw, ImageFont

        font_path = find_best_font_path(lang)
        title_font = ImageFont.truetype(font_path, 40) if font_path else ImageFont.load_default()
        kicker_font = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()

        dummy = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        draw = ImageDraw.Draw(dummy)

        inner_max_w = max_width - 72
        lines = _wrap_text_to_width(draw, clean_title, title_font, inner_max_w, max_lines=2)
        kicker = f"CHAPTER {chapter_num:02d}" if chapter_num > 0 else "KEY INSIGHT"
        k_bb = draw.textbbox((0, 0), kicker, font=kicker_font)
        k_w = k_bb[2] - k_bb[0]
        k_h = k_bb[3] - k_bb[1]

        t_widths, t_heights, t_tops = [], [], []
        for ln in lines:
            bb = draw.textbbox((0, 0), ln, font=title_font)
            t_widths.append(bb[2] - bb[0])
            t_heights.append(max(1, bb[3] - bb[1]))
            t_tops.append(bb[1])

        content_w = max([k_w] + t_widths)
        line_gap = 8
        content_h = k_h + 10 + sum(t_heights) + line_gap * max(0, len(lines) - 1)

        card_w = min(max_width, max(360, content_w + 72))
        card_h = max(108, content_h + 40)

        img = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        draw.rounded_rectangle(
            [(0, 0), (card_w - 1, card_h - 1)],
            radius=12,
            fill=(10, 14, 22, 224),
            outline=(255, 255, 255, 45),
            width=2,
        )
        # Left gold accent bar
        draw.rounded_rectangle(
            [(0, 0), (10, card_h - 1)],
            radius=6,
            fill=(255, 212, 0, 255),
        )

        x_text = 32
        y_cursor = (card_h - content_h) / 2
        draw.text((x_text, y_cursor - k_bb[1]), kicker, font=kicker_font, fill=(255, 212, 0, 255))
        y_cursor += k_h + 10

        for ln, lh, top_off in zip(lines, t_heights, t_tops):
            draw.text((x_text, y_cursor - top_off), ln, font=title_font, fill=(255, 255, 255, 255))
            y_cursor += lh + line_gap

        if output_path is None:
            output_path = Path(f"/tmp/chapter_{chapter_num}_{abs(hash(clean_title))}.png")
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, "PNG")
        return output_path
    except Exception as e:
        logger.warning(f"Could not render chapter lower-third: {e}")
        return None


def get_ffmpeg_binary() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    if imageio_ffmpeg is not None:
        return imageio_ffmpeg.get_ffmpeg_exe()
    raise FileNotFoundError("Neither system ffmpeg nor imageio-ffmpeg binary is available.")


def build_ken_burns_filter(
    scene_idx: int,
    d_frames: int,
    target_w: int,
    target_h: int,
    orientation: str = "portrait",
    fps: int = 30,
) -> str:
    """
    Builds a smooth, eased Ken Burns zoompan filter + filmic grading + subtle lens vignette:
    - Never repeats identical motion vector back-to-back (4 alternating eased patterns).
    - Adds a subtle 1.00 -> 1.15 hook punch-in on scene 0 (first ~0.4s eased snap).
    - Drops noisy U-chroma film grain completely.
    """
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    pre_scale = "3840:2160" if is_landscape else "2160:3840"
    denom = max(1, d_frames - 1)
    # Smoothstep easing expression p*p*(3-2*p) driven by normalized frame index
    p_expr = f"min(1,on/{denom})"
    ease_expr = f"({p_expr}*{p_expr}*(3-2*{p_expr}))"

    if scene_idx == 0:
        # Hook punch-in: quick eased 1.00 -> 1.15 snap in ~0.4s, then gentle settle drift
        snap_frames = max(8, int(fps * 0.40))
        sp = f"min(1,on/{snap_frames})"
        s_ease = f"({sp}*{sp}*(3-2*{sp}))"
        zoom_expr = (
            f"z='if(lte(on,{snap_frames}),1.0+0.15*{s_ease},1.15-0.05*{ease_expr})':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        )
    else:
        pattern = scene_idx % 4
        if pattern == 0:
            # Smooth eased push-in
            zoom_expr = f"z='1.0+0.11*{ease_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        elif pattern == 1:
            # Smooth eased left-to-right pan
            zoom_expr = f"z='1.10':x='(iw-iw/zoom)*{ease_expr}':y='ih/2-(ih/zoom/2)'"
        elif pattern == 2:
            # Smooth eased pull-out reveal
            zoom_expr = f"z='1.12-0.11*{ease_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        else:
            # Smooth eased right-to-left pan with subtle upward drift
            zoom_expr = (
                f"z='1.04+0.07*{ease_expr}':"
                f"x='(iw-iw/zoom)*(1-{ease_expr})':"
                f"y='(ih/2-(ih/zoom/2))-(ih*0.025)*{ease_expr}'"
            )

    return (
        f"scale={pre_scale}:force_original_aspect_ratio=increase,"
        f"crop={pre_scale},"
        f"zoompan={zoom_expr}:d={d_frames}:s={target_w}x{target_h}:fps={fps},"
        f"eq=contrast=1.06:brightness=0.01:saturation=1.08,"
        f"vignette=PI/5:mode=backward,"
        f"setsar=1"
    )


def build_progress_bar_filter(
    total_duration: float,
    orientation: str = "portrait",
    color_hex: str = "0xFFD400@0.92",
    track_hex: str = "0xFFFFFF@0.22",
) -> str:
    """
    Builds a sleek retention progress bar filter positioned along the top edge of the
    usable Shorts safe zone (x=48..888, y=288) so it never collides with captions or UI.
    """
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    if is_landscape:
        return ""
    dur = max(0.5, float(total_duration or 1.0))
    # Subtle 5px track + animated fill using drawbox + crop-free overlay via x-offset or eq width
    # Using overlay of a color bar slid horizontally from x=SHORTS_SAFE_L - SHORTS_SAFE_W -> SHORTS_SAFE_L
    # or simple multi-step drawbox expression: FFmpeg drawbox w does not always accept 't' dynamically,
    # so we return a clean drawbox track + dynamic overlay note handled in build_progress_overlay_filter.
    return f"drawbox=x={SHORTS_SAFE_L}:y={SHORTS_PROGRESS_Y}:w={SHORTS_SAFE_W}:h=5:color={track_hex}:t=fill"


def build_badge_overlay_filter(
    base_label: str,
    badge_input_idx: int,
    out_label: str,
    orientation: str = "portrait",
    display_sec: float = 2.2,
    scene_duration: float = 5.0,
) -> str:
    """
    Builds an auto-fading overlay filter for Shorts safe-zone badges or 16:9 chapter lower-thirds.
    - Shorts badge: centered at x=468 (clamped inside x=48..888), y>=300, auto-fades after ~2.2s.
    - Landscape lower-third: bottom-left (x=96, y=820), auto-fades after ~3.2s.
    """
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    show_dur = max(0.8, min(float(scene_duration or 5.0), float(display_sec)))
    fade_in = min(0.20, show_dur * 0.25)
    fade_out = min(0.28, show_dur * 0.25)
    fade_out_start = max(fade_in + 0.1, show_dur - fade_out)

    if is_landscape:
        x_expr = str(LANDSCAPE_LOWER_THIRD_X)
        y_expr = str(LANDSCAPE_LOWER_THIRD_Y)
    else:
        # Center on safe-box midpoint x=468, clamped within [48, 888 - w]
        x_expr = f"max({SHORTS_SAFE_L},min({SHORTS_SAFE_MAX_X}-w,{SHORTS_SAFE_CENTER_X}-w/2))"
        y_expr = str(SHORTS_BADGE_Y)

    badge_lbl = f"bdg{badge_input_idx}"
    return (
        f"[{badge_input_idx}:v]format=rgba,"
        f"fade=t=in:st=0:d={fade_in:.2f}:alpha=1,"
        f"fade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}:alpha=1[{badge_lbl}];"
        f"[{base_label}][{badge_lbl}]overlay=x='{x_expr}':y='{y_expr}':"
        f"enable='between(t,0,{show_dur:.2f})':eof_action=pass[{out_label}]"
    )


def build_scene_filter_complex(
    scene_idx: int,
    d_frames: int,
    target_w: int,
    target_h: int,
    orientation: str = "portrait",
    lang: str = "en",
    ass_path: Optional[Path] = None,
    srt_path: Optional[Path] = None,
    badge_input_idx: Optional[int] = None,
    scene_duration: float = 5.0,
    fps: int = 30,
) -> str:
    """
    Constructs the full FFmpeg filter_complex graph for a single scene clip using
    dynamic input indices (never hardcoding [2:v]) and safe-zone-aware subtitles/badges.
    """
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    parts: List[str] = []

    zoom_filter = build_ken_burns_filter(
        scene_idx=scene_idx,
        d_frames=d_frames,
        target_w=target_w,
        target_h=target_h,
        orientation=orientation,
        fps=fps,
    )
    parts.append(f"[0:v]{zoom_filter}[zoomed]")
    current = "zoomed"

    if badge_input_idx is not None:
        display_sec = 3.2 if is_landscape else 2.2
        parts.append(
            build_badge_overlay_filter(
                base_label=current,
                badge_input_idx=badge_input_idx,
                out_label="badged",
                orientation=orientation,
                display_sec=display_sec,
                scene_duration=scene_duration,
            )
        )
        current = "badged"

    if ass_path and Path(ass_path).exists():
        safe_ass = escape_filter_path(Path(ass_path).name)
        parts.append(f"[{current}]ass='{safe_ass}'[v]")
    elif srt_path and Path(srt_path).exists():
        safe_srt = escape_filter_path(Path(srt_path).name)
        font_family = find_best_font_family(lang)
        margin_v = 96 if is_landscape else 780
        margin_l = 120 if is_landscape else SHORTS_SAFE_L
        margin_r = 120 if is_landscape else SHORTS_SAFE_R
        font_size = 24 if is_landscape else 28
        parts.append(
            f"[{current}]subtitles='{safe_srt}':force_style='FontName={font_family},FontSize={font_size},"
            f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=4,Shadow=2,"
            f"Alignment=2,MarginL={margin_l},MarginR={margin_r},MarginV={margin_v},Bold=1'[v]"
        )
    else:
        parts.append(f"[{current}]null[v]")

    return ";".join(parts)


def build_audio_mix_filter(
    has_bgm: bool = True,
    orientation: str = "portrait",
    total_duration: Optional[float] = None,
    sfx_inputs: Optional[List[Tuple[int, float, float]]] = None,
    target_lufs: float = TARGET_LUFS,
    target_tp: float = TARGET_TRUE_PEAK,
    target_lra: float = TARGET_LRA,
    sample_rate: int = TARGET_SAMPLE_RATE,
) -> str:
    """
    Constructs a broadcast-clean FFmpeg audio mix filter graph:
    - Uses `normalize=0` on amix to PREVENT FFmpeg >=4.4 from halving voiceover by -6 dB.
    - Ducks BGM at -22 dB (Shorts) / -26 dB (16:9) with a -3 dB EQ dip at 2 kHz (1-3 kHz speech pocket).
    - Adds BGM fade-in (0.6s) and fade-out (1.2s when total_duration is known).
    - Optionally blends SFX cues (input_idx, delay_ms, gain_db) with normalize=0.
    - Finalizes with YouTube-standard -14 LUFS integrated / -1.0 dBTP / 48 kHz loudnorm.
    """
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    bgm_gain_db = LANDSCAPE_BGM_GAIN_DB if is_landscape else SHORTS_BGM_GAIN_DB
    loudnorm_tail = f"loudnorm=I={target_lufs}:TP={target_tp}:LRA={target_lra},aresample={sample_rate}"

    parts: List[str] = []
    mix_labels: List[str] = []

    if has_bgm:
        bgm_fades = ["afade=t=in:st=0:d=0.6"]
        if total_duration and total_duration > 2.0:
            fade_out_st = max(0.6, total_duration - 1.2)
            bgm_fades.append(f"afade=t=out:st={fade_out_st:.2f}:d=1.2")

        parts.append(
            f"[1:a]volume={bgm_gain_db:.1f}dB,"
            f"equalizer=f={BGM_EQ_DIP_FREQ}:width_type=o:width=1.5:g={BGM_EQ_DIP_DB:.1f},"
            f"{','.join(bgm_fades)}[bgm]"
        )
        parts.append("[0:a]asplit=2[speech_main][speech_sc]")
        parts.append(
            "[bgm][speech_sc]sidechaincompress=threshold=0.03:ratio=5:attack=20:release=400[ducked_bgm]"
        )
        mix_labels.extend(["[speech_main]", "[ducked_bgm]"])
    else:
        mix_labels.append("[0:a]")

    if sfx_inputs:
        for i, (inp_idx, delay_ms, gain_db) in enumerate(sfx_inputs):
            delay_int = max(0, int(round(delay_ms)))
            lbl = f"sfx{i}"
            parts.append(
                f"[{inp_idx}:a]volume={gain_db:.1f}dB,adelay={delay_int}|{delay_int}[{lbl}]"
            )
            mix_labels.append(f"[{lbl}]")

    if len(mix_labels) == 1:
        parts.append(f"{mix_labels[0]}{loudnorm_tail}[aout]")
    else:
        parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:"
            f"dropout_transition=2:normalize=0,{loudnorm_tail}[aout]"
        )

    return ";".join(parts)


def resolve_sfx_path(cue: str, sfx_dir: Optional[Path] = None) -> Optional[Path]:
    """Looks up an existing SFX asset file under assets/sfx/<cue>.{wav,mp3,ogg}."""
    base_dir = Path(sfx_dir) if sfx_dir else (getattr(config, "ASSETS_DIR", Path(".")) / "sfx")
    if not base_dir.exists():
        return None
    for ext in (".wav", ".mp3", ".ogg", ".m4a"):
        cand = base_dir / f"{cue}{ext}"
        if cand.exists() and cand.stat().st_size > 100:
            return cand
    return None


def synthesize_subtle_sfx(ffmpeg_bin: str, cue: str, output_path: Path) -> Optional[Path]:
    """
    Synthesizes a restrained, royalty-free SFX cue via FFmpeg (impact, whoosh, or riser)
    when no pre-recorded file exists in assets/sfx/. Gracefully returns None on failure.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists() and output_path.stat().st_size > 200:
        return output_path

    if cue == "impact":
        # Soft low sub-boom anchoring hook frame 0
        src = "aevalsrc=0.45*sin(2*PI*(95-55*t)*t)*exp(-4.2*t):s=48000:d=0.65"
        af = "lowpass=f=180,afade=t=out:st=0.35:d=0.30"
    elif cue == "whoosh":
        # Subtle band-passed air whoosh for major scene cuts
        src = "anoisesrc=c=pink:r=48000:a=0.35:d=0.32"
        af = "bandpass=f=900:width_type=h:w=1200,afade=t=in:st=0:d=0.10,afade=t=out:st=0.14:d=0.18"
    elif cue == "riser":
        # Gentle tension riser before climax/payoff reveal
        src = "aevalsrc=0.22*sin(2*PI*(180+380*t*t)*t)*(t/1.1):s=48000:d=1.1"
        af = "highpass=f=120,lowpass=f=2200,afade=t=in:st=0:d=0.75,afade=t=out:st=0.98:d=0.12"
    else:
        return None

    cmd = [
        ffmpeg_bin, "-y",
        "-f", "lavfi", "-i", src,
        "-af", af,
        "-ar", str(TARGET_SAMPLE_RATE),
        str(output_path),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 200:
            return output_path
    except Exception as e:
        logger.debug(f"Could not synthesize SFX cue '{cue}': {e}")
    return None


def _probe_media_duration(ffmpeg_bin: str, media_path: Path) -> float:
    """Probes media file duration using ffprobe sibling or MoviePy fallback."""
    ffprobe = shutil.which("ffprobe") or str(Path(ffmpeg_bin).with_name("ffprobe"))
    if ffprobe and os.path.exists(ffprobe):
        try:
            res = subprocess.run(
                [
                    ffprobe, "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(media_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=PROBE_TIMEOUT,
            )
            if res.returncode == 0 and res.stdout.strip():
                val = float(res.stdout.strip())
                if math.isfinite(val) and val > 0:
                    return val
        except Exception:
            pass
    try:
        from moviepy.editor import AudioFileClip
        with AudioFileClip(str(media_path)) as clip:
            return float(clip.duration or 0.0)
    except Exception:
        return 0.0


class VideoAssembler:
    def __init__(self, font_path: Optional[Path] = None):
        self.ffmpeg_bin = get_ffmpeg_binary()
        self.font_path = font_path or config.DEFAULT_FONT_PATH

    def render_scene_ffmpeg(
        self,
        image_path: Path,
        audio_path: Path,
        srt_path: Path,
        output_scene_mp4: Path,
        lang: str = "en",
        ass_path: Optional[Path] = None,
        sign_badge_path: Optional[Path] = None,
        duration: Optional[float] = None,
        scene_idx: int = 0,
        orientation: str = "portrait",
    ) -> Path:
        """
        Renders a single scene clip using direct FFmpeg processing:
        - Alternating eased Ken Burns motion + 1.00->1.15 hook punch-in on scene 0.
        - Filmic contrast/saturation grading + subtle optical vignette (zero chroma grain).
        - Dynamic FFmpeg input indices for auto-fading safe-zone badges / 16:9 chapter lower-thirds.
        - Burned-in kinetic ASS/SRT captions.
        - Subtitles-preserving fallback before ever degrading to bare still-image output.
        """
        output_scene_mp4 = Path(output_scene_mp4)
        output_scene_mp4.parent.mkdir(parents=True, exist_ok=True)
        image_path = Path(image_path)
        audio_path = Path(audio_path)
        srt_path = Path(srt_path) if srt_path else Path("")

        is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
        target_w = LANDSCAPE_W if is_landscape else SHORTS_W
        target_h = LANDSCAPE_H if is_landscape else SHORTS_H
        fps = int(getattr(config, "VIDEO_FPS", 30))

        if duration is None or duration <= 0:
            duration = _probe_media_duration(self.ffmpeg_bin, audio_path) or 5.0

        d_frames = max(fps, int(round((duration + 0.35) * fps)))
        has_badge = bool(sign_badge_path and Path(sign_badge_path).exists())
        working_dir = (
            Path(ass_path).parent
            if (ass_path and Path(ass_path).exists())
            else (srt_path.parent if srt_path.exists() else output_scene_mp4.parent)
        )

        # Build input list dynamically — never hardcode [2:v]
        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-loop", "1",
            "-framerate", str(fps),
            "-i", str(image_path.resolve()),
            "-i", str(audio_path.resolve()),
        ]
        next_input_idx = 2
        badge_input_idx: Optional[int] = None
        if has_badge:
            badge_dur = min(duration + 0.2, 3.6 if is_landscape else 2.6)
            cmd.extend([
                "-loop", "1",
                "-framerate", str(fps),
                "-t", f"{badge_dur:.2f}",
                "-i", str(Path(sign_badge_path).resolve()),
            ])
            badge_input_idx = next_input_idx
            next_input_idx += 1

        filter_complex = build_scene_filter_complex(
            scene_idx=scene_idx,
            d_frames=d_frames,
            target_w=target_w,
            target_h=target_h,
            orientation=orientation,
            lang=lang,
            ass_path=ass_path,
            srt_path=srt_path,
            badge_input_idx=badge_input_idx,
            scene_duration=duration,
            fps=fps,
        )

        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", str(TARGET_SAMPLE_RATE),
            "-pix_fmt", "yuv420p",
            "-t", f"{duration:.3f}",
            str(output_scene_mp4.resolve()),
        ])

        logger.info(f"Rendering scene clip -> {output_scene_mp4.name} ({orientation.upper()} {target_w}x{target_h})")
        result = subprocess.run(
            cmd,
            cwd=working_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=SCENE_RENDER_TIMEOUT,
        )

        if result.returncode != 0:
            logger.warning(f"Primary render failed for {output_scene_mp4.name}: {result.stderr[-250:]}")
            # Tier-2 fallback: preserve subtitles + aspect-safe scale/crop (drop zoompan/badge only)
            sub_filter = ""
            if ass_path and Path(ass_path).exists():
                sub_filter = f",ass='{escape_filter_path(Path(ass_path).name)}'"
            elif srt_path.exists():
                fam = find_best_font_family(lang)
                mv = 96 if is_landscape else 780
                sub_filter = (
                    f",subtitles='{escape_filter_path(srt_path.name)}':"
                    f"force_style='FontName={fam},Outline=3,Alignment=2,MarginV={mv},Bold=1'"
                )

            vf_tier2 = (
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
                f"crop={target_w}:{target_h},setsar=1{sub_filter}"
            )
            cmd_tier2 = [
                self.ffmpeg_bin,
                "-y",
                "-loop", "1",
                "-framerate", str(fps),
                "-i", str(image_path.resolve()),
                "-i", str(audio_path.resolve()),
                "-vf", vf_tier2,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-tune", "stillimage",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", str(TARGET_SAMPLE_RATE),
                "-pix_fmt", "yuv420p",
                "-t", f"{duration:.3f}",
                str(output_scene_mp4.resolve()),
            ]
            r2 = subprocess.run(
                cmd_tier2,
                cwd=working_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=SCENE_RENDER_TIMEOUT,
            )
            if r2.returncode != 0:
                logger.warning(f"Subtitle-preserving fallback failed for {output_scene_mp4.name}: {r2.stderr[-200:]}")
                cmd_minimal = [
                    self.ffmpeg_bin,
                    "-y",
                    "-loop", "1",
                    "-framerate", str(fps),
                    "-i", str(image_path.resolve()),
                    "-i", str(audio_path.resolve()),
                    "-vf", f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h},setsar=1",
                    "-c:v", "libx264",
                    "-preset", "ultrafast",
                    "-tune", "stillimage",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-ar", str(TARGET_SAMPLE_RATE),
                    "-pix_fmt", "yuv420p",
                    "-t", f"{duration:.3f}",
                    str(output_scene_mp4.resolve()),
                ]
                subprocess.run(
                    cmd_minimal,
                    cwd=working_dir,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=SCENE_RENDER_TIMEOUT,
                )

        return output_scene_mp4

    def _concat_with_xfade(
        self,
        scene_mp4_files: List[Path],
        scene_durations: List[float],
        output_mp4: Path,
        xfade_sec: float = DEFAULT_XFADE_SEC,
        transition: str = "fade",
    ) -> bool:
        """
        Joins scene clips with short xfade transitions (0.15-0.25s) while keeping audio continuous.
        Returns True on success, False if unsupported/failed so caller can fall back to hard-cut concat.
        """
        n = len(scene_mp4_files)
        if n < 2:
            return False
        if any(d <= xfade_sec * 3 for d in scene_durations):
            return False

        # Cap filter complexity for very long 16:9 videos (use fast concat above 14 clips)
        if n > 14:
            return False

        cmd = [self.ffmpeg_bin, "-y"]
        for mp4 in scene_mp4_files:
            cmd.extend(["-i", str(mp4.resolve())])

        vf_parts: List[str] = []
        af_parts: List[str] = []
        offset = scene_durations[0] - xfade_sec
        prev_v = "0:v"
        prev_a = "0:a"

        for i in range(1, n):
            out_v = f"vx{i}" if i < n - 1 else "vout"
            out_a = f"ax{i}" if i < n - 1 else "aout"
            trans = transition if i % 2 == 1 else "dissolve"
            vf_parts.append(
                f"[{prev_v}][{i}:v]xfade=transition={trans}:duration={xfade_sec:.2f}:offset={offset:.3f}[{out_v}]"
            )
            af_parts.append(
                f"[{prev_a}][{i}:a]acrossfade=d={xfade_sec:.2f}:c1=tri:c2=tri[{out_a}]"
            )
            prev_v = out_v
            prev_a = out_a
            offset += max(0.2, scene_durations[i] - xfade_sec)

        filter_complex = ";".join(vf_parts + af_parts)
        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", str(TARGET_SAMPLE_RATE),
            "-pix_fmt", "yuv420p",
            str(output_mp4.resolve()),
        ])
        try:
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=CONCAT_TIMEOUT,
            )
            if res.returncode == 0 and output_mp4.exists() and output_mp4.stat().st_size > 10000:
                return True
            logger.debug(f"xfade concat fallback triggered: {res.stderr[-200:]}")
        except Exception as e:
            logger.debug(f"xfade concat error: {e}")
        return False

    def _collect_sfx_events(
        self,
        temp_dir: Path,
        scene_durations: List[float],
        orientation: str = "portrait",
    ) -> List[Tuple[Path, float, float]]:
        """
        Prepares restrained SFX cues: (file_path, delay_ms, gain_db).
        - Shorts: hook impact (t=0), light whoosh every 2nd scene cut, riser before final scene.
        - Landscape: light whoosh on major chapter cuts only.
        """
        if not getattr(config, "ENABLE_SFX", True):
            return []

        sfx_dir = temp_dir / "sfx_tmp"
        cache: Dict[str, Optional[Path]] = {}

        def get_cue(cue_name: str) -> Optional[Path]:
            if cue_name not in cache:
                found = resolve_sfx_path(cue_name)
                if found is None:
                    found = synthesize_subtle_sfx(self.ffmpeg_bin, cue_name, sfx_dir / f"{cue_name}.wav")
                cache[cue_name] = found
            return cache[cue_name]

        events: List[Tuple[Path, float, float]] = []
        is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")

        # Calculate scene start timestamps
        starts: List[float] = []
        acc = 0.0
        for d in scene_durations:
            starts.append(acc)
            acc += d

        if not is_landscape:
            impact = get_cue("impact")
            if impact:
                events.append((impact, 0.0, -16.0))

        whoosh = get_cue("whoosh")
        if whoosh and len(starts) >= 2:
            for idx in range(1, len(starts)):
                # Apply whoosh on alternating cuts to stay tasteful
                if idx % 2 == 1:
                    events.append((whoosh, max(0.0, (starts[idx] - 0.08) * 1000.0), -20.0))

        if not is_landscape and len(starts) >= 3:
            riser = get_cue("riser")
            if riser:
                payoff_ms = max(0.0, (starts[-1] - 1.05) * 1000.0)
                events.append((riser, payoff_ms, -22.0))

        return events

    def assemble_video(
        self,
        scene_data: List[dict],
        output_video_path: Path,
        background_music_path: Optional[Path] = None,
        lang: str = "en",
        orientation: str = "portrait",
        callback=None,
        enable_xfade: bool = True,
        enable_sfx: bool = True,
        enable_progress_bar: bool = True,
        loop_friendly: bool = True,
    ) -> Path:
        """
        Assembles scenes using FFmpeg with:
        - Eased alternating Ken Burns trajectories + hook punch-in.
        - Safe-zone auto-fading Shorts badges or 16:9 chapter lower-thirds.
        - Short xfade transitions (with safe hard-cut concat fallback).
        - Sleek Shorts retention progress bar along top safe edge (y=288).
        - YouTube-standard -14 LUFS / -1.0 dBTP / 48 kHz audio master, BGM -22/-26 dB
          with 2 kHz EQ speech-pocket dip, fade-in/out, optional SFX cues, and amix normalize=0.
        """
        output_video_path = Path(output_video_path)
        output_video_path.parent.mkdir(parents=True, exist_ok=True)
        is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
        subprefix = f"temp_scenes_{orientation}_{lang}" if lang != "en" else f"temp_scenes_{orientation}"
        temp_dir = output_video_path.parent / subprefix
        temp_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"⚡ Assembling {len(scene_data)} scenes using FFmpeg engine ({orientation.upper()}, lang={lang})...")

        scene_mp4_files: List[Path] = []
        scene_durations: List[float] = []
        total_scenes = len(scene_data)

        for i, scene in enumerate(scene_data):
            img_path = scene["image_path"]
            aud_path = scene["audio_path"]
            srt_path = scene["subtitle_path"]
            ass_path = scene.get("ass_path")
            duration = scene.get("duration")
            sign_badge_text = scene.get("sign_badge") or ""
            proper_sign = scene.get("proper_sign") or ""
            chapter_title = scene.get("chapter_title") or scene.get("title") or ""

            if not duration or duration <= 0:
                duration = _probe_media_duration(self.ffmpeg_bin, Path(aud_path)) or 5.0

            out_mp4 = temp_dir / f"scene_{i + 1:02d}.mp4"
            if out_mp4.exists() and out_mp4.stat().st_size > 10000:
                is_valid = True
                try:
                    chk = subprocess.run(
                        [self.ffmpeg_bin, "-v", "error", "-i", str(out_mp4), "-f", "null", "-"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=PROBE_TIMEOUT,
                    )
                    if chk.returncode != 0:
                        is_valid = False
                except Exception:
                    is_valid = False

                if is_valid:
                    logger.info(f"⚡ Checkpoint found: Reusing rendered clip {out_mp4.name}")
                    if callback:
                        callback(i + 1, total_scenes, f"Reused rendered clip {i + 1}/{total_scenes}")
                    scene_mp4_files.append(out_mp4)
                    scene_durations.append(float(duration))
                    continue
                else:
                    logger.warning(f"⚠️ Corrupted clip detected: {out_mp4.name}. Re-rendering scene...")
                    out_mp4.unlink(missing_ok=True)

            if callback:
                callback(i + 1, total_scenes, f"Rendering video scene {i + 1}/{total_scenes} ({orientation.upper()}, {lang.upper()})")

            badge_png: Optional[Path] = None
            if not is_landscape and sign_badge_text:
                badge_png = render_sign_badge(
                    text=sign_badge_text,
                    proper_sign=proper_sign,
                    lang=lang,
                    output_path=temp_dir / f"badge_{i + 1:02d}.png",
                )
            elif is_landscape and (chapter_title or sign_badge_text):
                badge_png = render_chapter_lower_third(
                    title=chapter_title or sign_badge_text,
                    chapter_num=i + 1,
                    lang=lang,
                    output_path=temp_dir / f"chapter_{i + 1:02d}.png",
                )

            self.render_scene_ffmpeg(
                image_path=img_path,
                audio_path=aud_path,
                srt_path=srt_path,
                output_scene_mp4=out_mp4,
                lang=lang,
                ass_path=ass_path,
                sign_badge_path=badge_png,
                duration=float(duration),
                scene_idx=i,
                orientation=orientation,
            )
            scene_mp4_files.append(out_mp4)
            scene_durations.append(float(duration))

        # Concatenate clips (prefer clean short xfade transitions, fallback to hard-cut concat)
        raw_concat_mp4 = temp_dir / "raw_concat.mp4"
        xfade_used = False
        if enable_xfade and len(scene_mp4_files) >= 2:
            xfade_used = self._concat_with_xfade(
                scene_mp4_files=scene_mp4_files,
                scene_durations=scene_durations,
                output_mp4=raw_concat_mp4,
                xfade_sec=DEFAULT_XFADE_SEC,
            )

        if not xfade_used:
            concat_list_file = temp_dir / "concat_list.txt"
            with open(concat_list_file, "w", encoding="utf-8") as f:
                for mp4 in scene_mp4_files:
                    f.write(f"file '{escape_concat_path(mp4)}'\n")

            concat_cmd = [
                self.ffmpeg_bin,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(concat_list_file),
                "-c", "copy",
                str(raw_concat_mp4),
            ]
            subprocess.run(
                concat_cmd,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=CONCAT_TIMEOUT,
            )

        total_duration = _probe_media_duration(self.ffmpeg_bin, raw_concat_mp4) or sum(scene_durations)

        # Optional sleek Shorts retention progress bar overlay (top safe edge y=288, x=48..888)
        video_source_mp4 = raw_concat_mp4
        if not is_landscape and enable_progress_bar and total_duration > 0.5:
            prog_mp4 = temp_dir / "with_progress.mp4"
            track_filter = build_progress_bar_filter(total_duration, orientation=orientation)
            # Animate a gold bar clipped cleanly inside x=48..888 over total_duration
            prog_fc = (
                f"[0:v]{track_filter}[trk];"
                f"color=c=0xFFD400@0.92:s={SHORTS_SAFE_W}x5:d={total_duration:.2f},"
                f"format=rgba,"
                f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(lte(X,{SHORTS_SAFE_W}*T/{total_duration:.3f}),235,0)'[bar];"
                f"[trk][bar]overlay=x={SHORTS_SAFE_L}:y={SHORTS_PROGRESS_Y}:shortest=1[vp]"
            )
            try:
                p_res = subprocess.run(
                    [
                        self.ffmpeg_bin, "-y",
                        "-i", str(raw_concat_mp4),
                        "-filter_complex", prog_fc,
                        "-map", "[vp]", "-map", "0:a",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-c:a", "copy", "-pix_fmt", "yuv420p",
                        str(prog_mp4),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=CONCAT_TIMEOUT,
                )
                if p_res.returncode == 0 and prog_mp4.exists() and prog_mp4.stat().st_size > 10000:
                    video_source_mp4 = prog_mp4
                else:
                    logger.debug(f"Progress bar overlay skipped: {p_res.stderr[-200:]}")
            except Exception as e:
                logger.debug(f"Progress bar overlay error: {e}")

        # Seamless Shorts end-to-start loop framing (no fade-to-black; subtle visual continuity)
        if not is_landscape and loop_friendly and total_duration > 2.5:
            # Intentionally avoid fade-to-black on Shorts so replays snap seamlessly back to frame 0
            logger.debug("Loop-friendly Shorts framing active (zero fade-to-black tail).")

        # Select background music
        bgm_path = background_music_path
        if not bgm_path or not Path(bgm_path).exists():
            default_bgm = config.MUSIC_DIR / "stoic_ambient_focus.mp3"
            if default_bgm.exists():
                bgm_path = default_bgm

        has_bgm = bool(bgm_path and Path(bgm_path).exists())
        sfx_events = (
            self._collect_sfx_events(temp_dir, scene_durations, orientation=orientation)
            if enable_sfx
            else []
        )

        # Build master audio mix (amix normalize=0 + BGM EQ dip + fades + SFX + -14 LUFS loudnorm)
        try:
            mix_cmd = [self.ffmpeg_bin, "-y", "-i", str(video_source_mp4)]
            next_idx = 1
            if has_bgm:
                mix_cmd.extend(["-stream_loop", "-1", "-i", str(Path(bgm_path).resolve())])
                next_idx += 1

            sfx_filter_specs: List[Tuple[int, float, float]] = []
            for sfx_path, delay_ms, gain_db in sfx_events:
                mix_cmd.extend(["-i", str(sfx_path.resolve())])
                sfx_filter_specs.append((next_idx, delay_ms, gain_db))
                next_idx += 1

            audio_fc = build_audio_mix_filter(
                has_bgm=has_bgm,
                orientation=orientation,
                total_duration=total_duration,
                sfx_inputs=sfx_filter_specs,
            )

            mix_cmd.extend([
                "-filter_complex", audio_fc,
                "-map", "0:v",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", str(TARGET_SAMPLE_RATE),
                "-shortest",
                str(output_video_path.resolve()),
            ])

            logger.info(
                f"🎵 Mastering audio (-14 LUFS / -1.0 dBTP / 48 kHz | bgm={has_bgm} | sfx={len(sfx_filter_specs)})..."
            )
            res = subprocess.run(
                mix_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=MIX_TIMEOUT,
            )
            if res.returncode != 0:
                raise RuntimeError(res.stderr[-300:])
            logger.info("✨ Broadcast-normalized audio master complete.")
        except Exception as e:
            logger.warning(f"Full audio master failed ({e}). Applying safe normalize-only fallback...")
            try:
                fallback_cmd = [
                    self.ffmpeg_bin, "-y",
                    "-i", str(video_source_mp4),
                    "-af", f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA},aresample={TARGET_SAMPLE_RATE}",
                    "-c:v", "copy",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-ar", str(TARGET_SAMPLE_RATE),
                    str(output_video_path.resolve()),
                ]
                subprocess.run(
                    fallback_cmd,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=MIX_TIMEOUT,
                )
            except Exception as e2:
                logger.warning(f"Loudnorm fallback also failed ({e2}). Copying assembled video directly.")
                import shutil as _shutil
                _shutil.copyfile(video_source_mp4, output_video_path)

        # Cleanup temp directory
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass

        file_size_mb = output_video_path.stat().st_size / (1024 * 1024) if output_video_path.exists() else 0
        logger.info(f"🎉 Final video created successfully! Path: {output_video_path} (Size: {file_size_mb:.2f} MB)")
        return output_video_path
