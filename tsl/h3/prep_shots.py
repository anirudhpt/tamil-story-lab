#!/usr/bin/env python3
"""Derive the render-ready shot file from config/h3/vaikunta_h3_image_shots.json.

Fixes found in QC of blocks B1-B2:
  1. Characters described with "no crown" get a "NAME is bare-headed, no crown." line in the scene sentence;
     the generic "crown or no crown" wording (which itself primed crowns) becomes "hair and headwear".
  2. A character who is a silhouette, asleep / lying down, or small / distant in the scene has no sheet
     reference (the sheet pose wins otherwise): the reference is dropped and the character is described
     in words; the remaining pictures are renumbered.
  python tsl/h3/prep_shots.py IN.json OUT.json [--force-drop ID:name ...]
"""
import json, re, sys

SUBJ = re.compile(r"The ([\w\- ]+?) shown in <Picture (\d+)> is <Subject \d+>, fully preserved in identity: ")
STYLE = "Paint it in exactly the varnished painting style of"
DROP_WORDS = ["silhouette", "asleep", "sleeping", "lying", "slumber", "distant", "tiny", "far away", "small figure"]


def split(prompt):
    ms = list(SUBJ.finditer(prompt)); st = prompt.find(STYLE)
    if st < 0: st = prompt.find("No writing of any kind")
    head = prompt[:ms[0].start()] if ms else prompt[:st]
    subs = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else st
        subs.append({"name": m.group(1), "pic": int(m.group(2)), "desc": prompt[m.end():end].strip()})
    return head, subs, prompt[st:]


def scene_of(head):
    m = re.search(r"camera angle and setting: (.*?)(?= The character reference pictures|$)", head, re.S)
    return m.group(1) if m else head


def near(scene, name, words=None):
    """True when this character is asleep / lying / small in the scene (tight patterns, word boundaries)."""
    s = scene.lower(); n = re.escape(name.lower().split()[-1])
    pats = [rf"\b(sleeping|slumbering|reclining)( lord)? {n}\b", rf"\b{n}\b[^.,;]{{0,25}}\b(asleep|sleeps|sleeping|lies|lying)\b",
            rf"\b(tiny|distant|far-off)( figure of)?( lord)? {n}\b"]
    return any(re.search(x, s) for x in pats)


def prep(shot, force=()):
    p = shot["prompt"].replace("crown or no crown", "hair and headwear")
    refs = list(shot["refs"])
    if not any(r != "STYLE_FRAME" for r in refs):
        return {**shot, "prompt": p}
    head, subs, tail = split(p)
    scene = scene_of(head)
    many = len(subs) > 1
    keep, drop = [], []
    for s in subs:
        sil = "silhouette" in scene.lower()
        d = sil or (f"{shot['id']}:{s['name']}" in force) or (many and near(scene, s["name"]))
        (drop if d else keep).append(s)
    words = []
    for s in drop:
        words.append(s["desc"].rstrip(". ") + ".")
    bare = [s["name"].title() for s in subs if "no crown" in s["desc"].lower() and s not in drop]
    new_head = head
    if bare:
        new_head = new_head.replace(" The character reference pictures", " " + " ".join(f"{b} is bare-headed, no crown." for b in bare) + " The character reference pictures", 1)
    if drop:
        new_head = new_head.rstrip() + " " + " ".join(words) + " "
    body, new_refs = "", []
    for i, s in enumerate(keep, 1):
        body += f"The {s['name']} shown in <Picture {i}> is <Subject {i}>, fully preserved in identity: {s['desc']} "
        new_refs.append(refs[s["pic"] - 1])
    if not keep:  # every character described in words; drop the reference-identity sentence
        new_head = re.sub(r" The character reference pictures fix ONLY.*?background\.", "", new_head, flags=re.S)
    old_style_n = refs.index("STYLE_FRAME") + 1 if "STYLE_FRAME" in refs else None
    if old_style_n:
        tail = tail.replace(f"<Picture {old_style_n}>", f"<Picture {len(keep) + 1}>")
        new_refs.append("STYLE_FRAME")
    return {**shot, "refs": new_refs, "prompt": (new_head.rstrip() + " " + body + tail).replace("  ", " "),
            "dropped": [s["name"] for s in drop]}


if __name__ == "__main__":
    a = sys.argv[1:]; force = []
    if "--force-drop" in a: i = a.index("--force-drop"); force = a[i + 1:]; a = a[:i]
    d = json.load(open(a[0], encoding="utf8"))
    d["shots"] = [prep(s, force) for s in d["shots"]]
    json.dump(d, open(a[1], "w", encoding="utf8"), ensure_ascii=False, indent=1)
    for s in d["shots"]:
        if s.get("dropped"): print(s["id"], "refs dropped:", s["dropped"])
