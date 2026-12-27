import asyncio
import functools
import json
import logging
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import List, Tuple, Optional, Dict, Any

try:
    import edge_tts
except ImportError:  # pragma: no cover - optional in test environments
    edge_tts = None

try:
    from gtts import gTTS
except ImportError:  # pragma: no cover - optional in test environments
    gTTS = None

try:
    from moviepy.editor import AudioFileClip
except ImportError:  # pragma: no cover - optional in test environments
    AudioFileClip = None

try:
    import imageio_ffmpeg
except ImportError:  # pragma: no cover - optional in test environments
    imageio_ffmpeg = None

import config
from growth.network_guard import NetworkGuard

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Verified Shorts (1080x1920) & Landscape (1920x1080) Safe-Zone Defaults
# Source: Board #4 (Google vertical ad overlay spec, Dec 2026)
# Usable Shorts box: x=48..888 (840px wide, center X=468), y=288..1248
# ---------------------------------------------------------------------------
_SAFE_ZONE = getattr(config, "SHORTS_SAFE_ZONE", None) or {}
SHORTS_PLAY_RES_X = int(getattr(config, "VIDEO_WIDTH", 1080))
SHORTS_PLAY_RES_Y = int(getattr(config, "VIDEO_HEIGHT", 1920))
SHORTS_SAFE_MARGIN_L = int(_SAFE_ZONE.get("x_min", getattr(config, "SHORTS_SAFE_MARGIN_L", 48)))
SHORTS_SAFE_MARGIN_R = int(
    SHORTS_PLAY_RES_X - _SAFE_ZONE.get("x_max", SHORTS_PLAY_RES_X - getattr(config, "SHORTS_SAFE_MARGIN_R", 192))
)
SHORTS_SAFE_MARGIN_TOP = int(_SAFE_ZONE.get("y_min", getattr(config, "SHORTS_SAFE_MARGIN_TOP", 288)))
SHORTS_SAFE_MARGIN_BOTTOM = int(
    SHORTS_PLAY_RES_Y - _SAFE_ZONE.get("y_max", SHORTS_PLAY_RES_Y - getattr(config, "SHORTS_SAFE_MARGIN_BOTTOM", 672))
)
SHORTS_CAPTION_Y = int(_SAFE_ZONE.get("caption_y", 1080))
# Alignment=2 bottom-center anchor: offset baseline slightly below visual center_y (~1080 -> baseline 1140, MarginV=780)
# while guaranteeing MarginV stays >= bottom safe margin so captions never cross y_max (1248).
SHORTS_CAPTION_MARGIN_V = int(
    getattr(
        config,
        "SHORTS_CAPTION_MARGIN_V",
        max(SHORTS_SAFE_MARGIN_BOTTOM, SHORTS_PLAY_RES_Y - SHORTS_CAPTION_Y - 60),
    )
)

LANDSCAPE_PLAY_RES_X = 1920
LANDSCAPE_PLAY_RES_Y = 1080
LANDSCAPE_SAFE_MARGIN_L = int(getattr(config, "LANDSCAPE_SAFE_MARGIN_L", 120))
LANDSCAPE_SAFE_MARGIN_R = int(getattr(config, "LANDSCAPE_SAFE_MARGIN_R", 120))
LANDSCAPE_CAPTION_MARGIN_V = int(getattr(config, "LANDSCAPE_CAPTION_MARGIN_V", 96))

# Accent color for single focal keyword highlight (#FFD400 in ASS BGR hex)
ACCENT_COLOR_ASS = getattr(config, "CAPTION_ACCENT_COLOR_ASS", "&H0000D4FF&")
WHITE_COLOR_ASS = "&H00FFFFFF&"

# Punctuation sets (Latin + Devanagari/Gujarati)
SENTENCE_END_PUNCT = (".", "!", "?", "।", "॥", "…")
CLAUSE_BREAK_PUNCT = (",", ";", ":", "-", "–", "—")
ALL_TRIM_PUNCT = ".,!?;:\"'`()[]{}<>-–—।॥…"

# Stop words skipped when selecting the single emphasis keyword in a chunk
_STOP_WORDS_EN = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "at", "for", "with", "by", "from", "as", "or",
    "and", "but", "if", "so", "yet", "nor", "it", "its", "this", "that",
    "these", "those", "he", "she", "we", "they", "you", "your", "my", "our",
    "his", "her", "their", "do", "does", "did", "has", "have", "had", "can",
    "will", "just", "into", "than", "then", "out", "up", "about", "when",
    "what", "who", "how", "why",
}
_STOP_WORDS_HI = {
    "का", "की", "के", "में", "है", "हैं", "था", "थी", "थे", "से", "को", "और",
    "पर", "भी", "ही", "तो", "ये", "वो", "यह", "वह", "कि", "जो", "एक", "ना",
    "न", "हो", "कर", "या", "अगर", "जब", "तब", "इस", "उस", "अपने", "आप", "तुम",
    "हम", "वे", "मैं", "ने",
}
_STOP_WORDS_GU = {
    "નો", "ની", "નું", "ના", "માં", "છે", "હતો", "હતી", "હતું", "થી", "ને", "અને",
    "પણ", "જ", "તો", "આ", "તે", "એ", "કે", "જે", "એક", "ન", "નથી", "હોય", "કરી",
    "અથવા", "જો", "જ્યારે", "ત્યારે", "તમે", "હું", "આપણે", "તેઓ", "પર",
}

