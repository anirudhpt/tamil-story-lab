"""Pull spoken voiceover text out of a series script (step3/*_series.md).

Lines look like:  3. {dread} அது டிசம்பர் ... / நாங்க ... //
{...} is an emotion mark, / // /// are pause marks, [SFX: ...] is not spoken.
"""
import re

PART_RE = re.compile(r"^##\s+Part\s+(\d+)", re.I)
LINE_RE = re.compile(r"^\s*(\d+)\.\s+(.*)$")


def clean(line):
    line = re.sub(r"\[[^\]]*\]", " ", line)       # [SFX: ...]
    line = re.sub(r"\{[^}]*\}", " ", line)        # {emotion}
    line = line.replace("/", " ")
    return re.sub(r"\s+", " ", line).strip()


def parse(md_text):
    """Returns {part_no: {"lines": [(n, emotion, text)], "text": str}}."""
    parts, cur, in_vo = {}, None, False
    for raw in md_text.splitlines():
        m = PART_RE.match(raw)
        if m:
            cur, in_vo = int(m.group(1)), False
            parts[cur] = {"lines": []}
            continue
        if cur is None:
            continue
        if raw.strip().startswith("**Voiceover**"):
            in_vo = True
            continue
        if in_vo and raw.strip().startswith("**") and not LINE_RE.match(raw):
            in_vo = False
        m = LINE_RE.match(raw)
        if in_vo and m:
            emo = re.findall(r"\{([^}]*)\}", m.group(2))
            parts[cur]["lines"].append((int(m.group(1)), emo[0] if emo else "", clean(m.group(2))))
    for p in parts.values():
        p["text"] = " ".join(t for _, _, t in p["lines"])
        p["emotions"] = [e for _, e, _ in p["lines"] if e]
    return parts
