"""
Cross-Platform Social Adaptation Engine (2025-2026 Standards).

Pure-Python module (zero mandatory third-party dependencies) that adapts copy,
hashtags, CTAs, URLs, AI disclosure metadata, and carousel slide decks for:
- youtube_shorts / youtube_long
- instagram_reels / instagram_stories / instagram_carousel
- facebook_reels / facebook_feed
- whatsapp_status

Enforces:
- Meta Dec 18, 2025 official Instagram 5-hashtag cap (+ generic spam removal)
- Facebook 125-char mobile "See more" hook cutoff & Dec 2025 external link penalty
- Meta engagement-bait filter (downranked comment/like/tag/share/watch bait)
- Cross-platform artifact stripping (#Shorts, #Reels, "Subscribe below", "Link in bio", URLs)
- Meta Dec 2, 2026 "AI info" disclosure policy for realistic AI visuals/audio
- WhatsApp Status India 15-30s / <=15MB / 0-hashtag concise copy rules
- Full Unicode support for English, Hindi (Devanagari), and Gujarati scripts
"""

from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

try:
    import config
except Exception:  # pragma: no cover - standalone fallback
    config = None  # type: ignore[assignment]


_DEFAULT_AI_POLICY_EFFECTIVE = "2026-12-02"
_DEFAULT_AI_DISCLOSURE = "Created with AI assistance (educational content)."

_FALLBACK_PLATFORM_SPECS: Dict[str, Dict[str, Any]] = {
    "youtube_shorts": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": {"x_min": 48, "x_max": 888, "y_min": 288, "y_max": 1248, "center_x": 468, "caption_y": 1080},
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "target_duration_sec": (28, 55),
        "recommend_max_sec": 180,
        "hard_max_sec": 180,
        "hook_chars": 58,
        "allow_links_in_caption": False,
        "links_in_first_comment": False,
        "ai_label_name": "Altered or synthetic content",
    },
    "youtube_long": {
        "width": 1920,
        "height": 1080,
        "ratio": "16:9",
        "safe_zone": {"top": 54, "bottom": 54, "left": 96, "right": 96},
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "target_duration_sec": (600, 960),
        "recommend_max_sec": 3600,
        "hard_max_sec": 43200,
        "hook_chars": 50,
        "allow_links_in_caption": True,
        "links_in_first_comment": False,
        "ai_label_name": "Altered or synthetic content",
    },
    "instagram_reels": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": {
            "top": 269,
            "bottom": 672,
            "left": 65,
            "right": 65,
            "x_min": 65,
            "x_max": 1015,
            "y_min": 269,
            "y_max": 1248,
            "center_x": 540,
            "caption_y": 1060,
        },
        "organic_safe_zone": {"top": 250, "bottom": 420, "left": 60, "right": 130},
        "grid_crop_y": (240, 1680),
        "feed_crop_y": (285, 1635),
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "target_duration_sec": (15, 60),
        "recommend_max_sec": 180,
        "hard_max_sec": 900,
        "hook_chars": 125,
        "allow_links_in_caption": False,
        "links_in_first_comment": True,
        "best_ist_windows": {
            "days": ["Tue", "Wed", "Thu"],
            "times": ["09:00", "12:00", "18:00", "19:00"],
            "stories_times": ["07:00-09:00", "20:00-22:00"],
        },
        "ai_label_name": "AI info",
    },
    "instagram_stories": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": {
            "top": 269,
            "bottom": 672,
            "left": 65,
            "right": 65,
            "x_min": 65,
            "x_max": 1015,
            "y_min": 269,
            "y_max": 1248,
        },
        "hashtag_max": 2,
        "hashtag_target": (0, 2),
        "target_duration_sec": (10, 15),
        "recommend_max_sec": 60,
        "hard_max_sec": 60,
        "hook_chars": 90,
        "allow_links_in_caption": False,
        "links_in_first_comment": False,
        "best_ist_windows": {
            "days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
            "times": ["07:00", "08:00", "20:00", "21:00"],
        },
        "ai_label_name": "AI info",
    },
    "instagram_carousel": {
        "width": 1080,
        "height": 1350,
        "ratio": "4:5",
        "safe_zone": {"top": 120, "bottom": 120, "left": 80, "right": 80},
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "optimal_slides": (4, 5),
        "deep_slides": (7, 10),
        "hook_chars": 125,
        "allow_links_in_caption": False,
        "links_in_first_comment": True,
        "best_ist_windows": {
            "days": ["Tue", "Wed", "Thu"],
            "times": ["09:00", "12:00", "18:00", "19:00"],
        },
        "ai_label_name": "AI info",
    },
    "facebook_reels": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": {
            "top": 269,
            "bottom": 672,
            "left": 65,
            "right": 65,
            "x_min": 65,
            "x_max": 1015,
            "y_min": 269,
            "y_max": 1248,
            "center_x": 540,
            "caption_y": 1040,
        },
        "grid_crop_y": (240, 1680),
        "feed_crop_y": (285, 1635),
        "hashtag_max": 5,
        "hashtag_target": (0, 3),
        "target_duration_sec": (20, 60),
        "recommend_max_sec": 90,
        "hard_max_sec": 14400,
        "hook_chars": 125,
        "allow_links_in_caption": False,
        "links_in_first_comment": True,
        "ai_label_name": "AI info",
    },
    "facebook_feed": {
        "width": 1080,
        "height": 1350,
        "ratio": "4:5",
        "safe_zone": {"top": 80, "bottom": 80, "left": 80, "right": 80},
        "hashtag_max": 5,
        "hashtag_target": (0, 2),
        "hook_chars": 125,
        "allow_links_in_caption": False,
        "links_in_first_comment": True,
        "ai_label_name": "AI info",
    },
    "whatsapp_status": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": {
            "top": 288,
            "bottom": 288,
            "left": 65,
            "right": 65,
            "x_min": 65,
            "x_max": 1015,
            "y_min": 288,
            "y_max": 1632,
        },
        "hashtag_max": 0,
        "hashtag_target": (0, 0),
        "target_duration_sec": (15, 30),
        "recommend_max_sec": 30,
        "hard_max_sec": 90,
        "max_mb": 15,
        "hook_chars": 140,
        "caption_max_chars": 140,
        "allow_links_in_caption": False,
        "links_in_first_comment": False,
        "best_ist_windows": {
            "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
            "times": ["06:30", "07:30", "08:30"],
        },
        "ai_label_name": "AI disclosure note",
    },
}

