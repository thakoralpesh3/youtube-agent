"""
Creative Festival & Daily Marketing Engine.
Supports dual brand modes:
- "chamunda": "Chamunda Automobile Parts & Services" (Royal Enfield specialist, Kalol)
- "growth": Growth Mindset / Stoicism / Health & Discipline (from config.DEFAULT_NICHE)

Generates high-resolution safe-zone branded posters (1080x1920), vertical Reels/Stories
with -14 LUFS audio mastering & +faststart, hook-first <=5-hashtag captions adapted
via syndication.platform_adapter when available, and interactive Story Poll prompts.
"""

import hashlib
import logging
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

import config
from generator.audio_generator import AudioGenerator, create_word_highlight_ass
from generator.image_generator import ImageGenerator
from generator.script_generator import validate_family_safe
from generator.video_assembler import VideoAssembler, get_ffmpeg_binary
from growth.model_resolver import call_gemini_resilient
from syndication.festival_detector import FestivalInfo

logger = logging.getLogger("festival_creator")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

FESTIVAL_OUTPUT_DIR = config.OUTPUT_DIR / "festivals"
FESTIVAL_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Brand constants for Chamunda Automobile (Derived directly from official visiting card)
BRAND_NAME = "CHAMUNDA"
BRAND_SUBTITLE_GU = "ઓટો મોબાઇલ પાર્ટસ & સર્વિસ"
BRAND_SPECIALTY = "★ SPECIALIZES IN ROYAL ENFIELD ONLY ★"
BRAND_SERVICES = "GENUINE SPARE PARTS / ACCESSORIES & SERVICE"
BRAND_PILL_BADGES = "ACCESSORIES • MAINTENANCE • SERVICE • MODIFICATION"
BRAND_MODELS = "Bullet 350 • Classic 350 • Hunter • Meteor • Himalayan 450 • 650 Twins"
BRAND_ADDRESS = "Address: 4, Sanidhya Arcade, Opp. Sindbad Hotel, Kalol - 382721"
BRAND_CONTACTS = "Hitesh: 8490001582 | Alpesh: 7874719139"
DIVINE_BLESSING = "॥ જય શ્રી ચામુંડા માતાજી ॥"
VISITING_CARD_PATH = config.BASE_DIR / "assets" / "chamunda_visiting_card.jpg"

# Meta March 2026 Unified 9:16 Safe Zone & 3:4 / 4:5 Crop Bounds (1080x1920)
SAFE_ZONE_META = {"top": 269, "bottom": 672, "left": 65, "right": 65}
SAFE_CONTENT_BOUNDS = {
    "x_min": 65,
    "x_max": 1015,
    "y_min": 269,
    "y_max": 1248,
}
SAFE_CROP_4X5_Y = (285, 1635)  # Safe for both 3:4 grid (240..1680) and 4:5 feed (285..1635)
POSTER_FOOTER_MAX_Y = 1480
HASHTAG_CAP_IG = 5
FB_HOOK_MAX_CHARS = 125

# Fallback font paths
FONT_LATIN = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
FONT_DEVANAGARI = Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf")
FONT_GUJARATI = Path("/usr/share/fonts/truetype/noto/NotoSansGujarati-Bold.ttf")

# Disallowed engagement-bait phrases (Meta downranks these per 2025-2026 guidelines)
_ENGAGEMENT_BAIT_PATTERNS = [
    r"(?i)\bcomment\s+(?:yes|no|amen|1|2|below)\b[!.]*",
    r"(?i)\blike\s+if\s+you\s+agree\b[!.]*",
    r"(?i)\btag\s+a\s+friend\s+who\s+needs\s+this\b[!.]*",
    r"(?i)\bshare\s+to\s+unlock\b[!.]*",
    r"(?i)\bshare\s+with\s+\d+\s+friends\b[!.]*",
    r"(?i)\bfollow\s+for\s+more\b[!.]*",
]

_MUSIC_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}


def _resolve_brand_mode(brand_mode: Optional[str] = None) -> str:
    """Resolves brand mode ('chamunda' or 'growth'). Defaults to 'chamunda' for backward compat."""
    raw = str(brand_mode or getattr(config, "SOCIAL_BRAND_MODE", "auto") or "auto").strip().lower()
    if raw in ("growth", "mindset", "stoic", "stoicism", "youtube", "creator", "discipline"):
        return "growth"
    if raw in ("chamunda", "re", "royal_enfield", "auto_shop"):
        return "chamunda"
    return "chamunda"


def _get_growth_brand_label() -> str:
    custom = str(getattr(config, "SOCIAL_BRAND_NAME", "") or "").strip()
    if custom:
        return custom
    niche = str(getattr(config, "DEFAULT_NICHE", "DAILY DISCIPLINE") or "").strip()
    short = niche.split("(")[0].split(",")[0].strip()
    return short.upper()[:32] if short else "DAILY DISCIPLINE"


def detect_script_lang(text: str, fallback: str = "en") -> str:
    """Detects Devanagari / Gujarati / Latin script so headlines always match their glyphs."""
    has_latin = False
    for ch in text or "":
        code = ord(ch)
        if 0x0A80 <= code <= 0x0AFF:
            return "gu"
        if 0x0900 <= code <= 0x097F:
            return "hi"
        if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            has_latin = True
    if has_latin:
        return "en"
    return (fallback or "en").lower()


def resolve_font_path(lang: str = "en") -> Path:
    """Dynamically resolves an installed TrueType/OpenType font covering the requested script."""
    lang_code = (lang or "en").lower()
    candidates_map = getattr(config, "CAPTION_FONT_CANDIDATES", {}) or {}
    candidates: List[Path] = [Path(p) for p in candidates_map.get(lang_code, [])]

    extra_fallbacks: Dict[str, List[Path]] = {
        "gu": [
            FONT_GUJARATI,
            Path("/usr/share/fonts/truetype/lohit-gujarati/Lohit-Gujarati.ttf"),
            Path("/usr/share/fonts/truetype/samyak-fonts/Samyak-Gujarati.ttf"),
            Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
            Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
            FONT_LATIN,
        ],
        "hi": [
            FONT_DEVANAGARI,
            Path("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"),
            Path("/usr/share/fonts/truetype/gargi/gargi.ttf"),
            Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
            Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
            FONT_LATIN,
        ],
        "en": [
            Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            FONT_LATIN,
            Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        ],
    }
    candidates.extend(extra_fallbacks.get(lang_code, extra_fallbacks["en"]))

    for p in candidates:
        if p.exists():
            return p
    return FONT_LATIN


def get_font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    try:
        if path and Path(path).exists():
            return ImageFont.truetype(str(path), size)
    except Exception:
        pass
    return ImageFont.load_default()


