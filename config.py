import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*_args, **_kwargs):  # type: ignore[misc]
        return False

# Base directory
BASE_DIR = Path(__file__).resolve().parent

# Load .env file
load_dotenv(BASE_DIR / ".env")

# API Keys & Secrets (Supports multiple fallback keys for high-availability quota failover)
raw_gemini_keys = os.getenv("GEMINI_API_KEYS", os.getenv("GEMINI_API_KEY", ""))
GEMINI_API_KEYS = [k.strip() for k in raw_gemini_keys.split(",") if k.strip()]
for idx in range(1, 10):
    extra_k = os.getenv(f"GEMINI_API_KEY_{idx}", "").strip()
    if extra_k and extra_k not in GEMINI_API_KEYS:
        GEMINI_API_KEYS.append(extra_k)

GEMINI_API_KEY = GEMINI_API_KEYS[0] if GEMINI_API_KEYS else ""

# Autonomous Dynamic Model Resolver (Auto-upgrades to latest Gemini model, e.g. Gemini 4 Hydrogen, and respects user overrides)
try:
    from growth.model_resolver import (
        get_latest_gemini_model,
        get_candidate_models,
        set_runtime_model,
        get_runtime_model,
        call_gemini_resilient,
    )
    GEMINI_MODEL = get_latest_gemini_model(fallback=os.getenv("GEMINI_MODEL", "gemini-4-hydrogen"))
except Exception:
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")


def set_active_model(model_name: str) -> None:
    """Sets the active model dynamically for user override across both agents."""
    global GEMINI_MODEL
    GEMINI_MODEL = model_name
    try:
        from growth.model_resolver import set_runtime_model
        set_runtime_model(model_name)
    except Exception:
        pass

GEMINI_IMAGEN_MODEL = os.getenv("GEMINI_IMAGEN_MODEL", "imagen-3.0-generate-002")

# YouTube API Configuration
YOUTUBE_CLIENT_SECRET_FILE = os.getenv(
    "YOUTUBE_CLIENT_SECRET_FILE", str(BASE_DIR / "client_secret.json")
)
YOUTUBE_TOKEN_FILE = os.getenv("YOUTUBE_TOKEN_FILE", str(BASE_DIR / "token.json"))
YOUTUBE_PRIVACY_STATUS = os.getenv("YOUTUBE_PRIVACY_STATUS", "unlisted")  # public, private, unlisted

# Content Niche / Channel Strategy
DEFAULT_NICHE = os.getenv(
    "DEFAULT_NICHE",
    "High-Performance Growth Mindset, Stoicism, Health & Fitness Science, Mental Resilience, and Peak Daily Discipline (Strictly All-Ages & Family-Friendly)",
)
DEFAULT_CATEGORY_ID = os.getenv("YOUTUBE_CATEGORY_ID", "27")  # 27: Education, 26: Howto/Fitness, 22: People & Blogs
DAILY_UPLOAD_TIME = os.getenv("DAILY_UPLOAD_TIME", "23:30")  # HH:MM format for YouTube (Sharp 11:30 PM IST)
SOCIAL_DAILY_UPLOAD_TIME = os.getenv("SOCIAL_DAILY_UPLOAD_TIME", "23:30")  # Sharp 11:30 PM format for Social Stories (IG, FB, WA)
DAILY_CLEANER_TIME = os.getenv("DAILY_CLEANER_TIME", "23:55")  # HH:MM format for daily stuck video cleaner (Runs after uploads)
AUTORUN_ON_STARTUP = os.getenv("AUTORUN_ON_STARTUP", "true").lower() in ("1", "true", "yes")  # Automatically execute on startup (YouTube then Social)
AUTORUN_INTERVAL_HOURS = int(os.getenv("AUTORUN_INTERVAL_HOURS", "0"))  # 0 = disabled (startup-only trigger, recurring interval stopped)
SOCIAL_DAILY_POST_LIMIT = int(os.getenv("SOCIAL_DAILY_POST_LIMIT", "3"))  # Maximum social runs per day
YOUTUBE_DAILY_RUN_LIMIT = int(os.getenv("YOUTUBE_DAILY_RUN_LIMIT", "3"))  # Maximum YouTube runs per day (accommodates 8-hour interval: 24/8 = 3)

