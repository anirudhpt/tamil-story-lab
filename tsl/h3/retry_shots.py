#!/usr/bin/env python3
"""Build the retry shot file for stills that failed QC.

  python tsl/h3/retry_shots.py RUN.json OUT.json ID [ID ...]

Per shot, by what failed:
  - Vishnu in the frontal sheet pose: the camera framing is varied (close-up, three-quarter, low angle,
    from behind / over the shoulder, profile), and his fixed hand-gesture list becomes a plain list of
    attributes so the sheet pose is not re-asserted.
  - Crowns on bald characters (Papa Purusha, Mura): the reference is dropped, the character is described in
    words, with "completely bald, bare scalp, no crown, no helmet, no headwear of any kind".
  - Duplicates: "exactly one <name> in the picture".
  - TEXT_ONLY ids: every character reference and description is removed (landscape shots).
"""
import json, re, sys
sys.path.insert(0, __file__.rsplit("/", 1)[0] if "/" in __file__ else ".")
from prep_shots import split, scene_of

FRAMES = ["Camera: a close-up of his face and shoulders, seen in three-quarter view from his left.",
          "Camera: a low angle from below, looking up at him from the ground, his body turned in three-quarter profile.",
          "Camera: seen from behind and over his shoulder, towards what he faces.",
          "Camera: a side profile view, mid shot, mid-movement.",
          "Camera: a wide shot from high above, he is small in the frame."]
VISHNU_HANDS = re.compile(r"upper right hand holding the flaming golden Sudarshana discus, upper left hand the white conch, lower right hand raised in blessing, lower left hand resting on a gold mace")
BALD = {"papa", "mura", "madhu", "kaitabha"}
DUP = {"B3-05": "mura", "B2-05": "vishnu", "B4-22": "vishnu", "B5-11": "ekadasi", "B6-04": "ambarisha", "B6-07": "ambarisha", "B6-10": "ambarisha", "B6-15": "ambarisha"}
TEXT_ONLY = {"B2-26"}


def rebuild(shot, keep, drop_text, extra):
    head, subs, tail = split(shot["prompt"])
    body, refs = "", []
    for i, s in enumerate(keep, 1):
        body += f"The {s['name']} shown in <Picture {i}> is <Subject {i}>, fully preserved in identity: {s['desc']} "
        refs.append(shot["refs"][s["pic"] - 1])
    if not keep:
        head = re.sub(r" The character reference pictures fix ONLY.*?background\.", "", head, flags=re.S)
    head = head.replace(" The character reference pictures", " " + extra + " The character reference pictures", 1) if keep else head.rstrip() + " " + extra + " "
    head = head.rstrip() + " " + " ".join(drop_text) + " "
    return {**shot, "refs": refs, "prompt": re.sub(r"\s+", " ", head + body + tail)}


def retry(shot, n):
    head, subs, tail = split(shot["prompt"])
    sid = shot["id"]
    if sid in TEXT_ONLY:
        r = rebuild(shot, [], [], "No people or gods in the picture: a pure landscape.")
        r["prompt"] = re.sub(r"[A-Z][^.]*Vishnu[^.]*\.", "", r["prompt"]); return r
    keep, drop, extra = [], [], []
    for s in subs:
        nm = s["name"].lower()
        if nm in BALD:
            drop.append(s["desc"].rstrip(". ") + "; completely bald, bare scalp, no crown, no helmet, no headwear of any kind.")
        else:
            if nm == "vishnu":
                s = {**s, "desc": VISHNU_HANDS.sub("four arms holding the flaming golden Sudarshana discus, the white conch and a gold mace", s["desc"])}
                extra.append(FRAMES[n % len(FRAMES)] + " He is NOT standing frontally with raised palm.")
            keep.append(s)
    for who, pro in (("ekadasi", "her"), ("mura", "his")):
        if not extra and any(x["name"].lower() == who for x in subs):
            f = FRAMES[n % len(FRAMES)].replace("his face", f"{who.title()}'s face").replace("at him", f"at {who.title()}").replace(" he ", f" {who.title()} ").replace("his ", pro + " ")
            extra.append(f + f" {who.title()} is in motion and acting in the scene, NOT standing frontally in her sheet pose.".replace("her sheet", pro + " sheet"))
    if sid in DUP: extra.append(f"Exactly one {DUP[sid].title()} in the picture.")
    return rebuild(shot, keep, drop, " ".join(extra))


if __name__ == "__main__":
    src, out, ids = sys.argv[1], sys.argv[2], sys.argv[3:]
    d = json.load(open(src, encoding="utf8")); by = {s["id"]: s for s in d["shots"]}
    d["shots"] = [retry(by[i], k) for k, i in enumerate(ids)]
    json.dump(d, open(out, "w", encoding="utf8"), ensure_ascii=False, indent=1)
    for s in d["shots"]: print(s["id"], s["refs"])