_POWER_WORDS_EN = {
    "stop", "never", "always", "secret", "truth", "rule", "rules", "brain",
    "dopamine", "focus", "discipline", "habit", "habits", "mind", "power",
    "fear", "win", "lose", "kill", "kills", "destroy", "build", "elite",
    "stoic", "silent", "calm", "ego", "pain", "money", "time", "sleep",
    "energy", "stress", "cortisol", "eagle", "lion", "wolf", "bamboo", "zero",
    "first", "only", "real", "wrong", "trap", "lie", "lying", "mistake",
}

# Preferred font families per language, checked dynamically against fc-list / disk
FONT_PREFERENCES: Dict[str, List[str]] = {
    "en": [
        "Anton",
        "Montserrat",
        "Noto Sans",
        "Liberation Sans",
        "DejaVu Sans",
        "FreeSans",
    ],
    "hi": [
        "Noto Sans Devanagari",
        "Mukta",
        "Anek Devanagari",
        "Noto Sans",
        "FreeSans",
        "FreeSerif",
        "Unifont",
    ],
    "gu": [
        "Noto Sans Gujarati",
        "Mukta",
        "Noto Sans",
        "FreeSerif",
        "FreeSans",
        "Unifont",
    ],
}

# Regex matching emojis / pictographs / zero-width joiners that render as tofu in libass
_EMOJI_RE = re.compile(
    "["
    "\U00010000-\U0010FFFF"  # supplementary planes (emojis, symbols)
    "\u2600-\u27BF"          # misc symbols & dingbats
    "\u2300-\u23FF"          # misc technical
    "\u2B00-\u2BFF"          # misc symbols & arrows
    "\uFE00-\uFE0F"          # variation selectors
    "\u200B-\u200D"          # zero-width space/joiner
    "\uFEFF"                 # BOM
    "]+",
    flags=re.UNICODE,
)


