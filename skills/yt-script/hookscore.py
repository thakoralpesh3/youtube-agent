#!/usr/bin/env python3
"""hookscore.py - score a YouTube hook before you waste a take on it.

Unicode-aware for English, Hindi (Devanagari), and Gujarati.
Five properties, 0-100 each, and a verdict that is 60% the mean and 40% the weakest one. The
weakest-link weighting is deliberate: a hook with four strong properties and one dead one is a hook
that leaks at the dead one, and averaging hides that.

    python3 hookscore.py hooks.txt            # one hook per line, ranked
    python3 hookscore.py --hook "one line"    # score a single hook
    python3 hookscore.py --json hooks.txt     # machine-readable
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FORMULAS = json.load(open(os.path.join(HERE, "hooks.json"), encoding="utf-8"))["hooks"]

# Unicode-aware word regex excluding Devanagari danda (। U+0964, ॥ U+0965)
WORD_RE = re.compile(r"[a-z0-9'%$.]+|[\u0900-\u0963\u0966-\u097F]+|[\u0A80-\u0AFF]+")

FILLER = {
    "basically", "actually", "literally", "just", "really", "very", "so", "kind", "sort", "like",
    "guys", "hey", "hello", "welcome", "today", "video", "subscribe", "channel", "namaste",
    "नमस्ते", "हेलो", "स्वागत", "दोस्तों", "वीडियो", "सब्सक्राइब", "चैनल",
    "નમસ્તે", "હેલો", "સ્વાગત", "મિત્રો", "વિડિયો", "સબ્સ્ક્રાઇબ", "ચેનલ",
}
GREETINGS = (
    "hello", "hey guys", "hi everyone", "welcome back", "welcome to", "in this video",
    "today we", "let's talk", "let's get into it", "what's up", "namaste",
    "नमस्ते", "हेलो", "स्वागत है", "आज हम", "इस वीडियो में",
    "નમસ્તે", "હેલો", "સ્વાગત છે", "આજે આપણે", "આ વિડિયોમાં",
)
VAGUE = {
    "amazing", "incredible", "insane", "crazy", "huge", "massive", "game", "changer", "game-changer",
    "secret", "powerful", "ultimate", "best", "revolutionary", "mind", "blowing", "unbelievable",
    "glitch", "unlock", "dive",
}
CONCRETE = re.compile(
    r"((?:\d|[\u0966-\u096F]|[\u0AE6-\u0AEF])[\d\u0966-\u096F\u0AE6-\u0AEF,.]*\s?(%|k|m|x|s|h)?|\$\d"
    r"|(?:\d|[\u0966-\u096F]|[\u0AE6-\u0AEF])+\s?(second|minute|hour|day|week|month|year|सेकंड|मिनट|घंटे|दिन|મહિના|સેકન્ડ|મિનિટ|કલાક|દિવસ|વર્ષ)s?)",
    re.I,
)
YOU_EN = re.compile(r"\b(you|your|you're|youre|yourself)\b", re.I)
YOU_INDIC_TOKENS = (
    "तुम", "तुम्हारा", "तुम्हारी", "तुम्हारे", "तुम्हें", "आप", "आपका", "आपकी", "आपके", "आपको",
    "તમે", "તમારો", "તમારું", "તમારી", "તમને", "આપણે", "આપણું",
)
STAKE_EN = re.compile(
    r"\b(lose|lost|wasting|waste|quit|fail\w*|broke|cost\w*|risk\w*|before|stop\w*|never|die|dying|dead|ruin\w*|kill\w*|drain\w*|trap\w*|exhaust\w*|lazy|wrong|hijack\w*|burn\w*)\b",
    re.I,
)
STAKE_INDIC_TOKENS = (
    "खो", "बर्बाद", "हार", "नुकसान", "रुक", "गलती", "खतरा", "पहले", "कभी नहीं", "थक", "फंस", "खत्म", "आलस", "बंद",
    "બગાડ", "નુકસાન", "ભૂલ", "ઊભા", "રોકો", "પહેલા", "ક્યારેય", "થાક", "ફસા", "ખતમ", "જોખમ", "આળસ", "બંધ",
)
CURIOSITY_EN = re.compile(
    r"\b(why|how|what|which|until|before|but|nobody|almost|except|reason|actually|truth|real|hidden|myth|lie|lying|yet)\b",
    re.I,
)
CURIOSITY_INDIC_TOKENS = (
    "क्यों", "कैसे", "क्या", "कौन", "सच", "कारण", "लेकिन", "कोई नहीं", "असली", "छुपा", "नियम",
    "કેમ", "કેવી", "શું", "કયું", "સાચું", "કારણ", "પરંતુ", "પણ", "કોઈ", "અસલી", "નિયમ",
)
LOOP_BRIDGES = (
    "because", "why", "reason", "remember", "is why", "that is why", "notice how", "see why",
    "क्योंकि", "कारण", "याद रखें", "यही वजह", "देखें कि", "समझें कि", "इसीलिए",
    "કારણ", "યાદ રાખો", "સમજાશે", "જુઓ કે", "એટલે", "પછી જુઓ",
)


def words(t):
    return WORD_RE.findall((t or "").lower())


def has_greeting(t):
    low = (t or "").strip().lower()
    return any(low.startswith(g) or f" {g}" in low[:36] for g in GREETINGS)


def has_loop_bridge(t):
    txt = (t or "").strip()
    if not txt:
        return False
    low = txt.lower()
    if any(b in low for b in ("thanks for watching", "in conclusion", "देखने के लिए धन्यवाद", "જોવા બદલ આભાર")):
        return False
    tail = re.split(r"[.!?।\u0965\n]+", txt)
    tail = [s.strip().lower() for s in tail if s.strip()]
    last = tail[-1] if tail else low
    return txt.endswith(("...", "…", "—", "–")) or any(c in last for c in LOOP_BRIDGES)


def _count_indic_hits(t, tokens):
    low = (t or "").lower()
    return sum(1 for tok in tokens if tok in low)


def specificity(t):
    w = words(t)
    if not w:
        return 0
    nums = len(CONCRETE.findall(t))
    vague = sum(1 for x in w if x in VAGUE)
    filler = sum(1 for x in w if x in FILLER)
    s = 34 + nums * 22 - vague * 16 - filler * 5
    # proper nouns that are not sentence-initial read as named things (Latin script)
    s += min(18, 6 * sum(1 for x in t.split()[1:] if x[:1].isupper() and x[:1].isascii()))
    if has_greeting(t):
        s -= 18
    return max(0, min(100, s))


def address(t):
    n = len(YOU_EN.findall(t)) + _count_indic_hits(t, YOU_INDIC_TOKENS)
    head = " ".join((t or "").split()[:6])
    first = 30 if (YOU_EN.search(head) or _count_indic_hits(head, YOU_INDIC_TOKENS) > 0) else 0
    pen = 22 if has_greeting(t) else 0
    return max(0, min(100, 26 + n * 20 + first - pen))


def stakes(t):
    n = len(STAKE_EN.findall(t)) + _count_indic_hits(t, STAKE_INDIC_TOKENS)
    return max(0, min(100, 22 + n * 26 + (14 if CONCRETE.search(t) else 0)))


def curiosity(t):
    n = len(CURIOSITY_EN.findall(t)) + _count_indic_hits(t, CURIOSITY_INDIC_TOKENS)
    q = 18 if (t or "").strip().endswith("?") else 0
    # a hook that resolves itself has no gap left
    closed = -18 if re.search(r"\b(because|so that|which means)\b|क्योंकि|કારણ કે", t or "", re.I) else 0
    return max(0, min(100, 24 + n * 17 + q + closed))


def brevity(t):
    n = len(words(t))
    if n == 0:
        return 0
    # 8-24 words lands inside ~3-10s across EN/HI/GU
    if 8 <= n <= 24:
        return 100
    if n < 8:
        return max(30, 100 - (8 - n) * 11)
    return max(10, 100 - (n - 24) * 7)


PROPS = [
    ("SPECIFICITY", specificity),
    ("ADDRESS", address),
    ("STAKES", stakes),
    ("CURIOSITY", curiosity),
    ("BREVITY", brevity),
]


def classify(t):
    best, hits = None, 0
    for f in FORMULAS:
        n = sum(1 for p in f["match"] if re.search(p, t, re.I))
        if n > hits:
            best, hits = f, n
    return (best["name"] if best else "Unclassified"), hits


def score(t):
    parts = {n: fn(t) for n, fn in PROPS}
    vals = list(parts.values())
    verdict = round(0.6 * (sum(vals) / len(vals)) + 0.4 * min(vals))
    name, hits = classify(t)
    return parts, verdict, name, hits


def band(v):
    return "STRONG" if v >= 72 else "WORKABLE" if v >= 55 else "WEAK"


def report(t, parts, verdict, name, hits):
    print(f"\n  {t.strip()}")
    print(f"  {'-' * min(72, max(20, len(t.strip())))}")
    for k, v in parts.items():
        print(f"    {k:<12} {v:3d}  {'#' * (v // 5)}")
    print(f"    {'VERDICT':<12} {verdict:3d}  {band(verdict)}")
    if has_greeting(t):
        print("    warning      greeting detected — cut 'hello/welcome/नमस्ते/નમસ્તે' and start cold")
    print(f"    formula      {name}" + (f"  ({hits} pattern{'s' if hits != 1 else ''} matched)" if hits else "  (no formula matched - that is usually a summary, not a hook)"))
    low = min(parts, key=parts.get)
    print(f"    weakest      {low} - {FIX[low]}")


FIX = {
    "SPECIFICITY": "swap one adjective for a number, a name, or a timeframe",
    "ADDRESS": "address 'you' ('तुम/आप'/'તમે') in the first six words — no greetings",
    "STAKES": "name what it costs them to keep doing it the current way",
    "CURIOSITY": "cut the half of the sentence that answers itself",
    "BREVITY": "8 to 24 words. Read it out loud and stop where you run out of breath",
}


def main():
    a = sys.argv[1:]
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]
    if "--hook" in a:
        lines = [a[a.index("--hook") + 1]]
    elif a and os.path.exists(a[0]):
        lines = [l for l in open(a[0], encoding="utf-8").read().splitlines() if l.strip()]
    else:
        print(__doc__)
        sys.exit(1 if not a else 0)
    out = []
    for t in lines:
        parts, verdict, name, hits = score(t)
        out.append({
            "hook": t.strip(),
            "properties": parts,
            "verdict": verdict,
            "band": band(verdict),
            "formula": name,
            "anti_greeting": not has_greeting(t),
            "loop_bridge": has_loop_bridge(t),
            "matched": hits,
        })
    out.sort(key=lambda r: -r["verdict"])
    if as_json:
        print(json.dumps([{k: v for k, v in r.items() if k != "matched"} for r in out], indent=1, ensure_ascii=False))
        return
    for r in out:
        report(r["hook"], r["properties"], r["verdict"], r["formula"], r["matched"])
    if len(out) > 1:
        print(f"\n  winner: {out[0]['hook'].strip()}  ({out[0]['verdict']}, {out[0]['band']})\n")


if __name__ == "__main__":
    main()
