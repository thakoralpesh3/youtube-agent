#!/usr/bin/env python3
"""
faceless_rules.py - Lint and score a faceless Short script against 2025-2026 viral retention mechanics.
Supports English, Hindi (Devanagari), and Gujarati Unicode scripts.

Usage:
    python3 faceless_rules.py --script path/to/script.json
    python3 faceless_rules.py --text "Script voiceover text..."
    python3 faceless_rules.py --lang hi --text "आठ घंटे सोने के बाद भी..."
    python3 faceless_rules.py --json path/to/script.json
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Unicode-aware word matcher excluding Devanagari danda (। U+0964, ॥ U+0965)
WORD_RE = re.compile(r"[a-zA-Z0-9']+|[\u0900-\u0963\u0966-\u097F]+|[\u0A80-\u0AFF]+")
SENTENCE_SPLIT_RE = re.compile(r"[.!?।\u0965\n]+")

WEAK_STARTERS_BY_LANG: Dict[str, List[str]] = {
    "en": [
        "hello", "hey guys", "hi everyone", "welcome", "in this video",
        "today we", "let's talk", "let's get into it", "what's up", "good morning everyone",
    ],
    "hi": [
        "नमस्ते", "हेलो", "स्वागत है", "दोस्तों", "आज हम", "इस वीडियो में", "आज के वीडियो",
    ],
    "gu": [
        "નમસ્તે", "હેલો", "સ્વાગત છે", "મિત્રો", "આજે આપણે", "આ વિડિયોમાં", "આજના વિડિયો",
    ],
}

LOOP_CONNECTORS_BY_LANG: Dict[str, List[str]] = {
    "en": [
        "because", "why", "reason", "rule", "this is", "remember", "how to",
        "is why", "that is", "notice how", "see why", "which is why", "exact moment",
    ],
    "hi": [
        "क्योंकि", "कारण", "नियम", "याद रखें", "कैसे", "यही वजह", "समझें कि",
        "देखें कि", "इसीलिए", "यही कारण", "फिर देखिए",
    ],
    "gu": [
        "કારણ", "નિયમ", "યાદ રાખો", "કેવી રીતે", "સમજાશે", "જુઓ કે",
        "એટલે", "તે જ", "પછી જુઓ", "એ જ સાચું",
    ],
}

HARD_OUTROS = [
    "thanks for watching", "thank you for watching", "in conclusion",
    "don't forget to subscribe", "like and subscribe", "smash subscribe",
    "see you in the next video", "subscribe for more",
    "देखने के लिए धन्यवाद", "सब्सक्राइब करना न भूलें", "मिलते हैं अगले वीडियो में",
    "જોવા બદલ આભાર", "સબ્સ્ક્રાઇબ કરવાનું ભૂલશો નહીં", "મળીએ આગળના વિડિયોમાં",
]

BANNED_BUZZWORDS = [
    "behavioral glitch", "the glitch", "glitch", "game-changer",
    "let's get into it", "i am a doctor", "as a doctor", "i'm a doctor",
    "i am your therapist", "medical diagnosis",
]


def extract_words(text: str) -> List[str]:
    """Extracts Unicode-aware words across Latin, Devanagari, and Gujarati scripts."""
    return WORD_RE.findall(text or "")


def split_sentences(text: str) -> List[str]:
    """Splits sentences cleanly across English, Hindi (।/॥), and Gujarati punctuation."""
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(text or "") if s.strip()]


def detect_lang(text: str, hint: Optional[str] = None) -> str:
    """Detects script language ('en', 'hi', 'gu') from text or explicit hint."""
    if hint and hint.lower() in ("en", "hi", "gu"):
        return hint.lower()
    if not text:
        return "en"
    gu_count = len(re.findall(r"[\u0A80-\u0AFF]", text))
    hi_count = len(re.findall(r"[\u0900-\u097F]", text))
    if gu_count > hi_count and gu_count >= 5:
        return "gu"
    if hi_count >= 5:
        return "hi"
    return "en"


def has_loop_bridge(voiceover: str, lang: Optional[str] = None) -> bool:
    """Returns True if voiceover ends with a seamless loop bridge and avoids hard outro cliffs."""
    text = (voiceover or "").strip()
    if not text:
        return False
    lower = text.lower()
    if any(outro in lower for outro in HARD_OUTROS):
        return False
    sentences = split_sentences(text)
    tail = (sentences[-1] if sentences else text).lower()
    resolved_lang = detect_lang(text, lang)
    connectors = LOOP_CONNECTORS_BY_LANG.get(resolved_lang, []) + LOOP_CONNECTORS_BY_LANG["en"]
    if any(c in tail for c in connectors):
        return True
    # Open trailing punctuation (... / … / —) also signals a spoken loop bridge
    if text.endswith(("...", "…", "—", "–")):
        return True
    return False


def lint_faceless_script(data: dict, lang: Optional[str] = None) -> dict:
    issues: List[Tuple[str, str]] = []
    strengths: List[str] = []
    score = 100

    title = data.get("title", "")
    target = data.get("english") or data.get("hindi") or data.get("gujarati") or data
    scenes = target.get("scenes", [])
    voiceover = target.get("voiceover_script", "")

    # If voiceover is not given, compile from scenes
    if not voiceover and scenes:
        voiceover = " ".join([s.get("narration", "") for s in scenes])

    resolved_lang = detect_lang(voiceover or title, lang or target.get("language"))
    words = extract_words(voiceover)
    word_count = len(words)

    # 1. Total Duration & Word Count Pacing (2026 sweet spot: 28-55s)
    # Indic scripts carry slightly fewer English-equivalent words per unit time
    min_words, ideal_min, max_words = (50, 60, 145) if resolved_lang in ("hi", "gu") else (55, 60, 165)
    if word_count < min_words:
        issues.append((
            "too-short",
            f"Script has only {word_count} words ({resolved_lang.upper()}). Target {ideal_min}-140 words for a 28-55s Short."
        ))
        score -= 15
    elif word_count > max_words:
        issues.append((
            "too-long",
            f"Script has {word_count} words ({resolved_lang.upper()}). Risks exceeding 60s retention/music gate. Trim to under 140 words (gate on actual TTS duration)."
        ))
        score -= 20
    else:
        strengths.append(f"Optimal word count ({resolved_lang.upper()}): {word_count} words (28-55s sweet spot)")

    # 2. Scene Pacing & Cuts (<= 4.5s per scene; 4-6 distinct scenes)
    if scenes:
        num_scenes = len(scenes)
        if num_scenes < 4:
            issues.append(("slow-pacing", f"Only {num_scenes} scenes. High-retention Shorts need at least 4-6 visual scene beats."))
            score -= 15
        else:
            strengths.append(f"Fast visual pacing: {num_scenes} distinct scene cuts")

        for idx, sc in enumerate(scenes, 1):
            dur = float(sc.get("estimated_duration_sec", 0.0) or 0.0)
            if dur > 5.0:
                issues.append(("long-scene", f"Scene {idx} duration ({dur:.1f}s) is too long. Keep each clip <= 4.5s with visual beats every 1.5-2.0s."))
                score -= 10

            vp = sc.get("visual_prompt", "")
            if vp:
                vp_low = vp.lower()
                if "9:16" not in vp_low and "vertical" not in vp_low:
                    issues.append(("orientation", f"Scene {idx} prompt missing 9:16 vertical composition cue."))
                    score -= 5
                if "no text" not in vp_low and "text overlay" in vp_low:
                    issues.append(("ai-text-leak", f"Scene {idx} prompt might cause AI to render garbled text overlay."))
                    score -= 5
    else:
        issues.append(("no-scenes", "No individual scene visual breakdowns provided."))
        score -= 20

    # 3. Hook Analysis (0-1.5s cold open, zero greeting fillers)
    first_words = " ".join(words[:12]).lower() if words else ""
    weak_starters = WEAK_STARTERS_BY_LANG.get(resolved_lang, []) + WEAK_STARTERS_BY_LANG["en"]
    for w in weak_starters:
        if w in first_words:
            issues.append((
                "weak-hook",
                f"Hook opens with low-retention filler: '{w}'. Start cold at t=0.0s with stakes or pattern interrupt."
            ))
            score -= 25
            break

    # 4. Anti-template & 2026 Compliance check
    combined_low = f"{title} {voiceover}".lower()
    for term in BANNED_BUZZWORDS:
        if term in combined_low:
            if "doctor" in term or "therapist" in term or "diagnosis" in term:
                issues.append(("policy-persona", f"Avoid fake-expert persona phrasing '{term}'. Frame health/science as educational research summaries."))
                score -= 20
            else:
                issues.append(("banned-jargon", f"Remove cliché/overused term '{term}'. Use concrete plain language."))
                score -= 8
            break

    # 5. Seamless Loop Bridge & Hard Outro Check
    loop_ok = False
    if words:
        if any(outro in combined_low for outro in HARD_OUTROS):
            issues.append(("hard-outro", "Avoid 'thanks for watching / subscribe / in conclusion' cliffs. End on a seamless loop bridge back into line 1."))
            score -= 15
        elif has_loop_bridge(voiceover, resolved_lang):
            loop_ok = True
            strengths.append("Seamless loop potential: ending bridges back into the opening hook.")
        else:
            issues.append(("no-loop", "Last sentence ends on a hard stop. Add a loop connector that flows back into the opening hook."))
            score -= 10

    score = max(0, min(100, score))
    return {
        "score": score,
        "word_count": word_count,
        "scene_count": len(scenes),
        "language": resolved_lang,
        "has_loop_bridge": loop_ok,
        "issues": issues,
        "strengths": strengths,
    }


def main():
    parser = argparse.ArgumentParser(description="Lint and score a faceless Short script.")
    parser.add_argument("--script", type=str, help="Path to script.json or package.json")
    parser.add_argument("--text", type=str, help="Raw voiceover text")
    parser.add_argument("--lang", type=str, choices=["en", "hi", "gu"], default=None, help="Language override (auto-detected if omitted)")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    data = {}
    if args.script:
        p = Path(args.script)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"Error reading JSON: {e}", file=sys.stderr)
                sys.exit(1)
        else:
            print(f"File not found: {args.script}", file=sys.stderr)
            sys.exit(1)
    elif args.text:
        data = {"voiceover_script": args.text}
    else:
        parser.print_help()
        sys.exit(1)

    result = lint_faceless_script(data, lang=args.lang)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    print("=" * 60)
    print(f"🎬 FACELESS SHORTS RETENTION AUDIT ({result['language'].upper()}) | SCORE: {result['score']}/100")
    print("=" * 60)
    print(f"📊 Stats: {result['word_count']} words | {result['scene_count']} scenes | Loop bridge: {'YES' if result['has_loop_bridge'] else 'NO'}")

    if result["strengths"]:
        print("\n✅ Strengths:")
        for s in result["strengths"]:
            print(f"   • {s}")

    if result["issues"]:
        print("\n⚠️ Fixes Required:")
        for code, msg in result["issues"]:
            print(f"   [{code.upper()}] {msg}")
    else:
        print("\n✨ Script is 100% compliant with 2026 faceless Shorts retention standards!")
    print("=" * 60)


if __name__ == "__main__":
    main()