def _find_ffmpeg_exe() -> Optional[str]:
    """Resolves an available ffmpeg executable without crashing if absent."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    if imageio_ffmpeg is not None:
        try:
            exe = imageio_ffmpeg.get_ffmpeg_exe()
            if exe and os.path.exists(exe):
                return exe
        except Exception:
            pass
    return None


def _find_ffprobe_exe() -> Optional[str]:
    """Resolves an available ffprobe executable if installed."""
    exe = shutil.which("ffprobe")
    if exe:
        return exe
    ffmpeg_exe = _find_ffmpeg_exe()
    if ffmpeg_exe:
        sibling = Path(ffmpeg_exe).with_name("ffprobe")
        if sibling.exists():
            return str(sibling)
    return None


def get_audio_duration(audio_path: Path) -> float:
    """
    Returns audio duration in seconds using ffprobe, falling back to MoviePy.
    Returns 0.0 if the file does not exist or duration cannot be probed.
    """
    path = Path(audio_path)
    if not path.exists() or path.stat().st_size == 0:
        return 0.0

    ffprobe = _find_ffprobe_exe()
    if ffprobe:
        try:
            res = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            if res.returncode == 0 and res.stdout.strip():
                dur = float(res.stdout.strip())
                if math.isfinite(dur) and dur > 0:
                    return dur
        except Exception as e:
            logger.debug(f"ffprobe duration probe failed for {path.name}: {e}")

    if AudioFileClip is not None:
        try:
            with AudioFileClip(str(path)) as clip:
                dur = float(clip.duration or 0.0)
                if math.isfinite(dur) and dur > 0:
                    return dur
        except Exception as e:
            logger.debug(f"MoviePy duration probe failed for {path.name}: {e}")

    return 0.0


def _list_installed_fonts(lang: Optional[str] = None) -> List[str]:
    """Queries fontconfig (fc-list) for installed font family names."""
    fc_list = shutil.which("fc-list")
    if not fc_list:
        return []
    cmd = [fc_list]
    if lang:
        cmd.append(f":lang={lang}")
    cmd.append("family")
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        if res.returncode != 0:
            return []
        families: List[str] = []
        seen = set()
        for line in res.stdout.splitlines():
            for fam in line.split(","):
                name = fam.strip()
                if name and name not in seen:
                    seen.add(name)
                    families.append(name)
        return families
    except Exception as e:
        logger.debug(f"fc-list lookup failed for lang={lang}: {e}")
        return []


@functools.lru_cache(maxsize=16)
def detect_subtitle_font(lang: str = "en") -> str:
    """
    Detects the best actually-installed font family for the given language so libass
    renders Latin, Devanagari, and Gujarati cleanly without missing-font fallback issues.
    """
    lang_code = (lang or "en").lower()
    prefs = FONT_PREFERENCES.get(lang_code, FONT_PREFERENCES["en"])

    # 1. Check language-specific coverage via fontconfig
    lang_families = _list_installed_fonts(lang_code)
    if lang_families:
        lang_map = {f.lower(): f for f in lang_families}
        # Pass 1a: Exact match across all preferred families
        for preferred in prefs:
            p_low = preferred.lower()
            if p_low in lang_map:
                return lang_map[p_low]
        # Pass 1b: Safe prefix match (e.g., 'Noto Sans Devanagari Bold'), never mono/cjk/sample
        for preferred in prefs:
            p_low = preferred.lower()
            for installed_low, installed_real in lang_map.items():
                if any(bad in installed_low for bad in ("mono", "cjk", "sample", "emoji")):
                    continue
                if installed_low.startswith(p_low + " ") or installed_low == p_low:
                    return installed_real
        # Pass 1c: Any non-mono/non-cjk/non-sample font fontconfig guarantees supports the target script
        for fam in lang_families:
            low = fam.lower()
            if not any(bad in low for bad in ("sample", "mono", "cjk", "emoji")):
                return fam
        return lang_families[0]

    # 2. Fallback: check all installed fonts
    all_families = _list_installed_fonts(None)
    if all_families:
        all_map = {f.lower(): f for f in all_families}
        for preferred in prefs:
            if preferred.lower() in all_map:
                return all_map[preferred.lower()]

    # 3. Check bundled fonts inside config.FONTS_DIR for Latin
    if lang_code == "en":
        fonts_dir = getattr(config, "FONTS_DIR", None)
        if fonts_dir and Path(fonts_dir).exists():
            for ttf in sorted(Path(fonts_dir).glob("*.ttf")):
                stem = ttf.stem.lower()
                if "anton" in stem:
                    return "Anton"
                if "montserrat" in stem:
                    return "Montserrat"

    return "FreeSans" if lang_code == "hi" else "FreeSerif" if lang_code == "gu" else "DejaVu Sans"


def sanitize_ass_text(text: str) -> str:
    """
    Sanitizes text for libass ASS Dialogue events:
    - Strips emojis/pictographs/variation selectors to prevent tofu boxes.
    - Neutralizes raw '{', '}', and '\\' so they cannot break ASS override tags.
    - Normalizes whitespace and newlines.
    """
    if not text:
        return ""
    cleaned = _EMOJI_RE.sub("", text)
    cleaned = cleaned.replace("\\", " ")
    cleaned = cleaned.replace("{", "(").replace("}", ")")
    cleaned = cleaned.replace("\r", " ").replace("\n", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _pick_keyword_index(chunk_items: List[dict], lang: str = "en") -> int:
    """
    Selects the single highest-impact keyword in a caption chunk to highlight in accent color.
    Prioritizes numbers, power/emotion words, then longest non-stopword token.
    """
    if not chunk_items:
        return 0
    if len(chunk_items) == 1:
        return 0

    lang_code = (lang or "en").lower()
    stop_words = (
        _STOP_WORDS_HI if lang_code == "hi"
        else _STOP_WORDS_GU if lang_code == "gu"
        else _STOP_WORDS_EN
    )

    best_idx = 0
    best_score = -1.0
    for idx, item in enumerate(chunk_items):
        raw = item.get("word", "")
        stripped = raw.strip(ALL_TRIM_PUNCT)
        low = stripped.lower()
        if not stripped:
            continue

        score = float(len(stripped)) * 0.4
        if any(ch.isdigit() for ch in stripped):
            score += 10.0
        if lang_code == "en" and low in _POWER_WORDS_EN:
            score += 8.0
        if low in stop_words:
            score -= 6.0
        if raw.endswith(("!", "?")):
            score += 1.5
        if score > best_score:
            best_score = score
            best_idx = idx

    return best_idx


def chunk_words_for_captions(
    timings: List[dict],
    lang: str = "en",
    is_landscape: bool = False,
    max_words: Optional[int] = None,
    max_chars: Optional[int] = None,
) -> List[List[dict]]:
    """
    Groups timed words into tight, readable caption chunks (2-3 words for Shorts,
    4-5 words for 16:9 landscape), breaking cleanly on punctuation (including Devanagari '।').
    """
    if not timings:
        return []

    lang_code = (lang or "en").lower()
    if max_words is None:
        max_words = 5 if is_landscape else 3
    if max_chars is None:
        if is_landscape:
            max_chars = 36
        else:
            max_chars = 18 if lang_code == "en" else 20

    chunks: List[List[dict]] = []
    current: List[dict] = []
    current_chars = 0

    for item in timings:
        w = item.get("word", "").strip()
        if not w:
            continue
        added_len = len(w) + (1 if current else 0)

        # Flush before adding if character cap would be exceeded
        if current and (current_chars + added_len > max_chars or len(current) >= max_words):
            chunks.append(current)
            current = []
            current_chars = 0
            added_len = len(w)

        current.append(item)
        current_chars += added_len

        # Always break cleanly at sentence ends (including '।' and '॥')
        if any(w.endswith(p) for p in SENTENCE_END_PUNCT):
            chunks.append(current)
            current = []
            current_chars = 0
        # Break at clause punctuation if we already have >=2 words (or 1 long word)
        elif any(w.endswith(p) for p in CLAUSE_BREAK_PUNCT) and (
            len(current) >= 2 or (not is_landscape and len(w) >= 8)
        ):
            chunks.append(current)
            current = []
            current_chars = 0

    if current:
        chunks.append(current)

    # Avoid awkward orphan 1-word trailing chunk unless it ends a sentence or is long
    if len(chunks) >= 2 and len(chunks[-1]) == 1 and len(chunks[-2]) <= max_words - 1:
        prev_last = chunks[-2][-1].get("word", "")
        if not any(prev_last.endswith(p) for p in SENTENCE_END_PUNCT):
            merged = chunks[-2] + chunks[-1]
            merged_len = sum(len(x.get("word", "")) for x in merged) + max(0, len(merged) - 1)
            if merged_len <= max_chars + 4:
                chunks[-2] = merged
                chunks.pop()

    return chunks


def _parse_rate_pct(rate_str: str) -> int:
    """Parses Edge-TTS rate string like '+8%' or '-5%' into an integer percent."""
    if not rate_str:
        return 0
    m = re.match(r"^\s*([+-]?\d+)\s*%?\s*$", str(rate_str))
    return int(m.group(1)) if m else 0


def resolve_tts_prosody(
    lang: str = "en",
    base_rate: str = "+0%",
    scene_idx: int = 0,
    is_hook: bool = False,
) -> Tuple[str, str]:
    """
    Computes (rate, pitch) modulation for Edge-TTS:
    - Hook (scene 0) is slightly punchier and brighter than body narration.
    - When base_rate is default ('+0%'), EN runs crisp & brisk (+6% body / +10% hook)
      while HI/GU run slightly slower (+1% body / +4% hook) so conjunct matras stay clear.
    - Respects explicit non-default user rate overrides while keeping safe bounds.
    """
    lang_code = (lang or "en").lower()
    raw_pct = _parse_rate_pct(base_rate)
    hook_flag = bool(is_hook or scene_idx == 0)

    if raw_pct == 0:
        if lang_code in ("hi", "gu"):
            pct = 4 if hook_flag else 1
        else:
            pct = 10 if hook_flag else 6
    else:
        pct = raw_pct + (2 if hook_flag else 0)

    pct = max(-30, min(40, pct))
    rate_out = f"+{pct}%" if pct >= 0 else f"{pct}%"
    pitch_out = "+1Hz" if hook_flag else "+0Hz"
    return rate_out, pitch_out


def build_silenceremove_filter(
    silence_ms: int = 150,
    leave_ms: int = 70,
    threshold_db: str = "-38dB",
) -> str:
    """
    Builds an FFmpeg audio filter chain that:
    1. Strips leading silence (0ms pre-roll before word 1).
    2. Compresses internal pauses longer than silence_ms down to leave_ms (~60-80ms).
    3. Reverses to strip dead tail silence cleanly (0ms tail).
    """
    stop_dur = max(0.08, silence_ms / 1000.0)
    leave_dur = max(0.02, leave_ms / 1000.0)
    return (
        f"silenceremove=start_periods=1:start_threshold={threshold_db}:start_silence=0.01:"
        f"stop_periods=-1:stop_duration={stop_dur:.3f}:stop_threshold={threshold_db}:"
        f"stop_silence={leave_dur:.3f},"
        f"areverse,"
        f"silenceremove=start_periods=1:start_threshold={threshold_db}:start_silence=0.02,"
        f"areverse"
    )


def trim_audio_silence(
    audio_path: Path,
    silence_ms: int = 150,
    leave_ms: int = 70,
    threshold_db: str = "-38dB",
) -> bool:
    """
    Runs an optional FFmpeg silenceremove pass in-place to tighten TTS dead air.
    Returns True if trimmed successfully, or False as a graceful no-op if ffmpeg is absent/fails.
    """
    if not getattr(config, "ENABLE_SILENCE_TRIM", True):
        return False

    path = Path(audio_path)
    if not path.exists() or path.stat().st_size < 100:
        return False

    ffmpeg_exe = _find_ffmpeg_exe()
    if not ffmpeg_exe:
        logger.debug("ffmpeg not available — skipping silence trim pass.")
        return False

    tmp_path = path.with_name(f".trim_{path.name}")
    af_filter = build_silenceremove_filter(
        silence_ms=silence_ms,
        leave_ms=leave_ms,
        threshold_db=threshold_db,
    )
    codec_args = ["-c:a", "libmp3lame", "-q:a", "2"] if path.suffix.lower() == ".mp3" else []
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", str(path),
        "-af", af_filter,
        *codec_args,
        str(tmp_path),
    ]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if res.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 200:
            new_dur = get_audio_duration(tmp_path)
            if new_dur >= 0.2:
                tmp_path.replace(path)
                return True
        tmp_path.unlink(missing_ok=True)
    except Exception as e:
        logger.debug(f"Silence trim skipped for {path.name}: {e}")
        tmp_path.unlink(missing_ok=True)
    return False


def _rescale_word_boundaries(
    word_boundaries: List[dict],
    old_duration: float,
    new_duration: float,
) -> List[dict]:
    """Proportionally rescales word boundaries after silence trimming and clamps inside [0, new_duration]."""
    if not word_boundaries or new_duration <= 0:
        return []
    if old_duration <= 0:
        return word_boundaries

    ratio = new_duration / old_duration
    rescaled = []
    for wb in word_boundaries:
        w = wb.get("word", "").strip()
        if not w:
            continue
        start_s = max(0.0, min(new_duration, float(wb.get("start_s", 0.0)) * ratio))
        end_s = max(start_s, min(new_duration, float(wb.get("end_s", start_s)) * ratio))
        rescaled.append({
            "word": w,
            "start_s": start_s,
            "end_s": end_s,
        })
    return rescaled


def compute_cadence_timings(words: List[str], total_duration: float) -> List[dict]:
    """
    Computes natural speech cadence timings when raw neural word boundaries are unavailable.
    Accounts for phoneme length (character count) and natural punctuation pauses (commas, periods, etc.)
    instead of dividing total duration uniformly.
    """
    if not words:
        return []

    total_duration = max(0.2, float(total_duration or 0.2))
    weights = []
    pause_after = []
    total_pause = 0.0

    for w in words:
        clean_len = max(1, len(w.strip(".,!?;:\"'-–—।॥")))
        weight = max(1.5, float(clean_len))
        weights.append(weight)

        pause = 0.0
        if any(w.endswith(p) for p in (".", "!", "?", "।", "॥")):
            pause = 0.42
        elif any(w.endswith(p) for p in (",", ";", ":", "-", "–", "—")):
            pause = 0.22
        pause_after.append(pause)
        total_pause += pause

    max_allowable_pause = total_duration * 0.30
    if total_pause > max_allowable_pause:
        scale = max_allowable_pause / max(total_pause, 0.001)
        pause_after = [p * scale for p in pause_after]
        total_pause = max_allowable_pause

    speech_time = max(0.2, total_duration - total_pause)
    total_weight = sum(weights) or 1.0

    timings = []
    cur_time = 0.0
    for w, wt, p in zip(words, weights, pause_after):
        w_dur = (wt / total_weight) * speech_time
        start_s = cur_time
        end_s = start_s + w_dur
        timings.append({
            "word": w,
            "start_s": start_s,
            "end_s": end_s,
        })
        cur_time = end_s + p

    if timings and timings[-1]["end_s"] > 0:
        scale_factor = total_duration / timings[-1]["end_s"]
        for it in timings:
            it["start_s"] = max(0.0, min(total_duration, it["start_s"] * scale_factor))
            it["end_s"] = max(it["start_s"], min(total_duration, it["end_s"] * scale_factor))

    return timings


def create_srt_from_boundaries(
    timings: List[dict],
    duration: float,
    output_srt: Path,
    chunk_size: int = 4,
) -> None:
    """
    Creates a clean, synchronized SRT subtitle file using word timing boundaries.
    """
    output_srt = Path(output_srt)
    if not timings:
        output_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\n...\n", encoding="utf-8")
        return

    def format_time(seconds: float) -> str:
        seconds = max(0.0, seconds)
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int(round((seconds - int(seconds)) * 1000))
        if ms >= 1000:
            s += 1
            ms = 0
            if s >= 60:
                m += 1
                s = 0
                if m >= 60:
                    h += 1
                    m = 0
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines = []
    total = len(timings)
    idx = 1
    safe_dur = max(0.2, float(duration or 0.2))
    for i in range(0, total, chunk_size):
        chunk = timings[i : i + chunk_size]
        start_sec = max(0.0, min(safe_dur, float(chunk[0]["start_s"])))
        if i + chunk_size < total:
            end_sec = min(safe_dur, float(timings[i + chunk_size]["start_s"]))
        else:
            end_sec = min(safe_dur, max(float(chunk[-1]["end_s"]), start_sec + 0.1))
        if end_sec <= start_sec:
            end_sec = min(safe_dur, start_sec + 0.15)
        chunk_text = " ".join(sanitize_ass_text(item["word"]) for item in chunk).strip()
        if not chunk_text:
            continue
        lines.append(f"{idx}\n{format_time(start_sec)} --> {format_time(end_sec)}\n{chunk_text}\n")
        idx += 1

    output_srt.write_text("\n".join(lines), encoding="utf-8")


def create_srt_from_text(text: str, duration: float, output_srt: Path) -> None:
    """
    Creates a synchronized SRT file from text and audio duration,
    using natural cadence and punctuation pauses instead of naive division.
    """
    words = text.strip().split()
    if not words:
        Path(output_srt).write_text("1\n00:00:00,000 --> 00:00:01,000\n...\n", encoding="utf-8")
        return
    timings = compute_cadence_timings(words, duration)
    create_srt_from_boundaries(timings, duration, output_srt, chunk_size=4)


def create_word_highlight_ass(
    text: str,
    duration: float,
    output_ass: Path,
    lang: str = "en",
    word_boundaries: Optional[List[dict]] = None,
    orientation: str = "portrait",
    font_name: Optional[str] = None,
    accent_color: Optional[str] = None,
    single_keyword_highlight: bool = True,
) -> None:
    """
    Generates high-retention Hormozi-style kinetic ASS subtitles:
    - Exact Shorts 1080x1920 safe zone: MarginL=48, MarginR=192 (usable width=840px,
      center X=468px, NOT 540px), MarginV=780 (above Shorts bottom UI y=1248).
    - Clean CTV-readable bottom margin for 16:9 landscape (1920x1080).
    - 2-3 words/chunk broken cleanly on punctuation (including Devanagari '।').
    - ALL CAPS for EN only; natural case for HI/GU.
    - Single key word accent highlight (#FFD400 / &H0000D4FF&) per chunk with subtle
      2-3 frame scale pop animation, avoiding strobe fatigue and overlap flicker.
    - Dynamic installed font detection + ASS escaping + emoji stripping.
    """
    output_ass = Path(output_ass)
    output_ass.parent.mkdir(parents=True, exist_ok=True)
    lang_code = (lang or "en").lower()
    resolved_font = font_name or detect_subtitle_font(lang_code)
    accent = accent_color or ACCENT_COLOR_ASS
    is_landscape = str(orientation).lower() in ("landscape", "16:9", "widescreen")
    safe_duration = max(0.2, float(duration or 0.2))

    if is_landscape:
        play_res_x = LANDSCAPE_PLAY_RES_X
        play_res_y = LANDSCAPE_PLAY_RES_Y
        font_size = int(getattr(config, "LANDSCAPE_CAPTION_FONT_SIZE", 48))
        margin_l = LANDSCAPE_SAFE_MARGIN_L
        margin_r = LANDSCAPE_SAFE_MARGIN_R
        margin_v = LANDSCAPE_CAPTION_MARGIN_V
        outline = 4
        shadow = 2
    else:
        play_res_x = SHORTS_PLAY_RES_X
        play_res_y = SHORTS_PLAY_RES_Y
        font_size = int(getattr(config, "SHORTS_CAPTION_FONT_SIZE", 66 if lang_code == "en" else 58))
        margin_l = SHORTS_SAFE_MARGIN_L
        margin_r = SHORTS_SAFE_MARGIN_R
        margin_v = SHORTS_CAPTION_MARGIN_V
        outline = 7
        shadow = 3

    # Build sanitized word list
    words_raw = [sanitize_ass_text(w) for w in (text or "").strip().split()]
    words_raw = [w for w in words_raw if w]
    if not words_raw:
        words_raw = ["..."]

    # Prefer exact neural word boundaries when usable & sanitized
    timings: List[dict] = []
    if word_boundaries and len(word_boundaries) >= max(1, int(len(words_raw) * 0.5)):
        for wb in word_boundaries:
            w_text = sanitize_ass_text(str(wb.get("word", "")))
            if not w_text:
                continue
            start_s = max(0.0, min(safe_duration, float(wb.get("start_s", 0.0))))
            end_s = max(start_s, min(safe_duration, float(wb.get("end_s", start_s))))
            timings.append({
                "word": w_text,
                "start_s": start_s,
                "end_s": end_s,
            })

    if not timings:
        timings = compute_cadence_timings(words_raw, safe_duration)

    # Sort & guarantee non-decreasing start times
    timings.sort(key=lambda t: t["start_s"])

    chunks = chunk_words_for_captions(timings, lang=lang_code, is_landscape=is_landscape)
    if not chunks:
        chunks = [timings]

    def fmt(sec: float) -> str:
        sec = max(0.0, min(safe_duration, float(sec)))
        total_cs = int(round(sec * 100))
        h = total_cs // 360000
        m = (total_cs % 360000) // 6000
        s = (total_cs % 6000) // 100
        cs = total_cs % 100
        return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"

    events: List[str] = []
    prev_end_s = 0.0

    for c_idx, chunk_items in enumerate(chunks):
        chunk_start_s = max(prev_end_s, float(chunk_items[0]["start_s"]))
        if c_idx + 1 < len(chunks):
            next_start_s = float(chunks[c_idx + 1][0]["start_s"])
            chunk_end_s = min(safe_duration, max(float(chunk_items[-1]["end_s"]), next_start_s))
            # Never overlap next chunk
            if next_start_s > chunk_start_s:
                chunk_end_s = min(chunk_end_s, next_start_s)
        else:
            chunk_end_s = safe_duration

        chunk_end_s = max(chunk_start_s, min(safe_duration, chunk_end_s))
        if chunk_end_s <= chunk_start_s:
            # Skip zero-length event if already at end of clip
            if chunk_start_s >= safe_duration:
                continue
            chunk_end_s = min(safe_duration, chunk_start_s + 0.05)

        if single_keyword_highlight:
            kw_idx = _pick_keyword_index(chunk_items, lang=lang_code)
            parts: List[str] = []
            for j, itm in enumerate(chunk_items):
                clean_w = sanitize_ass_text(itm["word"])
                if lang_code == "en":
                    clean_w = clean_w.upper()
                if not clean_w:
                    continue
                if j == kw_idx:
                    parts.append(
                        f"{{\\c{accent}\\b1}}{clean_w}{{\\c{WHITE_COLOR_ASS}}}"
                    )
                else:
                    parts.append(clean_w)
            if not parts:
                continue
            # Subtle 2-3 frame scale pop on chunk entry (94% -> 108% -> 100%)
            pop_prefix = r"{\fscx94\fscy94\t(0,90,\fscx108\fscy108)\t(90,180,\fscx100\fscy100)}"
            line_str = pop_prefix + " ".join(parts)
            events.append(
                f"Dialogue: 0,{fmt(chunk_start_s)},{fmt(chunk_end_s)},Default,,0,0,0,,{line_str}"
            )
            prev_end_s = chunk_end_s
        else:
            # Optional word-by-word mode, strictly clamped to chunk_end_s to eliminate flicker
            local_prev_end = chunk_start_s
            for w_idx_in_chunk, active_item in enumerate(chunk_items):
                w_start_s = max(local_prev_end, min(chunk_end_s, float(active_item["start_s"])))
                if w_idx_in_chunk + 1 < len(chunk_items):
                    w_end_s = min(chunk_end_s, float(chunk_items[w_idx_in_chunk + 1]["start_s"]))
                else:
                    w_end_s = chunk_end_s
                w_end_s = min(chunk_end_s, max(w_start_s, w_end_s))
                if w_end_s <= w_start_s:
                    w_end_s = min(chunk_end_s, w_start_s + 0.05)
                if w_end_s <= w_start_s:
                    continue

                line_parts = []
                for j, itm in enumerate(chunk_items):
                    clean_w = sanitize_ass_text(itm["word"])
                    if lang_code == "en":
                        clean_w = clean_w.upper()
                    if not clean_w:
                        continue
                    if j == w_idx_in_chunk:
                        line_parts.append(
                            f"{{\\c{accent}\\t(0,90,\\fscx108\\fscy108)\\t(90,180,\\fscx100\\fscy100)}}{clean_w}{{\\r}}"
                        )
                    else:
                        line_parts.append(f"{{\\c{WHITE_COLOR_ASS}\\fscx100\\fscy100}}{clean_w}{{\\r}}")
                if not line_parts:
                    continue
                events.append(
                    f"Dialogue: 0,{fmt(w_start_s)},{fmt(w_end_s)},Default,,0,0,0,,{' '.join(line_parts)}"
                )
                local_prev_end = w_end_s
            prev_end_s = max(prev_end_s, local_prev_end)

    ass_header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {play_res_x}\n"
        f"PlayResY: {play_res_y}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{resolved_font},{font_size},&H00FFFFFF,{accent.rstrip('&')},&H00000000,&H90000000,"
        f"1,0,0,0,100,100,0,0,1,{outline},{shadow},2,{margin_l},{margin_r},{margin_v},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events)
        + "\n"
    )

    output_ass.write_text(ass_header, encoding="utf-8")


VOICE_MAP = {
    "en": "en-US-ChristopherNeural",
    "hi": "hi-IN-MadhurNeural",
    "gu": "gu-IN-NiranjanNeural",
}

FALLBACK_VOICE_MAP = {
    "en": "en-US-GuyNeural",
    "hi": "hi-IN-SwaraNeural",
    "gu": "gu-IN-DhwaniNeural",
}


class AudioGenerator:
    def __init__(self, voice: str = config.TTS_VOICE, rate: str = config.TTS_RATE):
        self.default_voice = voice
        self.rate = rate

    def get_voice_for_lang(self, lang: str, attempt: int = 1) -> str:
        lang_lower = (lang or "en").lower()
        if attempt > 1 and lang_lower in FALLBACK_VOICE_MAP:
            return FALLBACK_VOICE_MAP[lang_lower]
        return VOICE_MAP.get(lang_lower, self.default_voice)

    async def _synthesize_edge_async(
        self,
        text: str,
        output_path: Path,
        subtitle_path: Path,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> List[dict]:
        if edge_tts is None:
            raise ImportError("edge_tts package is not installed")

        selected_voice = voice or self.default_voice
        selected_rate = rate if rate is not None else self.rate
        kwargs: Dict[str, Any] = {
            "text": text,
            "voice": selected_voice,
            "rate": selected_rate,
            "boundary": "WordBoundary",
        }
        if pitch:
            kwargs["pitch"] = pitch

        try:
            communicate = edge_tts.Communicate(**kwargs)
        except TypeError:
            # Older edge-tts builds may not accept pitch/boundary kwargs identically
            kwargs.pop("pitch", None)
            communicate = edge_tts.Communicate(**kwargs)

        word_boundaries: List[dict] = []
        with open(output_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_file.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start_s = chunk["offset"] / 10_000_000.0
                    dur_s = chunk["duration"] / 10_000_000.0
                    word_boundaries.append({
                        "word": chunk["text"],
                        "start_s": start_s,
                        "end_s": start_s + dur_s,
                    })

        duration = get_audio_duration(output_path)
        if word_boundaries:
            create_srt_from_boundaries(word_boundaries, duration, subtitle_path, chunk_size=4)
        else:
            create_srt_from_text(text, duration, subtitle_path)

        return word_boundaries

    def _generate_edge_tts(
        self,
        text: str,
        output_path: Path,
        subtitle_path: Path,
        lang: str = "en",
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> Tuple[bool, List[dict]]:
        if edge_tts is None:
            logger.debug("edge_tts not installed — skipping Edge-TTS.")
            return False, []

        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            voice = self.get_voice_for_lang(lang, attempt=attempt)
            try:
                logger.info(
                    f"Generating TTS audio via Edge-TTS ({voice} | lang={lang} | rate={rate or self.rate}) - attempt {attempt}..."
                )
                word_boundaries = asyncio.run(
                    self._synthesize_edge_async(
                        text,
                        output_path,
                        subtitle_path,
                        voice=voice,
                        rate=rate,
                        pitch=pitch,
                    )
                )
                if output_path.exists() and output_path.stat().st_size > 100:
                    return True, word_boundaries
            except Exception as e:
                logger.warning(f"Edge-TTS attempt {attempt} failed: {e}")
                if attempt < max_attempts:
                    time.sleep(min(4.0, attempt * 1.0))
        return False, []

    def _generate_gtts(
        self,
        text: str,
        output_path: Path,
        subtitle_path: Path,
        lang: str = "en",
    ) -> Tuple[bool, List[dict]]:
        if gTTS is None:
            logger.debug("gTTS not installed — skipping gTTS fallback.")
            return False, []

        gtts_lang = "gu" if lang == "gu" else "hi" if lang == "hi" else "en"
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(f"Generating voiceover via gTTS engine (lang={gtts_lang}) - attempt {attempt}...")
                tts = gTTS(text=text, lang=gtts_lang, slow=False)
                tts.save(str(output_path))

                duration = get_audio_duration(output_path)
                words = text.strip().split()
                timings = compute_cadence_timings(words, duration)
                create_srt_from_boundaries(timings, duration, subtitle_path, chunk_size=4)
                return True, timings
            except Exception as e:
                logger.warning(f"gTTS attempt {attempt} failed: {e}")
                if attempt < max_attempts:
                    time.sleep(min(4.0, attempt * 1.2))
        return False, []

    def generate_audio(
        self,
        text: str,
        output_path: Path,
        subtitle_path: Path,
        lang: str = "en",
        callback=None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        trim_silence: bool = True,
    ) -> Tuple[Path, Path, List[dict]]:
        output_path = Path(output_path)
        subtitle_path = Path(subtitle_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        subtitle_path.parent.mkdir(parents=True, exist_ok=True)

        def _do_synth():
            # 1. Try Edge-TTS (with neural WordBoundary events + rate/pitch modulation)
            success, words = self._generate_edge_tts(
                text,
                output_path,
                subtitle_path,
                lang=lang,
                rate=rate,
                pitch=pitch,
            )
            # 2. Fallback to gTTS (with natural cadence & punctuation pauses)
            if not success:
                success, words = self._generate_gtts(text, output_path, subtitle_path, lang=lang)
            if not success:
                raise ConnectionError(f"TTS network services temporarily unavailable for text: {text[:50]}...")

            # 3. Optional FFmpeg silenceremove pass (0ms pre-roll/tail, gaps >150ms -> ~70ms)
            if trim_silence:
                old_dur = get_audio_duration(output_path)
                if trim_audio_silence(output_path):
                    new_dur = get_audio_duration(output_path)
                    if new_dur > 0 and old_dur > 0 and abs(new_dur - old_dur) > 0.02:
                        if words:
                            words = _rescale_word_boundaries(words, old_dur, new_dur)
                            create_srt_from_boundaries(words, new_dur, subtitle_path, chunk_size=4)
                        else:
                            words = compute_cadence_timings(text.strip().split(), new_dur)
                            create_srt_from_text(text, new_dur, subtitle_path)

            return output_path, subtitle_path, words

        # Wrap in network guard for auto-resume if connection drops
        return NetworkGuard.resilient_call(_do_synth, callback=callback)

    def generate_scene_audios(
        self,
        scenes: List[dict],
        run_dir: Path,
        lang: str = "en",
        subfolder: Optional[str] = None,
        orientation: str = "portrait",
        callback=None,
        trim_silence: bool = True,
    ) -> List[dict]:
        folder_name = subfolder if subfolder else (f"audio_{lang}" if lang != "en" else "audio")
        audio_dir = Path(run_dir) / folder_name
        audio_dir.mkdir(parents=True, exist_ok=True)

        scene_audio_results = []
        total_scenes = len(scenes)
        for idx, scene in enumerate(scenes):
            scene_num = scene.get("scene_number", idx + 1)
            text = scene.get("narration", "")
            rate, pitch = resolve_tts_prosody(
                lang=lang,
                base_rate=self.rate,
                scene_idx=idx,
                is_hook=(idx == 0),
            )

            audio_file = audio_dir / f"scene_{scene_num:02d}.mp3"
            srt_file = audio_dir / f"scene_{scene_num:02d}.srt"
            ass_file = audio_dir / f"scene_{scene_num:02d}.ass"
            meta_file = audio_dir / f"scene_{scene_num:02d}.meta.json"
            words_file = audio_dir / f"scene_{scene_num:02d}.words.json"

            # Checkpoint validation: verify cached files match CURRENT narration text exactly
            reusable = False
            word_boundaries: List[dict] = []
            if audio_file.exists() and srt_file.exists() and meta_file.exists():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                    if (
                        meta.get("text") == text.strip()
                        and meta.get("orientation") == orientation
                        and audio_file.stat().st_size > 100
                    ):
                        reusable = True
                        if words_file.exists():
                            word_boundaries = json.loads(words_file.read_text(encoding="utf-8"))
                except Exception:
                    reusable = False

            if reusable:
                logger.info(f"⚡ Checkpoint verified: Reusing matching voiceover for scene {scene_num} ({lang}, {folder_name})")
                if callback:
                    callback(idx + 1, total_scenes, f"Reused verified voice for scene {idx + 1}/{total_scenes} ({lang.upper()})")
                duration = get_audio_duration(audio_file)
            else:
                if callback:
                    callback(idx + 1, total_scenes, f"Synthesizing voice for scene {idx + 1}/{total_scenes} ({lang.upper()})")
                _, _, word_boundaries = self.generate_audio(
                    text,
                    audio_file,
                    srt_file,
                    lang=lang,
                    callback=callback,
                    rate=rate,
                    pitch=pitch,
                    trim_silence=trim_silence,
                )
                duration = get_audio_duration(audio_file)

                # Persist words and metadata checkpoints to enforce sync integrity
                try:
                    meta_data = {
                        "text": text.strip(),
                        "lang": lang,
                        "orientation": orientation,
                        "duration": duration,
                        "rate": rate,
                        "pitch": pitch,
                        "silence_trimmed": bool(trim_silence),
                    }
                    meta_file.write_text(json.dumps(meta_data, ensure_ascii=False, indent=2), encoding="utf-8")
                    if word_boundaries:
                        words_file.write_text(json.dumps(word_boundaries, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception as e:
                    logger.debug(f"Could not write meta/words file for scene {scene_num}: {e}")

            # Always generate/refresh kinetic ASS subtitles with verified orientation & safe zones
            create_word_highlight_ass(
                text=text,
                duration=duration,
                output_ass=ass_file,
                lang=lang,
                word_boundaries=word_boundaries,
                orientation=orientation,
            )

            scene_audio_results.append({
                "scene_number": scene_num,
                "narration": text,
                "audio_path": audio_file,
                "subtitle_path": srt_file,
                "ass_path": ass_file,
                "duration": duration,
                "word_boundaries": word_boundaries,
                "speaker_entity": scene.get("speaker_entity", ""),
                "speaking_action": scene.get("speaking_action", ""),
                "proper_sign": scene.get("proper_sign", ""),
                "sign_badge": scene.get("sign_badge", ""),
                "chapter_title": scene.get("chapter_title", scene.get("title", "")),
            })

        return scene_audio_results