_PLATFORM_ALIASES: Dict[str, str] = {
    "yt": "youtube_shorts",
    "youtube": "youtube_long",
    "yt_shorts": "youtube_shorts",
    "youtube_short": "youtube_shorts",
    "shorts": "youtube_shorts",
    "yt_long": "youtube_long",
    "ig": "instagram_reels",
    "instagram": "instagram_reels",
    "ig_reel": "instagram_reels",
    "ig_reels": "instagram_reels",
    "instagram_reel": "instagram_reels",
    "ig_story": "instagram_stories",
    "ig_stories": "instagram_stories",
    "instagram_story": "instagram_stories",
    "ig_carousel": "instagram_carousel",
    "carousel": "instagram_carousel",
    "fb": "facebook_reels",
    "facebook": "facebook_reels",
    "fb_reel": "facebook_reels",
    "fb_reels": "facebook_reels",
    "facebook_reel": "facebook_reels",
    "fb_story": "facebook_reels",
    "fb_stories": "facebook_reels",
    "fb_feed": "facebook_feed",
    "facebook_post": "facebook_feed",
    "wa": "whatsapp_status",
    "whatsapp": "whatsapp_status",
    "wa_status": "whatsapp_status",
    "whatsapp_story": "whatsapp_status",
}

# Hashtag regex supporting ASCII, Devanagari (Hindi), and Gujarati scripts + combining marks
_HASHTAG_RE = re.compile(r"(?<!\w)#([\w\u0900-\u097F\u0A80-\u0AFF]+)", re.UNICODE)

# URL regex matching full URLs and common shorteners
_URL_RE = re.compile(
    r"(?i)\b(?:"
    r"https?://[^\s<>\"')\]}]+"
    r"|www\.[^\s<>\"')\]}]+"
    r"|(?:bit\.ly|tinyurl\.com|youtu\.be|t\.co|rb\.gy|is\.gd|goo\.gl|cutt\.ly|shorturl\.at)/[^\s<>\"')\]}]+"
    r")"
)

# Generic low-signal hashtags that add zero discovery reach under Meta 2025-2026 rules
_GENERIC_SPAM_TAGS = {
    "explore",
    "explorepage",
    "instagood",
    "instadaily",
    "fyp",
    "foryou",
    "foryoupage",
    "viral",
    "trending",
    "viralreels",
    "viralshorts",
    "viralvideo",
    "reels",
    "reelsinstagram",
    "reelsvideo",
    "reelsindia",
    "instareels",
    "igreels",
    "reelitfeelit",
    "trendingreels",
    "like4like",
    "follow4follow",
    "f4f",
    "l4l",
    "followforfollow",
    "followme",
    "follow",
    "like",
    "likes",
    "comment",
    "share",
    "photooftheday",
    "picoftheday",
    "love",
    "fb",
    "facebook",
    "instagram",
    "insta",
}

_YT_ONLY_TAGS = {"shorts", "short", "youtubeshorts", "ytshorts", "youtubeshort", "ytshort", "youtubevideo"}
_IG_ONLY_TAGS = {"reels", "instagramreels", "instareels", "igreels", "reelsinstagram", "reelitfeelit"}
_FB_ONLY_TAGS = {"facebookreels", "fbreels", "facebookvideo"}

# Cross-platform CTA / phrasing artifacts
_YT_CTA_PATTERNS = [
    (re.compile(r"(?im)^\s*(?:please\s+)?subscribe(?:\s+(?:below|now|to\s+(?:our|my|the)\s+channel))?(?:\s+and\s+(?:hit|press|click)\s+(?:the\s+)?bell(?:\s+icon)?)?[!.]*\s*$"), "subscribe_cta"),
    (re.compile(r"(?i)\b(?:please\s+)?subscribe(?:\s+(?:below|now|to\s+(?:our|my|the)\s+channel))?(?:\s+for\s+more)?[!.,]*"), "subscribe_cta"),
    (re.compile(r"(?i)\b(?:hit|press|tap|click)\s+(?:the\s+)?(?:notification\s+)?bell(?:\s+icon)?[!.,]*"), "bell_icon_cta"),
    (re.compile(r"(?i)\bsmash\s+(?:the\s+)?like\s+button[!.,]*"), "like_button_cta"),
    (re.compile(r"(?i)\blike\s*(?:,|&|and)\s*subscribe[!.,]*"), "like_subscribe_cta"),
]

