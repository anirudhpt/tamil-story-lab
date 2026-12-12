#!/usr/bin/env python3
"""Copied from anirudhpt/animation-pipeline tools/keyframes.py (branch surasa, the Karthigai Deepam painterly tool); changes: JPEG refs, camera text.
Make one first frame (keyframe) per shot for an AI-video remake of an animatic.

Each shot's frame is an image edit with gpt-image (tools/openai_image.py) from three things:
  1. the animatic frame at the middle of the shot (composition, camera, positions),
  2. the character reference images the shot names (identity, kept the same in every shot),
  3. the look (a `define style` block in the look file) plus the shot's own description.

  python tools/keyframes.py scripts/jatayu/painterly/shots.json scripts/jatayu/painterly/look.md \
      --video jatayu-film/out/jatayu-animatic-ta.mp4 --chars scripts/jatayu/keyframes-out/chars \
      --out scripts/jatayu/keyframes-out/shots --jobs 6 --skip-existing
  python tools/keyframes.py ... --only s04h,s05f        # redo a few
  python tools/keyframes.py shots.json look.md --no-animatic --chars ... --out ...   # no animatic: frames from the descriptions alone
  python tools/keyframes.py ... --sheet                  # contact sheet of what exists -> <out>/contact-*.jpg

shots.json: [{"id": "s01c", "t0": 13.3, "t1": 17.5, "chars": ["jatayu"], "desc": "..."}, ...] in film seconds.
Character references are <chars>/char-<name>.png (made from the look file's `## char-<name>` prompts).
The animatic frame is cropped to the picture inside the 2.39:1 letterbox (`--crop-bars`, default 132 px at 1080p).
"""
import argparse
import concurrent.futures as cf
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from openai_image import generate  # noqa: E402

COMPOSE = ("Use the FIRST reference image, a rough animatic frame, only for the composition: camera angle, framing, "
           "where each figure is and what they are doing. Repaint it completely in the style described. ")


def small_jpeg(p):
    """tamil-story-lab change: send references as ~1 MB-free JPEGs (large PNG uploads were dropped mid-upload)."""
    from PIL import Image
    j = p.with_suffix(".ref.jpg")
    if not j.exists():
        im = Image.open(p).convert("RGB"); im.thumbnail((1024, 1024)); im.save(j, quality=90)
    return j


def style_of(look):
    m = re.search(r"```define style\n(.*?)```", Path(look).read_text(encoding="utf-8"), re.S)
    if not m:
        sys.exit(f"{look}: no ```define style block")
    return m.group(1).strip()


def frame(video, t, path, bars):
    vf = f"crop=iw:ih-{2 * bars}:0:{bars},scale=1536:-2" if bars else "scale=1536:-2"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", vf, str(path)], check=True)


def make(shot, a, style):
    out = Path(a.out) / f"{shot['id']}.png"
    if a.skip_existing and out.exists():
        return shot["id"], "skipped"
    ref = Path(a.out) / "animatic" / f"{shot['id']}.png"
    if not a.no_animatic:
        ref.parent.mkdir(parents=True, exist_ok=True)
        frame(a.video, (shot["t0"] + shot["t1"]) / 2 + a.offset, ref, a.crop_bars)
    chars = [Path(a.chars) / f"char-{c}.png" for c in shot.get("chars", [])]
    chars = [small_jpeg(c) if c.exists() else c for c in chars]
    missing = [str(c) for c in chars if not c.exists()]
    if missing:
        return shot["id"], "missing character reference " + ", ".join(missing)
    names = ", ".join(shot.get("chars", []))
    prompt = (f"{style} {'' if a.no_animatic else COMPOSE}"
              + (f"The {'' if a.no_animatic else 'other '}reference images are character model sheets ({names}): keep every character exactly as drawn there. " if chars else "")
              + f"Shot: {shot['desc']}" + (f" Camera: {shot['camera']}." if shot.get('camera') else ""))
    try:
        refs = ([] if a.no_animatic else [str(ref)]) + [str(c) for c in chars]
        img, usage = generate(prompt, a.model, a.size, a.quality, None, refs)
    except (SystemExit, Exception) as e:  # an API or network error: report it and carry on with the other shots
        return shot["id"], f"FAILED {e}"
    out.write_bytes(img)
    return shot["id"], f"ok {usage.get('total_tokens') if usage else ''}"


def sheet(shots, a):
    from PIL import Image, ImageDraw
    done = [s for s in shots if (Path(a.out) / f"{s['id']}.png").exists()]
    for page in range(0, len(done), 12):
        g = Image.new("RGB", (1920, 1080), "black")
        d = ImageDraw.Draw(g)
        for i, s in enumerate(done[page:page + 12]):
            im = Image.open(Path(a.out) / f"{s['id']}.png").convert("RGB").resize((480, 320))
            x, y = (i % 4) * 480, (i // 4) * 360
            g.paste(im, (x, y))
            d.text((x + 6, y + 324), f"{s['id']}  {s['t0']:.1f}-{s['t1']:.1f}s", fill="white")
        p = Path(a.out) / f"contact-{page // 12 + 1:02d}.jpg"
        g.save(p, quality=85)
        print(p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots")
    ap.add_argument("look")
    ap.add_argument("--video", help="the animatic (with letterbox; see --crop-bars); not needed with --no-animatic")
    ap.add_argument("--chars", required=True, help="folder with char-<name>.png references")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", help="comma-separated shot ids")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--model", default="gpt-image-2.6-sunburst")
    ap.add_argument("--quality", default="high", choices=["low", "medium", "high"])
    ap.add_argument("--size", default="1536x1024")
    ap.add_argument("--crop-bars", type=int, default=132)
    ap.add_argument("--offset", type=float, default=0.0, help="seconds added to each shot's middle when taking the frame")
    ap.add_argument("--no-animatic", action="store_true", help="leave the animatic frame out (when its flat drawing leaks into the result)")
    ap.add_argument("--sheet", action="store_true", help="only write contact sheets of the frames that exist")
    a = ap.parse_args()
    if not a.video and not a.no_animatic and not a.sheet:
        ap.error("--video is needed unless --no-animatic is given")
    shots = json.loads(Path(a.shots).read_text(encoding="utf-8"))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    if a.sheet:
        return sheet(shots, a)
    if a.only:
        want = set(a.only.split(","))
        shots = [s for s in shots if s["id"] in want]
    style = style_of(a.look)
    print(f"{len(shots)} shot(s) with {a.model}, {a.quality}")
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for sid, msg in ex.map(lambda s: make(s, a, style), shots):
            print(sid, msg, flush=True)


if __name__ == "__main__":
    main()