# GitHub Actions Cloud Dispatch Configuration (Zero-delay sharp dispatch)
DISPATCH_TO_GITHUB_ACTIONS = os.getenv("DISPATCH_TO_GITHUB_ACTIONS", "true").lower() in ("1", "true", "yes")
GITHUB_REPO = os.getenv("GITHUB_REPO", "thakoralpesh3/youtube-agent")
GITHUB_YOUTUBE_WORKFLOW = os.getenv("GITHUB_YOUTUBE_WORKFLOW", "daily_youtube_agent.yml")
GITHUB_SOCIAL_WORKFLOW = os.getenv("GITHUB_SOCIAL_WORKFLOW", "daily_social_agent.yml")

# Strict Content Safety & Age Appropriateness Policy (Under-18 Safe / All-Ages Family Friendly)
STRICT_NO_18_PLUS = True
MAX_AGE_RATING = "ALL_AGES"
PROHIBIT_SEXY_CONTENT = True
PROHIBIT_NUDE_CONTENT = True
PROHIBIT_PORN_CONTENT = True
PROHIBIT_18_PLUS_CONTENT = True
ENFORCE_MODEST_CLOTHING = True

SAFETY_GUARDRAILS = (
    "CRITICAL ZERO-TOLERANCE SAFETY POLICY (NO 18+, NO NUDE, NO PORN, NO SEXY CONTENT):\n"
    "- STRICTLY FORBIDDEN: Any nude, naked, semi-nude, topless, or bottomless imagery.\n"
    "- STRICTLY FORBIDDEN: Any porn, pornography, erotica, xxx, nsfw, or sexually suggestive themes.\n"
    "- STRICTLY FORBIDDEN: Any sexy, sensual, provocative, seductive, or erotic content, poses, or attire.\n"
    "- STRICTLY FORBIDDEN: Any swimwear, bikini, lingerie, underwear, revealing cleavage, bare chest, or shirtless human figures.\n"
    "- MANDATORY: All human figures must be fully clothed in modest attire (running jackets, tracksuits, modest sportswear with NO exposed skin/torso).\n"
    "- MANDATORY: Prefer majestic wildlife (eagles, lions, wolves, horses, falcons) and powerful living nature (mountains, redwood forests, oceans).\n"
    "- STRICTLY FORBIDDEN: Any violence, gore, weapons, alcohol, tobacco, vaping, drugs, gambling, or adult language.\n"
    "- MANDATORY: All content (topics, scripts, visual prompts, narrations, captions, and hashtags) MUST be 100% wholesome, inspiring, educational, clean, and safe for all viewers of all ages (G/PG rating)."
)

# Curated High-Performance Content Pillars (Discipline, Fitness, Mindset, Health, Living Organisms & Nature's Laws)
DEFAULT_CONTENT_PILLARS = [
    "Why discipline always beats motivation: The neuroscience of willpower",
    "How to rebuild your dopamine receptors and eliminate chronic brain fog",
    "The Eagle's Vision: How apex predators lock onto goals and ignore storm clouds",
    "The 3 non-negotiable morning habits of elite high performers",
    "The Wolfpack Discipline: Relentless endurance and loyalty to personal standards",
    "The brutal truth about fat loss and muscle hypertrophy science",
    "Stoic psychological rules for staying unshakeable under pressure",
    "Bamboo Resilience: Why bending in the storm beats rigid resistance (Antifragility in Nature)",
    "The sleep and circadian rhythm protocol for 2x energy and recovery",
    "How the 1% rule and micro-habits compound into unstoppable momentum",
    "Cortisol, stress, and chronic fatigue: How modern life drains your energy",
    "The Lion's Presence: Silent authority, calm power, and predatory focus",
    "The biological benefits of cold exposure, heat shock proteins, and fasting",
    "How to master deep work and get 8 hours of productive output in 3 hours",
    "Deep Roots of the Ancient Oak: Building unshakeable character in chaotic environments",
]

# Voice / TTS Settings
TTS_VOICE = os.getenv("TTS_VOICE", "en-US-ChristopherNeural")  # high quality Edge-TTS neural voice
TTS_RATE = os.getenv("TTS_RATE", "+0%")

# Video Assembly Specs
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30

# Directories
OUTPUT_DIR = BASE_DIR / "output"
ASSETS_DIR = BASE_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
MUSIC_DIR = ASSETS_DIR / "music"
SFX_DIR = ASSETS_DIR / "sfx"
VOICE_PROFILE_PATH = BASE_DIR / "templates" / "voice.md"
SOCIAL_TRACKER_FILE = OUTPUT_DIR / "social_daily_tracker.json"
YOUTUBE_TRACKER_FILE = OUTPUT_DIR / "youtube_daily_tracker.json"
YOUTUBE_CLEANER_TRACKER_FILE = OUTPUT_DIR / "youtube_cleaner_tracker.json"