_LINK_IN_BIO_PATTERNS = [
    (re.compile(r"(?i)\blink\s+in\s+(?:my\s+|our\s+|the\s+)?bio[!.,]*"), "link_in_bio"),
    (re.compile(r"(?i)\bcheck\s+(?:out\s+)?(?:the\s+)?link\s+in\s+(?:my\s+|our\s+|the\s+)?bio[!.,]*"), "link_in_bio"),
]

_WATERMARK_PATTERNS = [
    (re.compile(r"(?i)\b(?:made|edited|created)\s+(?:with|in|on)\s+capcut\b[!.,]*"), "watermark_warning:capcut"),
    (re.compile(r"(?i)\btiktok\s+watermark\b[!.,]*"), "watermark_warning:tiktok"),
    (re.compile(r"(?i)\b(?:made|created)\s+(?:with|in|on)\s+tiktok\b[!.,]*"), "watermark_warning:tiktok"),
    (re.compile(r"(?i)\bdownloaded\s+from\s+(?:tiktok|youtube|capcut|snaptik)\b[!.,]*"), "watermark_warning:third_party"),
]

# Meta-penalized engagement bait patterns (#28)
_ENGAGEMENT_BAIT_RULES: List[Tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"(?i)\b(?:comment|type|drop)\s+[\"']?(?:yes|no|1|2|amen|done|me|true|false|\u0939\u093e\u0901|\u0939\u093e|\u0ab9\u0abe)[\"']?(?:\s+(?:below|if\s+you\s+agree|in\s+the\s+comments?))?[!.,]*"),
        "comment_bait",
        "",
    ),
    (
        re.compile(r"(?i)\b(?:like|double[- ]?tap|heart)\s+if\s+you\s+agree[!.,]*"),
        "like_bait",
        "",
    ),
    (
        re.compile(r"(?i)\btag\s+(?:a\s+friend|\d+\s+friends?|someone\s+who\s+(?:needs|should\s+see)\s+this)[!.,]*"),
        "tag_bait",
        "",
    ),
    (
        re.compile(r"(?i)\bshare\s+(?:this\s+)?(?:with\s+\d+\s+friends?|to\s+unlock[^\n.!?]*)[!.,]*"),
        "share_bait",
        "",
    ),
    (
        re.compile(r"(?i)\breact\s+[^\n.!?]{1,20}\s+for\s+[^\n.!?]{1,25}(?:\s*[,/|]\s*[^\n.!?]{1,20}\s+for\s+[^\n.!?]{1,25})?[!.,]*"),
        "react_bait",
        "",
    ),
    (
        re.compile(r"(?i)\b(?:watch|wait|stay)\s+(?:until|till|for)\s+the\s+(?:very\s+)?end[!.,]*"),
        "watch_bait",
        "",
    ),
]

_CTAS: Dict[str, Dict[str, str]] = {
    "instagram": {
        "en": "Save this protocol for your next reset, and send it to someone building discipline in silence.",
        "hi": "इसे सेव करें और उस दोस्त को भेजें जो शांत रहकर अनुशासन बना रहा है।",
        "gu": "આ સેવ કરો અને એવા મિત્રને મોકલો જે શાંતિથી શિસ્ત બનાવી રહ્યો છે.",
    },
    "instagram_save": {
        "en": "Save this protocol before your next morning reset.",
        "hi": "अगली सुबह की शुरुआत से पहले इसे सेव कर लें।",
        "gu": "આવતી સવારની શરૂઆત પહેલાં આ સેવ કરી લો.",
    },
    "instagram_share": {
        "en": "Send this to someone who needs a calm reminder today.",
        "hi": "इसे उस व्यक्ति को भेजें जिसे आज इस शांत याद की ज़रूरत है।",
        "gu": "આ એ વ્યક્તિને મોકલો જેને આજે આ શાંત યાદની જરૂર છે.",
    },
    "facebook": {
        "en": "Which small habit has helped you stay steady the most?",
        "hi": "आपकी कौन-सी एक छोटी आदत आपको सबसे ज़्यादा स्थिर रखती है?",
        "gu": "તમારી કઈ એક નાની આદત તમને સૌથી વધુ સ્થિર રાખે છે?",
    },
    "festival_ig": {
        "en": "Save this greeting and send warm wishes to family and close friends.",
        "hi": "इस शुभकामना को सेव करें और परिवार व दोस्तों के साथ साझा करें।",
        "gu": "આ શુભેચ્છા સેવ કરો અને પરિવાર તથા મિત્રોને મોકલો.",
    },
    "festival_fb": {
        "en": "Which family tradition from this day do you cherish the most?",
        "hi": "इस पर्व की कौन-सी पारिवारिक परंपरा आपको सबसे प्यारी है?",
        "gu": "આ તહેવારની કઈ પારિવારિક પરંપરા તમને સૌથી વધુ ગમે છે?",
    },
}

_CAROUSEL_CTA_DEFAULTS: Dict[str, str] = {
    "en": "Save this deck for later and send it to a friend building daily discipline.",
    "hi": "इसे सेव करें और रोज़ाना अनुशासन बनाने वाले दोस्त को भेजें।",
    "gu": "આ સેવ કરો અને દરરોજ શિસ્ત બનાવતા મિત્રને મોકલો.",
}


