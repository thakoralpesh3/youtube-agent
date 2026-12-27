"""A/B Title & Thumbnail Variant Generator and Winner Selector.

Implements 2026 Education/Mindset packaging rules:
- 30-50 char sweet spot for long-form (<=58 chars for Shorts), trimmed cleanly on word boundaries.
- NO ALL CAPS in titles (AIR Media-Tech 2026 study: hurts CTR in Education).
- Complementary 0-3 word thumbnail badge that avoids repeating words from the title.
- 3 distinct psychological angles mapped to thumbnail layout styles.
"""

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ROOT_DIR = Path(__file__).resolve().parent.parent
_TITLE_SKILL_DIR = _ROOT_DIR / "skills" / "yt-package"

_STOP_WORDS = {
    "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is", "are",
    "with", "your", "you", "my", "i", "this", "that", "it", "how", "what", "why",
    "does", "do", "can", "from", "into", "most", "about",
}

_PRESERVED_ACRONYMS = {"AI", "DNA", "ATP", "REM", "HI", "GU", "EN", "IQ", "EQ", "AD", "BC", "AM", "PM", "TV", "HR"}

_SMALL_WORDS = {"a", "an", "the", "and", "or", "but", "for", "nor", "on", "at", "to", "by", "of", "in"}

_TRAILING_DANGLERS = {"the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "with", "that", "your", "my"}

_BADGE_POOLS = {
    "curiosity_myth_bust": ["HIDDEN TRAP", "REAL REASON", "STOP GUESSING", "WRONG ADVICE"],
    "mechanism_bracket": ["CORE MECHANISM", "DAILY SHIFT", "PROVEN SYSTEM", "INSIDE LOOK"],
    "question_promise": ["7-DAY TEST", "START NOW", "ONE RULE", "CLEAR ANSWER"],
}


def _has_gujarati(text: str) -> bool:
    return bool(re.search(r"[\u0A80-\u0AFF]", text))


def _has_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097F]", text))


def _has_indic_script(text: str) -> bool:
    return _has_devanagari(text) or _has_gujarati(text)


def _load_title_checker():
    """Lazily imports skills/yt-package/title.py check() with graceful fallback."""
    try:
        skill_path = str(_TITLE_SKILL_DIR)
        if skill_path not in sys.path and _TITLE_SKILL_DIR.exists():
            sys.path.insert(0, skill_path)
        import title as title_lint  # type: ignore
        return getattr(title_lint, "check", None)
    except Exception:
        return None


def _smart_title_case(text: str) -> str:
    """Converts shouting ALL CAPS text into clean Title Case while preserving Indic & acronyms."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    cleaned = re.sub(r"\s*#shorts\b", "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned:
        return ""
    if _has_indic_script(cleaned):
        return cleaned

    words = cleaned.split()
    out: List[str] = []
    for idx, word in enumerate(words):
        prefix = ""
        suffix = ""
        m = re.match(r"^([(\[\"']*)(.*?)([)\],.?!:;\"']*)$", word)
        core = word
        if m:
            prefix, core, suffix = m.groups()
        upper_core = core.upper()
        if upper_core in _PRESERVED_ACRONYMS:
            cased = upper_core
        elif re.fullmatch(r"\d+[xXkKmM%]?", core):
            cased = core
        elif core.isupper() and len(core) > 1:
            low = core.lower()
            cased = low if (idx > 0 and idx < len(words) - 1 and low in _SMALL_WORDS) else low.capitalize()
        elif idx > 0 and idx < len(words) - 1 and core.lower() in _SMALL_WORDS and not core[0].isupper():
            cased = core.lower()
        else:
            cased = core[:1].upper() + core[1:] if core else core
        out.append(f"{prefix}{cased}{suffix}")
    return " ".join(out)


def _trim_word_boundary(text: str, max_chars: int) -> str:
    """Trims text cleanly at a word boundary without leaving dangling prepositions or broken brackets."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) <= max_chars:
        return s

    clipped = s[:max_chars]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    clipped = clipped.rstrip(" ,;:-—–")

    parts = clipped.split()
    while len(parts) > 2 and parts[-1].lower().strip(".,?!:;()") in _TRAILING_DANGLERS:
        parts.pop()
    result = " ".join(parts).rstrip(" ,;:-—–")

    # Clean up unbalanced trailing parenthesis if trimmed mid-bracket
    if result.count("(") > result.count(")"):
        result = result.rsplit("(", 1)[0].rstrip(" ,;:-—–")
    return result


def _title_tokens(text: str) -> set:
    return {
        t for t in re.findall(r"[a-z0-9\u0900-\u097F\u0A80-\u0AFF]+", (text or "").lower())
        if t not in _STOP_WORDS and len(t) > 1
    }