# 2026 Content Generation, Packaging & Audio Standards (from Shorts/Long-form research)
SHORTS_SAFE_ZONE = {
    "x_min": 48,
    "x_max": 888,
    "y_min": 288,
    "y_max": 1248,
    "center_x": 468,
    "caption_y": 1080,
}
SHORTS_TARGET_DURATION_SEC = (28, 55)
SHORTS_MAX_SAFE_DURATION_SEC = 58  # Stay under 60s to avoid global Content ID block rule
LONG_TARGET_DURATION_MIN = (10, 16)
LONG_TITLE_CHAR_RANGE = (30, 50)
SHORTS_TITLE_MAX_CHARS = 58

AUDIO_TARGET_LUFS = -14.0
AUDIO_TRUE_PEAK_DB = -1.0
AUDIO_SAMPLE_RATE = 48000
SHORTS_TTS_RATE_BY_LANG = {"en": "+8%", "hi": "+3%", "gu": "+2%"}
LONG_TTS_RATE = "+0%"

# 7 Rotating Narrative Archetypes (anti-template variety for Inauthentic Content compliance)
ANTI_TEMPLATE_ARCHETYPES = [
    "Historical Parable",
    "Contrarian Myth-Bust",
    "Protocol Breakdown",
    "Nature/Wildlife Parallel",
    "Tier/Ranking",
    "Rule List",
    "Couplet + Everyday Case",
]

# 2026 YouTube AI / Inauthentic Content Policy Guardrails
AI_POLICY_GUARDRAILS = (
    "2026 YOUTUBE AI & INAUTHENTIC CONTENT COMPLIANCE:\n"
    "- Frame neuroscience, health, fitness, and discipline topics as educational research summaries citing published concepts/mechanisms/philosophers.\n"
    "- NEVER impersonate a doctor, therapist, licensed coach, or fake human expert giving medical, legal, financial, or personal diagnoses.\n"
    "- Deliver an original, distinct angle and concrete insight on every run (no generic interchangeable quote slideshows).\n"
    "- Rotate narrative archetypes, hook formulas, visual layouts, and music moods across runs to avoid mass-produced identical templates.\n"
    "- Include a concise disclosure note whenever photorealistic AI visuals or AI-generated music assets are used."
)

DEFAULT_DISCLOSURE_LINE = (
    "Note: Some visuals or background audio may include AI-generated elements. "
    "Educational commentary only — not medical advice."
)

# Default font path
DEFAULT_FONT_PATH = FONTS_DIR / "Montserrat-Variable.ttf"
if not DEFAULT_FONT_PATH.exists():
    # Fallback to LiberationSans if custom font not found
    DEFAULT_FONT_PATH = Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")

