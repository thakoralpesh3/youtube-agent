import importlib.util
import json
import logging
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Callable
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

import config
from growth.model_resolver import call_gemini_resilient, get_candidate_models, mark_model_successful

logger = logging.getLogger(__name__)

import re

# Strict All-Ages / Zero-Tolerance Patterns (No 18+, No Nude, No Porn, No Sexy Content)
PROHIBITED_18_PLUS_PATTERNS = [
    # 18+, Adult, Pornography, Erotica
    r"18\+",
    r"adult[\s_-]+(only|content|material|film|video|theme)",
    r"nsfw",
    r"porn\w*",
    r"sex\b",
    r"sexual\w*",
    r"sexy\w*",
    r"sensual\w*",
    r"erotic\w*",
    r"fetish\w*",
    r"bdsm",
    r"kinky\w*",
    r"xxx",
    # Nude, Naked, Revealing & Provocative Attire
    r"nud\w*",
    r"naked\w*",
    r"shirtless\w*",
    r"topless\w*",
    r"bottomless\w*",
    r"bare[\s_-]*chest\w*",
    r"bare[\s_-]*skin",
    r"cleavag\w*",
    r"bikini\w*",
    r"swimsuit\w*",
    r"swimwear\w*",
    r"lingerie\w*",
    r"underwear\w*",
    r"panties\w*",
    r"bra\b",
    r"brassiere\w*",
    r"thong\w*",
    r"provocative\w*",
    r"seducti\w*",
    r"horny\w*",
    r"lust\w*",
    r"strip\b",
    r"stripper\w*",
    r"striptease\w*",
    r"escort\w*",
    r"hookup\w*",
    r"onlyfans",
    r"camgirl\w*",
    # Anatomy Slang
    r"boobs\w*",
    r"breasts?\b",
    r"buttocks?\b",
    r"penis\w*",
    r"vagina\w*",
    r"pussy\w*",
    # Drugs, Alcohol & Tobacco
    r"drugs?\b",
    r"cocaine",
    r"heroin",
    r"meth\b",
    r"weed\b",
    r"marijuana",
    r"vaping",
    r"vape\b",
    r"tobacco",
    r"cigarette\w*",
    r"alcohol\w*",
    r"liquor\w*",
    r"whiskey",
    r"vodka",
    r"drunk\w*",
    r"hangover\w*",
    # Gambling
    r"casino\w*",
    r"gambling\w*",
    r"betting\w*",
    # Extreme Violence & Weapons
    r"suicide\w*",
    r"murder\w*",
    r"gore\b",
    r"bloodshed\w*",
    r"massacre\w*",
    r"weapons?\b",
    r"gunshot\w*",
]

# Legacy terms list for backwards compatibility
PROHIBITED_18_PLUS_TERMS = [
    "18+", "adult content", "porn", "sex", "sexy", "nude", "nudity", "bikini", "cleavage", "shirtless"
]


def validate_family_safe(text: str) -> bool:
    """Validates that text strictly complies with the all-ages / zero 18+ / zero sexy policy."""
    lower = text.lower()
    for pat in PROHIBITED_18_PLUS_PATTERNS:
        full_pat = r"(?:^|\W)" + pat + r"(?:$|\W)"
        m = re.search(full_pat, lower)
        if m:
            matched_term = m.group(0).strip()
            raise ValueError(
                f"Content safety violation: Prohibited term detected: '{matched_term}'. Content must be strictly all-ages safe (zero 18+, zero sexy, zero nude)."
            )
    return True


POLICY_PROHIBITED_PATTERNS = [
    r"\bi(?:'m| am) a (?:doctor|physician|cardiologist|psychiatrist|therapist|licensed clinician)\b",
    r"\bas (?:a|your) (?:doctor|physician|therapist|clinician|medical expert)\b",
    r"\bi (?:diagnose|prescribe) (?:you|this)\b",
    r"\bguaranteed medical cure\b",
    r"\breplaces? (?:your )?(?:doctor|medication|therapy)\b",
]


def validate_policy_compliance(text: str) -> bool:
    """Blocks fake-doctor/therapist AI personas and deceptive medical-diagnosis claims (2026 YouTube policy)."""
    lower = (text or "").lower()
    for pat in POLICY_PROHIBITED_PATTERNS:
        m = re.search(pat, lower)
        if m:
            raise ValueError(
                f"2026 Policy compliance violation: '{m.group(0)}'. Frame health/science content as educational research summaries only, never as a fake doctor/therapist persona."
            )
    return True


EXPANDED_GROWTH_THEMES = [
    "Neuroscience of Willpower & Brain Friction (Anterior Mid-Cingulate Cortex expansion)",
    "Stoic Mental Fortitude & Emotional Resilience (Marcus Aurelius & Epictetus rules for calm under pressure)",
    "The Eagle's Law: How Apex Predators Filter Out Distraction and Lock on High-Value Targets",
    "The Deep Work Fortress: Mastering Elite Focus and Distraction-Free Execution",
    "The Wolfpack Mental Model: Savage Endurance, Quiet Strength, and Relentless Loyalty to Standards",
    "The 20-Second Rule: Eliminating Habit Friction for Automatic Daily Discipline",
    "Antifragility in Living Nature: How Ancient Trees and Wild Organisms Thrive Under Harsh Stress",
    "Circadian Biology, Deep Sleep Architecture & Hormonal Reset",
    "The Lion Mindset: Silent Authority, Predatory Focus, and Calm Decisive Power",
    "Dopamine Detox, Focus Optimization & Eliminating Brain Fog",
    "Bamboo Resilience: Why Bending in the Storm Beats Rigid Resistance (Natural Elasticity)",
    "Hormesis & Longevity Protocols (Cold Exposure, Natural Thermal Adaptation, Autophagy)",
    "High-Performance Daily Routine & 4-Hour Deep Work Mastery",
    "The Psychology of Discipline vs Motivation: Why Motivation is a Trap",
    "Overcoming Procrastination & The Friction Principle of Action",
    "Mental Toughness & Breaking Past the 40% Perceived Barrier",
    "Delayed Gratification & The Compound Effect of Micro-Habits",
    "Managing Cortisol, Chronic Stress & Restoring Peak Energy",
    "The Ancient Stoic Armor: Unshakeable Inner Equanimity Under External Chaos",
    "The Stoic Art of Unshakeable Confidence and Detachment from Validation",
]

# Backwards compatibility alias
EXPANDED_ADULT_THEMES = EXPANDED_GROWTH_THEMES


