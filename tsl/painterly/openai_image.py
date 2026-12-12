#!/usr/bin/env python3
"""Generate images with the OpenAI Images API from a prompts file.

The prompts file is markdown: each "## <name>" heading starts one image, and the
```prompt fenced block under it is the prompt. A ```define NAME block sets text that
any prompt can pull in with {{NAME}}, so a shared style is written once. Standard library only.

  python tools/openai_image.py style-lab/style-frames.md --only shadow-puppet
  python tools/openai_image.py style-lab/style-frames.md --quality medium --size 1536x1024
  python tools/openai_image.py style-lab/vox-pack/library.md --quality low --jobs 6 --skip-existing
  python tools/openai_image.py scripts/x/assets.md --only sheet-a --ref model-sheet.png   # keep a design consistent

--ref (repeatable) sends reference images to the edits endpoint, so every pose follows one approved design.

Reads OPENAI_API_KEY (or relies on a proxy that injects it), OPENAI_IMAGE_MODEL
(default gpt-image-1). Prints the image count before spending; --yes skips the prompt.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path


def read_prompts(path):
    text = Path(path).read_text(encoding="utf-8")
    defs = {k: " ".join(v.split()) for k, v in re.findall(r"^```define (\S+)\n(.*?)```", text, flags=re.S | re.M)}
    items = re.findall(r"^## (.+?)\n.*?```prompt\n(.*?)```", text, flags=re.S | re.M)
    fill = lambda p: re.sub(r"\{\{(\S+?)\}\}", lambda m: defs[m.group(1)], p)
    return [(n, fill(p)) for n, p in items]


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def multipart(fields, files):
    """Encode form fields and (name, path) files as multipart/form-data."""
    boundary = "----openai-image-" + os.urandom(8).hex()
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, path in files:
        ext = Path(path).suffix.lower().lstrip(".")
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png")
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{Path(path).name}"\r\n'
                     f"Content-Type: {mime}\r\n\r\n".encode() + Path(path).read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def generate(prompt, model, size, quality, background, refs=()):
    body = {"model": model, "prompt": prompt.strip(), "size": size, "quality": quality, "n": 1}
    if background:
        body["background"] = background
    headers = {}
    if os.environ.get("OPENAI_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['OPENAI_API_KEY']}"
    if refs:  # reference images: the edits endpoint takes them as image[]
        data, headers["Content-Type"] = multipart({k: str(v) for k, v in body.items()}, [("image[]", r) for r in refs])
        url = "https://api.openai.com/v1/images/edits"
    else:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        url = "https://api.openai.com/v1/images/generations"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"OpenAI returned {e.code}: {e.read().decode('utf-8', 'replace')}")
    return base64.b64decode(data["data"][0]["b64_json"]), data.get("usage")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompts")
    ap.add_argument("--only", help="comma-separated heading names to generate")
    ap.add_argument("--model", default=os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst"))
    ap.add_argument("--size", default="1536x1024", help="1536x1024 is the 16:9-ish landscape size")
    ap.add_argument("--quality", default="medium", choices=["low", "medium", "high"])
    ap.add_argument("--background", choices=["transparent", "opaque"], help="transparent for cutouts")
    ap.add_argument("--out", help="output folder (default: <prompts folder>/out)")
    ap.add_argument("--jobs", type=int, default=1, help="images to generate in parallel")
    ap.add_argument("--skip-existing", action="store_true", help="skip names already saved in the output folder")
    ap.add_argument("--ref", action="append", default=[], help="reference image (repeatable); uses the edits endpoint")
    ap.add_argument("--yes", action="store_true")
    args = ap.parse_args()

    items = read_prompts(args.prompts)
    if args.only:
        wanted = {w.strip() for w in args.only.split(",")}
        items = [(n, p) for n, p in items if n.strip() in wanted]
    out = Path(args.out or Path(args.prompts).parent / "out")
    if args.skip_existing:
        items = [(n, p) for n, p in items if not (out / f"{slug(n)}.png").exists()]
    if not items:
        sys.exit("no matching prompts")
    print(f"{len(items)} image(s) with {args.model}, {args.quality}, {args.size}" + (f", {len(args.ref)} reference(s)" if args.ref else "") + ": " + ", ".join(n for n, _ in items))
    if not args.yes and input("generate? [y/N] ").strip().lower() != "y":
        return

    out.mkdir(parents=True, exist_ok=True)

    def one(item):
        name, prompt = item
        try:
            img, usage = generate(prompt, args.model, args.size, args.quality, args.background, args.ref)
        except SystemExit as e:  # one failed image shouldn't stop the batch
            print(f"FAILED {name}: {e}", flush=True)
            return
        dest = out / f"{slug(name)}.png"
        dest.write_bytes(img)
        print(f"saved {dest}" + (f"  usage={usage}" if usage else ""), flush=True)

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(one, items))


if __name__ == "__main__":
    main()