def _pick_non_duplicate_badge(angle: str, title: str, hook_style: str = "curiosity") -> str:
    """Picks a punchy 0-3 word thumbnail badge sharing zero significant words with title."""
    t_tokens = _title_tokens(title)
    preferred = []
    if angle == "curiosity_myth_bust" and hook_style:
        hs = re.sub(r"[^a-zA-Z0-9 ]+", " ", hook_style).strip().upper()
        if hs and 1 <= len(hs.split()) <= 3:
            preferred.append(hs)
    preferred.extend(_BADGE_POOLS.get(angle, _BADGE_POOLS["curiosity_myth_bust"]))
    preferred.extend(["QUIET POWER", "MINDSET SHIFT", "KEY RULE", "NO FLUFF"])

    for badge in preferred:
        b_tokens = _title_tokens(badge)
        if b_tokens and not (b_tokens & t_tokens):
            return " ".join(badge.split()[:3])
    return "KEY SHIFT"


def _score_title_pair(title: str, badge: str, min_chars: int = 30, max_chars: int = 50) -> int:
    """Scores a (title, thumbnail_badge) pair using skills/yt-package/title.py when available."""
    checker = _load_title_checker()
    if checker is not None:
        try:
            res = checker(title, thumb=badge)
            base_score = int(res.get("score", 50))
        except Exception:
            base_score = 60
    else:
        base_score = 70
        if title.endswith("?"):
            base_score += 6
        if re.search(r"\d", title):
            base_score += 8
        if _title_tokens(title) & _title_tokens(badge):
            base_score -= 18

    n = len(title)
    if min_chars <= n <= max_chars:
        base_score += 18
    elif n < min_chars:
        base_score -= min(20, (min_chars - n))
    else:
        base_score -= min(30, (n - max_chars) * 2)

    # Penalize shouting ALL CAPS words in Education/Mindset titles
    all_caps_words = [
        w for w in re.findall(r"[A-Za-z]{3,}", title)
        if w.isupper() and w not in _PRESERVED_ACRONYMS
    ]
    base_score -= 15 * len(all_caps_words)

    # Penalize repeated words inside a single title (e.g., "3 Rules (Stoic Rule)")
    stems = [re.sub(r"s$", "", w) for w in re.findall(r"[a-z]{4,}", title.lower())]
    if len(stems) != len(set(stems)):
        base_score -= 14

    return max(0, min(100, base_score))


def _strip_leading_framing(core: str) -> str:
    """Removes redundant/nested leading framing words & trailing parenthetical tags."""
    s = re.sub(r"\s*\([^)]{1,24}\)\s*$", "", (core or "").strip()).strip()
    patterns = (
        r"^(?:the truth about|the secret (?:of|behind)|the real reason)\s+",
        r"^(?:what nobody tells you about|what happens when you)\s+",
        r"^(?:why you (?:lose|fail|can't|cannot|always|never)|why we)\s+",
        r"^(?:why|how to|how|what|when)\s+",
    )
    for _ in range(3):
        updated = s
        for pat in patterns:
            updated = re.sub(pat, "", updated, flags=re.IGNORECASE).strip()
        if updated == s or not updated:
            break
        s = updated
    return s


def _starts_with_question_clause(text: str) -> bool:
    """Detects full question/clause openings like 'Why You ...', 'What ...', 'How ...'."""
    return bool(re.match(r"^(?:why|how|what|when|who)\s+", (text or "").strip(), flags=re.IGNORECASE))


def _has_clause_verb(core: str) -> bool:
    """Detects trailing clause verbs like 'Procrastination Happens' or 'Sleep Works'."""
    return bool(re.search(r"\b(?:happens|works|matters|fails|breaks|changes|starts|stops|drains)$", (core or "").strip(), flags=re.IGNORECASE))


def _starts_with_imperative(core: str) -> bool:
    """Detects imperative verb openings like 'Stop ...', 'Fix ...', 'Build ...'."""
    return bool(re.match(r"^(?:stop|quit|avoid|fix|build|master|beat|kill|reset|break)\b", core, flags=re.IGNORECASE))


def _bracket_label_for(hook_style: str, core: str) -> str:
    """Selects a credible Education/Mindset bracket frame."""
    cue = f"{hook_style} {core}".lower()
    if any(k in cue for k in ("stoic", "marcus", "seneca", "epictetus", "anger", "calm", "ego")):
        return "Stoic Rule"
    if any(k in cue for k in ("eagle", "lion", "wolf", "bamboo", "oak", "nature")):
        return "Nature Law"
    if any(k in cue for k in ("habit", "morning", "routine", "protocol", "sleep")):
        return "Protocol"
    return "Science"