def _normalize_platform(platform: str) -> str:
    """Normalizes platform aliases into canonical keys."""
    key = (platform or "instagram_reels").strip().lower().replace("-", "_").replace(" ", "_")
    return _PLATFORM_ALIASES.get(key, key)


def _normalize_lang(lang: str) -> str:
    """Normalizes language code to en / hi / gu."""
    l = (lang or "en").strip().lower()
    if l.startswith("hi"):
        return "hi"
    if l.startswith("gu"):
        return "gu"
    return "en"


def _dedupe_preserve(items: List[str]) -> List[str]:
    """Deduplicates strings preserving first-seen order."""
    seen = set()
    out: List[str] = []
    for item in items:
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _cleanup_spacing(text: str) -> str:
    """Normalizes whitespace and removes empty/orphan lines cleanly."""
    lines = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = re.sub(r"[ \t]{2,}", " ", raw_line).strip()
        cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
        lines.append(cleaned)
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _step_back_combining(text: str, idx: int) -> int:
    """Ensures a cut index never splits a Unicode base char from combining marks (HI/GU)."""
    idx = max(0, min(idx, len(text)))
    while idx > 0 and idx < len(text) and unicodedata.category(text[idx]).startswith("M"):
        idx -= 1
    return idx


def get_platform_spec(platform: str) -> Dict[str, Any]:
    """
    Returns a copy of the 2026 platform spec dictionary for the given platform.
    Supported canonical keys:
    youtube_shorts, youtube_long, instagram_reels, instagram_stories,
    instagram_carousel, facebook_reels, facebook_feed, whatsapp_status.
    """
    canonical = _normalize_platform(platform)
    specs_source = getattr(config, "SOCIAL_PLATFORM_SPECS", None) if config else None
    if isinstance(specs_source, dict) and canonical in specs_source:
        spec = copy.deepcopy(specs_source[canonical])
    elif canonical in _FALLBACK_PLATFORM_SPECS:
        spec = copy.deepcopy(_FALLBACK_PLATFORM_SPECS[canonical])
    else:
        spec = copy.deepcopy(_FALLBACK_PLATFORM_SPECS["instagram_reels"])
        canonical = "instagram_reels"
    spec["platform"] = canonical
    return spec


def truncate_word_safe(text: str, max_chars: int, suffix: str = "...") -> str:
    """
    Truncates text cleanly without slicing mid-word, mid-hashtag, or mid-combining-mark.
    Preserves full Devanagari/Gujarati grapheme integrity.
    """
    if max_chars <= 0:
        return ""
    cleaned = (text or "").strip()
    if len(cleaned) <= max_chars:
        return cleaned

    if len(suffix) >= max_chars:
        cut = _step_back_combining(cleaned, max_chars)
        return cleaned[:cut].rstrip()

    budget = max_chars - len(suffix)
    candidate = cleaned[:budget]

    # Prefer cutting at the last whitespace boundary if it keeps >= 40% of the budget
    last_ws = max(candidate.rfind(" "), candidate.rfind("\n"), candidate.rfind("\t"))
    if last_ws >= int(budget * 0.4):
        trimmed = candidate[:last_ws]
    else:
        # Avoid cutting inside a word/hashtag when possible
        if last_ws > 0:
            trimmed = candidate[:last_ws]
        else:
            cut = _step_back_combining(cleaned, budget)
            trimmed = cleaned[:cut]

    trimmed = trimmed.rstrip(" ,;:-–—|/\t\n")
    # Never leave a dangling lone '#' at the end
    trimmed = re.sub(r"\s*#$", "", trimmed).rstrip()
    if not trimmed:
        cut = _step_back_combining(cleaned, budget)
        trimmed = cleaned[:cut].rstrip()
    return f"{trimmed}{suffix}"


def _extract_urls(text: str) -> Tuple[str, List[str]]:
    """Extracts all external URLs / shorteners and removes them from text."""
    found: List[str] = []

    def _repl(match: re.Match[str]) -> str:
        raw_url = match.group(0).rstrip(".,;:!?)")
        if raw_url:
            found.append(raw_url)
        return ""

    cleaned = _URL_RE.sub(_repl, text)
    return cleaned, _dedupe_preserve(found)