def get_topic_history() -> List[str]:
    """Retrieves recent topics and titles to avoid repeating content."""
    history = []
    history_file = config.OUTPUT_DIR / "topic_history.json"
    if history_file.exists():
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            pass

    # Also check past run directory scripts
    for script_file in sorted(config.OUTPUT_DIR.glob("run_*/script.json"), reverse=True)[:30]:
        try:
            with open(script_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                title = data.get("title", "")
                topic = data.get("topic", "")
                entry = f"{title} (Topic: {topic})"
                if entry and entry not in history:
                    history.append(entry)
        except Exception:
            pass

    return history[-30:]


def record_topic_history(topic: str, title: str):
    """Saves newly generated topic to history to ensure future uniqueness."""
    history_file = config.OUTPUT_DIR / "topic_history.json"
    history = []
    if history_file.exists():
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            pass

    entry = f"{title} (Topic: {topic})"
    if entry not in history:
        history.append(entry)

    try:
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save topic history: {e}")


class Scene(BaseModel):
    scene_number: int = Field(description="Sequential scene number starting from 1")
    narration: str = Field(
        description="The exact spoken voiceover text for this scene. Punchy, calm, authoritative, and engaging."
    )
    speaker_entity: str = Field(
        default="Faceless Cinematic Narrator",
        description="Visual focal subject for this scene (e.g. 'Soaring golden eagle above storm clouds', 'Macro clockwork mechanism', 'Ancient marble bust in rim light', 'Calm silhouette overlooking sunrise valley'). Do NOT force a talking head onto nature/science/B-roll scenes."
    )
    speaking_action: str = Field(
        default="Composed cinematic visual storytelling with subtle natural movement",
        description="Visual action or camera motion matching the narration beat (e.g. 'Slow push-in as mist clears', 'Macro hourglass sand falling', 'Focused hand writing in walnut journal')."
    )
    proper_sign: str = Field(
        default="Subtle visual focal cue matching the beat",
        description="Optional visual focal cue or composition accent matching the beat (no forced hand signs on non-human scenes)."
    )
    sign_badge: str = Field(
        default="🧠 RULE #1",
        description="Optional short punchy 2-3 word on-screen graphic badge in the language of this script (e.g. '⏸ PAUSE', '🧠 RULE #1', '🎯 FOCUS', '🔁 REMEMBER'). Never use 'THE GLITCH'."
    )
    visual_prompt: str = Field(
        description="Detailed prompt for AI image generator. Depict evocative faceless cinematography matching the narration (nature, wildlife, architecture, macro physics, moody study spaces, or calm silhouettes). Shot on ARRI Alexa LF, 35mm anamorphic prime lens, T1.5 shallow depth of field, authentic natural lighting, 9:16 vertical composition, 8k resolution, photorealistic editorial realism, strictly all-ages safe, no text overlay."
    )
    estimated_duration_sec: float = Field(
        default=3.8, description="Estimated duration of narration in seconds (3.0 to 4.5s ideal for Shorts pacing)"
    )


class CommunityPoll(BaseModel):
    question: str = Field(
        description="A thought-provoking, debate-igniting YouTube Community Poll question relating directly to the Short's theme"
    )
    options: List[str] = Field(
        description="4 high-impact multiple choice options for viewers to vote on"
    )
    post_text: str = Field(
        description="Short 1-2 sentence context text accompanying the poll with relevant hashtags"
    )


class ShortsScript(BaseModel):
    topic: str = Field(description="The core topic, stoic lesson, or health/fitness principle explored in the video")
    title: str = Field(
        description="Viral, high-converting YouTube Shorts title (<=55-60 chars, hook inside first 35 chars), ending with #Shorts"
    )
    description: str = Field(
        description="SEO-optimized description including summary, educational disclaimer if health-related, and 3-5 clean relevant hashtags like #Mindset #Discipline #Stoicism #Shorts"
    )
    tags: List[str] = Field(
        description="10-15 YouTube keyword tags for motivation, health science, fitness, discipline, and psychology"
    )
    category_id: str = Field(
        default=config.DEFAULT_CATEGORY_ID,
        description="YouTube category ID: 27=Education, 26=Howto & Style, 22=People & Blogs",
    )
    pinned_comment: str = Field(
        description="One binary or identity-based pinned comment question tied directly to the Short (never generic 'thanks for watching')"
    )
    scenes: List[Scene] = Field(
        description="A sequence of 5-6 tight scenes making up a 28 to 55 second high-retention vertical Short ending with a seamless loop bridge"
    )
    community_poll: Optional[CommunityPoll] = Field(
        default=None,
        description="Matching YouTube Community Poll to ignite organic reach and subscriber debate"
    )


class LanguageScript(BaseModel):
    language: str = Field(description="Language code: en, hi, or gu")
    title: str = Field(
        description=(
            "Catchy, curiosity-driven title <=55-60 characters (hook in first 35 chars) ending with #Shorts. "
            "CRITICAL: Written in the authentic native script of this language! "
            "For 'en': Crisp English title ending with #Shorts. "
            "For 'hi': Natural Hindi/Hinglish title written in Devanagari script ending with #Shorts (no English letters). "
            "For 'gu': Natural Gujarati title written in Gujarati script ending with #Shorts (no English letters)."
        )
    )
    description: str = Field(
        description="Two concise sentences explaining the video's educational value in the native language/script."
    )
    hashtags: str = Field(
        description="A single string of 3-5 tightly relevant hashtags (e.g., '#shorts #stoicism #discipline #DailyGrowth')"
    )
    tags: List[str] = Field(
        default=["Daily Growth", "Motivation", "Self Improvement", "Health", "Shorts"],
        description="List of 8-12 YouTube search keyword tags"
    )
    voiceover_script: str = Field(
        description="Exact spoken text for a 28-55s Short (EN 60-140 words; HI/GU ~10-20% tighter English-equivalent idea count in natural conversational Hinglish/Gujlish), 0-1.5s cold open hook, seamless loop-bridge ending back to line 1."
    )
    pinned_comment: Optional[str] = Field(
        default=None,
        description="One binary or identity-based pinned comment question in the native language/script to drive fast comment velocity."
    )
    scenes: List[Scene] = Field(
        description="Sequence of 5-6 rapid timed scenes (3.0-4.5s each) with narration and 9:16 faceless cinematic visual prompts"
    )


class TrilingualShortsPackage(BaseModel):
    topic: str = Field(
        description="The chosen topic: stoic mental resilience, neuroscience/health habits, realistic financial discipline, or nature/wildlife mindset parallels"
    )
    theme_category: str = Field(
        description="Category: 'stoic_resilience', 'health_habits', 'financial_discipline', 'focus_psychology', 'habit_architecture', or 'nature_parallel'"
    )
    visual_prompt: str = Field(
        description="Detailed descriptive prompt for 9:16 vertical faceless cinematic background footage (ARRI Alexa LF, 35mm anamorphic lens, natural lighting, editorial realism, no text overlay)"
    )
    english: LanguageScript = Field(description="Complete English Short package")
    hindi: LanguageScript = Field(description="Complete Hindi Short package in Devanagari script (conversational Hinglish feel)")
    gujarati: LanguageScript = Field(description="Complete Gujarati Short package in Gujarati script (conversational Gujlish feel)")
    community_poll: Optional[CommunityPoll] = Field(
        default=None,
        description="Matching YouTube Community Poll to ignite organic reach and subscriber debate"
    )


class LongVideoScene(BaseModel):
    scene_number: int = Field(description="Sequential scene number starting from 1")
    chapter_title: str = Field(description="Curiosity/keyword-rich YouTube chapter title (e.g. 'Why Dopamine Drops Below Baseline', NOT 'Point 2')")
    narration: str = Field(description="Spoken voiceover narration for this chapter/scene with contrast loops, named anchors, and a re-hook into the next chapter")
    visual_prompt: str = Field(
        description="Detailed prompt for AI image generator for a 16:9 widescreen landscape cinema still shot on ARRI Alexa LF, 35mm anamorphic prime lens, T1.5 shallow depth of field, authentic natural lighting, 16:9 horizontal composition, CTV-readable clean subject, 8k resolution, editorial cinematography realism, strictly all-ages safe, no text overlay."
    )
    estimated_duration_sec: float = Field(default=18.0, description="Estimated duration in seconds")


class LongVideoScript(BaseModel):
    topic: str = Field(description="The core topic or educational explainer theme explored in this full-length 16:9 video")
    title: str = Field(
        description="Curiosity-driven YouTube title in 30-50 characters, Sentence case or Title Case (NO ALL CAPS for Education/Mindset, NO #Shorts tag, NO 'Masterclass Guide')"
    )
    description: str = Field(
        description="Full SEO description: 2-line above-fold summary, valid chapters (00:00 start, >=3 chapters, >=10s each, curiosity-rich labels), key takeaways, educational research note (if health-related), binge-loop playlist prompt, and 3-5 relevant hashtags"
    )
    tags: List[str] = Field(
        description="10-15 high-volume YouTube search keyword tags including bilingual/transliterated variants where relevant"
    )
    category_id: str = Field(
        default=config.DEFAULT_CATEGORY_ID,
        description="YouTube category ID: 27=Education, 26=Howto & Style, 22=People & Blogs"
    )
    thumbnail_headline: str = Field(
        description="Short, punchy 0-3 word high-contrast text to display boldly on the 16:9 thumbnail (MUST NOT repeat words from the title, e.g., 'FIX THIS', 'NOT LAZY', 'BRAIN TRAP')"
    )
    thumbnail_accent: Optional[str] = Field(
        default=None,
        description="Optional short 2-3 word complementary kicker below the thumbnail headline specific to this topic (e.g., 'SCIENCE EXPLAINED', 'NO WILLPOWER')"
    )
    thumbnail_visual_prompt: str = Field(
        description="Detailed prompt for 16:9 widescreen thumbnail artwork featuring ONE clear focal subject, clean visual contrast, cinematic ARRI Alexa lighting, and uncluttered negative space for 0-3 word text"
    )
    scenes: List[LongVideoScene] = Field(
        description="Sequence of 6 to 10 sequential chapters/scenes with 3-job 0-30s hook, pattern interrupts, contrast loops, bounded protocol payoff, and next-problem bridge outro"
    )
    pinned_comment: str = Field(
        description="One specific commitment/reflection question tied to the video (e.g. 'Which 1 habit will you test for the next 7 days?')"
    )


from growth.growth_engine import GrowthEngine
from growth.network_guard import NetworkGuard

_SKILL_MODULE_CACHE: Dict[str, Any] = {}


def _load_skill_module(rel_path: str) -> Any:
    """Loads a local skill scorer script once cleanly without altering sys.path."""
    if rel_path in _SKILL_MODULE_CACHE:
        return _SKILL_MODULE_CACHE[rel_path]
    full_path = config.BASE_DIR / rel_path
    if not full_path.exists():
        _SKILL_MODULE_CACHE[rel_path] = None
        return None
    try:
        spec = importlib.util.spec_from_file_location(f"skill_{full_path.stem}", str(full_path))
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        _SKILL_MODULE_CACHE[rel_path] = mod
        return mod
    except Exception as e:
        logger.debug(f"Could not load skill scorer {rel_path}: {e}")
        _SKILL_MODULE_CACHE[rel_path] = None
        return None


_VOICE_PROFILE_CACHE: Optional[str] = None
_HOOKS_LIBRARY_CACHE: Optional[Dict[str, Any]] = None


def _load_voice_profile() -> str:
    """Loads templates/voice.md once and returns a concise prompt-ready voice directive."""
    global _VOICE_PROFILE_CACHE
    if _VOICE_PROFILE_CACHE is not None:
        return _VOICE_PROFILE_CACHE
    voice_path = config.BASE_DIR / "templates" / "voice.md"
    if voice_path.exists():
        try:
            text = voice_path.read_text(encoding="utf-8").strip()
            # Keep compact to avoid inflating prompt token cost
            _VOICE_PROFILE_CACHE = text[:2600]
            return _VOICE_PROFILE_CACHE
        except Exception as e:
            logger.debug(f"Could not load voice.md: {e}")
    _VOICE_PROFILE_CACHE = ""
    return _VOICE_PROFILE_CACHE


def _load_hooks_library() -> Dict[str, Any]:
    """Loads skills/yt-script/hooks.json once for hook formulas and narrative rotation archetypes."""
    global _HOOKS_LIBRARY_CACHE
    if _HOOKS_LIBRARY_CACHE is not None:
        return _HOOKS_LIBRARY_CACHE
    hooks_path = config.BASE_DIR / "skills" / "yt-script" / "hooks.json"
    if hooks_path.exists():
        try:
            _HOOKS_LIBRARY_CACHE = json.loads(hooks_path.read_text(encoding="utf-8"))
            return _HOOKS_LIBRARY_CACHE
        except Exception as e:
            logger.debug(f"Could not load hooks.json: {e}")
    _HOOKS_LIBRARY_CACHE = {"hooks": [], "narrative_archetypes": []}
    return _HOOKS_LIBRARY_CACHE


DEFAULT_NARRATIVE_ARCHETYPES = [
    {"id": "historical-parable", "name": "Historical Parable", "shorts_shape": "Ancient crisis -> 1 sharp rule -> modern parallel -> loop bridge.", "longform_shape": "In-medias-res historical anchor -> modern mirror -> 3-5 principles -> bounded protocol."},
    {"id": "myth-bust", "name": "Myth-Bust", "shorts_shape": "Call out common myth -> biological reason it fails -> opposite 1-step fix -> loop bridge.", "longform_shape": "Contrarian myth hook -> problem before solution -> core mechanism -> contrast loops -> protocol."},
    {"id": "tier-ranking", "name": "Tier/Ranking", "shorts_shape": "Rank 3 habits -> hold #1 until beat 4 -> takeaway -> loop bridge.", "longform_shape": "Show ranking early, withhold #1 -> break down traps -> reveal #1 winner."},
    {"id": "protocol-breakdown", "name": "Protocol Breakdown", "shorts_shape": "Exact timed rule -> mechanism in 1 line -> step 1/2/3 -> loop bridge.", "longform_shape": "Bounded outcome promise -> science -> step-by-step daily protocol -> 7-day test."},
    {"id": "nature-wildlife-parallel", "name": "Nature/Wildlife Parallel", "shorts_shape": "Survival behavior in nature -> pivot to human focus -> crisp rule -> loop bridge.", "longform_shape": "Sensory nature scene -> biological adaptation -> 3 human mindset parallels."},
    {"id": "contrarian-truth", "name": "Contrarian Truth", "shorts_shape": "Blunt reality check -> hidden cost -> calm reframe -> loop bridge.", "longform_shape": "Internal contradiction -> contrast loop -> real anchors -> identity shift."},
    {"id": "couplet-everyday-case", "name": "Couplet + Everyday Case", "shorts_shape": "Memorable proverb/couplet -> relatable daily moment -> practical takeaway -> loop bridge.", "longform_shape": "Timeless proverb/couplet -> modern distractions -> 3 real-world traps -> bridge outro."},
]


def _pick_narrative_archetype(avoid_titles: List[str], content_format: str = "shorts") -> str:
    """Rotates narrative archetypes across runs to avoid repetitive template patterns (2026 Inauthentic Content policy)."""
    lib = _load_hooks_library()
    archetypes = lib.get("narrative_archetypes") or DEFAULT_NARRATIVE_ARCHETYPES
    idx = len(avoid_titles or []) % len(archetypes)
    chosen = archetypes[idx]
    shape_key = "longform_shape" if content_format == "long" else "shorts_shape"
    shape = chosen.get(shape_key, chosen.get("shorts_shape", ""))
    return f"Archetype: {chosen['name']} — {shape}"


def _sample_hook_formulas(count: int = 3, include_indic: bool = False) -> str:
    """Selects concise hook formulas from hooks.json to inject into script prompts."""
    lib = _load_hooks_library()
    hooks = lib.get("hooks") or []
    if not hooks:
        return ""
    preferred_ids = {
        "in-medias-res-historical", "nature-wildlife-parallel", "neuro-mechanism-flip",
        "question-mirror", "ranking-result-tease", "the-warning", "the-mistake",
        "contrarian-flip", "the-clock", "the-list",
    }
    pool = [h for h in hooks if h.get("id") in preferred_ids] or hooks
    picked = random.sample(pool, min(count, len(pool)))
    if include_indic:
        for hid in ("hindi-direct-consequence", "gujarati-dignity-hook"):
            match = next((h for h in hooks if h.get("id") == hid), None)
            if match and match not in picked:
                picked.append(match)
    return "\n".join(
        f"- {h['name']}: {h['shape']} Example: \"{h['example']}\""
        for h in picked
    )


def _validate_lang_script_safe(lang_pkg: LanguageScript) -> bool:
    """Validates ALL text fields of a LanguageScript against family-safety and 2026 policy rules."""
    chunks = [
        lang_pkg.title,
        lang_pkg.description,
        lang_pkg.hashtags,
        " ".join(lang_pkg.tags or []),
        lang_pkg.voiceover_script,
        lang_pkg.pinned_comment or "",
    ]
    for sc in lang_pkg.scenes or []:
        chunks.extend([
            sc.narration,
            sc.visual_prompt,
            sc.speaker_entity,
            sc.speaking_action,
            sc.proper_sign,
            sc.sign_badge,
        ])
    combined = " ".join(c for c in chunks if c)
    validate_family_safe(combined)
    validate_policy_compliance(combined)
    return True


def _validate_package_safe(package: TrilingualShortsPackage) -> bool:
    """Validates EVERY field across EN, HI, GU, topic, visual_prompt, and community_poll."""
    top_chunks = [package.topic, package.theme_category, package.visual_prompt]
    if package.community_poll:
        top_chunks.extend([
            package.community_poll.question,
            " ".join(package.community_poll.options or []),
            package.community_poll.post_text,
        ])
    top_text = " ".join(c for c in top_chunks if c)
    validate_family_safe(top_text)
    validate_policy_compliance(top_text)
    _validate_lang_script_safe(package.english)
    _validate_lang_script_safe(package.hindi)
    _validate_lang_script_safe(package.gujarati)
    return True


def _validate_short_safe(script: ShortsScript) -> bool:
    """Validates EVERY field of a single ShortsScript."""
    chunks = [
        script.topic,
        script.title,
        script.description,
        " ".join(script.tags or []),
        script.pinned_comment,
    ]
    for sc in script.scenes or []:
        chunks.extend([
            sc.narration,
            sc.visual_prompt,
            sc.speaker_entity,
            sc.speaking_action,
            sc.proper_sign,
            sc.sign_badge,
        ])
    if script.community_poll:
        chunks.extend([
            script.community_poll.question,
            " ".join(script.community_poll.options or []),
            script.community_poll.post_text,
        ])
    combined = " ".join(c for c in chunks if c)
    validate_family_safe(combined)
    validate_policy_compliance(combined)
    return True


def _validate_long_safe(script: LongVideoScript) -> bool:
    """Validates EVERY field of a LongVideoScript."""
    chunks = [
        script.topic,
        script.title,
        script.description,
        " ".join(script.tags or []),
        script.thumbnail_headline,
        script.thumbnail_accent or "",
        script.thumbnail_visual_prompt,
        script.pinned_comment,
    ]
    for sc in script.scenes or []:
        chunks.extend([sc.chapter_title, sc.narration, sc.visual_prompt])
    combined = " ".join(c for c in chunks if c)
    validate_family_safe(combined)
    validate_policy_compliance(combined)
    return True


def _normalize_title_tokens(title: str) -> set:
    """Extracts meaningful lowercase title tokens excluding #Shorts boilerplate."""
    cleaned = re.sub(r"#shorts\b", "", (title or "").lower())
    return {w for w in re.findall(r"[a-z0-9\u0900-\u097f\u0a80-\u0aff]+", cleaned) if len(w) > 2}


def is_repetitive_title(title: str, avoid_titles: List[str]) -> bool:
    """Returns True if title matches or closely overlaps (>=80%) any previously uploaded/saturated title."""
    cand_norm = re.sub(r"\s+", " ", re.sub(r"#shorts\b", "", (title or "").lower())).strip()
    cand_toks = _normalize_title_tokens(title)
    if not cand_norm:
        return True
    for old in avoid_titles:
        old_clean = re.sub(r"\(Topic:.*", "", old, flags=re.IGNORECASE).strip()
        old_norm = re.sub(r"\s+", " ", re.sub(r"#shorts\b", "", old_clean.lower())).strip()
        if not old_norm:
            continue
        if cand_norm == old_norm:
            return True
        old_toks = _normalize_title_tokens(old_clean)
        if cand_toks and old_toks and len(cand_toks) >= 3:
            overlap = len(cand_toks & old_toks) / max(len(cand_toks | old_toks), 1)
            if overlap >= 0.80:
                return True
    return False


class ScriptGenerator:
    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_keys = [api_key] if api_key else (getattr(config, "GEMINI_API_KEYS", None) or [config.GEMINI_API_KEY])
        self.api_keys = [k for k in self.api_keys if k]
        self.current_key_idx = 0
        self.api_key = self.api_keys[0] if self.api_keys else ""
        self.model_name = model_name or config.GEMINI_MODEL

        if not self.api_key:
            raise ValueError(
                "GEMINI_API_KEY is not set. Please set it in .env or pass it to ScriptGenerator."
            )

        self.client = genai.Client(api_key=self.api_key, http_options=types.HttpOptions(timeout=60000.0))
        self.growth_engine = GrowthEngine(api_key=self.api_key)

    def rotate_api_key(self) -> bool:
        """Rotates to next available GEMINI_API_KEY if multiple are provided."""
        if len(self.api_keys) > 1:
            self.current_key_idx = (self.current_key_idx + 1) % len(self.api_keys)
            self.api_key = self.api_keys[self.current_key_idx]
            self.client = genai.Client(api_key=self.api_key, http_options=types.HttpOptions(timeout=60000.0))
            logger.info(f"🔄 Rotated Gemini API key to key #{self.current_key_idx + 1} of {len(self.api_keys)}")
            return True
        return False

    def _ensure_native_title(self, title: str, lang: str, english_title: str) -> str:
        """
        Validates that the title is truly written in the target native script.
        If missing native characters (e.g. Gemini returned an English title),
        localizes the English title via Gemini into authentic Hindi or Gujarati.
        """
        has_native = False
        if lang == "hi" and re.search(r"[\u0900-\u097F]", title):
            has_native = True
        elif lang == "gu" and re.search(r"[\u0A80-\u0AFF]", title):
            has_native = True

        if has_native and title.strip() != english_title.strip():
            return title

        logger.info(f"🌐 [Title Localizer] Localizing title to authentic {lang.upper()} script...")
        lang_name = "Hindi in Devanagari script" if lang == "hi" else "Gujarati in Gujarati script"
        prompt = (
            f"Translate and localize this YouTube Shorts title into viral, natural, catchy {lang_name}. "
            f"Keep it under 60 characters and end strictly with #Shorts. "
            f"Do NOT return any English letters, explanation, or quotes. Only return the localized title:\n"
            f"'{english_title}'"
        )
        models_to_try = get_candidate_models(preferred=self.model_name, tier="hydrogen")
        for model in models_to_try:
            try:
                resp = self.client.models.generate_content(
                    model=model,
                    contents=prompt,
                )
                raw_text = resp.text.strip()
                clean_title = None
                for line in raw_text.splitlines():
                    cleaned_line = line.strip().strip('*').strip('"').strip("'").strip()
                    if re.search(r'#Shorts', cleaned_line, re.IGNORECASE):
                        clean_title = cleaned_line
                        break
                if not clean_title:
                    first_line = raw_text.splitlines()[0].strip().strip('*').strip('"').strip("'").strip()
                    clean_title = f"{first_line} #Shorts" if not first_line.endswith("#Shorts") else first_line

                logger.info(f"✨ [Title Localizer] Successfully localized {lang.upper()} title using {model}: '{clean_title}'")
                return clean_title
            except Exception as e:
                logger.debug(f"Candidate {model} failed for title localization: {e}. Trying next model...")

        logger.warning(f"⚠️ Could not auto-localize {lang} title across candidate models.")
        return title

    def _get_avoid_titles(self) -> List[str]:
        """Combines local topic history and channel-wide saturated titles from GrowthEngine."""
        combined = list(get_topic_history())
        try:
            for t in self.growth_engine.get_saturated_titles():
                if t and t not in combined:
                    combined.append(t)
        except Exception:
            pass
        return combined

    def _pick_recommended_topic(self, avoid_titles: List[str]) -> Optional[str]:
        """Consumes fresh unrepeated topic ideas from GrowthEngine.recommended_next_topics when available."""
        try:
            memory = self.growth_engine.load_growth_memory()
            recs = memory.get("recommended_next_topics") or []
            fresh = [
                r.strip() for r in recs
                if isinstance(r, str) and r.strip() and not is_repetitive_title(r, avoid_titles)
            ]
            if fresh:
                return fresh[0]
        except Exception as e:
            logger.debug(f"Could not read recommended_next_topics: {e}")
        return None

    def _audit_short_quality(self, lang_pkg: Any, avoid_titles: List[str]) -> Dict[str, Any]:
        """Scores a Shorts script using repo skill linters (faceless_rules, hookscore, title)."""
        issues: List[str] = []
        title = getattr(lang_pkg, "title", "")
        scenes = getattr(lang_pkg, "scenes", []) or []
        lang_code = getattr(lang_pkg, "language", None)
        first_hook = scenes[0].narration if scenes else ""

        if is_repetitive_title(title, avoid_titles):
            issues.append(f"Title '{title}' duplicates or closely overlaps a saturated channel title.")

        faceless_mod = _load_skill_module("skills/faceless-shorts/faceless_rules.py")
        fl_score = 100
        if faceless_mod and hasattr(faceless_mod, "lint_faceless_script"):
            try:
                res = faceless_mod.lint_faceless_script(lang_pkg.model_dump(), lang=lang_code)
            except TypeError:
                res = faceless_mod.lint_faceless_script(lang_pkg.model_dump())
            fl_score = res.get("score", 100)
            for _, msg in res.get("issues", []):
                issues.append(msg)

        hook_verdict = 75
        hook_mod = _load_skill_module("skills/yt-script/hookscore.py")
        if hook_mod and hasattr(hook_mod, "score") and first_hook:
            _, hook_verdict, _, _ = hook_mod.score(first_hook)
            if hook_verdict < 62:
                issues.append(f"Opening hook scored {hook_verdict}/100: needs direct 'you' address + concrete stakes/curiosity gap (zero greetings).")

        title_score = 80
        title_mod = _load_skill_module("skills/yt-package/title.py")
        if title_mod and hasattr(title_mod, "check") and title:
            try:
                tr = title_mod.check(title, mode="shorts")
            except TypeError:
                tr = title_mod.check(re.sub(r"#shorts\b", "", title, flags=re.I).strip())
            title_score = tr.get("score", 80)
            for k, msg in tr.get("issues", []):
                if k in ("length", "cliche", "hook-cut"):
                    issues.append(msg)

        return {
            "faceless_score": fl_score,
            "hook_score": hook_verdict,
            "title_score": title_score,
            "issues": issues,
            "needs_polish": bool(issues and (fl_score < 78 or hook_verdict < 62 or title_score < 72 or any("duplicates" in i for i in issues))),
        }

    def _polish_trilingual_package(self, package: TrilingualShortsPackage, avoid_titles: List[str]) -> TrilingualShortsPackage:
        """Runs 1 targeted quality-polish pass if pre-publish scoring flags weak hooks/pacing/duplicates."""
        audit = self._audit_short_quality(package.english, avoid_titles)
        logger.info(
            f"📊 [Pre-Publish Quality Audit] Faceless={audit['faceless_score']}/100 | "
            f"Hook={audit['hook_score']}/100 | Title={audit['title_score']}/100"
        )
        if not audit["needs_polish"]:
            return package

        if self.client:
            polish_prompt = f"""
Improve this Trilingual Shorts package to maximize VVSA (>75%), APV (>100% loop), WATCH TIME, and COMMENTS.
Fix ONLY these diagnosed weaknesses across English, Hindi (Devanagari, natural conversational Hinglish), and Gujarati (natural conversational Gujlish):
{chr(10).join('- ' + i for i in audit['issues'])}

REQUIREMENTS:
1. Plain, concrete, relatable Title <=55-60 chars (hook in first 35 chars) ending with #Shorts (NO 'Glitch', NO 'Masterclass Guide', NO duplicate titles).
2. Scene 1 hook: 0-1.5s cold open directly addressing 'you' ('तुम/आप'/'તમે') with immediate stakes. ZERO greetings ('Hello/Hey/नमस्ते/નમસ્તે').
3. 5 to 6 scenes, each 3.0 to 4.5 seconds estimated_duration_sec (visual beat energy change every 1.5-2.0s). EN 60-140 words; HI/GU ~10-20% tighter English-equivalent idea count.
4. End the final scene with a seamless loop-bridge phrase flowing straight back into Scene 1 (NO 'thanks for watching' or 'subscribe' cliff).
5. Include a binary/identity pinned_comment question and 3-5 clean hashtags.
6. Visual prompts: evocative faceless cinematography (nature, wildlife, architecture, macro physics, calm silhouettes) — do NOT force open-mouth talking heads onto non-human scenes.
7. 2026 Compliance: strictly G/PG all-ages safe, NO fake-doctor/therapist persona or diagnosis advice (educational research summaries only).

CURRENT PACKAGE JSON:
{json.dumps(package.model_dump(), ensure_ascii=False)}
"""
            try:
                res, used_model = call_gemini_resilient(
                    client=self.client,
                    contents=polish_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=TrilingualShortsPackage,
                        temperature=0.5,
                    ),
                    preferred_model=self.model_name,
                    tier="hydrogen",
                    task_name="Pre-Publish Shorts Quality Polish",
                )
                improved = TrilingualShortsPackage(**json.loads(res.text))
                improved.hindi.title = self._ensure_native_title(improved.hindi.title, "hi", improved.english.title)
                improved.gujarati.title = self._ensure_native_title(improved.gujarati.title, "gu", improved.english.title)
                _validate_package_safe(improved)
                logger.info(f"✨ [Quality Polish] Upgraded trilingual script via {used_model}")
                return improved
            except Exception as e:
                logger.debug(f"Pre-publish polish skipped cleanly: {e}")

        # Deterministic safety clamp so scene durations stay snappy
        for lang_obj in (package.english, package.hindi, package.gujarati):
            for sc in lang_obj.scenes:
                if sc.estimated_duration_sec > 4.5:
                    sc.estimated_duration_sec = 4.2
        return package

    def _polish_shorts_script(self, script: ShortsScript, avoid_titles: List[str]) -> ShortsScript:
        """Runs 1 targeted quality-polish pass for single ShortsScript if pre-publish scoring flags issues."""
        audit = self._audit_short_quality(script, avoid_titles)
        logger.info(
            f"📊 [Short Quality Audit] Faceless={audit['faceless_score']}/100 | "
            f"Hook={audit['hook_score']}/100 | Title={audit['title_score']}/100"
        )
        if not audit["needs_polish"]:
            return script

        if self.client:
            polish_prompt = f"""
Improve this YouTube Shorts script to maximize VVSA (>75%), APV (>100% loop), and comment velocity.
Fix ONLY these diagnosed weaknesses:
{chr(10).join('- ' + i for i in audit['issues'])}

RULES:
- Title: <=55-60 chars, hook inside first 35 chars, ending with #Shorts (NO 'Glitch', NO duplicate titles).
- Scene 1: 0-1.5s cold-open hook directly addressing 'you' with concrete stakes/curiosity. ZERO greetings.
- 5-6 tight scenes, 60-140 words total, each estimated_duration_sec 3.0-4.5s.
- Final scene ends on a seamless loop bridge back into line 1 (NO 'thanks for watching' / 'subscribe' cliff).
- Pinned comment: 1 crisp binary or identity question tied to the video.
- Visual prompts: faceless cinematic imagery (no forced open-mouth talking heads on B-roll/nature/science scenes).
- 2026 Compliance: strictly G/PG all-ages safe, educational research framing only (NO fake-doctor/therapist persona).

CURRENT SCRIPT JSON:
{json.dumps(script.model_dump(), ensure_ascii=False)}
"""
            try:
                res, used_model = call_gemini_resilient(
                    client=self.client,
                    contents=polish_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ShortsScript,
                        temperature=0.5,
                    ),
                    preferred_model=self.model_name,
                    tier="hydrogen",
                    task_name="Pre-Publish Single Short Polish",
                )
                improved = ShortsScript(**json.loads(res.text))
                _validate_short_safe(improved)
                logger.info(f"✨ [Quality Polish] Upgraded single Short script via {used_model}")
                return improved
            except Exception as e:
                logger.debug(f"Single Short polish skipped cleanly: {e}")

        for sc in script.scenes:
            if sc.estimated_duration_sec > 4.5:
                sc.estimated_duration_sec = 4.2
        return script

    def _polish_long_script(self, script: LongVideoScript, avoid_titles: List[str]) -> LongVideoScript:
        """Audits 16:9 long video CTR packaging (30-50 char Title Case, no ALL CAPS) & 0-30s 3-job hook."""
        issues: List[str] = []
        if is_repetitive_title(script.title, avoid_titles) or "masterclass guide" in script.title.lower():
            issues.append(f"Title '{script.title}' sounds generic/repetitive. Rewrite in 30-50 chars Sentence/Title Case with curiosity or specific number.")

        title_mod = _load_skill_module("skills/yt-package/title.py")
        if title_mod and hasattr(title_mod, "check"):
            try:
                tr = title_mod.check(script.title, script.thumbnail_headline, mode="long")
            except TypeError:
                tr = title_mod.check(script.title, script.thumbnail_headline)
            for k, msg in tr.get("issues", []):
                if k in ("duplicate", "thumb-length", "vague", "length", "all-caps", "cliche"):
                    issues.append(msg)

        hook_mod = _load_skill_module("skills/yt-script/hookscore.py")
        if hook_mod and hasattr(hook_mod, "score") and script.scenes:
            _, hv, _, _ = hook_mod.score(script.scenes[0].narration[:220])
            if hv < 60:
                issues.append(f"First 30s hook scored {hv}/100: execute all 3 jobs (confirm promise, stakes/credibility, open loop) with zero greetings.")

        if not issues or not self.client:
            return script

        polish_prompt = f"""
Upgrade this 16:9 Education/Mindset YouTube video script for higher CTR, satisfaction, and multi-minute watch hours.
Fix ONLY these packaging & retention issues:
{chr(10).join('- ' + i for i in issues)}

RULES:
- Title: 30-50 characters, Sentence case or Title Case (NO ALL CAPS for Education/Mindset, NO 'Masterclass Guide', NO 'Glitch', NO #Shorts).
- thumbnail_headline: 0-3 bold words using COMPLETELY DIFFERENT words from the title.
- thumbnail_accent: optional 2-3 concrete kicker words (never 'WATCH BEFORE IT IS TOO LATE').
- Scene 1 (0-30s hook): confirm title promise, establish stakes/credibility, open a curiosity loop (zero logos/greetings).
- Include contrast loops ('Most people think X. What actually happens is Y.'), named real-world/philosopher/study anchors, and chapter-boundary re-hooks.
- Final scene: next-problem bridge outro (NO 'in conclusion' or 'thanks for watching').
- pinned_comment: one specific 7-day commitment/reflection question.
- 2026 Compliance: strictly G/PG all-ages safe, educational research summaries only (NO fake-doctor persona).

CURRENT SCRIPT JSON:
{json.dumps(script.model_dump(), ensure_ascii=False)}
"""
        try:
            res, used_model = call_gemini_resilient(
                client=self.client,
                contents=polish_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=LongVideoScript,
                    temperature=0.5,
                ),
                preferred_model=self.model_name,
                tier="hydrogen",
                task_name="Pre-Publish Long Video Polish",
            )
            improved = LongVideoScript(**json.loads(res.text))
            _validate_long_safe(improved)
            logger.info(f"✨ [Quality Polish] Upgraded 16:9 watch-hours script via {used_model}")
            return improved
        except Exception as e:
            logger.debug(f"Long script polish skipped cleanly: {e}")
            return script

    def generate_trilingual_script(self, specific_topic: Optional[str] = None, callback: Optional[Callable] = None) -> TrilingualShortsPackage:
        """
        Generates a synchronized 3-language video package (English, Hindi, Gujarati)
        in a SINGLE prompt call, focused on stoic resilience, daily health science,
        financial discipline, or nature/wildlife mindset parallels.
        """
        NetworkGuard.wait_for_network(callback=callback)
        avoid_titles = self._get_avoid_titles()
        growth_intelligence = self.growth_engine.get_growth_prompt_context(content_format="shorts")
        archetype_instruction = _pick_narrative_archetype(avoid_titles, content_format="shorts")
        hook_examples = _sample_hook_formulas(count=3, include_indic=True)
        voice_guide = _load_voice_profile()

        # Target Pillars
        trilingual_pillars = [
            "stoic mental resilience, unshakeable inner peace, and nature's living endurance under pressure",
            "practical daily health habits, circadian energy science, and natural vitality (educational research summaries)",
            "realistic financial discipline, compounding micro-money rules, and sustainable growth",
            "lessons from apex predators and wild living creatures: focus, grit, and survival mastery",
        ]
        recommended_topic = None if specific_topic else self._pick_recommended_topic(avoid_titles)
        chosen_pillar = specific_topic or recommended_topic or random.choice(trilingual_pillars)

        history_instruction = ""
        if avoid_titles:
            formatted_history = "\n".join([f"- {t}" for t in avoid_titles[-20:]])
            history_instruction = f"""
CRITICAL UNIQUENESS REQUIREMENT:
Ensure this topic and title are 100% unique and NEVER repeat or paraphrase:
{formatted_history}
"""

        voice_section = f"\nCHANNEL VOICE PROFILE (follow strictly):\n{voice_guide}\n" if voice_guide else ""
        hooks_section = f"\nHOOK FORMULAS TO DRAW FROM:\n{hook_examples}\n" if hook_examples else ""

        system_instruction = (
            "You are an elite YouTube Shorts producer creating original, high-retention, strictly all-ages trilingual Shorts "
            "(English, Hindi in Devanagari, Gujarati in Gujarati script).\n"
            "Focus pillars: stoic mental resilience, practical daily health/neuroscience habits, realistic financial discipline, "
            "or survival/focus principles drawn from living nature and wildlife. Pick one clear idea per Short.\n\n"
            f"{config.SAFETY_GUARDRAILS}\n"
            f"{voice_section}"
            "STRICT AGE-APPROPRIATE & 2026 YOUTUBE POLICY COMPLIANCE:\n"
            "- Strictly G/PG all-ages safe: NO 18+ adult content, nudity, sexy/provocative attire, profanity, violence, weapons, alcohol, tobacco, drugs, gambling, or self-harm.\n"
            "- NO fake-doctor / therapist / expert AI persona giving medical or diagnosis advice. Frame health, sleep, dopamine, and fitness strictly as educational summaries of published research (e.g., 'Sleep research shows...', NEVER 'I am a doctor and you should...').\n"
            "- NO photorealistic deceptive claims pretending synthetic scenes are real news or medical proof.\n"
            "- ORIGINALITY (Inauthentic Content Policy): Include at least one concrete mechanism, named thinker (e.g., Marcus Aurelius, Epictetus, Zeno, Seneca), or specific nature/science detail so every Short delivers distinct original value.\n\n"
            "ANTI-TEMPLATE NARRATIVE ROTATION FOR THIS RUN:\n"
            f"{archetype_instruction}\n"
            f"{hooks_section}\n"
            "2025-2026 SHORTS RETENTION ARCHITECTURE (5-6 SCENES, 28-55s SWEET SPOT):\n"
            "1. Scene 1 (0-1.5s Cold-Open Hook): Opening frame IS the hook. Zero greetings ('Hello', 'Hey guys', 'Welcome', 'नमस्ते', 'નમસ્તે'). Instant pattern interrupt + promise for a complete stranger.\n"
            "2. Scene 2 (The Trap / Mechanism): Unmask the real cognitive, biological, or behavioral reason people stay stuck. NEVER use cliché buzzwords like 'Behavioral Glitch' or 'The Glitch'.\n"
            "3. Scene 3 (Core Principle / Rule #1): Deliver the named, actionable shift with crisp numbers or contrast ('Most people think X. What actually happens is Y.').\n"
            "4. Scene 4 (Concrete Step): One immediately testable action viewers can try today.\n"
            "5. Final Scene (Seamless Loop Bridge): End with a grammatical/conceptual bridge phrase that flows straight back into Scene 1 ('...and that is the exact reason', '...remember why', '...यही कारण है कि...', '...એટલે સમજાશે કે...'). NEVER end with 'thanks for watching' or 'subscribe' cliff!\n\n"
            "LOCALIZATION RULES (EN / HI / GU):\n"
            "- ENGLISH ('en'): 60-140 words total (28-55s). Direct second-person ('You').\n"
            "- HINDI ('hi'): Devanagari script, **natural conversational Hinglish** with crisp everyday anchor nouns where Indian speakers naturally use them (no stiff Sanskritized prose!). Keep ~10-20% tighter English-equivalent idea count so TTS stays crisp in 30-48s.\n"
            "- GUJARATI ('gu'): Gujarati script, **natural conversational Gujlish** with warm proverb-adjacent authority (no robotic word-for-word translation). Keep ~10-20% tighter English-equivalent idea count so TTS stays crisp in 30-48s.\n"
            "- Titles: <=55-60 chars with core hook inside first 35 chars, ending with #Shorts. HI/GU titles must use strictly Devanagari/Gujarati script (zero English words except #Shorts).\n"
            "- Hashtags: 3-5 clean, tightly relevant tags (no tag spam).\n"
            "- Pinned Comment: Provide 1 binary or identity question per language (e.g., '1 = Night scroll trap, 2 = Morning snooze trap — which one are you fixing tomorrow?') to drive fast comment velocity.\n\n"
            "FACELESS CINEMATIC VISUAL PROMPTS (9:16 VERTICAL):\n"
            "- Match visuals naturally to the story: dramatic wildlife/nature metaphors (eagle, wolf, lion, bamboo), ancient stone architecture, macro physics (clockwork, hourglass, water ripples), moody study desks, or calm silhouettes.\n"
            "- Do NOT force 'talking speaker with mouth open' or mandatory hand-sign poses onto non-human, nature, science, or B-roll scenes!\n"
            "- Optional subtle `sign_badge` (2-3 crisp localized words) only when helpful: EN ('⏸ PAUSE', '🧠 RULE #1', '🎯 FOCUS', '✅ TRY THIS', '🔁 LOOP'), HI ('⏸ रुकिए', '🧠 नियम #1', '🎯 फोकस', '✅ आज करें', '🔁 याद रखें'), GU ('⏸ થોભો', '🧠 નિયમ #1', '🎯 ધ્યાન', '✅ આ કરો', '🔁 યાદ રાખો'). Never use 'THE GLITCH'.\n"
            "- Style: 9:16 vertical framing, ARRI Alexa LF, 35mm anamorphic prime lens, T1.5 shallow depth of field, natural lighting, editorial cinematography realism, strictly modest/all-ages safe, NO text rendered inside the image."
        )

        prompt = f"""
Generate a complete Trilingual YouTube Shorts package (English, Hindi, Gujarati).

Target Focus Pillar: {chosen_pillar}
{f'(Selected from channel GrowthEngine recommended_next_topics)' if recommended_topic else ''}
{growth_intelligence}
{history_instruction}

Ensure Hindi uses genuine Devanagari script (natural conversational Hinglish cadence) and Gujarati uses genuine Gujarati script (warm, sharp Gujlish cadence).
Enforce strict G/PG all-ages safety and 2026 policy compliance (no fake-doctor persona, no deceptive claims).
"""
        candidate_models = get_candidate_models(preferred=self.model_name, tier="hydrogen")

        for model in candidate_models:
            for key_attempt in range(len(self.api_keys)):
                try:
                    logger.info(f"Generating Trilingual Shorts package using Gemini model: {model} (key #{self.current_key_idx + 1})")
                    response = self.client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            response_mime_type="application/json",
                            response_schema=TrilingualShortsPackage,
                            temperature=0.75,
                        ),
                    )
                    package_data = json.loads(response.text)
                    package = TrilingualShortsPackage(**package_data)

                    # Ensure Hindi and Gujarati titles are in native scripts (Devanagari and Gujarati)
                    package.hindi.title = self._ensure_native_title(package.hindi.title, "hi", package.english.title)
                    package.gujarati.title = self._ensure_native_title(package.gujarati.title, "gu", package.english.title)

                    # Validate ALL fields across EN, HI, GU, visual prompts, and community poll
                    _validate_package_safe(package)

                    # Pre-publish quality scoring & targeted optimization
                    mark_model_successful(model)
                    package = self._polish_trilingual_package(package, avoid_titles)

                    # Record topic history
                    record_topic_history(package.topic, package.english.title)
                    return package
                except Exception as e:
                    logger.warning(f"Model {model} failed for trilingual package: {e}.")
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        if self.rotate_api_key():
                            continue
                    break

        logger.warning("⚠️ All Gemini candidate models and API keys encountered rate limits (429/503). Activating autonomous high-retention Trilingual Shorts generator...")
        package = self._create_fallback_trilingual_package(chosen_pillar or specific_topic or "stoic mental resilience", avoid_titles=avoid_titles)
        record_topic_history(package.topic, package.english.title)
        return package

    def generate_script(self, niche: Optional[str] = None, specific_topic: Optional[str] = None, callback: Optional[Callable] = None) -> ShortsScript:
        # Pre-check network connectivity
        NetworkGuard.wait_for_network(callback=callback)
        niche = niche or config.DEFAULT_NICHE
        avoid_titles = self._get_avoid_titles()
        growth_intelligence = self.growth_engine.get_growth_prompt_context(content_format="shorts")
        archetype_instruction = _pick_narrative_archetype(avoid_titles, content_format="shorts")
        hook_examples = _sample_hook_formulas(count=3, include_indic=False)
        voice_guide = _load_voice_profile()

        history_instruction = ""
        if avoid_titles:
            formatted_history = "\n".join([f"- {t}" for t in avoid_titles[-20:]])
            history_instruction = f"""
CRITICAL UNIQUENESS REQUIREMENT:
You MUST generate a completely unique and novel topic that has NEVER been covered before.
DO NOT repeat or closely duplicate any of these recently generated or saturated videos:
{formatted_history}
"""

        recommended_topic = None if specific_topic else self._pick_recommended_topic(avoid_titles)
        chosen_topic = specific_topic or recommended_topic or random.choice(EXPANDED_GROWTH_THEMES)
        if specific_topic:
            chosen_topic_prompt = f"Specific Topic Requested: {specific_topic}"
        elif recommended_topic:
            chosen_topic_prompt = f"Recommended Growth Topic: {recommended_topic}\nBuild a fresh, specific angle around this topic."
        else:
            chosen_topic_prompt = (
                f"Theme Pillar: {chosen_topic}\n"
                "Create a fresh, mind-shifting, highly specific viral angle within this theme that immediately commands attention."
            )

        voice_section = f"\nCHANNEL VOICE PROFILE:\n{voice_guide}\n" if voice_guide else ""
        hooks_section = f"\nHOOK FORMULAS TO DRAW FROM:\n{hook_examples}\n" if hook_examples else ""

        system_instruction = (
            "You are an elite YouTube Shorts creator and scriptwriter specializing in strictly all-ages, family-friendly content: "
            "Mindset, Discipline, Health & Fitness Science, Stoic Philosophy, and Nature/Wildlife Parallels.\n\n"
            f"{config.SAFETY_GUARDRAILS}\n"
            f"{voice_section}"
            "STRICT SAFETY & 2026 YOUTUBE POLICY COMPLIANCE:\n"
            "1. Strictly G/PG all-ages safe: NO 18+, adult, nude, sexy, profanity, violence, weapons, alcohol, tobacco, drugs, gambling, or self-harm.\n"
            "2. NO fake-doctor/therapist/medical-diagnosis AI persona. Frame health, dopamine, sleep, and fitness strictly as educational summaries of published research.\n"
            "3. NO photorealistic deceptive claims.\n\n"
            "ANTI-TEMPLATE NARRATIVE ROTATION:\n"
            f"{archetype_instruction}\n"
            f"{hooks_section}\n"
            "2025-2026 SHORTS RETENTION ARCHITECTURE:\n"
            "- Scene 1 (0-1.5s cold open): Instant pattern interrupt + promise for a complete stranger. ZERO greetings/intros.\n"
            "- Scene 2: Expose the real cognitive/biological trap using plain concrete language (NEVER say 'Behavioral Glitch' or 'The Glitch').\n"
            "- Scene 3: Deliver the named mechanism, thinker (Marcus Aurelius, Epictetus, Zeno), or Rule #1 shift.\n"
            "- Scene 4: One immediate actionable step.\n"
            "- Final Scene: Seamless loop-bridge ending flowing straight back into Scene 1 (NO 'thanks for watching' / 'subscribe' cliff).\n"
            "- Total words: 60-140 words across 5-6 tight scenes (each estimated_duration_sec 3.0-4.5s; 28-55s sweet spot).\n"
            "- Visual prompts: Evocative faceless 9:16 cinematography (wildlife, nature, ancient stone, macro physics, moody study desk, calm silhouettes). Do NOT force 'talking speaker with mouth open' or hand-sign poses onto non-human/B-roll scenes. NO text rendered inside images.\n"
            "- Optional `sign_badge`: 2-3 clean words (e.g., '⏸ PAUSE', '🧠 RULE #1', '🎯 FOCUS', '✅ TRY THIS', '🔁 LOOP')."
        )

        prompt = f"""
Generate an exceptional and 100% UNIQUE YouTube Short script.

Target Audience: All Ages & Self-Improvers (Motivation, Fitness Science, Health, Stoicism, Discipline - Strictly Family-Friendly).
Niche/Theme: {niche}
{chosen_topic_prompt}
{growth_intelligence}
{history_instruction}

Requirements:
- 5 to 6 scenes total (3.0-4.5s each; 28-55s total).
- Total narration word count 60-140 words.
- Title <=55-60 chars (hook in first 35 chars) ending with #Shorts.
- Description includes 2 concise sentences + 3-5 clean hashtags (#shorts #discipline #mindset #stoicism).
- 10-15 YouTube keyword tags.
- Category ID default: "{config.DEFAULT_CATEGORY_ID}".
- Pinned comment: 1 crisp binary or identity question tied directly to the Short.
"""

        candidate_models = get_candidate_models(preferred=self.model_name, tier="hydrogen")

        last_error = None
        for model in candidate_models:
            for key_attempt in range(len(self.api_keys)):
                try:
                    logger.info(f"Generating YouTube Shorts script using Gemini model: {model} (key #{self.current_key_idx + 1})")
                    response = self.client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            response_mime_type="application/json",
                            response_schema=ShortsScript,
                            temperature=0.8,
                        ),
                    )
                    raw_text = response.text
                    script_data = json.loads(raw_text)
                    script = ShortsScript(**script_data)

                    # Validate ALL fields for family safety & 2026 compliance
                    _validate_short_safe(script)
                    mark_model_successful(model)

                    # Pre-publish quality audit & targeted polish pass
                    script = self._polish_shorts_script(script, avoid_titles)

                    # Record to history for future uniqueness
                    record_topic_history(script.topic, script.title)
                    return script
                except Exception as e:
                    logger.warning(f"Model {model} failed with: {e}.")
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        if self.rotate_api_key():
                            continue
                    last_error = e
                    break

        logger.warning(f"⚠️ All Gemini models and API keys encountered rate limits (429/503): {last_error}. Activating autonomous high-retention Shorts script generator...")
        script = self._create_fallback_shorts_script(chosen_topic, avoid_titles=avoid_titles)
        record_topic_history(script.topic, script.title)
        return script

    def generate_long_video_script(
        self,
        topic: Optional[str] = None,
        seed_topic: Optional[str] = None,
        callback: Optional[Callable] = None,
    ) -> LongVideoScript:
        """
        Generates a high-retention standard YouTube landscape video script (16:9 widescreen)
        built on the 2025-2026 focused-explainer architecture: 3-job 0-30s hook, contrast loops,
        chapter re-hooks, named real-world anchors, bounded protocol payoff, and next-problem bridge outro.
        """
        NetworkGuard.wait_for_network(callback=callback)
        avoid_titles = self._get_avoid_titles()
        growth_intelligence = self.growth_engine.get_growth_prompt_context(content_format="long")
        archetype_instruction = _pick_narrative_archetype(avoid_titles, content_format="long")
        hook_examples = _sample_hook_formulas(count=3, include_indic=False)
        voice_guide = _load_voice_profile()

        recommended_topic = None if (topic or seed_topic) else self._pick_recommended_topic(avoid_titles)
        chosen_topic = topic or seed_topic or recommended_topic or random.choice(EXPANDED_GROWTH_THEMES)

        history_instruction = ""
        if avoid_titles and not topic:
            formatted_history = "\n".join([f"- {t}" for t in avoid_titles[-20:]])
            history_instruction = f"""
CRITICAL UNIQUENESS REQUIREMENT:
Ensure this topic and title are 100% unique and fresh. NEVER repeat generic 'Masterclass Guide' titles or any of these:
{formatted_history}
"""

        voice_section = f"\nCHANNEL VOICE PROFILE:\n{voice_guide}\n" if voice_guide else ""
        hooks_section = f"\nHOOK FORMULAS TO DRAW FROM:\n{hook_examples}\n" if hook_examples else ""

        system_instruction = (
            "You are an elite YouTube retention & packaging producer building high-satisfaction 16:9 landscape videos "
            "(Education / Mindset / Stoicism / Neuroscience / Health & Fitness Science / Nature Metaphors).\n"
            "Model the pacing and clarity of a focused 10-16 min explainer (delivered across tight, punchy sequential chapters).\n\n"
            f"{config.SAFETY_GUARDRAILS}\n"
            f"{voice_section}"
            "STRICT SAFETY & 2026 YOUTUBE POLICY COMPLIANCE:\n"
            "- Strictly G/PG all-ages safe: NO 18+, adult, nude, sexy, profanity, violence, weapons, alcohol, tobacco, drugs, gambling, or self-harm.\n"
            "- NO fake-doctor/therapist AI persona giving medical or diagnosis advice. Frame health, sleep, dopamine, and fitness strictly as educational summaries of published research.\n"
            "- NO photorealistic deceptive claims.\n"
            "- ANTI-SLOP ORIGINALITY: Include named real-world anchors (e.g., Zeno, Marcus Aurelius, Epictetus, Seneca, or widely documented biology/psychology principles) and distinct insights—zero generic filler.\n\n"
            "ANTI-TEMPLATE NARRATIVE ROTATION:\n"
            f"{archetype_instruction}\n"
            f"{hooks_section}\n"
            "2025-2026 LONG-FORM RETENTION ARCHITECTURE:\n"
            "1. Scene 1 — 3-Job Hook (0-30s): (a) Confirm title/thumbnail promise immediately, (b) establish stakes/credibility, (c) open a curiosity loop whose payoff lands later. ZERO logos, intros, or 'Hey guys welcome back'.\n"
            "2. Scene 2 — The Trap / Misconception: Validate viewer pain and show why common advice fails (problem before solution).\n"
            "3. Scenes 3-5 — Core Mechanism & Story Spine: Alternate micro-story/nature metaphor -> science/Stoic principle -> everyday example. Weave contrast loops ('Most people think X. What actually happens is Y.'), pattern interrupts (every 45-90s equivalent), and re-hooks at every chapter boundary.\n"
            "4. Scene 6 — Bounded Protocol Payoff: Close the main open loop with a concrete, numbered, time-bounded action plan (e.g., 20-min boredom reset, 3-question fear check).\n"
            "5. Final Scene — Next-Problem Bridge Outro: NEVER say 'in conclusion' or 'thanks for watching'. Frame the NEXT problem created by today's solution and bridge naturally to a companion video/playlist (session-extension signal).\n\n"
            "2026 PACKAGING RULES (TITLE + THUMBNAIL = 1 UNIT):\n"
            "- Title: **30-50 characters**, **Sentence case or Title Case — NO ALL CAPS** for Education/Mindset (AIR Media-Tech 2026 study), NO #Shorts tag, NO 'Masterclass Guide', NO 'Glitch'. Use curiosity gap, viewer question, specific number, or restrained brackets like '(Science Explained)'.\n"
            "- Thumbnail_Headline: **0-3 bold words** using COMPLETELY DIFFERENT words from the title (zero duplication!).\n"
            "- Thumbnail_Accent: Optional 2-3 word complementary kicker (never 'WATCH BEFORE IT IS TOO LATE').\n"
            "- Thumbnail_Visual_Prompt: ONE clear focal subject with clean visual contrast and uncluttered negative space on the left third for 0-3 word text.\n"
            "- Chapters in description: valid YouTube format starting at `00:00`, >=3 chapters, >=10s each, **curiosity/keyword-rich labels** (e.g., `00:25 Why Dopamine Drops Below Baseline`, never `Point 2`).\n"
            "- Pinned Comment: One specific 7-day commitment or reflection question.\n"
            "- Visual prompts: CTV-readable 16:9 widescreen editorial stills (ARRI Alexa LF, 35mm anamorphic lens, natural cinematic lighting, all-ages safe, NO text rendered inside images)."
        )

        prompt = f"""
Generate a complete, high-retention Standard YouTube Landscape Video script (16:9 format).

Core Topic: {chosen_topic}
{f'(Selected from channel GrowthEngine recommended_next_topics)' if recommended_topic else ''}
{growth_intelligence}
{history_instruction}

Ensure valid curiosity-rich chapter breakdown starting at 00:00, a 2-line above-fold description summary, a binge-loop next-video note, and 3-5 clean hashtags.
Enforce strict G/PG all-ages safety and 2026 policy compliance.
"""
        candidate_models = get_candidate_models(preferred=self.model_name, tier="hydrogen")

        last_error = None
        for model in candidate_models:
            for key_attempt in range(len(self.api_keys)):
                try:
                    logger.info(f"Generating Standard YouTube Video script using Gemini model: {model} (key #{self.current_key_idx + 1})")
                    response = self.client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            response_mime_type="application/json",
                            response_schema=LongVideoScript,
                            temperature=0.75,
                        ),
                    )
                    raw_text = response.text
                    script_data = json.loads(raw_text)
                    script = LongVideoScript(**script_data)

                    # Validate ALL fields for family safety & 2026 policy compliance
                    _validate_long_safe(script)
                    mark_model_successful(model)
                    script = self._polish_long_script(script, avoid_titles)

                    record_topic_history(script.topic, script.title)
                    return script
                except Exception as e:
                    logger.warning(f"Model {model} failed for long video script: {e}.")
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        if self.rotate_api_key():
                            continue
                    last_error = e
                    break

        logger.warning(f"⚠️ All Gemini models and API keys encountered rate limits or errors: {last_error}. Activating autonomous high-quality standard video script generator...")
        script = self._create_fallback_long_video_script(chosen_topic, avoid_titles=avoid_titles)
        record_topic_history(script.topic, script.title)
        return script

    def _create_fallback_long_video_script(self, topic: str, avoid_titles: Optional[List[str]] = None) -> LongVideoScript:
        """
        Constructs a unique, high-CTR, family-safe LongVideoScript when Gemini API quota
        is temporarily exceeded, varying title & framing (30-50 chars Title Case, NO ALL CAPS).
        """
        avoid = avoid_titles or self._get_avoid_titles()
        raw_clean = re.sub(r"[^a-zA-Z0-9\s,&:'-]", "", (topic or "Daily Focus")).strip()
        # Detect if the topic is already a question/imperative clause (e.g. "Why Procrastination Happens", "How Sleep Works")
        clause_match = re.match(
            r"^(?:why|how|what|when|where|stop|never|don't|dont|avoid|fix|quit|beat)\b\s+(.*)",
            raw_clean,
            flags=re.IGNORECASE,
        )
        is_clause = bool(clause_match)
        noun_source = clause_match.group(1) if clause_match else raw_clean
        # Strip leading filler articles and trailing intransitive verbs for clean template slots
        noun_source = re.sub(r"^(?:you|your|to|the|a|an)\s+", "", noun_source.strip(), flags=re.IGNORECASE)
        noun_source = re.sub(r"\s+(?:happens|works|matters|fails|starts|stops|feels|is|are)\s*$", "", noun_source.strip(), flags=re.IGNORECASE)
        short_focus = " ".join(noun_source.split()[:3]).title() or "Deep Focus"

        title_candidates = []
        if is_clause:
            clean_clause = re.sub(r"\s+", " ", raw_clean).strip().title()
            second_suffix = "What Actually Helps" if "work" in clean_clause.lower() else "What Works"
            if len(clean_clause) <= 38:
                title_candidates.append((f"{clean_clause} (3 Fixes)", "NOT LAZY", "BIOLOGY SHIFT"))
                title_candidates.append((f"{clean_clause}: {second_suffix}", "TRUE CAUSE", "SCIENCE VIEW"))
            elif len(clean_clause) <= 50:
                title_candidates.append((clean_clause, "NOT LAZY", "BIOLOGY SHIFT"))
            title_candidates.extend([
                (f"3 Steps to Fix {short_focus}", "SILENT DRAIN", "7-DAY RESET"),
                (f"The Real Truth on {short_focus}", "TRUE CAUSE", "SCIENCE VIEW"),
                (f"5 Minutes to Reset {short_focus}", "5 MIN RULE", "HABIT LOOP"),
            ])
        else:
            title_candidates.extend([
                (f"Why You Lose {short_focus} (3 Fixes)", "NOT LAZY", "BIOLOGY SHIFT"),
                (f"3 Habits Draining Your {short_focus}", "SILENT DRAIN", "7-DAY RESET"),
                (f"How Calm Minds Build {short_focus}", "BRAIN RESET", "ZERO HYPE"),
                (f"5 Minutes to Reset {short_focus}", "5 MIN RULE", "HABIT LOOP"),
                (f"Why Willpower Fails {short_focus}", "TRUE CAUSE", "SCIENCE VIEW"),
            ])
        chosen_title, headline, accent = title_candidates[0]
        for cand_title, cand_hl, cand_acc in title_candidates:
            cand_fit = cand_title if len(cand_title) <= 50 else cand_title[:50].rsplit(" ", 1)[0]
            if not is_repetitive_title(cand_fit, avoid):
                chosen_title, headline, accent = cand_fit, cand_hl, cand_acc
                break
        if is_repetitive_title(chosen_title, avoid):
            chosen_title = f"{short_focus}: 3 Rules ({time.strftime('%b %d')})"[:50]

        description = f"""You're not lazy — constant stimulation quietly drains your {short_focus} before the day even begins.
Here is the research-backed 3-step protocol built around Stoic focus and habit design.

Chapters:
00:00 Why Energy Drops Before Noon
00:18 The Hidden Attention Trap
00:36 Why Willpower Alone Backfires
00:54 The 3-Step Daily Protocol
01:14 What Happens After 7 Days

Educational note: Content summarizes published psychology and Stoic philosophy concepts for learning only — not medical advice.
Watch next: Check the Daily Growth playlist on this channel for the sleep-cycle reset that powers morning focus.

#focus #discipline #stoicism #habits #mindset"""

        tags = [
            "self improvement", "focus habits", "discipline", "dopamine baseline",
            "stoic mindset", "marcus aurelius", "daily growth", "mental clarity",
            "productivity science", "morning routine", "how to focus", "anushasan",
        ]

        scenes = [
            LongVideoScene(
                scene_number=1,
                chapter_title="Why Energy Drops Before Noon",
                narration=(
                    f"If you start the morning busy yet finish exhausted with zero progress on {short_focus}, it is not a character flaw. "
                    f"You're about to see the exact brain trap that burns attention early, plus a 3-step protocol you can test in under five minutes today."
                ),
                visual_prompt=(
                    "Cinematic 16:9 widescreen shot of morning fog lifting off a quiet pine ridge toward golden sunrise, "
                    "clean high-contrast composition, ARRI Alexa LF, 35mm anamorphic lens, 8k, no text"
                ),
                estimated_duration_sec=16.0,
            ),
            LongVideoScene(
                scene_number=2,
                chapter_title="The Hidden Attention Trap",
                narration=(
                    "Most people think procrastination means laziness. What actually happens in neuroscience research is simpler: "
                    "fast feeds spike novelty early, making slow deep work feel uncomfortable by comparison. "
                    "But knowing the trap isn't enough when stress hits — here is why forcing harder backfires."
                ),
                visual_prompt=(
                    "Cinematic 16:9 macro shot of brass clockwork gears slowing in warm dramatic chiaroscuro lighting, "
                    "shallow depth of field, ARRI Alexa LF, 35mm lens, documentary realism, 8k, no text"
                ),
                estimated_duration_sec=17.0,
            ),
            LongVideoScene(
                scene_number=3,
                chapter_title="Why Willpower Alone Backfires",
                narration=(
                    "Two thousand years ago, Epictetus warned that fighting every impulse drains peace of mind. "
                    "Trying to brute-force focus inside a noisy environment wears willpower thin before noon. "
                    "That is why calm performers redesign friction instead of chasing motivation."
                ),
                visual_prompt=(
                    "Cinematic 16:9 widescreen shot of ancient classical stone columns bathed in crisp golden morning sunbeams, "
                    "quiet architectural symmetry, ARRI Alexa LF, 35mm anamorphic lens, 8k, no text"
                ),
                estimated_duration_sec=16.0,
            ),
            LongVideoScene(
                scene_number=4,
                chapter_title="The 3-Step Daily Protocol",
                narration=(
                    "Step one: protect the first 30 minutes after waking from rapid feeds and step into natural daylight. "
                    "Step two: apply the 20-second rule so your hardest task opens instantly while distractions sit one room away. "
                    "Step three: defend one uninterrupted 60-minute deep block before checking messages."
                ),
                visual_prompt=(
                    "Cinematic 16:9 widescreen shot of a minimalist walnut study desk with open journal, brass pen, and warm sunlight shafts, "
                    "calm purposeful atmosphere, ARRI Alexa LF, 35mm anamorphic prime lens, 8k, no text"
                ),
                estimated_duration_sec=18.0,
            ),
            LongVideoScene(
                scene_number=5,
                chapter_title="What Happens After 7 Days",
                narration=(
                    f"Run that 3-step {short_focus} test for seven mornings and watch resistance drop. "
                    "Once your focus holds steady, the next bottleneck is deep recovery — because tired brains still slip back into scrolling. "
                    "Watch the sleep-cycle reset linked next on screen to lock in both halves of the system."
                ),
                visual_prompt=(
                    "Cinematic 16:9 wide shot of a lone eagle soaring calmly above mist-covered granite peaks at dawn, "
                    "crisp horizon, natural light, ARRI Alexa LF, 35mm lens, 8k, no text"
                ),
                estimated_duration_sec=16.0,
            ),
        ]

        return LongVideoScript(
            topic=short_focus,
            title=chosen_title[:80],
            description=description,
            tags=tags,
            category_id=config.DEFAULT_CATEGORY_ID,
            thumbnail_headline=headline,
            thumbnail_accent=accent,
            thumbnail_visual_prompt=(
                "High-contrast 16:9 landscape thumbnail artwork of an ancient marble Stoic bust lit by warm golden rim light "
                "on the right half, deep dark clean negative space on the left third for 2-3 bold words, ARRI Alexa LF, 35mm lens, 8k, no text"
            ),
            scenes=scenes,
            pinned_comment=f"Which of the 3 steps for {short_focus} will you commit to for the next 7 days? Reply 1, 2, or 3 below.",
        )

    def _create_fallback_trilingual_package(
        self,
        topic: str,
        avoid_titles: Optional[List[str]] = None,
    ) -> TrilingualShortsPackage:
        """
        Constructs a fresh, fast-paced, non-duplicate TrilingualShortsPackage
        across English, Hindi (Devanagari), and Gujarati when Gemini API quota
        is exhausted, selecting from a rotating multi-topic pool and filtering
        out saturated/recently uploaded titles.
        """
        avoid_titles = avoid_titles if avoid_titles is not None else self._get_avoid_titles()
        presets = [
            {
                "keywords": ["sleep", "morning", "health", "energy", "vitality"],
                "theme_cat": "health_habits",
                "pillar": "Practical Daily Health Habits",
                "en_title": "Why 90% Wake Up Exhausted After 8 Hours #Shorts",
                "hi_title": "8 घंटे सोने के बाद भी थकान क्यों रहती है #Shorts",
                "gu_title": "8 કલાક ઊંઘ્યા પછી પણ થાક કેમ લાગે છે #Shorts",
                "en_s": [
                    "You slept eight full hours, yet your brain feels completely foggy.",
                    "Sleep research points to a 90-minute cycle alarm ringing too late.",
                    "Waking mid-deep-sleep floods your mind with heavy sleep inertia.",
                    "Set a 45-minute screen curfew and cool room temperature tonight.",
                    "Follow that one clock tonight, and that is the exact reason...",
                ],
                "hi_s": [
                    "आठ घंटे की नींद के बाद भी आपका दिमाग भारी और थका क्यों लगता है?",
                    "क्योंकि आप अपनी 90 मिनट की गहरी sleep cycle के बीच उठ जाते हैं।",
                    "अधूरी cycle में जागने से पूरा दिन आलस और भारीपन रहता है।",
                    "आज रात सोने से 45 मिनट पहले phone बंद करें और कमरा ठंडा रखें।",
                    "इस 90 मिनट की घड़ी को समझ लिया, तो यही असली कारण है कि...",
                ],
                "gu_s": [
                    "આઠ કલાકની પૂરી ઊંઘ પછી પણ સવારે મગજ ભારે કેમ લાગે છે?",
                    "કારણ કે તમે 90 મિનિટની ઊંડી sleep cycle વચ્ચે જાગી જાઓ છો.",
                    "અધૂરી cycle માં ઉઠવાથી આખો દિવસ સુસ્તી અને થાક લાગ્યા કરે છે.",
                    "આજે રાત્રે સૂવાના 45 મિનિટ પહેલાં phone બંધ કરી રૂમ ઠંડો રાખો.",
                    "જો આ ઊંઘનું ચક્ર સમજી લેશો, તો એ જ સાચું કારણ છે કે...",
                ],
                "poll_q": "What ruins your morning energy most often?",
                "poll_opts": ["Late phone scrolling", "Irregular wake time", "Heavy late dinner", "Waking mid-cycle"],
                "en_pin": "1 = Night scroll trap, 2 = Morning snooze trap — which one are you fixing tonight?",
                "hi_pin": "1 = रात की phone scrolling, 2 = सुबह का snooze — आज किसे ठीक करेंगे?",
                "gu_pin": "1 = રાત્રે phone scroll, 2 = સવારે snooze — આજે શું બદલશો?",
            },
            {
                "keywords": ["money", "financ", "wealth", "rich", "spend"],
                "theme_cat": "financial_discipline",
                "pillar": "Realistic Financial Discipline",
                "en_title": "The 72-Hour Rule Quiet Savers Swear By #Shorts",
                "hi_title": "पैसा बचाने का 72 घंटे वाला शांत नियम #Shorts",
                "gu_title": "પૈસા બચાવવાનો 72 કલાકનો અનોખો નિયમ #Shorts",
                "en_s": [
                    "Most savings vanish on things you barely remember three days later.",
                    "Impulse buying chases a quick dopamine hit before logic wakes up.",
                    "Wait 72 hours before buying anything you did not already plan for.",
                    "Most of the time, the urge drops away while your savings grow quietly.",
                    "Try this 72-hour pause for thirty days, and notice how fast...",
                ],
                "hi_s": [
                    "ज्यादातर कमाई ऐसी चीजों में जाती है जिन्हें आप तीन दिन बाद भूल जाते हैं।",
                    "जल्दबाजी की shopping दिमाग में quick dopamine देकर बजट तोड़ देती है।",
                    "किसी भी बिना प्लान वाली चीज से पहले 72 घंटे का pause जरूर रखें।",
                    "ज्यादातर मामलों में इच्छा खुद शांत हो जाती है और savings बढ़ती है।",
                    "तीस दिन इस शांत नियम को आजमाएं, फिर खुद देखें कि कैसे...",
                ],
                "gu_s": [
                    "મોટાભાગની કમાણી એવી વસ્તુઓમાં જાય છે જે ત્રણ દિવસમાં ભૂલાઈ જાય છે.",
                    "ઉતાવળી ખરીદી મગજના આવેગનો ફાયદો ઉઠાવી બચત તોડી નાખે છે.",
                    "કોઈ પણ બિનજરૂરી વસ્તુ લેતા પહેલા 72 કલાક રાહ જોવાની ટેવ પાડો.",
                    "મોટાભાગના કિસ્સામાં લેવાની ઈચ્છા ઓગળી જશે અને savings વધશે.",
                    "ત્રીસ દિવસ આ શાંત નિયમ અપનાવો, અને જુઓ કે કેવી રીતે...",
                ],
                "poll_q": "Which money habit helps you save the most?",
                "poll_opts": ["72-hour wait rule", "Auto-transfer on payday", "Planned shopping list", "Tracking subscriptions"],
                "en_pin": "Which saves you more: 1 = 72-hour wait rule, 2 = Fixed monthly list?",
                "hi_pin": "आपकी बचत कौन बढ़ाता है: 1 = 72-घंटे का नियम, 2 = पहले से list?",
                "gu_pin": "તમારી બચત શેનાથી વધે: 1 = 72-કલાકનો નિયમ, 2 = નક્કી કરેલી યાદી?",
            },
            {
                "keywords": ["focus", "dopamine", "phone", "procrastin", "productiv"],
                "theme_cat": "focus_psychology",
                "pillar": "Deep Focus & Attention Mastery",
                "en_title": "Why 5 Minutes Of Boredom Fixes Broken Focus #Shorts",
                "hi_title": "5 मिनट बोर होने से focus तेज कैसे होता है #Shorts",
                "gu_title": "5 મિનિટ શાંત બેસવાથી ફોકસ કેમ બમણું થાય છે #Shorts",
                "en_s": [
                    "You stare at work for an hour yet finish almost nothing meaningful.",
                    "Constant micro-scrolls keep your brain chasing cheap novelty.",
                    "Sit in silence for five plain minutes before starting your hardest task.",
                    "When outside noise drops, deep focus suddenly feels natural and clear.",
                    "Give your mind five empty minutes tomorrow morning, and see why...",
                ],
                "hi_s": [
                    "आप एक घंटे काम के सामने बैठते हैं, फिर भी काम पूरा क्यों नहीं होता?",
                    "बार-बार phone check करने से दिमाग की deep focus ताकत घटती है।",
                    "सबसे कठिन काम से पहले बस 5 मिनट बिना phone चुपचाप बैठें।",
                    "जैसे ही शोर शांत होता है, दिमाग अपने आप काम में लग जाता है।",
                    "कल सुबह दिमाग को पांच शांत मिनट देकर देखें, और समझें कि...",
                ],
                "gu_s": [
                    "એક કલાક કામ સામે બેઠા પછી પણ અગત્યનું કામ કેમ પૂરું નથી થતું?",
                    "વારંવાર phone ચેક કરવાની ટેવ મગજનું deep focus નબળું પાડે છે.",
                    "સૌથી અઘરું કામ શરૂ કરતા પહેલા માત્ર 5 મિનિટ શાંત બેસો.",
                    "જ્યારે બહારનો શોર બંધ થાય, ત્યારે એકાગ્રતા આપમેળે લાગી જાય છે.",
                    "કાલે સવારે મગજને ફક્ત પાંચ ખાલી મિનિટ આપો, અને જુઓ કે...",
                ],
                "poll_q": "What kills your deep work streak fastest?",
                "poll_opts": ["Phone notifications", "Tab switching", "Unclear first step", "Mental fatigue"],
                "en_pin": "What breaks your focus first: 1 = Notifications, 2 = Overthinking the start?",
                "hi_pin": "आपका focus पहले क्या तोड़ता है: 1 = Notifications, 2 = Overthinking?",
                "gu_pin": "તમારું ફોકસ પહેલા કોણ તોડે છે: 1 = Notifications, 2 = વધુ વિચારવું?",
            },
            {
                "keywords": ["stoic", "calm", "anger", "mind", "stress", "resilien"],
                "theme_cat": "stoic_resilience",
                "pillar": "Stoic Mental Resilience",
                "en_title": "The 3-Second Stoic Trick That Disarms Any Insult #Shorts",
                "hi_title": "गुस्सा और अपमान शांत करने की 3-सेकंड की ट्रिक #Shorts",
                "gu_title": "ગુસ્સો અને અપમાન શાંત કરવાની 3-સેકન્ડની રીત #Shorts",
                "en_s": [
                    "One rude comment can hijack your mood for the entire afternoon.",
                    "Ego wants an instant reply, which hands away your calm for free.",
                    "Pause for three silent seconds and look steadily before answering.",
                    "Marcus Aurelius lived by that pause — it keeps control in your hands.",
                    "Use silence before speaking next time, and that is exactly why...",
                ],
                "hi_s": [
                    "किसी की एक कड़वी बात आपका पूरा दिन खराब कर सकती है।",
                    "अहंकार तुरंत जवाब मांगता है और हम अपनी शांति खो देते हैं।",
                    "जवाब देने से पहले बस 3 सेकंड शांत रहकर सामने वाले को देखें।",
                    "यह छोटा pause तनाव कम करता है और control आपके हाथ में रखता है।",
                    "अगली बार बोलने से पहले तीन सेकंड रुकें, और यही कारण है कि...",
                ],
                "gu_s": [
                    "કોઈની એક કડવી વાત તમારો આખો દિવસ બગાડી શકે છે.",
                    "આપણો અહંકાર તરત જવાબ આપવા દોડે છે અને શાંતિ છીનવાઈ જાય છે.",
                    "જવાબ આપતા પહેલા માત્ર 3 સેકન્ડ શાંત રહીને સામે જુઓ.",
                    "આ નાનો વિરામ તમારી શાંતિ જાળવે છે અને પરિસ્થિતિ સંભાળી લે છે.",
                    "આવતી વખતે બોલતા પહેલા ત્રણ સેકન્ડ થોભી જુઓ, એટલે સમજાશે કે...",
                ],
                "poll_q": "How do you stay calm during unfair criticism?",
                "poll_opts": ["Pause 3 seconds", "Ask a calm question", "Walk away briefly", "Reframe objectively"],
                "en_pin": "Under pressure, which works better for you: 1 = 3-second silence, 2 = Walking away?",
                "hi_pin": "गुस्से में क्या बेहतर काम करता है: 1 = 3-सेकंड चुप रहना, 2 = वहां से हटना?",
                "gu_pin": "ગુસ્સામાં શું વધુ મદદ કરે છે: 1 = 3-સેકન્ડ મૌન, 2 = શાંતિથી દૂર જવું?",
            },
            {
                "keywords": ["respect", "charisma", "speak", "social", "confiden", "eagle", "lion", "wolf"],
                "theme_cat": "nature_parallel",
                "pillar": "Nature & Composure Mastery",
                "en_title": "Why An Eagle Never Fights Crows At Low Altitude #Shorts",
                "hi_title": "बाज़ कौवों से नीचे क्यों नहीं लड़ता #Shorts",
                "gu_title": "ગરુડ ક્યારેય નીચે કાગડાઓ સાથે કેમ નથી લડતું #Shorts",
                "en_s": [
                    "An eagle never wastes energy fighting crows at ground level.",
                    "Most people argue with every loud distraction and lose their focus.",
                    "The eagle simply opens its wings and climbs into thinner, colder air.",
                    "Higher standards silence petty noise without saying a single word.",
                    "Keep climbing toward your real work today, and remember why...",
                ],
                "hi_s": [
                    "बाज़ कभी जमीन के पास कौवों से उलझकर अपनी energy नहीं गंवाता।",
                    "ज्यादातर लोग हर बहस में पड़कर अपना focus और शांति खो देते हैं।",
                    "बाज़ सिर्फ अपने पंख खोलता है और आसमान में बहुत ऊपर उठ जाता है।",
                    "ऊंचाई पर पहुंचते ही शोर खुद शांत हो जाता है, बिना कुछ कहे।",
                    "आज हर बेकार बहस से ऊपर उठकर देखें, और याद रखें कि...",
                ],
                "gu_s": [
                    "ગરુડ ક્યારેય નીચે કાગડાઓ સાથે લડીને પોતાની શક્તિ નથી બગાડતું.",
                    "મોટાભાગના લોકો દરેક નાની દલીલમાં ફસાઈને પોતાનું ફોકસ ગુમાવે છે.",
                    "ગરુડ માત્ર પોતાની પાંખો ફેલાવીને આકાશમાં ખૂબ ઊંચે ઊડી જાય છે.",
                    "ઊંચાઈ પર પહોંચતા જ બધો શોર કોઈ શબ્દ વિના શાંત થઈ જાય છે.",
                    "આજે દરેક નકામી દલીલથી ઉપર ઊઠો, અને યાદ રાખો કે...",
                ],
                "poll_q": "Which nature mindset resonates most with you right now?",
                "poll_opts": ["Eagle (altitude)", "Wolf (patience)", "Bamboo (resilience)", "Ant (consistency)"],
                "en_pin": "Which mindset hits hardest right now: 1 = Eagle, 2 = Wolf, 3 = Bamboo?",
                "hi_pin": "आज कौन सा mindset सबसे ज्यादा जुड़ा: 1 = बाज़, 2 = भेड़िया, 3 = बांस?",
                "gu_pin": "આજે કયો સ્વભાવ વધુ ગમે છે: 1 = ગરુડ, 2 = વરુ, 3 = વાંસ?",
            },
            {
                "keywords": ["habit", "discipline", "gym", "consisten", "routine"],
                "theme_cat": "habit_architecture",
                "pillar": "Habit & Identity Architecture",
                "en_title": "The Two-Day Rule That Never Breaks A Habit Streak #Shorts",
                "hi_title": "आदत न टूटने देने का अचूक 2-दिन वाला नियम #Shorts",
                "gu_title": "સારી ટેવ ક્યારેય ન તૂટે તેનો 2-દિવસનો નિયમ #Shorts",
                "en_s": [
                    "One missed workout quietly turns into quitting for three whole months.",
                    "Perfectionism fools you into thinking a bad day means starting over.",
                    "Never miss twice: do a five-minute minimum version on tough days.",
                    "Showing up briefly keeps your habit identity alive all year.",
                    "Protect day two at all costs, and you will see why...",
                ],
                "hi_s": [
                    "एक दिन की छुट्टी धीरे-धीरे तीन महीने के आलस में बदल जाती है।",
                    "परफेक्ट बनने की सोच हमें छोटे कदम लेने से भी रोकती है।",
                    "कभी लगातार दो दिन मत छोड़िए: व्यस्त दिन बस 5 मिनट जरूर करें।",
                    "छोटी consistency पूरे साल आपकी अच्छी habit को टूटने नहीं देती।",
                    "दूसरे दिन को किसी भी कीमत पर बचा लें, फिर देखिए कि कैसे...",
                ],
                "gu_s": [
                    "એક દિવસની છૂટછાટ ધીમે ધીમે ત્રણ મહિનાની આળસમાં ફેરવાઈ જાય છે.",
                    "બધું પરફેક્ટ કરવાની જીદ આપણને નાના પ્રયાસોથી પણ દૂર રાખે છે.",
                    "ક્યારેય સતત બે દિવસ ન ચૂકો: વ્યસ્ત દિવસે પણ 5 મિનિટ જરૂર કરો.",
                    "નાનકડું સાતત્ય આખું વર્ષ તમારી સારી ટેવને જીવંત રાખે છે.",
                    "બીજા દિવસને કોઈ પણ ભોગે જાળવી રાખો, અને પછી જુઓ કે...",
                ],
                "poll_q": "How do you recover after missing a habit day?",
                "poll_opts": ["Never miss twice rule", "5-minute minimum", "Lower daily friction", "Restart next morning"],
                "en_pin": "Which habit are you protecting with the 2-day rule this week?",
                "hi_pin": "इस हफ्ते 2-दिन के नियम से आप कौन सी habit बचा रहे हैं?",
                "gu_pin": "આ અઠવાડિયે 2-દિવસના નિયમથી તમે કઈ ટેવ સાચવશો?",
            },
        ]

        topic_lower = (topic or "").lower()
        fresh_presets = [
            p for p in presets
            if not is_repetitive_title(p["en_title"], avoid_titles)
        ] or presets

        matched = [
            p for p in fresh_presets
            if any(k in topic_lower for k in p["keywords"])
        ]
        if matched:
            chosen = matched[int(time.time()) % len(matched)]
        else:
            chosen = fresh_presets[int(time.time() // 60) % len(fresh_presets)]

        # Fix minor mixed-script character guard in Gujarati title safety
        theme_cat = chosen["theme_cat"]
        pillar_name = chosen["pillar"]
        base_prompt = (
            "Cinematic 9:16 vertical editorial film frame, natural warm key lighting, "
            "shallow depth of field, ARRI Alexa LF 35mm documentary realism, 8k detail, strictly all-ages safe, no text overlay"
        )
        scene_styles = [
            "dramatic dawn light breaking across misty granite peaks, crisp contrast",
            "close-up macro atmospheric shot of mechanical clockwork gears and falling hourglass sand",
            "minimalist walnut study desk with open notebook, brass pen, and morning shadow geometry",
            "calm solitary silhouette beside a tall window overlooking sunrise horizon",
            "wide tranquil mountain vista bathed in warm golden light mirroring opening frame mood",
        ]
        badges_map = {
            "en": ["⏸ PAUSE", "🧠 THE TRAP", "⚡ SHIFT", "✅ TRY THIS", "🔁 REMEMBER"],
            "hi": ["⏸ ध्यान दें", "🧠 असली सच", "⚡ नियम", "✅ आज करें", "🔁 याद रखें"],
            "gu": ["⏸ થોભો", "🧠 સાચું કારણ", "⚡ નિયમ", "✅ આ કરો", "🔁 યાદ રાખો"],
        }

        def _make_lang_scenes(lines: List[str], lang_code: str) -> List[Scene]:
            durations = [3.8, 3.8, 4.0, 4.0, 3.6]
            badges = badges_map[lang_code]
            return [
                Scene(
                    scene_number=idx + 1,
                    narration=lines[idx],
                    speaker_entity="Faceless Cinematic Scene",
                    speaking_action="Smooth visual storytelling motion matching narration beat",
                    proper_sign=f"Visual focus beat #{idx + 1}",
                    sign_badge=badges[idx],
                    visual_prompt=f"{base_prompt}, {scene_styles[idx]}",
                    estimated_duration_sec=durations[idx],
                )
                for idx in range(5)
            ]

        en_vo = " ".join(chosen["en_s"])
        hi_vo = " ".join(chosen["hi_s"])
        gu_vo = " ".join(chosen["gu_s"])

        poll = CommunityPoll(
            question=chosen["poll_q"],
            options=chosen["poll_opts"],
            post_text=f"{chosen['poll_q']} Share your pick below! #DailyGrowth #Mindset",
        )

        # Normalize Gujarati title if any Devanagari glyph slipped in
        gu_title = chosen["gu_title"].replace("स", "સ").replace("क", "ક")

        english_pkg = LanguageScript(
            language="en",
            title=chosen["en_title"],
            description=f"{chosen['en_s'][0]} {chosen['en_s'][2]}",
            hashtags="#shorts #mindset #discipline #DailyGrowth",
            tags=["Daily Growth", pillar_name, "Self Improvement", "Psychology", "Shorts"],
            voiceover_script=en_vo,
            pinned_comment=chosen["en_pin"],
            scenes=_make_lang_scenes(chosen["en_s"], "en"),
        )
        hindi_pkg = LanguageScript(
            language="hi",
            title=chosen["hi_title"],
            description=f"{chosen['hi_s'][0]} {chosen['hi_s'][2]}",
            hashtags="#shorts #hindimotivation #mindset #DailyGrowth",
            tags=["डेली ग्रोथ", "आत्म विकास", "मानसिक मजबूती", "प्रेरणा", "शॉर्ट्स"],
            voiceover_script=hi_vo,
            pinned_comment=chosen["hi_pin"],
            scenes=_make_lang_scenes(chosen["hi_s"], "hi"),
        )
        gujarati_pkg = LanguageScript(
            language="gu",
            title=gu_title,
            description=f"{chosen['gu_s'][0]} {chosen['gu_s'][2]}",
            hashtags="#shorts #gujaratimotivation #mindset #DailyGrowth",
            tags=["ડેઇલી ગ્રોથ", "પ્રેરણા", "માનસિક શાંતિ", "આત્મવિશ્વાસ", "શોર્ટસ"],
            voiceover_script=gu_vo,
            pinned_comment=chosen["gu_pin"],
            scenes=_make_lang_scenes(chosen["gu_s"], "gu"),
        )

        return TrilingualShortsPackage(
            topic=pillar_name,
            theme_category=theme_cat,
            visual_prompt=base_prompt,
            english=english_pkg,
            hindi=hindi_pkg,
            gujarati=gujarati_pkg,
            community_poll=poll,
        )

    def _create_fallback_shorts_script(self, topic: str, avoid_titles: Optional[List[str]] = None) -> ShortsScript:
        """
        Constructs an elite single ShortsScript when Gemini API quota is reached.
        """
        trilingual_fallback = self._create_fallback_trilingual_package(topic, avoid_titles=avoid_titles)
        en = trilingual_fallback.english
        return ShortsScript(
            topic=trilingual_fallback.topic,
            title=en.title,
            description=f"{en.description}\n\n{en.hashtags}",
            tags=en.tags,
            category_id=config.DEFAULT_CATEGORY_ID,
            pinned_comment=en.pinned_comment or "1 = Night scroll trap, 2 = Morning snooze trap — which are you fixing tomorrow?",
            scenes=en.scenes,
            community_poll=trilingual_fallback.community_poll,
        )

