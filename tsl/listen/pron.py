"""Compare a Tamil ASR transcript with the script and flag words that look mispronounced.

ASR makes its own mistakes and the script is written in spoken Tamil, so every flag is a
CANDIDATE for a human to check, not a verdict. The flags worth most attention are words whose
only difference is inside a confusable letter group (ழ/ள/ல, ற/ர, ண/ன/ந): that is the classic
TTS slip, and an ASR that hears ள where the script has ழ is evidence the voice said ள.
"""
import difflib
import re
import unicodedata

GROUPS = [set("ழளல"), set("றர"), set("ணனந")]
GROUP_NAME = {0: "ழ/ள/ல", 1: "ற/ர", 2: "ண/ன/ந"}
_PUNCT = re.compile(r"[^\w஀-௿]+")


def norm(text):
    text = unicodedata.normalize("NFC", text).replace("‌", "").replace("‍", "")
    return [w for w in _PUNCT.sub(" ", text).split() if w]


def _group(ch):
    for i, g in enumerate(GROUPS):
        if ch in g:
            return i
    return None


def letter_swaps(ref, hyp):
    """Single-letter substitutions between two words: [(ref_char, hyp_char, group_or_None)], plus
    whether every difference is such a substitution inside a confusable group."""
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    swaps, only_group = [], True
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "replace" and a2 - a1 == b2 - b1:
            for x, y in zip(ref[a1:a2], hyp[b1:b2]):
                g = _group(x)
                swaps.append((x, y, g if g is not None and _group(y) == g else None))
                if swaps[-1][2] is None:
                    only_group = False
        else:
            only_group = False
            swaps.append((ref[a1:a2], hyp[b1:b2], None))
    return swaps, only_group and bool(swaps)


def char_error_rate(ref, hyp):
    r, h = "".join(ref.split()), "".join(hyp.split())
    sm = difflib.SequenceMatcher(None, r, h, autojunk=False)
    errs = sum(max(a2 - a1, b2 - b1) for op, a1, a2, b1, b2 in sm.get_opcodes() if op != "equal")
    return errs / max(len(r), 1)


def compare(script, asr, names=()):
    """script, asr: plain text. names: proper nouns that must be right (hard rule)."""
    ref, hyp = norm(script), norm(asr)
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    pairs, missing, extra = [], [], []
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op == "equal":
            pairs += [(w, w) for w in ref[a1:a2]]
        elif op == "delete":
            missing += ref[a1:a2]
        elif op == "insert":
            extra += hyp[b1:b2]
        else:
            r, h = ref[a1:a2], hyp[b1:b2]
            if len(r) == len(h):
                pairs += list(zip(r, h))
            else:  # uneven block: align word by word on similarity
                for i, w in enumerate(r):
                    best = max(h, key=lambda x: difflib.SequenceMatcher(None, w, x).ratio(), default="")
                    if best and difflib.SequenceMatcher(None, w, best).ratio() >= 0.5:
                        pairs.append((w, best))
                    else:
                        missing.append(w)
    words_ok = sum(1 for a, b in pairs if a == b)
    confusions, other = [], []
    for a, b in pairs:
        if a == b:
            continue
        swaps, only_group = letter_swaps(a, b)
        item = {"script": a, "heard": b}
        if only_group:
            item["letters"] = sorted({GROUP_NAME[g] for _, _, g in swaps})
            confusions.append(item)
        elif any(g is not None for _, _, g in swaps):
            item["letters"] = sorted({GROUP_NAME[g] for _, _, g in swaps if g is not None})
            other.append(item)
        else:
            other.append(item)
    heard = set(hyp)
    name_check = {}
    for n in names:
        nn = norm(n)[0] if norm(n) else n
        stem = nn[:max(3, len(nn) - 2)]
        name_check[n] = any(w.startswith(stem) for w in heard)
    return {
        "script_words": len(ref), "asr_words": len(hyp),
        "word_match_rate": round(words_ok / max(len(ref), 1), 3),
        "char_error_rate": round(char_error_rate(" ".join(ref), " ".join(hyp)), 3),
        "confusable_letter_flags": confusions,
        "other_mismatches": other,
        "missing_script_words": missing,
        "extra_heard_words": extra,
        "names_heard": name_check,
    }