def strip_cross_platform_artifacts(text: str, target_platform: str) -> Tuple[str, List[str]]:
    """
    Strips cross-platform leaks and artifacts inappropriate for `target_platform`:
    - #Shorts / #YouTubeShorts on non-YouTube platforms
    - #Reels / #InstaReels on non-Instagram platforms
    - #FacebookReels / #FBReels on non-Facebook platforms
    - "Subscribe below", bell-icon / smash-like CTAs on IG/FB/WA
    - "Link in bio" on FB/WA
    - Raw & shortened external URLs on IG/FB/WA
    - Third-party watermark mentions (emits watermark_warning:* flags)
    """
    canonical = _normalize_platform(target_platform)
    is_yt = canonical.startswith("youtube")
    is_ig = canonical.startswith("instagram")
    is_fb = canonical.startswith("facebook")
    is_wa = canonical.startswith("whatsapp")

    working = text or ""
    removed: List[str] = []

    # 1. Remove external URLs on IG/FB/WA before hashtag scanning (avoids #anchor confusion)
    if is_ig or is_fb or is_wa:
        working, urls = _extract_urls(working)
        for u in urls:
            removed.append(f"url:{u}")

    # 2. Remove watermark references and warn caller
    for pattern, label in _WATERMARK_PATTERNS:
        if pattern.search(working):
            working = pattern.sub("", working)
            removed.append(label)

    # 3. Remove YouTube-only CTAs on non-YouTube targets
    if not is_yt:
        for pattern, label in _YT_CTA_PATTERNS:
            if pattern.search(working):
                working = pattern.sub("", working)
                removed.append(label)

    # 4. Remove "Link in bio" on FB / WA
    if is_fb or is_wa:
        for pattern, label in _LINK_IN_BIO_PATTERNS:
            if pattern.search(working):
                working = pattern.sub("", working)
                removed.append(label)

    # 5. Strip platform-mismatched hashtags (and all hashtags on WA)
    def _tag_repl(match: re.Match[str]) -> str:
        raw_tag = match.group(0)
        tag_key = match.group(1).lower()
        if is_wa:
            removed.append(raw_tag)
            return ""
        if not is_yt and tag_key in _YT_ONLY_TAGS:
            removed.append(raw_tag)
            return ""
        if not is_ig and tag_key in _IG_ONLY_TAGS:
            removed.append(raw_tag)
            return ""
        if not is_fb and tag_key in _FB_ONLY_TAGS:
            removed.append(raw_tag)
            return ""
        return raw_tag

    working = _HASHTAG_RE.sub(_tag_repl, working)

    # Remove dangling empty parens/brackets left by stripped URLs or phrases
    working = re.sub(r"\(\s*\)|\[\s*\]", "", working)
    return _cleanup_spacing(working), _dedupe_preserve(removed)


def filter_engagement_bait(text: str) -> Tuple[str, List[str]]:
    """
    Detects and removes Meta-penalized engagement bait phrases:
    - "Comment YES" / "Comment 1" / "Comment AMEN"
    - "Like if you agree" / "Double tap if you agree"
    - "Tag a friend" / "Tag 3 friends"
    - "Share with 10 friends" / "Share to unlock"
    - "React ❤️ for A, 😮 for B"
    - "Watch until the end"
    Returns (cleaned_text, flagged_labels).
    """
    working = text or ""
    flagged: List[str] = []

    for pattern, label, replacement in _ENGAGEMENT_BAIT_RULES:
        if pattern.search(working):
            matches = pattern.findall(working)
            for m in matches:
                snippet = m.strip() if isinstance(m, str) else label
                flagged.append(f"{label}:{snippet}" if snippet else label)
            working = pattern.sub(replacement, working)

    return _cleanup_spacing(working), _dedupe_preserve(flagged)


def build_ai_disclosure_meta(
    is_photorealistic_ai: bool = False,
    has_realistic_ai_audio: bool = False,
    platform: str = "instagram",
) -> Dict[str, Any]:
    """
    Implements Meta's Dec 2, 2026 "AI info" labeling rule:
    Unlabeled realistic AI photos, videos, OR realistic-sounding audio become
    ineligible for recommendations on organic Instagram and Facebook.
    Stylized/cartoon/animated visuals without realistic AI audio do not require it.
    """
    canonical = _normalize_platform(platform)
    spec = get_platform_spec(canonical)
    is_meta = canonical.startswith("instagram") or canonical.startswith("facebook")
    policy_effective = getattr(config, "META_AI_LABEL_POLICY_EFFECTIVE", _DEFAULT_AI_POLICY_EFFECTIVE) if config else _DEFAULT_AI_POLICY_EFFECTIVE
    default_note = getattr(config, "META_DEFAULT_AI_DISCLOSURE", _DEFAULT_AI_DISCLOSURE) if config else _DEFAULT_AI_DISCLOSURE

    reasons: List[str] = []
    if is_photorealistic_ai:
        reasons.append("photorealistic_ai_visual")
    if has_realistic_ai_audio:
        reasons.append("realistic_ai_audio")

    required = bool(is_photorealistic_ai or has_realistic_ai_audio)
    eligible_without_label = not (is_meta and required)
    warning = ""
    if is_meta and required:
        warning = (
            f"Meta AI disclosure required (effective {policy_effective}): "
            "Apply 'AI info' label or content may be ineligible for recommendations."
        )

    return {
        "platform": canonical,
        "ai_disclosure_required": required,
        "is_photorealistic_ai": bool(is_photorealistic_ai),
        "has_realistic_ai_audio": bool(has_realistic_ai_audio),
        "label_name": spec.get("ai_label_name", "AI info"),
        "policy_effective": policy_effective,
        "note": default_note if required else "",
        "reasons": reasons,
        "eligible_without_label": eligible_without_label,
        "recommendation_warning": warning,
    }


def _trim_to_words(text: str, max_words: int = 20) -> str:
    """Keeps body slide text crisp (1 idea / 10-20 words per slide)."""
    words = (text or "").split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words]).rstrip(",;:") + "..."