def _select_best_candidate(
    candidates: List[str],
    angle: str,
    hook_style: str,
    min_chars: int,
    max_chars: int,
    used_titles: set,
) -> Tuple[str, str, int]:
    """Selects highest-scoring unique complete candidate + non-duplicating badge."""
    scored: List[Tuple[int, int, str, str]] = []
    target_mid = (min_chars + max_chars) // 2
    for raw in candidates:
        cleaned = _smart_title_case(raw)
        if not cleaned:
            continue
        fits_untrimmed = 1 if len(cleaned) <= max_chars else 0
        title = cleaned if fits_untrimmed else _trim_word_boundary(cleaned, max_chars=max_chars)
        if not title or title.lower() in used_titles:
            continue
        badge = _pick_non_duplicate_badge(angle, title, hook_style=hook_style)
        score = _score_title_pair(title, badge, min_chars=min_chars, max_chars=max_chars)
        scored.append((fits_untrimmed, score, title, badge))

    if not scored:
        fallback = _trim_word_boundary(_smart_title_case(candidates[0]), max_chars=max_chars)
        badge = _pick_non_duplicate_badge(angle, fallback, hook_style=hook_style)
        return fallback, badge, _score_title_pair(fallback, badge, min_chars=min_chars, max_chars=max_chars)

    # Strongly prefer complete untrimmed titles over clipped ones
    scored.sort(key=lambda item: (-item[0], -item[1], abs(len(item[2]) - target_mid)))
    _, best_score, best_title, best_badge = scored[0]
    return best_title, best_badge, best_score


def build_ab_variants(base_title: str, hook_style: str = "curiosity") -> List[Dict[str, Any]]:
    """Builds 3 distinct, 2026-optimized title/thumbnail A/B test variants.

    Preserves exact contract: returns 3 dicts with keys
    ``variant``, ``title``, ``thumbnail_badge``, and ``ctr`` (plus metadata keys
    ``score``, ``layout_style``, ``angle``, ``char_count``).
    """
    return _build_variants_internal(base_title=base_title, hook_style=hook_style, is_short=False)