def _strip_engagement_bait(text: str) -> str:
    cleaned = text or ""
    for pat in _ENGAGEMENT_BAIT_PATTERNS:
        cleaned = re.sub(pat, "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _trim_hook_to_fold(hook: str, max_chars: int = FB_HOOK_MAX_CHARS) -> str:
    """Keeps line 1 punchy and within mobile fold cutoff on a clean word boundary."""
    text = re.sub(r"\s+", " ", (hook or "").strip())
    # Never start line 1 with #, @, or bare "I "
    text = re.sub(r"^[#@]+\s*", "", text)
    if len(text) <= max_chars:
        return text
    clipped = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{clipped}..." if clipped else text[:max_chars]


def _get_audio_duration_sec(audio_path: Path) -> float:
    """Determines audio duration without relying on fragile moviepy imports."""
    try:
        from generator.audio_generator import get_audio_duration

        dur = float(get_audio_duration(audio_path))
        if dur > 0.2:
            return dur
    except Exception as e:
        logger.debug(f"audio_generator.get_audio_duration fallback: {e}")

    ffprobe = shutil.which("ffprobe")
    if ffprobe and audio_path.exists():
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(audio_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                val = float((proc.stdout.decode("utf-8", errors="ignore") or "").strip())
                if val > 0.2:
                    return val
        except Exception as e:
            logger.debug(f"ffprobe duration check fallback: {e}")

    # Last-resort safe estimate for narration MP3 (~16 KB/s at 128 kbps)
    try:
        size_bytes = audio_path.stat().st_size
        if size_bytes > 1000:
            return max(5.0, min(90.0, size_bytes / 16000.0))
    except Exception:
        pass
    return 15.0


def _select_music_track(festival: FestivalInfo) -> Optional[Path]:
    """Rotates deterministically across available background music tracks in config.MUSIC_DIR."""
    music_dir = getattr(config, "MUSIC_DIR", None)
    if not music_dir or not Path(music_dir).exists():
        return None
    tracks = sorted(
        p for p in Path(music_dir).iterdir()
        if p.is_file() and p.suffix.lower() in _MUSIC_EXTENSIONS and p.stat().st_size > 1024
    )
    if not tracks:
        return None
    seed = f"{festival.date_str}::{festival.festival_name}".encode("utf-8", errors="ignore")
    idx = int(hashlib.sha256(seed).hexdigest(), 16) % len(tracks)
    return tracks[idx]


def _safe_adapt_caption(
    raw_text: str,
    platform: str,
    *,
    lang: str = "en",
    title: str = "",
    hashtags: Optional[List[str]] = None,
    is_festival: bool = False,
    include_ai_disclosure: bool = False,
    is_photorealistic_ai: bool = False,
    has_realistic_ai_audio: bool = False,
    keep_contact: Optional[bool] = None,
    brand_mode: Optional[str] = None,
    cta_goal: Optional[str] = None,
) -> Dict[str, Any]:
    """Lazily calls syndication.platform_adapter.adapt_caption with a clean local fallback."""
    try:
        from syndication.platform_adapter import adapt_caption

        return adapt_caption(
            raw_text,
            platform,
            lang=lang,
            title=title,
            hashtags=hashtags,
            is_festival=is_festival,
            include_ai_disclosure=include_ai_disclosure,
            is_photorealistic_ai=is_photorealistic_ai,
            has_realistic_ai_audio=has_realistic_ai_audio,
            keep_contact=keep_contact,
            brand_mode=brand_mode,
            cta_goal=cta_goal,
        )
    except ImportError:
        cleaned = _strip_engagement_bait(raw_text)
        cleaned = re.sub(r"(?i)#(?:shorts|youtubeshorts)\b", "", cleaned)
        tags = []
        seen = set()
        for t in hashtags or []:
            tok = str(t).strip()
            if not tok:
                continue
            if not tok.startswith("#"):
                tok = f"#{tok.lstrip('#')}"
            if tok.lower() not in seen:
                seen.add(tok.lower())
                tags.append(tok)
        cap_limit = 5 if platform.lower() in ("instagram", "facebook") else 0
        final_tags = tags[:cap_limit] if cap_limit else []
        ai_required = bool(is_photorealistic_ai or has_realistic_ai_audio)
        ai_note = (
            "Visuals include AI-generated artwork." if ai_required else ""
        )
        lines = [ln.rstrip() for ln in cleaned.splitlines()]
        first_line = next((ln.strip() for ln in lines if ln.strip()), "")
        return {
            "caption": cleaned.strip(),
            "hashtags": final_tags,
            "first_comment": "",
            "ai_disclosure_required": ai_required,
            "ai_disclosure_note": ai_note,
            "warnings": [],
            "removed_artifacts": [],
            "hook_chars": len(first_line),
        }
    except Exception as e:
        logger.debug(f"platform_adapter fallback notice: {e}")
        cleaned = _strip_engagement_bait(raw_text)
        first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
        return {
            "caption": cleaned.strip(),
            "hashtags": list(hashtags or [])[:HASHTAG_CAP_IG],
            "first_comment": "",
            "ai_disclosure_required": bool(is_photorealistic_ai or has_realistic_ai_audio),
            "ai_disclosure_note": "Visuals include AI-generated artwork." if is_photorealistic_ai else "",
            "warnings": [str(e)],
            "removed_artifacts": [],
            "hook_chars": len(first_line),
        }


def build_story_poll_prompt(
    festival: FestivalInfo,
    lang: str = "hi",
    brand_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Builds a low-friction 50/50 interactive Story Poll specification.
    Verified IG Metricool 2026 finding: polls/sliders drive +88% replies and -6% exits.
    Quiz stickers have had API rendering instability, so pair with Poll + Emoji Slider fallback.
    """
    mode = _resolve_brand_mode(brand_mode)
    lang_code = (lang or "hi").lower()
    fest_short = festival.festival_name.split("/")[0].split("(")[0].strip()

    if festival.poll_question:
        question = festival.poll_question
    elif mode == "chamunda":
        if lang_code == "gu":
            question = f"{fest_short} રાઇડ પ્લાન?"
        elif lang_code == "hi":
            question = f"{fest_short} पर राइड या पूजा?"
        else:
            question = f"{fest_short}: Morning ride or family pooja?"
    else:
        if lang_code == "gu":
            question = f"{fest_short} સંકલ્પ: આજે શરૂઆત?"
        elif lang_code == "hi":
            question = f"{fest_short} संकल्प: आज से शुरुआत?"
        else:
            question = f"{fest_short} reset: 6 AM habit done?"

    if mode == "chamunda":
        if lang_code == "gu":
            options = ["હાઇવે રાઇડ", "પરિવાર પૂજન"]
            qbox = "તમારી રોયલ એન્ફિલ્ડ સાથેની યાદગાર પળ લખો:"
        elif lang_code == "hi":
            options = ["हाईवे राइड", "परिवार पूजा"]
            qbox = "अपनी रॉयल एनफील्ड की सबसे यादगार यात्रा बताएं:"
        else:
            options = ["Highway Ride", "Service & Pooja"]
            qbox = "Which route should we ride next weekend?"
    else:
        if lang_code == "gu":
            options = ["હા, શરૂ કર્યું", "આજે શરૂ કરીશ"]
            qbox = "આજે કઈ એક આદત પર ધ્યાન આપશો?"
        elif lang_code == "hi":
            options = ["हाँ, हो गया", "आज से पक्का"]
            qbox = "आज आप कौन-सी एक आदत सुधार रहे हैं?"
        else:
            options = ["Done Today", "Starting Tomorrow"]
            qbox = "One habit you are protecting this week?"

    return {
        "sticker_type": "poll",
        "fallback_sticker": "emoji_slider",
        "question": question,
        "options": options,
        "lang": lang_code,
        "brand_mode": mode,
        "placement": {
            "y_pct": 0.62,
            "safe_top_px": SAFE_ZONE_META["top"],
            "safe_bottom_px": SAFE_ZONE_META["bottom"],
            "safe_left_px": SAFE_ZONE_META["left"],
            "safe_right_px": SAFE_ZONE_META["right"],
        },
        "question_box_prompt": qbox,
        "follow_up_frame_note": "Share the poll result split in a follow-up Story frame 12-18h later to boost replies.",
    }


def get_poster_layout_spec() -> Dict[str, Any]:
    """Exposes exact poster safe-zone coordinates for layout audits and tests."""
    return {
        "canvas": (config.VIDEO_WIDTH, config.VIDEO_HEIGHT),
        "meta_safe_zone": dict(SAFE_ZONE_META),
        "safe_content_bounds": dict(SAFE_CONTENT_BOUNDS),
        "crop_4x5_y": SAFE_CROP_4X5_Y,
        "header_box": (70, 288, config.VIDEO_WIDTH - 70, 412),
        "headline_y": 428,
        "blessing_y_range": (1015, 1240),
        "footer_y_range": (1252, POSTER_FOOTER_MAX_Y),
    }


class ChamundaFestivalCreator:
    """
    Dedicated creative marketing generator supporting Chamunda Automobile (Royal Enfield Only)
    and Growth Mindset / Discipline modes. Produces safe-zone branded posters, mastered vertical
    Reels/Stories, and hook-first <=5-hashtag captions for Instagram, Facebook, and WhatsApp.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        brand_mode: Optional[str] = None,
    ):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.model_name = model_name or config.GEMINI_MODEL
        self.brand_mode = _resolve_brand_mode(brand_mode)
        self.image_gen = ImageGenerator(api_key=self.api_key)
        self.audio_gen = AudioGenerator()
        self.video_assembler = VideoAssembler()
        self.ffmpeg_bin = get_ffmpeg_binary()

    def _effective_brand_mode(self, brand_mode: Optional[str] = None) -> str:
        return _resolve_brand_mode(brand_mode) if brand_mode is not None else self.brand_mode

    def _get_social_analytics_context(self) -> Tuple[str, Dict[str, Any]]:
        """Loads evolved Instagram/Facebook social growth intelligence safely."""
        try:
            from growth.social_analytics import SocialGrowthEngine

            engine = SocialGrowthEngine()
            mem = engine.load_social_memory()
            return engine.get_social_prompt_context(), mem
        except Exception as e:
            logger.debug(f"Social analytics context fallback: {e}")
            return "", {}

    def _generate_broll_frames(
        self,
        festival: FestivalInfo,
        poster_path: Path,
        out_dir: Path,
        slug: str,
        brand_mode: Optional[str] = None,
    ) -> List[Path]:
        """Generates up to 2 extra vertical B-roll frames for dynamic multi-cut Reels."""
        mode = self._effective_brand_mode(brand_mode)
        frames: List[Path] = [poster_path]
        if mode == "growth":
            scene_prompts = [
                (
                    f"Cinematic 9:16 vertical golden sunrise over serene Indian mountain peaks, "
                    f"subtle festive warm light rays, calm atmospheric depth, symbolizing {festival.festival_name}, "
                    f"all-ages safe, strictly no text overlay, no watermark, 8k photorealistic"
                ),
                (
                    f"Cinematic 9:16 vertical tranquil morning nature metaphor, glowing traditional diyas "
                    f"beside still water reflecting dawn sky, theme: {festival.mindset_tie_in or festival.significance}, "
                    f"all-ages safe, strictly no text overlay, no watermark, 8k photorealistic"
                ),
            ]
        else:
            scene_prompts = [
                (
                    f"Cinematic 9:16 vertical close-up inside a clean Royal Enfield motorcycle workshop in Kalol India, "
                    f"sparkling chrome exhaust pipes, genuine OEM Royal Enfield engine parts, proud mechanic inspecting tappet alignment, "
                    f"golden warm rim light, 8k photorealistic photography, theme: {festival.motorcycle_theme}, strictly no text overlay"
                ),
                (
                    f"Cinematic 9:16 vertical golden hour shot of a Royal Enfield Classic 350 and Himalayan cruising on an open Gujarat highway, "
                    f"rider in proper riding jacket and helmet, warm spiritual sunrise sky, motion depth, "
                    f"theme: {festival.festival_name}, strictly all-ages safe, no text overlay"
                ),
            ]

        for idx, b_prompt in enumerate(scene_prompts, start=1):
            b_path = out_dir / f"broll_{festival.date_str}_{slug}_{idx}.png"
            if b_path.exists() and b_path.stat().st_size > 20000:
                frames.append(b_path)
                continue
            try:
                generated = self.image_gen.generate_scene_image(
                    prompt=b_prompt,
                    output_path=b_path,
                    orientation="portrait",
                )
                if generated and Path(generated).exists() and Path(generated).stat().st_size > 20000:
                    frames.append(Path(generated))
            except Exception as e:
                logger.debug(f"B-roll frame #{idx} generation skipped: {e}")
        return frames

    # --------------------------------------------------------------------------
    # 1. FESTIVE POSTER (IMAGE) GENERATION
    # --------------------------------------------------------------------------
    def _build_image_prompt(self, festival: FestivalInfo, brand_mode: Optional[str] = None) -> str:
        """
        Engineers a family-safe vertical 9:16 visual prompt tailored to the active brand mode.
        """
        mode = self._effective_brand_mode(brand_mode)
        if mode == "growth":
            metaphors = [
                "a majestic golden eagle soaring above calm sunlit mountain peaks",
                "a serene ancient banyan tree illuminated by warm festive sunrise rays",
                "calm river water reflecting warm glowing earthen diyas at dawn",
                "dramatic misty Himalayan ridge bathed in golden morning light",
            ]
            chosen_visual = random.choice(metaphors)
            return (
                f"Masterpiece cinematic vertical 9:16 fine-art photograph shot on Hasselblad medium format camera, "
                f"featuring {chosen_visual} inspired by {festival.festival_name}, "
                f"warm golden hour ambiance, subtle festive marigold and warm light bokeh, "
                f"symbolizing {festival.mindset_tie_in or festival.significance}, "
                f"clean open composition in middle frame for headline readability, "
                f"strictly all-ages family-friendly, zero violence, zero adult themes, "
                f"no text, no watermark, 8k photorealistic masterpiece"
            )

        re_models = [
            "Royal Enfield Classic 350 in gleaming chrome and maroon",
            "Royal Enfield Bullet 350 in iconic gloss black with hand-painted gold pinstripes",
            "Royal Enfield Himalayan 450 expedition motorcycle",
            "Royal Enfield Continental GT 650 twin cafe racer in chrome",
        ]
        chosen_bike = random.choice(re_models)

        living_subjects = [
            "a proud, passionate Indian Royal Enfield rider in festive traditional kurta standing respectfully beside the motorcycle with hands folded in namaste",
            "a focused, joyful rider admiring the machine with deep devotion and living festive warmth",
            "a spirited Indian family celebrating together in colorful festive attire beside the motorcycle",
            "a master Royal Enfield technician and a passionate rider standing proudly together beside the motorcycle outside the workshop in festive traditional attire",
            "a distinguished motorcyclist performing traditional festive pooja on the Royal Enfield with fresh marigolds and glowing diya",
        ]
        chosen_subject = random.choice(living_subjects)

        return (
            f"Masterpiece cinematic portrait shot on Hasselblad H6D-100c medium format camera, 80mm prime lens, featuring {chosen_subject} and a {chosen_bike}, "
            f"exquisitely decorated for {festival.festival_name} with vibrant fresh orange and yellow marigold flower garlands draped over the chrome headlamp and fuel tank, "
            f"traditional auspicious Indian festive oil lamps (diyas) softly glowing with natural warm golden flame reflections on the polished motorcycle chrome and fuel tank paint, "
            f"authentic mechanical engine cooling fins, genuine leather saddle stitching, crisp metallic highlights, "
            f"subtle temple stone architecture and warm festive cultural bokeh in background, natural festive golden hour lighting, "
            f"strictly family-friendly, fully clothed in modest festive traditional Indian attire (royal sherwani, embroidered kurta), "
            f"respectful folded hands in namaste, all-ages safe, zero sexy elements, zero provocative clothing, zero revealing garments, no violence, no nudity, "
            f"hyper-realistic 8k resolution, natural human skin pores and warm joyful expressions, optical depth of field, vertical 9:16 framing, "
            f"no text, no watermark, commercial automotive photography masterpiece"
        )

    def _wrap_text(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
        max_width: int,
    ) -> List[str]:
        words = (text or "").split()
        lines: List[str] = []
        cur_line: List[str] = []
        for word in words:
            cur_line.append(word)
            test_line = " ".join(cur_line)
            bbox = draw.textbbox((0, 0), test_line, font=font)
            if (bbox[2] - bbox[0]) > max_width and len(cur_line) > 1:
                cur_line.pop()
                lines.append(" ".join(cur_line))
                cur_line = [word]
        if cur_line:
            lines.append(" ".join(cur_line))
        return lines

    def generate_poster(
        self,
        festival: FestivalInfo,
        lang: str = "hi",
        output_dir: Optional[Path] = None,
        brand_mode: Optional[str] = None,
    ) -> Path:
        """
        Generates a 1080x1920 vertical festive poster with ALL critical headline, blessing,
        and branding elements safely positioned inside Meta/universal safe bounds
        (x: 65..1015, y: 269..1248 for critical text; footer <= 1480 for 3:4 & 4:5 crop safety).
        """
        mode = self._effective_brand_mode(brand_mode)
        out_dir = output_dir or FESTIVAL_OUTPUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", festival.festival_name).lower().strip("_")
        poster_filename = f"poster_{festival.date_str}_{slug}.jpg"
        raw_bg_path = out_dir / f"raw_{poster_filename}"
        final_poster_path = out_dir / poster_filename

        if final_poster_path.exists() and final_poster_path.stat().st_size > 10000:
            logger.info(f"⚡ Checkpoint found: Reusing existing festive poster {final_poster_path.name}")
            return final_poster_path

        # 1. Generate visual background
        prompt = self._build_image_prompt(festival, brand_mode=mode)
        logger.info(f"🎨 Generating festive artwork ({mode}) for {festival.festival_name}...")

        success = self.image_gen._generate_with_gemini_imagen(prompt, raw_bg_path)
        if not success:
            logger.info("Falling back to Pollinations Flux for festive visual...")
            success = self.image_gen._generate_with_pollinations(prompt, raw_bg_path)

        W, H = config.VIDEO_WIDTH, config.VIDEO_HEIGHT
        if not success or not raw_bg_path.exists():
            bg_image = Image.new("RGB", (W, H), color=(25, 10, 15))
            draw_bg = ImageDraw.Draw(bg_image)
            for y in range(H):
                r = int(28 + (y / H) * 32)
                g = int(16 + (y / H) * 14)
                b = int(24 + (y / H) * 18)
                draw_bg.line([(0, y), (W, y)], fill=(r, g, b))
        else:
            bg_image = Image.open(raw_bg_path).convert("RGBA")
            bg_image = bg_image.resize((W, H), Image.Resampling.LANCZOS)

        # 2. Add subtle dark scrims inside header and lower-message regions for crisp legibility
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw_ov = ImageDraw.Draw(overlay)

        # Top safe-zone gradient scrim (y: 0..600)
        for y in range(600):
            alpha = int(210 * (1 - (y / 600) ** 1.4))
            draw_ov.line([(0, y), (W, y)], fill=(10, 6, 8, max(0, alpha)))

        # Bottom message & footer scrim (y: 940..1920)
        for y in range(940, H):
            progress = min(1.0, (y - 940) / 560)
            alpha = int(235 * progress)
            draw_ov.line([(0, y), (W, y)], fill=(8, 12, 10, alpha))

        canvas = Image.alpha_composite(bg_image.convert("RGBA"), overlay)
        draw = ImageDraw.Draw(canvas)

        # Dynamic script-aware font resolution (never use Latin-only font for HI/GU!)
        safe_left = max(SAFE_ZONE_META["left"] + 5, 70)
        safe_right = max(SAFE_ZONE_META["right"] + 5, 70)
        safe_w = W - safe_left - safe_right  # 940px

        font_latin_path = resolve_font_path("en")
        font_gu_path = resolve_font_path("gu")
        font_lang_path = resolve_font_path(lang)

        font_brand = get_font(font_latin_path, 38)
        font_badge = get_font(font_latin_path, 21)
        font_sub = get_font(font_latin_path, 20)
        font_divine = get_font(font_gu_path, 26)
        font_blessing = get_font(font_lang_path, 30)
        font_addr = get_font(font_latin_path, 20)
        font_contact = get_font(font_latin_path, 20)

        # -------------------------------------------------------------
        # SAFE-ZONE HEADER: y = 288..410 (inside top>=269 & 4:5 crop y>=285)
        # -------------------------------------------------------------
        pill_box = [safe_left, 288, W - safe_right, 412]
        draw.rounded_rectangle(
            pill_box,
            radius=20,
            fill=(14, 24, 18, 225),
            outline=(225, 180, 50, 235),
            width=3,
        )

        if mode == "chamunda":
            brand_bbox = draw.textbbox((0, 0), BRAND_NAME, font=font_brand)
            bw = brand_bbox[2] - brand_bbox[0]
            draw.text(((W - bw) / 2 + 2, 297), BRAND_NAME, fill=(130, 20, 25), font=font_brand)
            draw.text(((W - bw) / 2, 295), BRAND_NAME, fill=(255, 245, 235), font=font_brand)

            font_sub_gu = get_font(font_gu_path, 24)
            font_sub_lat = get_font(font_latin_path, 24)
            w1 = font_sub_gu.getbbox("ઓટો મોબાઇલ પાર્ટસ ")[2]
            w2 = font_sub_lat.getbbox("& ")[2]
            w3 = font_sub_gu.getbbox("સર્વિસ")[2]
            total_sub_w = w1 + w2 + w3
            start_x = (W - total_sub_w) / 2
            draw.text((start_x, 342), "ઓટો મોબાઇલ પાર્ટસ ", fill=(255, 255, 255), font=font_sub_gu)
            draw.text((start_x + w1, 342), "& ", fill=(255, 215, 60), font=font_sub_lat)
            draw.text((start_x + w1 + w2, 342), "સર્વિસ", fill=(255, 255, 255), font=font_sub_gu)

            badge_bbox = draw.textbbox((0, 0), BRAND_SPECIALTY, font=font_badge)
            badgew = badge_bbox[2] - badge_bbox[0]
            draw.text(((W - badgew) / 2, 378), BRAND_SPECIALTY, fill=(255, 205, 60), font=font_badge)
        else:
            g_label = _get_growth_brand_label()
            brand_bbox = draw.textbbox((0, 0), g_label, font=font_brand)
            bw = brand_bbox[2] - brand_bbox[0]
            draw.text(((W - bw) / 2 + 2, 310), g_label, fill=(0, 0, 0, 200), font=font_brand)
            draw.text(((W - bw) / 2, 308), g_label, fill=(255, 245, 230), font=font_brand)

            sub_tag = "MINDSET • DISCIPLINE • DAILY WISDOM"
            st_bbox = draw.textbbox((0, 0), sub_tag, font=font_badge)
            stw = st_bbox[2] - st_bbox[0]
            draw.text(((W - stw) / 2, 366), sub_tag, fill=(255, 208, 70), font=font_badge)

        # -------------------------------------------------------------
        # SAFE-ZONE HEADLINE: y = 428..540 (script-aware font!)
        # -------------------------------------------------------------
        greet_text = festival.greeting_headline.strip()
        headline_script = detect_script_lang(greet_text, fallback=lang)
        if headline_script == "en":
            greet_text = greet_text.upper()
        headline_font_path = resolve_font_path(headline_script)

        head_size = 46
        font_headline = get_font(headline_font_path, head_size)
        while head_size >= 24:
            font_headline = get_font(headline_font_path, head_size)
            bbox = draw.textbbox((0, 0), greet_text, font=font_headline)
            if (bbox[2] - bbox[0]) <= safe_w:
                break
            head_size -= 3

        head_lines = self._wrap_text(draw, greet_text, font_headline, safe_w)[:2]
        head_y = 432
        for h_line in head_lines:
            hb = draw.textbbox((0, 0), h_line, font=font_headline)
            hw = hb[2] - hb[0]
            draw.text(((W - hw) / 2 + 3, head_y + 3), h_line, fill=(0, 0, 0, 235), font=font_headline)
            draw.text(((W - hw) / 2, head_y), h_line, fill=(255, 226, 95), font=font_headline)
            head_y += head_size + 10

        # -------------------------------------------------------------
        # SAFE-ZONE BLESSING & CRITICAL MESSAGE: y = 1015..1240 (<= 1248!)
        # -------------------------------------------------------------
        blessing_text = (
            festival.blessing_message_gu
            if lang == "gu"
            else festival.blessing_message_hi
            if lang == "hi"
            else festival.blessing_message_en
        )
        bless_script = detect_script_lang(blessing_text, fallback=lang)
        font_blessing = get_font(resolve_font_path(bless_script), 30)
        lines = self._wrap_text(draw, blessing_text, font_blessing, safe_w - 20)[:3]

        top_note = DIVINE_BLESSING if mode == "chamunda" else (festival.mindset_tie_in or "Save & share this reminder.")
        top_note_script = detect_script_lang(top_note, fallback="gu" if mode == "chamunda" else "en")
        font_top_note = get_font(resolve_font_path(top_note_script), 25 if mode == "chamunda" else 22)
        note_lines = self._wrap_text(draw, top_note, font_top_note, safe_w - 20)[:1]

        # Compute tight vertical block anchored strictly above y=1240
        note_y = 1018
        for n_line in note_lines:
            nb = draw.textbbox((0, 0), n_line, font=font_top_note)
            nw = nb[2] - nb[0]
            draw.text(((W - nw) / 2 + 2, note_y + 2), n_line, fill=(0, 0, 0, 230), font=font_top_note)
            draw.text(((W - nw) / 2, note_y), n_line, fill=(255, 215, 70), font=font_top_note)

        # Backplate behind blessing text for instant mobile legibility
        bless_box_y1 = 1062
        bless_box_y2 = min(SAFE_CONTENT_BOUNDS["y_max"] - 8, 1236)  # <= 1240
        draw.rounded_rectangle(
            [safe_left, bless_box_y1, W - safe_right, bless_box_y2],
            radius=18,
            fill=(10, 14, 12, 185),
            outline=(225, 180, 50, 160),
            width=2,
        )

        line_step = 42
        block_h = len(lines) * line_step
        bless_y = bless_box_y1 + max(14, (bless_box_y2 - bless_box_y1 - block_h) // 2)
        for line in lines:
            if bless_y + 32 > bless_box_y2:
                break
            lb = draw.textbbox((0, 0), line, font=font_blessing)
            lw = lb[2] - lb[0]
            draw.text(((W - lw) / 2 + 2, bless_y + 2), line, fill=(0, 0, 0, 230), font=font_blessing)
            draw.text(((W - lw) / 2, bless_y), line, fill=(255, 255, 255), font=font_blessing)
            bless_y += line_step

        # -------------------------------------------------------------
        # COMPACT FOOTER (y = 1252..1480 — safe inside 3:4 & 4:5 crops!)
        # -------------------------------------------------------------
        footer_y1 = 1256
        footer_y2 = POSTER_FOOTER_MAX_Y  # 1480 (well inside 4:5 crop y<=1635)
        max_footer_h = footer_y2 - footer_y1  # 224px

        if mode == "chamunda" and VISITING_CARD_PATH.exists():
            vc_img = Image.open(VISITING_CARD_PATH).convert("RGBA")
            aspect = vc_img.height / max(1, vc_img.width)
            target_h = min(max_footer_h, int(safe_w * aspect))
            target_w = min(safe_w, int(target_h / max(0.1, aspect)))
            vc_resized = vc_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

            mask = Image.new("L", (target_w, target_h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, target_w, target_h], radius=18, fill=255)

            border_card = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            ImageDraw.Draw(border_card).rounded_rectangle(
                [1, 1, target_w - 2, target_h - 2],
                radius=18,
                outline=(225, 180, 50, 245),
                width=3,
            )
            rounded_card = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            rounded_card.paste(vc_resized, (0, 0), mask)
            rounded_card = Image.alpha_composite(rounded_card, border_card)

            card_x = (W - target_w) // 2
            card_y = footer_y1 + (max_footer_h - target_h) // 2
            canvas.paste(rounded_card.convert("RGB"), (card_x, card_y), mask)
        elif mode == "chamunda":
            draw.rounded_rectangle(
                [safe_left, footer_y1, W - safe_right, footer_y2],
                radius=20,
                fill=(14, 25, 18, 232),
                outline=(225, 175, 50, 235),
                width=2,
            )
            mb_bbox = draw.textbbox((0, 0), BRAND_MODELS, font=font_sub)
            mw = mb_bbox[2] - mb_bbox[0]
            draw.text(((W - mw) / 2, footer_y1 + 22), BRAND_MODELS, fill=(245, 240, 230), font=font_sub)

            spec_text = "★ Genuine RE Spare Parts • Expert Engine Tuning ★"
            sp_bbox = draw.textbbox((0, 0), spec_text, font=font_sub)
            sw = sp_bbox[2] - sp_bbox[0]
            draw.text(((W - sw) / 2, footer_y1 + 60), spec_text, fill=(255, 205, 60), font=font_sub)

            addr_bbox = draw.textbbox((0, 0), BRAND_ADDRESS, font=font_addr)
            aw = addr_bbox[2] - addr_bbox[0]
            draw.text(((W - aw) / 2, footer_y1 + 108), BRAND_ADDRESS, fill=(255, 255, 255), font=font_addr)

            cnt_bbox = draw.textbbox((0, 0), BRAND_CONTACTS, font=font_contact)
            cw = cnt_bbox[2] - cnt_bbox[0]
            draw.text(((W - cw) / 2, footer_y1 + 152), BRAND_CONTACTS, fill=(255, 225, 75), font=font_contact)
        else:
            # Clean minimal footer card for growth/mindset mode (encourages organic reshares)
            draw.rounded_rectangle(
                [safe_left + 40, footer_y1 + 36, W - safe_right - 40, footer_y1 + 160],
                radius=20,
                fill=(14, 18, 22, 210),
                outline=(225, 185, 75, 210),
                width=2,
            )
            cta_line = festival.share_cta or "Save this reminder • Share with someone building discipline"
            cta_font = get_font(font_latin_path, 22)
            cta_lines = self._wrap_text(draw, cta_line, cta_font, safe_w - 130)[:2]
            cy = footer_y1 + 64 if len(cta_lines) == 2 else footer_y1 + 82
            for cl in cta_lines:
                cb = draw.textbbox((0, 0), cl, font=cta_font)
                cw = cb[2] - cb[0]
                draw.text(((W - cw) / 2, cy), cl, fill=(245, 240, 225), font=cta_font)
                cy += 34

        final_img = canvas.convert("RGB")
        final_img.save(final_poster_path, "JPEG", quality=95)
        logger.info(f"✅ Branded Safe-Zone Poster saved ({mode}): {final_poster_path.name}")

        if raw_bg_path.exists():
            try:
                raw_bg_path.unlink()
            except Exception:
                pass

        return final_poster_path

    # --------------------------------------------------------------------------
    # 2. FESTIVE VIDEO (REEL / STORY) GENERATION
    # --------------------------------------------------------------------------
    def _generate_video_script(
        self,
        festival: FestivalInfo,
        lang: str = "hi",
        brand_mode: Optional[str] = None,
    ) -> str:
        """
        Uses Gemini reasoning + live SocialGrowthEngine insights to generate a punchy
        15-25s video narration script tailored to brand mode and language.
        """
        mode = self._effective_brand_mode(brand_mode)
        lang_name = (
            "Gujarati (genuine Gujarati script)"
            if lang == "gu"
            else "Hindi (genuine Devanagari script)"
            if lang == "hi"
            else "English"
        )
        social_context, _ = self._get_social_analytics_context()

        if mode == "growth":
            prompt = f"""
You are a top short-form scriptwriter for a calm, high-retention Growth Mindset, Stoicism & Discipline channel.

Theme / Festival: {festival.festival_name}
Cultural Significance: {festival.significance}
Mindset Tie-In: {festival.mindset_tie_in or festival.significance}
Target Language: {lang_name}
{social_context}

Directives:
- HOOK FIRST (0-2 seconds): Start with a memorable contrast or truth that stops scrolling.
- Warmly wish viewers for {festival.festival_name} and connect it to one actionable daily habit or calm reflection.
- Length: 35 to 55 words (fits 15-22 seconds spoken pace).
- Natural CTA at end: invite viewers to save or share with someone starting their week strong. Zero engagement-bait ("Comment YES", "Like if you agree").
- 100% family-friendly, all-ages safe. Output ONLY the spoken narration text.
"""
        else:
            prompt = f"""
You are an elite short-form automotive & devotional Reel scriptwriter for "Chamunda Auto Mobile Parts & Services" (ચામુંડા ઓટો મોબાઇલ પાર્ટસ & સર્વિસ) located at Kalol, Gujarat.
Business Profile: Chamunda Automobile specializes EXCLUSIVELY in Royal Enfield motorcycles (Bullet 350, Classic 350, Hunter, Meteor, Himalayan 450, 650 Twins). Offers genuine RE spare parts, accessories, periodic maintenance, expert engine tuning, and custom modification.
Location: 4, Sanidhya Arcade, Opp. Sindbad Hotel, Kalol.
Contacts: Hitesh (8490001582) and Alpesh (7874719139).

Target Theme / Festival: {festival.festival_name}
Cultural / Technical Significance: {festival.significance}
Motorcycle Theme: {festival.motorcycle_theme}
Target Language: {lang_name}
{social_context}

Reasoning Directives:
- HOOK FIRST (First 3 seconds): Open immediately with an arresting question, bold Royal Enfield bike truth, or devotional invocation that stops Instagram Reels scrolling.
- Deep Cultural & Biker Resonance: Synthesize {festival.festival_name} with the legendary thump ("Dug-Dug") of Royal Enfield and Maa Chamunda's blessings on every highway and mountain pass.
- Length: Exactly 35 to 55 words (fits 15-20 seconds spoken pace).
- Tone: Proud, celebratory, authoritative, passionate about the Royal Enfield heartbeat and rider safety.
- STRICT CONTENT SAFETY (ZERO 18+ TOLERANCE): 100% wholesome, family-friendly, all-ages safe.
- Mention Chamunda Auto Kalol for genuine Royal Enfield parts, service & modification, and end with a natural prompt to save or share with a riding friend. Zero engagement-bait.
- Do NOT include scene headers or stage directions. Output ONLY the spoken narration text in the requested native script.
"""
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=self.api_key, http_options=types.HttpOptions(timeout=25000.0))
            res, _model = call_gemini_resilient(
                client=client,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.75),
                preferred_model=self.model_name,
                tier="hydrogen",
                task_name="Social Festive Reel Script",
            )
            cleaned = (res.text or "").strip().replace('"', "").replace("\n", " ")
            cleaned = _strip_engagement_bait(cleaned)
            if len(cleaned) > 30:
                validate_family_safe(cleaned)
                return cleaned
        except Exception as e:
            logger.debug(f"Festive Reel script Gemini fallback: {e}")

        if mode == "growth":
            tie_in = festival.mindset_tie_in or "One quiet daily habit beats a hundred loud resolutions."
            if lang == "gu":
                return f"{festival.festival_name} ની હાર્દિક શુભકામનાઓ! {festival.blessing_message_gu} આ શુભ દિવસે એક નાની સારી આદત શરૂ કરો અને તેને કોઈ ખાસ મિત્ર સાથે શેર કરો."
            if lang == "hi":
                return f"{festival.festival_name} की हार्दिक शुभकामनाएं! {festival.blessing_message_hi} इस शुभ दिन एक छोटी लेकिन पक्की आदत शुरू करें और इसे अपनों के साथ शेयर करें।"
            return f"Happy {festival.festival_name}! {tie_in} {festival.blessing_message_en} Save this reminder and share it with someone building steady discipline."

        if lang == "gu":
            return f"રોયલ એન્ફિલ્ડના તમામ રાઇડર્સને ચામુંડા ઓટો મોબાઇલ પાર્ટસ & સર્વિસ, કલોલ તરફથી {festival.festival_name} ની હાર્દિક શુભકામનાઓ! મા ચામુંડાના આશીર્વાદથી તમારી બુલેટનો અવાજ ગુંજતો રહે. જેન્યુઈન સ્પેરપાર્ટ્સ, એક્સેસરીઝ, સર્વિસ અને મોડિફિકેશન માટે પધારો સાનિધ્ય આર્કેડ, કલોલ."
        elif lang == "hi":
            return f"रॉयल एनफील्ड के सभी राइडर्स को चामुंडा ऑटो मोबाइल पार्ट्स एंड सर्विसेज, कलोल की तरफ से {festival.festival_name} की हार्दिक शुभकामनाएं! मां चामुंडा की कृपा से आपकी बुलेट की धड़कन सदा गूंजती रहे। ओरिजिनल स्पेयर पार्ट्स, एसेसरीज, सर्विस और मॉडिफिकेशन के लिए पधारें सानिध्य आर्केड, कलोल।"
        else:
            return f"Wishing all Royal Enfield riders a blessed and joyous {festival.festival_name} from Chamunda Auto Mobile Parts & Services, Kalol! Trust only genuine RE parts, accessories, expert service, and custom modification for your machine. May Maa Chamunda protect every mile. Ride with pride!"

    def generate_video(
        self,
        festival: FestivalInfo,
        poster_path: Path,
        lang: str = "hi",
        output_dir: Optional[Path] = None,
        brand_mode: Optional[str] = None,
    ) -> Path:
        """
        Renders a 1080x1920 vertical Reel/Story MP4 video with:
        - Dynamic multi-cut B-roll + safe-zone poster visual
        - Edge-TTS / gTTS neural voiceover + synchronized ASS highlight subtitles
        - Rotated background music with sidechain ducking and amix normalize=0
        - -14 LUFS / -1.0 dBTP / 48 kHz loudnorm mastering and -movflags +faststart
        """
        mode = self._effective_brand_mode(brand_mode)
        out_dir = output_dir or FESTIVAL_OUTPUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", festival.festival_name).lower().strip("_")

        video_filename = f"video_{festival.date_str}_{slug}_{lang}.mp4"
        final_video_path = out_dir / video_filename

        if final_video_path.exists() and final_video_path.stat().st_size > 50000:
            logger.info(f"⚡ Checkpoint found: Reusing existing festive video {final_video_path.name}")
            return final_video_path

        audio_path = out_dir / f"audio_{festival.date_str}_{slug}_{lang}.mp3"
        srt_path = out_dir / f"subs_{festival.date_str}_{slug}_{lang}.srt"
        ass_path = out_dir / f"subs_{festival.date_str}_{slug}_{lang}.ass"

        script_text = self._generate_video_script(festival, lang=lang, brand_mode=mode)

        # 1. Synthesize or reuse voiceover audio
        if audio_path.exists() and srt_path.exists() and audio_path.stat().st_size > 1000:
            logger.info(f"⚡ Checkpoint found: Reusing existing festive voiceover ({audio_path.name})")
        else:
            logger.info(f"🎙️ Generated festive voiceover script ({lang}): {script_text[:60]}...")
            voice = (
                "gu-IN-NiranjanNeural"
                if lang == "gu"
                else "hi-IN-MadhurNeural"
                if lang == "hi"
                else "en-US-ChristopherNeural"
            )
            logger.info(f"Synthesizing voiceover with {voice}...")
            self.audio_gen._generate_edge_tts(script_text, audio_path, srt_path, lang=lang)
            if not audio_path.exists() or audio_path.stat().st_size < 100:
                self.audio_gen._generate_gtts(script_text, audio_path, srt_path, lang=lang)

        # 2. Probe duration cleanly (no MoviePy dependency) & generate ASS highlight subtitles
        duration = _get_audio_duration_sec(audio_path) + 0.5
        create_word_highlight_ass(script_text, duration, ass_path, lang=lang)

        # 3. Rotate background music & configure -14 LUFS mastering
        music_file = _select_music_track(festival)
        has_music = music_file is not None and music_file.exists()
        target_lufs = float(getattr(config, "AUDIO_TARGET_LUFS", -14.0))
        true_peak = float(getattr(config, "AUDIO_TRUE_PEAK_DB", -1.0))
        sample_rate = int(getattr(config, "AUDIO_SAMPLE_RATE", 48000))
        loudnorm_filter = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11"

        logger.info(
            f"🎬 Assembling festive video ({duration:.1f}s, mode={mode}, "
            f"music={music_file.name if has_music else 'none'})..."
        )

        frames = self._generate_broll_frames(festival, poster_path, out_dir, slug, brand_mode=mode)
        if len(frames) >= 2:
            seg_dur = duration / len(frames)
            seg_frames = max(30, int((seg_dur + 0.25) * 30))
            input_args: List[str] = []
            vid_chains: List[str] = []
            concat_labels: List[str] = []
            for idx, frame in enumerate(frames):
                input_args.extend(["-loop", "1", "-t", f"{seg_dur:.2f}", "-i", str(frame.resolve())])
                zoom_step = "0.0009" if idx % 2 == 0 else "0.0007"
                vid_chains.append(
                    f"[{idx}:v]scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
                    f"zoompan=z='min(zoom+{zoom_step},1.10)':d={seg_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                    f"s={config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}:fps=30,setsar=1[v{idx}]"
                )
                concat_labels.append(f"[v{idx}]")

            audio_idx = len(frames)
            input_args.extend(["-i", str(audio_path.resolve())])
            video_graph = (
                f"{';'.join(vid_chains)};"
                f"{''.join(concat_labels)}concat=n={len(frames)}:v=1:a=0,"
                f"eq=contrast=1.08:brightness=0.01:saturation=1.12,"
                f"vignette=PI/5:mode=backward,noise=c1s=3:c0f=u+t,ass='{ass_path.name}'[v]"
            )
            if has_music and music_file:
                music_idx = len(frames) + 1
                input_args.extend(["-stream_loop", "-1", "-i", str(music_file.resolve())])
                filter_complex = (
                    f"{video_graph};"
                    f"[{music_idx}:a]volume=0.18[bgm];"
                    f"[bgm][{audio_idx}:a]sidechaincompress=threshold=0.08:ratio=8:attack=100:release=400[ducked_bgm];"
                    f"[ducked_bgm][{audio_idx}:a]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
                    f"{loudnorm_filter}[a]"
                )
            else:
                filter_complex = f"{video_graph};[{audio_idx}:a]{loudnorm_filter}[a]"

            cmd = [
                self.ffmpeg_bin, "-y",
                *input_args,
                "-filter_complex", filter_complex,
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "veryfast",
                "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                "-t", f"{duration:.2f}",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                "-shortest",
                str(final_video_path.resolve()),
            ]
        else:
            d_frames = max(30, int((duration + 0.5) * 30))
            cinematic_filter = (
                f"scale=2160:3840,"
                f"zoompan=z='min(zoom+0.0007,1.08)':d={d_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={config.VIDEO_WIDTH}x{config.VIDEO_HEIGHT}:fps=30,"
                f"eq=contrast=1.08:brightness=0.01:saturation=1.12,"
                f"vignette=PI/5:mode=backward,"
                f"noise=c1s=3:c0f=u+t"
            )
            subtitle_filter = f"{cinematic_filter},ass='{ass_path.name}'"

            if has_music and music_file:
                filter_complex = (
                    f"[0:v]{subtitle_filter}[v];"
                    f"[2:a]volume=0.18[bgm];"
                    f"[bgm][1:a]sidechaincompress=threshold=0.08:ratio=8:attack=100:release=400[ducked_bgm];"
                    f"[ducked_bgm][1:a]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
                    f"{loudnorm_filter}[a]"
                )
                cmd = [
                    self.ffmpeg_bin,
                    "-y",
                    "-loop", "1",
                    "-i", str(poster_path.resolve()),
                    "-i", str(audio_path.resolve()),
                    "-stream_loop", "-1",
                    "-i", str(music_file.resolve()),
                    "-filter_complex", filter_complex,
                    "-map", "[v]",
                    "-map", "[a]",
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-ar", str(sample_rate),
                    "-t", f"{duration:.2f}",
                    "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    "-shortest",
                    str(final_video_path.resolve()),
                ]
            else:
                cmd = [
                    self.ffmpeg_bin,
                    "-y",
                    "-loop", "1",
                    "-i", str(poster_path.resolve()),
                    "-i", str(audio_path.resolve()),
                    "-vf", subtitle_filter,
                    "-af", loudnorm_filter,
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-ar", str(sample_rate),
                    "-t", f"{duration:.2f}",
                    "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    str(final_video_path.resolve()),
                ]

        proc = subprocess.run(cmd, cwd=str(ass_path.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            logger.warning(
                f"Kinetic FFmpeg render error, falling back to safe render: "
                f"{proc.stderr.decode('utf-8', errors='ignore')[-300:]}"
            )
            fallback_sub_filter = f"scale={config.VIDEO_WIDTH}:{config.VIDEO_HEIGHT},ass='{ass_path.name}'"
            if has_music and music_file:
                fallback_complex = (
                    f"[0:v]{fallback_sub_filter}[v];"
                    f"[2:a]volume=0.18[bgm];"
                    f"[bgm][1:a]sidechaincompress=threshold=0.08:ratio=8:attack=100:release=400[ducked_bgm];"
                    f"[ducked_bgm][1:a]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
                    f"{loudnorm_filter}[a]"
                )
                cmd_fb = [
                    self.ffmpeg_bin, "-y", "-loop", "1", "-i", str(poster_path.resolve()),
                    "-i", str(audio_path.resolve()), "-stream_loop", "-1", "-i", str(music_file.resolve()),
                    "-filter_complex", fallback_complex, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                    "-t", f"{duration:.2f}", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", "-shortest",
                    str(final_video_path.resolve()),
                ]
            else:
                cmd_fb = [
                    self.ffmpeg_bin, "-y", "-loop", "1", "-i", str(poster_path.resolve()),
                    "-i", str(audio_path.resolve()), "-vf", fallback_sub_filter,
                    "-af", loudnorm_filter,
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                    "-t", f"{duration:.2f}", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    str(final_video_path.resolve()),
                ]
            subprocess.run(cmd_fb, cwd=str(ass_path.parent), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        logger.info(f"🎉 Mastered Festive Reel / Video ready: {final_video_path.name}")
        return final_video_path

    # --------------------------------------------------------------------------
    # 3. HOOK-FIRST SOCIAL CAPTION GENERATOR (<=5 HASHTAGS)
    # --------------------------------------------------------------------------
    def _build_hashtag_list(
        self,
        festival: FestivalInfo,
        social_mem: Dict[str, Any],
        mode: str,
        max_tags: int = HASHTAG_CAP_IG,
    ) -> List[str]:
        fest_clean = festival.festival_name.split("/")[0].split("(")[0].strip()
        fest_tag = re.sub(r"[^a-zA-Z0-9]+", "", fest_clean)
        tags: List[str] = []
        seen = set()

        def _add(raw_tag: str) -> None:
            t = str(raw_tag or "").strip()
            if not t:
                return
            if not t.startswith("#"):
                t = f"#{t.lstrip('#')}"
            t = re.sub(r"\s+", "", t)
            if t in ("#",) or t.lower() in {"#shorts", "#youtubeshorts", "#explore", "#reels", "#instagood"}:
                return
            if t.lower() not in seen and len(tags) < max_tags:
                seen.add(t.lower())
                tags.append(t)

        # Prioritize top analytics hashtags first so e.g. #BulletKalol stays inside top-5 slot!
        for extra in (social_mem.get("top_hashtags") or []):
            if mode == "growth" and any(k in str(extra).lower() for k in ("bullet", "enfield", "chamunda", "kalol")):
                continue
            _add(extra)

        if mode == "chamunda":
            defaults = [
                f"#{fest_tag}" if fest_tag else "",
                "#ChamundaAutomobile",
                "#RoyalEnfield",
                "#Kalol",
                "#GujaratBikers",
            ]
        else:
            safe_fest_tag = (
                f"#{fest_tag}"
                if fest_tag and not any(k in fest_tag.lower() for k in ("bullet", "enfield", "chamunda", "kalol"))
                else ""
            )
            defaults = [
                safe_fest_tag,
                "#GrowthMindset",
                "#DailyDiscipline",
                "#Stoicism",
                "#MorningReset",
            ]
        for d_tag in defaults:
            _add(d_tag)

        return tags[:max_tags]

    def generate_caption(
        self,
        festival: FestivalInfo,
        lang: str = "hi",
        platform: str = "instagram",
        brand_mode: Optional[str] = None,
    ) -> str:
        """
        Generates a hook-first, analytics-informed caption (<=5 hashtags on IG/FB,
        line 1 inside 125-char mobile fold, DM-share/save CTA, zero engagement-bait).
        Preserves Chamunda Automobile phone ("8490001582") & top hashtag in chamunda mode.
        """
        mode = self._effective_brand_mode(brand_mode)
        blessing = (
            festival.blessing_message_gu
            if lang == "gu"
            else festival.blessing_message_hi
            if lang == "hi"
            else festival.blessing_message_en
        )

        social_context, social_mem = self._get_social_analytics_context()
        evolved_hook = ""
        try:
            subject_desc = (
                "Chamunda Auto Mobile Parts & Services (Royal Enfield Only, Kalol Gujarat)"
                if mode == "chamunda"
                else "a calm Growth Mindset, Stoicism & Daily Discipline page"
            )
            prompt = (
                f"Write a crisp 1-line scroll-stopping hook (under 110 characters) in {lang.upper()} or English for "
                f"{subject_desc} on theme '{festival.festival_name}'. "
                f"{social_context}\n"
                "Rules: 100% family-safe, zero hashtags, no 'Comment YES' or 'Like if you agree', do not start with # or @."
            )
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=self.api_key, http_options=types.HttpOptions(timeout=15000.0))
            res, _ = call_gemini_resilient(
                client=client,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.75),
                preferred_model=self.model_name,
                tier="hydrogen",
                task_name="Social Adaptive Caption Hook",
            )
            cleaned = _strip_engagement_bait((res.text or "").strip().replace('"', ""))
            if 15 <= len(cleaned) <= 260:
                validate_family_safe(cleaned)
                evolved_hook = cleaned
        except Exception as e:
            logger.debug(f"Adaptive social caption hook fallback: {e}")

        # Hook MUST be line 1 (before fold / within 125 chars for FB "See more")
        raw_hook = evolved_hook or festival.hook_angle or festival.greeting_headline
        line_one_hook = _trim_hook_to_fold(raw_hook, max_chars=FB_HOOK_MAX_CHARS)

        selected_tags = self._build_hashtag_list(
            festival,
            social_mem,
            mode=mode,
            max_tags=0 if platform.lower() == "whatsapp" else HASHTAG_CAP_IG,
        )
        tag_str = " ".join(selected_tags)

        share_cta = festival.share_cta or (
            "Save this checklist before your next highway ride and share it with a fellow Royal Enfield rider."
            if mode == "chamunda"
            else "Save this reminder for your morning reset and pass it along to someone building discipline."
        )

        if mode == "chamunda":
            base_caption = (
                f"{line_one_hook}\n\n"
                f"🚩 {festival.greeting_headline} 🚩\n"
                f"{blessing}\n\n"
                f"{share_cta}\n\n"
                f"🏍️ CHAMUNDA (ચામુંડા)\n"
                f"ઓટો મોબાઇલ પાર્ટસ & સર્વિસ\n"
                f"★ SPECIALIZES EXCLUSIVELY IN ROYAL ENFIELD ★\n"
                f"• Bullet 350 • Classic 350 • Hunter • Meteor • Himalayan 450 • 650 Twins\n\n"
                f"📞 Contact: Hitesh: 8490001582 | Alpesh: 7874719139\n"
                f"📍 4, Sanidhya Arcade, Opp. Sindbad Hotel, Kalol - 382721"
            )
        else:
            tie_in = festival.mindset_tie_in or festival.significance
            base_caption = (
                f"{line_one_hook}\n\n"
                f"{festival.greeting_headline}\n"
                f"{blessing}\n\n"
                f"{tie_in}\n"
                f"{share_cta}"
            )

        raw_with_tags = f"{base_caption}\n\n{tag_str}".strip() if tag_str else base_caption.strip()

        adapted = _safe_adapt_caption(
            raw_with_tags,
            platform=platform,
            lang=lang,
            title="",
            hashtags=selected_tags,
            is_festival=True,
            include_ai_disclosure=True,
            is_photorealistic_ai=True,
            has_realistic_ai_audio=False,
            keep_contact=(mode == "chamunda"),
            brand_mode=mode,
            cta_goal="share_save",
        )
        final_caption = str(adapted.get("caption") or base_caption).strip()
        final_caption = _strip_engagement_bait(final_caption)

        # Ensure hashtags aren't dropped or duplicated beyond cap (<=5 for IG/FB)
        if platform.lower() != "whatsapp" and selected_tags:
            existing_tags = re.findall(r"#[A-Za-z0-9_]+", final_caption)
            if len(existing_tags) > HASHTAG_CAP_IG:
                # Strip all inline tags and append clean top-5 block
                body_only = re.sub(r"(?:\s*#[A-Za-z0-9_]+)+$", "", final_caption).strip()
                final_caption = f"{body_only}\n\n{tag_str}".strip()
            elif not existing_tags:
                final_caption = f"{final_caption}\n\n{tag_str}".strip()

        # Backward-compat guard in Chamunda mode: keep contact phone & top analytics hashtag intact
        if mode == "chamunda":
            if "8490001582" not in final_caption:
                final_caption = f"{final_caption}\n📞 Hitesh: 8490001582 | Alpesh: 7874719139".strip()
            top_mem_tags = social_mem.get("top_hashtags") or []
            if top_mem_tags and platform.lower() != "whatsapp":
                first_mem = str(top_mem_tags[0]).strip()
                if first_mem and not first_mem.startswith("#"):
                    first_mem = f"#{first_mem.lstrip('#')}"
                if first_mem and first_mem.lower() not in final_caption.lower():
                    final_caption = f"{final_caption} {first_mem}".strip()

        return final_caption.strip()