def build_carousel_slides(
    title: str,
    points: List[str],
    cta: str = "",
    lang: str = "en",
    max_slides: int = 8,
) -> List[Dict[str, Any]]:
    """
    Builds Meta Graph API-safe 4:5 (1080x1350) carousel slide metadata dicts.
    - Slide 1: bold hook cover
    - Slides 2..N-1: 1 idea per slide, crisp 10-20 word body text
    - Final slide: Save + DM-Share CTA (localized EN/HI/GU default)
    """
    norm_lang = _normalize_lang(lang)
    spec = getattr(config, "CAROUSEL_API_SPEC", None) if config else None
    width = int(spec["width"]) if isinstance(spec, dict) and "width" in spec else 1080
    height = int(spec["height"]) if isinstance(spec, dict) and "height" in spec else 1350
    ratio = str(spec["ratio"]) if isinstance(spec, dict) and "ratio" in spec else "4:5"
    pad_x = int(spec["padding_x"]) if isinstance(spec, dict) and "padding_x" in spec else 80
    pad_y = int(spec["padding_y"]) if isinstance(spec, dict) and "padding_y" in spec else 120

    safe_max = max(3, min(int(max_slides or 8), 20))
    body_limit = safe_max - 2  # reserve Slide 1 (hook) + Final Slide (CTA)
    clean_points = [p.strip() for p in (points or []) if p and p.strip()][:body_limit]

    clean_title = (title or "Daily Discipline Protocol").strip()
    cta_text = (cta or "").strip() or _CAROUSEL_CTA_DEFAULTS.get(norm_lang, _CAROUSEL_CTA_DEFAULTS["en"])

    safe_box = {
        "x_min": pad_x,
        "x_max": width - pad_x,
        "y_min": pad_y,
        "y_max": height - pad_y,
        "w": width - (2 * pad_x),
        "h": height - (2 * pad_y),
    }

    slides: List[Dict[str, Any]] = [
        {
            "role": "hook",
            "headline": truncate_word_safe(clean_title, 70),
            "body": "",
            "width": width,
            "height": height,
            "ratio": ratio,
            "aspect_ratio": ratio,
            "padding_x": pad_x,
            "padding_y": pad_y,
            "safe_box": safe_box,
            "lang": norm_lang,
        }
    ]

    for idx, pt in enumerate(clean_points, 1):
        slides.append(
            {
                "role": "point",
                "headline": f"{idx}.",
                "body": _trim_to_words(pt, max_words=20),
                "width": width,
                "height": height,
                "ratio": ratio,
                "aspect_ratio": ratio,
                "padding_x": pad_x,
                "padding_y": pad_y,
                "safe_box": safe_box,
                "lang": norm_lang,
            }
        )

    slides.append(
        {
            "role": "cta",
            "headline": "Save & Share" if norm_lang == "en" else ("सेव और शेयर करें" if norm_lang == "hi" else "સેવ અને શેર કરો"),
            "body": truncate_word_safe(cta_text, 140),
            "width": width,
            "height": height,
            "ratio": ratio,
            "aspect_ratio": ratio,
            "padding_x": pad_x,
            "padding_y": pad_y,
            "safe_box": safe_box,
            "lang": norm_lang,
        }
    )

    total = len(slides)
    for i, slide in enumerate(slides, 1):
        slide["slide_number"] = i
        slide["total_slides"] = total

    return slides


def _clean_and_cap_hashtags(
    candidates: List[str],
    canonical_platform: str,
    max_tags: int,
) -> Tuple[List[str], List[str]]:
    """Normalizes, deduplicates, filters spam/wrong-platform tags, and caps count."""
    is_yt = canonical_platform.startswith("youtube")
    is_ig = canonical_platform.startswith("instagram")
    is_fb = canonical_platform.startswith("facebook")
    is_wa = canonical_platform.startswith("whatsapp")

    kept: List[str] = []
    removed: List[str] = []
    seen_lower = set()

    for raw in candidates:
        tag = (raw or "").strip()
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = f"#{tag}"
        # Extract valid Unicode tag body (strip trailing punctuation)
        m = _HASHTAG_RE.match(tag)
        if not m:
            removed.append(tag)
            continue
        body = m.group(1)
        body_lower = body.lower()
        normalized = f"#{body}"

        if is_wa:
            removed.append(normalized)
            continue
        if not is_yt and body_lower in _YT_ONLY_TAGS:
            removed.append(normalized)
            continue
        if not is_ig and body_lower in _IG_ONLY_TAGS:
            removed.append(normalized)
            continue
        if not is_fb and body_lower in _FB_ONLY_TAGS:
            removed.append(normalized)
            continue
        if (is_ig or is_fb) and body_lower in _GENERIC_SPAM_TAGS:
            removed.append(normalized)
            continue
        if body_lower in seen_lower:
            continue
        seen_lower.add(body_lower)
        kept.append(normalized)

    if max_tags <= 0:
        removed.extend(kept)
        return [], _dedupe_preserve(removed)

    if len(kept) > max_tags:
        removed.extend(kept[max_tags:])
        kept = kept[:max_tags]

    return kept, _dedupe_preserve(removed)


def _select_cta(
    canonical_platform: str,
    norm_lang: str,
    *,
    is_festival: bool = False,
    cta_goal: Optional[str] = None,
    body_lower: str = "",
) -> str:
    """Chooses a non-bait platform-aligned CTA in EN/HI/GU if none is already present."""
    goal = (cta_goal or "").strip().lower()
    if goal == "none":
        return ""

    if canonical_platform in ("instagram_reels", "instagram_carousel"):
        # Skip appending if body already carries a save/send/share prompt
        if any(k in body_lower for k in ("save this", "send this", "सेव करें", "भेजें", "સેવ કરો", "મોકલો")):
            return ""
        if is_festival:
            return _CTAS["festival_ig"].get(norm_lang, _CTAS["festival_ig"]["en"])
        if goal == "save":
            return _CTAS["instagram_save"].get(norm_lang, _CTAS["instagram_save"]["en"])
        if goal == "share":
            return _CTAS["instagram_share"].get(norm_lang, _CTAS["instagram_share"]["en"])
        return _CTAS["instagram"].get(norm_lang, _CTAS["instagram"]["en"])

    if canonical_platform in ("facebook_reels", "facebook_feed"):
        # Skip if body already ends with an open question
        if "?" in body_lower[-120:]:
            return ""
        if is_festival:
            return _CTAS["festival_fb"].get(norm_lang, _CTAS["festival_fb"]["en"])
        return _CTAS["facebook"].get(norm_lang, _CTAS["facebook"]["en"])

    return ""