def _build_variants_internal(
    base_title: str,
    hook_style: str = "curiosity",
    topic: str = "",
    is_short: bool = False,
) -> List[Dict[str, Any]]:
    min_chars = 24 if is_short else 30
    max_chars = 58 if is_short else 50

    raw_base = _smart_title_case(base_title)
    if not raw_base:
        raw_base = _smart_title_case(topic) or "Build Daily Focus"

    core = _strip_leading_framing(raw_base).rstrip("?.!") or raw_base.rstrip("?.!")
    # Compact long cores before framing so templates produce full grammatical titles within limit
    compact_core = _trim_word_boundary(core, max_chars=max(18, max_chars - 16))
    bracket = _bracket_label_for(hook_style, f"{topic} {core}")

    if _has_gujarati(raw_base):
        angle_specs = [
            ("A", "curiosity_myth_bust", "split_contrast", [
                raw_base,
                f"{core} — સાચું સત્ય",
                f"{core}: મોટી ભૂલ?",
            ]),
            ("B", "mechanism_bracket", "spotlight_minimal", [
                f"{core} ({bracket})",
                f"{core} — 3 નિયમ",
                f"{core} | વિજ્ઞાનનું સત્ય",
            ]),
            ("C", "question_promise", "editorial_band", [
                f"{core} કેવી રીતે સુધારવી?",
                f"શું {core} શક્ય છે?",
                f"7 દિવસમાં {core}",
            ]),
        ]
    elif _has_devanagari(raw_base):
        angle_specs = [
            ("A", "curiosity_myth_bust", "split_contrast", [
                raw_base,
                f"{core} — असली सच",
                f"{core}: क्या आप यह गलती करते हैं?",
            ]),
            ("B", "mechanism_bracket", "spotlight_minimal", [
                f"{core} ({bracket})",
                f"{core} — 3 नियम",
                f"{core} | वैज्ञानिक कारण",
            ]),
            ("C", "question_promise", "editorial_band", [
                f"{core} कैसे सुधारें?",
                f"क्या {core} संभव है?",
                f"7 दिन में {core}",
            ]),
        ]
    elif _starts_with_imperative(core):
        angle_specs = [
            ("A", "curiosity_myth_bust", "split_contrast", [
                f"{compact_core}: What Most Miss",
                f"{compact_core} (And Why It Fails)",
                f"The Real Trap When You {compact_core}",
                _trim_word_boundary(raw_base, max_chars),
            ]),
            ("B", "mechanism_bracket", "spotlight_minimal", [
                f"{compact_core} ({bracket})",
                f"{compact_core}: 3 Steps",
                f"How to {compact_core} ({bracket})",
            ]),
            ("C", "question_promise", "editorial_band", [
                f"Can You {compact_core} in 7 Days?",
                f"Ready to {compact_core} Today?",
                f"12 Minutes to {compact_core}",
            ]),
        ]
    elif _starts_with_question_clause(raw_base) and _has_clause_verb(core):
        subject = re.sub(
            r"\s+(?:happens|works|matters|fails|breaks|changes|starts|stops|drains)$",
            "",
            compact_core,
            flags=re.IGNORECASE,
        ).strip() or compact_core
        angle_specs = [
            ("A", "curiosity_myth_bust", "split_contrast", [
                f"Why {compact_core} (Real Cause)",
                f"The Trap Behind {subject}",
                f"What Triggers {subject}",
                _trim_word_boundary(raw_base, max_chars),
            ]),
            ("B", "mechanism_bracket", "spotlight_minimal", [
                f"How {subject} Works ({bracket})",
                f"{subject}: 3 Proven Fixes",
                f"Fix {subject} ({bracket})",
            ]),
            ("C", "question_promise", "editorial_band", (
                [
                    f"Why {compact_core}?",
                    f"12 Minutes to Fix {subject}",
                    f"Can You Beat {subject} in 7 Days?",
                ]
                if any(k in subject.lower() for k in ("procrastin", "stress", "anger", "distract", "anxiety", "burnout", "fatigue"))
                else [
                    f"Why {compact_core}?",
                    f"Does {subject} Really Work?",
                    f"12 Minutes to Master {subject}",
                ]
            )),
        ]
    else:
        angle_specs = [
            ("A", "curiosity_myth_bust", "split_contrast", [
                f"Why {compact_core} Fails Most People",
                f"Why {compact_core} Breaks First",
                f"The Trap Behind {compact_core}",
                f"Hidden Cost of {compact_core}",
                _trim_word_boundary(raw_base, max_chars),
            ]),
            ("B", "mechanism_bracket", "spotlight_minimal", [
                f"{compact_core} ({bracket})",
                f"How {compact_core} Works ({bracket})",
                f"{compact_core}: 3 Proven Steps",
                f"Fix {compact_core} ({bracket})",
            ]),
            ("C", "question_promise", "editorial_band", [
                f"Can {compact_core} Reset Your Focus?",
                f"12 Minutes to Master {compact_core}",
                f"Does {compact_core} Really Work?",
                f"Why {compact_core} Changes Everything?",
            ]),
        ]

    variants: List[Dict[str, Any]] = []
    used_titles = set()
    for variant_id, angle, layout_style, candidates in angle_specs:
        title, badge, score = _select_best_candidate(
            candidates=candidates,
            angle=angle,
            hook_style=hook_style,
            min_chars=min_chars,
            max_chars=max_chars,
            used_titles=used_titles,
        )
        used_titles.add(title.lower())
        variants.append({
            "variant": variant_id,
            "title": title,
            "thumbnail_badge": badge,
            "ctr": 0.0,
            "score": score,
            "layout_style": layout_style,
            "angle": angle,
            "char_count": len(title),
        })

    return variants


def suggest_ab_packaging(
    base_title: str,
    topic: str = "",
    is_short: bool = False,
    hook_style: str = "curiosity",
) -> Dict[str, Any]:
    """Returns enriched A/B packaging recommendations with scored variants and metadata."""
    variants = _build_variants_internal(
        base_title=base_title,
        hook_style=hook_style,
        topic=topic,
        is_short=is_short,
    )
    recommended = max(variants, key=lambda v: (float(v.get("score", 0)), -abs(v.get("char_count", 40) - 40)))
    target_range = (24, 58) if is_short else (30, 50)
    notes = [
        f"Title range target: {target_range[0]}-{target_range[1]} chars",
        "No ALL CAPS in titles (Education CTR best practice)",
        "0-3 word non-duplicate thumbnail badges assigned",
    ]
    return {
        "variants": variants,
        "recommended": recommended,
        "char_target": target_range,
        "is_short": is_short,
        "topic": topic,
        "packaging_notes": notes,
    }


def select_winning_variant(variants: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Returns the variant with the highest observed CTR."""
    if not variants:
        raise ValueError("variants list must not be empty")
    return max(
        variants,
        key=lambda v: (float(v.get("ctr", 0.0)), float(v.get("score", 0.0))),
    )