# Ordered multilingual caption/thumbnail font candidates (custom assets -> Noto/Mukta -> installed system fallbacks)
CAPTION_FONT_CANDIDATES = {
    "en": [
        FONTS_DIR / "Anton-Regular.ttf",
        FONTS_DIR / "Montserrat-Black.ttf",
        FONTS_DIR / "Montserrat-ExtraBold.ttf",
        FONTS_DIR / "Montserrat-Bold.ttf",
        FONTS_DIR / "Montserrat-Variable.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
    ],
    "hi": [
        FONTS_DIR / "NotoSansDevanagari-ExtraBold.ttf",
        FONTS_DIR / "NotoSansDevanagari-Bold.ttf",
        FONTS_DIR / "Mukta-ExtraBold.ttf",
        FONTS_DIR / "Mukta-Bold.ttf",
        FONTS_DIR / "AnekDevanagari-Bold.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"),
        Path("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ],
    "gu": [
        FONTS_DIR / "NotoSansGujarati-Bold.ttf",
        FONTS_DIR / "NotoSansGujarati-Black.ttf",
        FONTS_DIR / "Mukta-ExtraBold.ttf",
        FONTS_DIR / "Mukta-Bold.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSansGujarati-Bold.ttf"),
        Path("/usr/share/fonts/truetype/lohit-gujarati/Lohit-Gujarati.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ],
}

# Ensure required directories exist
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
FONTS_DIR.mkdir(parents=True, exist_ok=True)
MUSIC_DIR.mkdir(parents=True, exist_ok=True)
SFX_DIR.mkdir(parents=True, exist_ok=True)

# Online Web Control Center & Remote Access
WEB_SERVER_HOST = os.getenv("WEB_SERVER_HOST", "0.0.0.0")
WEB_SERVER_PORT = int(os.getenv("WEB_SERVER_PORT", "8085"))
# SECURITY WARNING: Always override DASHBOARD_PASSWORD via environment variable or .env in production.
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "chamunda2026")

# Optional Telegram Remote Control Bot
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# WhatsApp Failure Alerts & Notifications
ENABLE_WHATSAPP_ALERTS = os.getenv("ENABLE_WHATSAPP_ALERTS", "true").lower() in ("1", "true", "yes")
WHATSAPP_TARGET_PHONE = os.getenv("WHATSAPP_TARGET_PHONE", "").strip()
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", os.getenv("META_ACCESS_TOKEN", "")).strip()
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
CALLMEBOT_PHONE = os.getenv("CALLMEBOT_PHONE", "").strip()
CALLMEBOT_APIKEY = os.getenv("CALLMEBOT_APIKEY", "").strip()

# Attempt loading target phone from social_credentials.json if missing in .env
if not WHATSAPP_TARGET_PHONE:
    try:
        import json
        _sc_file = BASE_DIR / "social_credentials.json"
        if _sc_file.exists():
            _sc_data = json.loads(_sc_file.read_text(encoding="utf-8"))
            WHATSAPP_TARGET_PHONE = _sc_data.get("whatsapp", {}).get("target_phone", "").strip()
            if not WHATSAPP_TOKEN:
                WHATSAPP_TOKEN = _sc_data.get("whatsapp", {}).get("token", "").strip()
            if not WHATSAPP_PHONE_NUMBER_ID:
                WHATSAPP_PHONE_NUMBER_ID = _sc_data.get("whatsapp", {}).get("phone_number_id", "").strip()
    except Exception:
        pass


# ==============================================================================
# 2026 Meta / Cross-Platform Social Specifications & Policy Constants
# ==============================================================================
META_GRAPH_API_VERSION = os.getenv("META_GRAPH_API_VERSION", "v21.0")
META_AI_LABEL_POLICY_EFFECTIVE = "2026-12-02"
META_DEFAULT_AI_DISCLOSURE = "Created with AI assistance (educational content)."

# Brand mode: "chamunda" | "growth" | "auto"
SOCIAL_BRAND_MODE = os.getenv("SOCIAL_BRAND_MODE", "auto").strip().lower() or "auto"

# Official Meta March 2026 unified 9:16 safe zones (1080x1920)
IG_REELS_SAFE_ZONE = {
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
}
IG_REELS_ORGANIC_SAFE_ZONE = {
    "top": 250,
    "bottom": 420,
    "left": 60,
    "right": 130,
}
FB_REELS_SAFE_ZONE = {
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
}
STORIES_SAFE_ZONE = {
    "top": 269,
    "bottom": 672,
    "left": 65,
    "right": 65,
    "x_min": 65,
    "x_max": 1015,
    "y_min": 269,
    "y_max": 1248,
}
WA_STATUS_SAFE_ZONE = {
    "top": 288,
    "bottom": 288,
    "left": 65,
    "right": 65,
    "x_min": 65,
    "x_max": 1015,
    "y_min": 288,
    "y_max": 1632,
}
# Intersection of YT Shorts + IG Reels + FB Reels/Stories (1080x1920)
UNIVERSAL_VERTICAL_SAFE_BOX = {
    "x_min": 65,
    "x_max": 888,
    "y_min": 288,
    "y_max": 1248,
    "w": 823,
    "h": 960,
}

# Instagram 2025-2026 profile grid (3:4) & in-feed (4:5) vertical crop bounds
IG_GRID_3X4_CROP_Y = (240, 1680)
IG_FEED_4X5_CROP_Y = (285, 1635)

# Meta Graph API carousel spec (4:5 mandatory for API schedulers; 3:4 is in-app only)
CAROUSEL_API_SPEC = {
    "width": 1080,
    "height": 1350,
    "ratio": "4:5",
    "padding_x": 80,
    "padding_y": 120,
    "optimal_slides": (4, 5),
    "deep_slides": (7, 10),
}

# Unified per-platform specs (caps, durations, safe zones, IST posting windows)
SOCIAL_PLATFORM_SPECS = {
    "youtube_shorts": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": SHORTS_SAFE_ZONE,
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "target_duration_sec": SHORTS_TARGET_DURATION_SEC,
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
        "safe_zone": IG_REELS_SAFE_ZONE,
        "organic_safe_zone": IG_REELS_ORGANIC_SAFE_ZONE,
        "grid_crop_y": IG_GRID_3X4_CROP_Y,
        "feed_crop_y": IG_FEED_4X5_CROP_Y,
        "hashtag_max": 5,  # Official Dec 18, 2025 Meta cap
        "hashtag_target": (3, 5),
        "target_duration_sec": (15, 60),
        "recommend_max_sec": 180,  # >3m loses ~50% non-follower reach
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
        "safe_zone": STORIES_SAFE_ZONE,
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
        "width": CAROUSEL_API_SPEC["width"],
        "height": CAROUSEL_API_SPEC["height"],
        "ratio": CAROUSEL_API_SPEC["ratio"],
        "safe_zone": {
            "top": CAROUSEL_API_SPEC["padding_y"],
            "bottom": CAROUSEL_API_SPEC["padding_y"],
            "left": CAROUSEL_API_SPEC["padding_x"],
            "right": CAROUSEL_API_SPEC["padding_x"],
        },
        "hashtag_max": 5,
        "hashtag_target": (3, 5),
        "optimal_slides": CAROUSEL_API_SPEC["optimal_slides"],
        "deep_slides": CAROUSEL_API_SPEC["deep_slides"],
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
        "safe_zone": FB_REELS_SAFE_ZONE,
        "grid_crop_y": IG_GRID_3X4_CROP_Y,
        "feed_crop_y": IG_FEED_4X5_CROP_Y,
        "hashtag_max": 5,
        "hashtag_target": (0, 3),
        "target_duration_sec": (20, 60),
        "recommend_max_sec": 90,
        "hard_max_sec": 14400,
        "hook_chars": 125,  # Mobile "See more" cutoff
        "allow_links_in_caption": False,  # Dec 2025 external link penalty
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
        "hook_chars": 125,  # Mobile "See more" cutoff
        "allow_links_in_caption": False,
        "links_in_first_comment": True,
        "ai_label_name": "AI info",
    },
    "whatsapp_status": {
        "width": 1080,
        "height": 1920,
        "ratio": "9:16",
        "safe_zone": WA_STATUS_SAFE_ZONE,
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

# ==============================================================================
# Complete YouTube Studio Upload-Page Defaults (Data API v3)
# ==============================================================================
YOUTUBE_DEFAULT_LANGUAGE = os.getenv("YOUTUBE_DEFAULT_LANGUAGE", "en").strip() or "en"
YOUTUBE_LICENSE = os.getenv("YOUTUBE_LICENSE", "youtube").strip() or "youtube"  # "youtube" or "creativeCommon"
YOUTUBE_EMBEDDABLE = os.getenv("YOUTUBE_EMBEDDABLE", "true").lower() in ("1", "true", "yes")
YOUTUBE_PUBLIC_STATS_VIEWABLE = os.getenv("YOUTUBE_PUBLIC_STATS_VIEWABLE", "true").lower() in ("1", "true", "yes")
YOUTUBE_MADE_FOR_KIDS = os.getenv("YOUTUBE_MADE_FOR_KIDS", "false").lower() in ("1", "true", "yes")
YOUTUBE_HAS_PAID_PRODUCT_PLACEMENT = os.getenv("YOUTUBE_HAS_PAID_PRODUCT_PLACEMENT", "false").lower() in ("1", "true", "yes")
YOUTUBE_CONTAINS_SYNTHETIC_MEDIA = os.getenv("YOUTUBE_CONTAINS_SYNTHETIC_MEDIA", "false").lower() in ("1", "true", "yes")
YOUTUBE_NOTIFY_SUBSCRIBERS = os.getenv("YOUTUBE_NOTIFY_SUBSCRIBERS", "true").lower() in ("1", "true", "yes")
YOUTUBE_UPLOAD_CAPTIONS = os.getenv("YOUTUBE_UPLOAD_CAPTIONS", "true").lower() in ("1", "true", "yes")
YOUTUBE_AUTO_PLAYLIST = os.getenv("YOUTUBE_AUTO_PLAYLIST", "true").lower() in ("1", "true", "yes")
YOUTUBE_RECORDING_LOCATION = os.getenv("YOUTUBE_RECORDING_LOCATION", "").strip()
YOUTUBE_PLAYLIST_NAMES = {
    "shorts_en": os.getenv("YOUTUBE_PLAYLIST_SHORTS_EN", "Daily Growth — English Shorts"),
    "shorts_hi": os.getenv("YOUTUBE_PLAYLIST_SHORTS_HI", "Daily Growth — Hindi Shorts"),
    "shorts_gu": os.getenv("YOUTUBE_PLAYLIST_SHORTS_GU", "Daily Growth — Gujarati Shorts"),
    "long": os.getenv("YOUTUBE_PLAYLIST_LONG", "Daily Growth — Mindset & Science Masterclasses"),
}