def _strip_leading_mentions_and_tags(line: str) -> str:
    """Ensures line 1 never begins with '#' or '@' (Meta SEO hook rule)."""
    cleaned = line.strip()
    while cleaned and cleaned[0] in ("#", "@"):
        parts = cleaned.split(maxsplit=1)
        cleaned = parts[1].strip() if len(parts) > 1 else ""
    return cleaned


def adapt_caption(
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
    keep_contact: Optional[str] = None,
    brand_mode: Optional[str] = None,
    cta_goal: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Adapts raw title/caption/hashtags for the target platform under 2025-2026 rules.

    Returns dict with exact keys:
    - caption: str
    - hashtags: list[str]
    - first_comment: str
    - ai_disclosure_required: bool
    - ai_disclosure_note: str
    - warnings: list[str]
    - removed_artifacts: list[str]
    - hook_chars: int
    """
    canonical = _normalize_platform(platform)
    norm_lang = _normalize_lang(lang)
    spec = get_platform_spec(canonical)
    is_ig = canonical.startswith("instagram")
    is_fb = canonical.startswith("facebook")
    is_wa = canonical.startswith("whatsapp")
    is_yt = canonical.startswith("youtube")

    _ = brand_mode or (getattr(config, "SOCIAL_BRAND_MODE", "auto") if config else "auto")

    warnings: List[str] = []
    removed_artifacts: List[str] = []

    # 1. Extract URLs from raw_text and title first (so FB/IG links move cleanly to Comment 1)
    combined_source_urls: List[str] = []
    raw_no_urls = raw_text or ""
    title_no_urls = title or ""
    if not spec.get("allow_links_in_caption", False):
        title_no_urls, t_urls = _extract_urls(title_no_urls)
        raw_no_urls, r_urls = _extract_urls(raw_no_urls)
        combined_source_urls = _dedupe_preserve(t_urls + r_urls)
        if combined_source_urls:
            if is_wa:
                warnings.append("urls_removed_from_wa_status")
            else:
                warnings.append("urls_moved_to_first_comment")
            for u in combined_source_urls:
                removed_artifacts.append(f"url:{u}")

    # 2. Extract inline hashtags before stripping so legitimate niche tags can be curated
    inline_tags: List[str] = []
    for src in (title_no_urls, raw_no_urls):
        for m in _HASHTAG_RE.finditer(src):
            inline_tags.append(f"#{m.group(1)}")

    explicit_tags: List[str] = []
    if hashtags:
        for item in hashtags:
            if not item:
                continue
            # Support callers passing a whitespace-separated string inside a list element
            for piece in str(item).split():
                if piece.strip():
                    explicit_tags.append(piece.strip())

    # 3. Strip cross-platform artifacts & engagement bait from title and body
    clean_title, t_removed = strip_cross_platform_artifacts(title_no_urls, canonical)
    clean_body, b_removed = strip_cross_platform_artifacts(raw_no_urls, canonical)
    removed_artifacts.extend(t_removed)
    removed_artifacts.extend(b_removed)

    if is_ig or is_fb:
        clean_title, t_bait = filter_engagement_bait(clean_title)
        clean_body, b_bait = filter_engagement_bait(clean_body)
        if t_bait or b_bait:
            warnings.append("engagement_bait_removed")
            removed_artifacts.extend(t_bait)
            removed_artifacts.extend(b_bait)

    # Also remove inline hashtags from body text so they appear neatly in one capped block
    clean_title_no_tags = _cleanup_spacing(_HASHTAG_RE.sub("", clean_title))
    clean_body_no_tags = _cleanup_spacing(_HASHTAG_RE.sub("", clean_body))

    # Avoid duplicating contact string prematurely if we re-append verbatim at end
    contact_str = (keep_contact or "").strip()

    # Emit watermark warnings explicitly in warnings list
    for art in removed_artifacts:
        if art.startswith("watermark_warning:") and art not in warnings:
            warnings.append(art)

    # 4. Curate & cap hashtags per platform
    if canonical in ("facebook_reels",):
        effective_tag_cap = 3  # Target 0-3 clean tags on FB (hard cap <=5)
    elif canonical in ("facebook_feed",):
        effective_tag_cap = 2  # Target 0-2 clean tags on FB Feed
    else:
        effective_tag_cap = int(spec.get("hashtag_max", 5))

    final_tags, dropped_tags = _clean_and_cap_hashtags(
        explicit_tags + inline_tags,
        canonical,
        effective_tag_cap,
    )
    removed_artifacts.extend(dropped_tags)
    if len(explicit_tags) + len(inline_tags) > len(final_tags) and dropped_tags:
        if is_wa:
            warnings.append("hashtags_removed_for_wa_status")
        elif is_ig and len(_dedupe_preserve(explicit_tags + inline_tags)) > effective_tag_cap:
            warnings.append("hashtags_capped_to_5")
        elif is_fb and len(_dedupe_preserve(explicit_tags + inline_tags)) > effective_tag_cap:
            warnings.append(f"hashtags_capped_to_{effective_tag_cap}")

    # 5. Build hook line (line 1) and body paragraphs
    hook_limit = int(spec.get("hook_chars", 125))
    body_lines = [ln.strip() for ln in clean_body_no_tags.split("\n") if ln.strip()]

    hook_line = ""
    remaining_lines: List[str] = []

    if clean_title_no_tags:
        hook_line = _strip_leading_mentions_and_tags(clean_title_no_tags)
        # Drop duplicate first body line if it repeats the title verbatim
        if body_lines and body_lines[0].lower().rstrip(".!?") == hook_line.lower().rstrip(".!?"):
            remaining_lines = body_lines[1:]
        elif body_lines and body_lines[0].lower().startswith(hook_line.lower()[:30]) and len(hook_line) > 15:
            remaining_lines = body_lines[1:]
        else:
            remaining_lines = body_lines
    elif body_lines:
        hook_line = _strip_leading_mentions_and_tags(body_lines[0])
        remaining_lines = body_lines[1:]

    # Ensure line 1 never exceeds FB 125-char "See more" cutoff (and stays crisp everywhere)
    if is_fb and len(hook_line) > 125:
        hook_line = truncate_word_safe(hook_line, 125)
        warnings.append("fb_hook_truncated_to_125_chars")
    elif is_ig and len(hook_line) > hook_limit:
        hook_line = truncate_word_safe(hook_line, hook_limit)

    # 6. Build AI disclosure metadata (Meta Dec 2, 2026 "AI info" rule)
    ai_meta = build_ai_disclosure_meta(
        is_photorealistic_ai=is_photorealistic_ai,
        has_realistic_ai_audio=has_realistic_ai_audio,
        platform=canonical,
    )
    ai_disclosure_required = bool(ai_meta["ai_disclosure_required"])
    ai_note = ai_meta["note"] or (
        getattr(config, "META_DEFAULT_AI_DISCLOSURE", _DEFAULT_AI_DISCLOSURE)
        if (config and include_ai_disclosure)
        else (_DEFAULT_AI_DISCLOSURE if include_ai_disclosure else "")
    )
    if ai_meta["recommendation_warning"]:
        warnings.append(ai_meta["recommendation_warning"])

    # 7. Assemble final caption per platform
    first_comment = ""
    if combined_source_urls and spec.get("links_in_first_comment", False):
        first_comment = "Links mentioned:\n" + "\n".join(combined_source_urls)

    if is_wa:
        # WhatsApp Status: ultra-concise 1-2 crisp lines, <=140 chars target, 0 hashtags
        wa_target = int(spec.get("caption_max_chars", 140))
        wa_lines: List[str] = []
        if hook_line:
            wa_lines.append(hook_line)
        if remaining_lines:
            # Take at most 1 short supporting line if it helps convey the core message
            second = remaining_lines[0]
            if second and second.lower() != hook_line.lower():
                wa_lines.append(second)

        wa_core = "\n".join(wa_lines[:2]).strip()
        if contact_str and contact_str not in wa_core:
            avail = wa_target - len(contact_str) - 1
            if avail >= 30:
                wa_core = truncate_word_safe(wa_core, avail) if len(wa_core) > avail else wa_core
                final_caption = f"{wa_core}\n{contact_str}".strip()
            else:
                wa_core = truncate_word_safe(wa_core, wa_target) if len(wa_core) > wa_target else wa_core
                final_caption = f"{wa_core}\n{contact_str}".strip()
                warnings.append("wa_status_exceeds_140_chars_with_contact")
        else:
            if len(wa_core) > wa_target:
                wa_core = truncate_word_safe(wa_core, wa_target)
                warnings.append("wa_status_truncated_to_140_chars")
            final_caption = wa_core
    else:
        sections: List[str] = []
        if hook_line:
            sections.append(hook_line)
        if remaining_lines:
            sections.append("\n".join(remaining_lines))

        body_so_far = "\n\n".join(sections).lower()
        cta_line = _select_cta(
            canonical,
            norm_lang,
            is_festival=is_festival,
            cta_goal=cta_goal,
            body_lower=body_so_far,
        )
        if cta_line:
            sections.append(cta_line)

        if contact_str and contact_str not in "\n".join(sections):
            sections.append(contact_str)

        if include_ai_disclosure and ai_note:
            if ai_note.lower() not in "\n".join(sections).lower():
                sections.append(ai_note)

        if final_tags and not (is_yt and canonical == "youtube_long" and len(final_tags) == 0):
            sections.append(" ".join(final_tags))

        final_caption = "\n\n".join(s for s in sections if s and s.strip()).strip()

    # Final safety guard: ensure keep_contact is always present verbatim when passed
    if contact_str and contact_str not in final_caption:
        final_caption = f"{final_caption}\n{contact_str}".strip()

    hook_chars = len(final_caption.split("\n", 1)[0]) if final_caption else 0

    return {
        "caption": final_caption,
        "hashtags": final_tags,
        "first_comment": first_comment,
        "ai_disclosure_required": ai_disclosure_required,
        "ai_disclosure_note": ai_note,
        "warnings": _dedupe_preserve(warnings),
        "removed_artifacts": _dedupe_preserve(removed_artifacts),
        "hook_chars": hook_chars,
    }
