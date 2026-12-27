#!/usr/bin/env python3
"""title.py - lint a YouTube title and thumbnail pairing before you publish it.

    python3 title.py --title "..." --thumb "FIX THIS"
    python3 title.py --title "..." --mode shorts
    python3 title.py titles.txt            # one per line, ranked
    python3 title.py --title "..." --json

Unicode-aware for English, Hindi (Devanagari), and Gujarati.

2026 packaging rules (AIR Media-Tech 18,080-channel study):
- Long-form Education/Mindset: 30-50 char sweet spot; avoid ALL CAPS shouting.
- Shorts: <=55-60 chars with core hook inside the first 35 chars.
- Pairing: title + thumbnail are one unit; 0-3 bold thumbnail words must NOT duplicate title words.
"""
import json, os, re, sys

DESKTOP, MOBILE, HARD = 60, 40, 100
LONG_SWEET_MIN, LONG_SWEET_MAX = 30, 50
SHORTS_IDEAL_MAX, SHORTS_HOOK_WINDOW = 55, 35

WORD_RE = re.compile(r"[a-z0-9']+|[\u0900-\u0963\u0966-\u097F]+|[\u0A80-\u0AFF]+")
NUM_RE = re.compile(r"(?:\d|[\u0966-\u096F]|[\u0AE6-\u0AEF])+(?:[,.](?:\d|[\u0966-\u096F]|[\u0AE6-\u0AEF])+)*%?")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

VAGUE = {
    "amazing", "incredible", "insane", "crazy", "huge", "massive", "ultimate", "best", "powerful",
    "secret", "revolutionary", "mindblowing", "epic", "perfect", "complete", "everything",
    "glitch", "game-changer", "gamechanger", "unlock",
}
BANNED_PHRASES = ["masterclass guide", "definitive guide", "behavioral glitch", "watch before it's too late"]
STOP = {
    "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is", "are", "with", "your", "you", "my", "i",
    "this", "that", "it", "how", "what", "why",
    "का", "के", "की", "को", "में", "से", "पर", "और", "या", "है", "हैं", "यह", "वह", "एक",
    "નો", "ની", "નું", "ના", "ને", "માં", "થી", "પર", "અને", "છે", "આ", "એ", "એક",
}
CURIOSITY_MARKERS = [
    "why", "how", "real reason", "nobody", "fails", "truth", "never", "stop", "only", "myth", "trap",
    "क्यों", "कैसे", "सच", "कारण", "नियम", "કેમ", "કેવી", "સાચું", "કારણ", "નિયમ",
]
ALLOWED_ACRONYMS = {"AI", "TV", "IQ", "EQ", "UK", "US", "DNA", "REM", "CTV", "PDF", "API", "ADHD", "AMCC"}


def words(t):
    """Unicode-aware word tokenization for English, Hindi (Devanagari), and Gujarati."""
    return WORD_RE.findall((t or "").lower())


def _is_indic(t):
    return bool(re.search(r"[\u0900-\u097F\u0A80-\u0AFF]", t or ""))


def _all_caps_words(t):
    caps = []
    for raw in (t or "").split():
        cleaned = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", raw)
        if len(cleaned) >= 3 and cleaned.isupper() and cleaned not in ALLOWED_ACRONYMS:
            caps.append(cleaned)
    return caps


def check(title, thumb=None, mode="long"):
    t = (title or "").strip()
    is_shorts = (mode or "long").lower() == "shorts"
    # For Shorts scoring, evaluate core text without trailing #Shorts tag when checking hook window
    t_core = re.sub(r"\s*#shorts\b", "", t, flags=re.I).strip() if is_shorts else t
    n = len(t)
    n_core = len(t_core)
    issues, good = [], []

    if is_shorts:
        if n > HARD:
            issues.append(("length", f"{n} characters - YouTube's hard limit is {HARD}"))
        elif n > DESKTOP:
            issues.append(("length", f"{n} characters - trim to <=55-60 chars for Shorts feed"))
        elif n <= SHORTS_IDEAL_MAX:
            good.append(f"{n} characters, inside the <=55-char Shorts sweet spot")
        else:
            good.append(f"{n} characters, within the 60-char Shorts ceiling")
        if n_core > SHORTS_HOOK_WINDOW:
            head = t_core[:SHORTS_HOOK_WINDOW].rsplit(" ", 1)[0]
            front_w = [w for w in words(head) if w not in STOP]
            if len(front_w) < 2:
                issues.append(("hook-cut", f'first {SHORTS_HOOK_WINDOW} chars ("{head}...") lack a clear subject/hook'))
        emojis = EMOJI_RE.findall(t)
        if len(emojis) > 1:
            issues.append(("emojis", f"{len(emojis)} emojis - keep Shorts titles to 0-1 emoji"))
    else:
        if n > HARD:
            issues.append(("length", f"{n} characters - YouTube's hard limit is {HARD}"))
        elif n > 90:
            issues.append(("length", f"{n} characters - 90+ chars consistently hurt browse views; aim for 30-50"))
        elif n > DESKTOP:
            issues.append(("length", f"{n} characters - desktop search cuts near {DESKTOP}; aim for 30-50"))
        elif LONG_SWEET_MIN <= n <= LONG_SWEET_MAX:
            good.append(f"{n} characters, inside the 30-50 char 2026 Education sweet spot")
        elif n < LONG_SWEET_MIN:
            good.append(f"{n} characters, crisp and punchy (30-50 char sweet spot)")
        else:
            good.append(f"{n} characters, inside the {DESKTOP}-character desktop cut")

        if n > MOBILE and n > LONG_SWEET_MAX:
            head = t[:MOBILE].rsplit(" ", 1)[0]
            issues.append(("mobile", f'a mobile feed shows about "{head}..." - check the subject survives'))

    # Education/Mindset ALL-CAPS penalty (strict on long-form; Latin only)
    if not _is_indic(t_core):
        caps = _all_caps_words(t_core)
        latin_letters = re.findall(r"[A-Za-z]", t_core)
        upper_ratio = (sum(1 for ch in latin_letters if ch.isupper()) / len(latin_letters)) if latin_letters else 0.0
        if not is_shorts:
            if len(caps) >= 2 or upper_ratio >= 0.45:
                issues.append(("all-caps", f"{len(caps)} ALL-CAPS words - hurts Education/Mindset CTR; use Sentence or Title Case"))
            elif len(caps) == 1:
                issues.append(("all-caps", f"avoid ALL-CAPS word '{caps[0]}' in Education/Mindset titles; use Title Case"))
        else:
            if len(caps) > 2:
                issues.append(("shouting", f"{len(caps)} all-caps words - two is the ceiling before it reads as spam"))
            elif caps:
                good.append(f"{len(caps)} all-caps word for emphasis")

    tl = t_core.lower()
    v = [w for w in words(t_core) if w in VAGUE]
    if v:
        issues.append(("vague", f"{', '.join(sorted(set(v)))} - swap for a number, name, or concrete outcome"))
    for bp in BANNED_PHRASES:
        if bp in tl:
            issues.append(("cliche", f"avoid generic phrase '{bp}'"))
            break

    nums = NUM_RE.findall(t_core)
    if nums:
        good.append(f"carries a concrete figure ({', '.join(nums[:3])})")
    elif not any(m in tl for m in CURIOSITY_MARKERS):
        issues.append(("no-number", "no number, date, or curiosity trigger - add specificity"))

    if t_core.endswith("?"):
        good.append("open question in the title")
    elif any(m in tl for m in CURIOSITY_MARKERS):
        good.append("carries a curiosity-gap signal")

    if not is_shorts and re.search(r"[\[(][^\]\)]{2,24}[\])]", t_core):
        good.append("uses brackets/parentheses context signal")

    toks = words(t_core)
    front = [w for w in toks[:3] if w not in STOP]
    if not front:
        issues.append(("front-load", "the first three words are all filler - move the subject forward"))

    if thumb:
        tw, hw = set(toks) - STOP, set(words(thumb)) - STOP
        shared = tw & hw
        if shared:
            issues.append((
                "duplicate",
                f"thumbnail repeats the title on {', '.join(sorted(shared))} - the thumbnail should say what the title does not",
            ))
        else:
            good.append("thumbnail and title carry different words")
        thumb_len = len(words(thumb))
        if thumb_len > 3:
            issues.append(("thumb-length", f"{thumb_len} words on the thumbnail - 0-3 bold words is the 2026 standard"))

    score = max(0, min(100, 100 - 14 * len(issues) + 4 * len(good)))
    return {"title": t, "chars": n, "score": score, "issues": issues, "good": good}


def show(r):
    print(f'\n  "{r["title"]}"')
    print(f"  {r['chars']} chars   score {r['score']}/100")
    for k, m in r["issues"]:
        print(f"    x  {k:<12} {m}")
    for m in r["good"]:
        print(f"    ok              {m}")


def main():
    a = sys.argv[1:]
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]
    mode = "long"
    if "--mode" in a:
        idx = a.index("--mode")
        if idx + 1 < len(a):
            mode = a[idx + 1]
            del a[idx : idx + 2]
    thumb = None
    if "--thumb" in a:
        idx = a.index("--thumb")
        if idx + 1 < len(a):
            thumb = a[idx + 1]
            del a[idx : idx + 2]
    if "--title" in a:
        rows = [check(a[a.index("--title") + 1], thumb, mode=mode)]
    elif a and os.path.exists(a[0]):
        rows = [check(l, thumb, mode=mode) for l in open(a[0], encoding="utf-8").read().splitlines() if l.strip()]
    else:
        print(__doc__)
        sys.exit(1)
    rows.sort(key=lambda r: -r["score"])
    if as_json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return
    for r in rows:
        show(r)
    print()


if __name__ == "__main__":
    main()
