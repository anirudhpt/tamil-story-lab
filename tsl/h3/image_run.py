#!/usr/bin/env python3
"""Render a shot list of stills with MiniMax-H3-Image on a running ComfyUI pod (stock graph: bf16, 6 steps, CFG 1,
euler/simple, native 5024x3360), queueing every shot at once so the GPU never idles, and fetch each result.

  python tsl/h3/image_run.py --pod POD_ID --shots config/h3/vaikunta_h3_image_shots.json \
      --refs C:/.../vaikunta_refs/vaikunta_characters --style-frame C:/.../s5-ekadasi.jpg --out OUT_DIR [--ids B1-01 B1-02] [--seed 7777]

Shot file: {"shots": [{"id", "refs": ["char-NAME.jpg", ..., "STYLE_FRAME"], "prompt"}]}. refs are <Picture 1..n> in order;
char-NAME.jpg maps to NAME.jpg in --refs, STYLE_FRAME to --style-frame. Empty refs = text-to-image.
Writes OUT/ID.jpg (1536x1024, q90) and OUT/png/ID.png; skips shots whose JPG exists, so a rerun resumes.
The pod's ComfyUI keeps its own copy of every PNG in its output folder (on the network volume).
"""
import argparse, json, time, uuid, urllib.request, urllib.parse
from pathlib import Path
from PIL import Image

H = {"User-Agent": "Mozilla/5.0"}


def call(base, path, data=None, ctype="application/json", timeout=300):
    r = urllib.request.Request(base + path, data, {**H, **({"Content-Type": ctype} if data else {})})
    for i in range(5):
        try:
            return urllib.request.urlopen(r, timeout=timeout).read()
        except Exception as e:
            if i == 4: raise
            time.sleep(5 * (i + 1))


def upload(base, p):
    b = uuid.uuid4().hex; f = Path(p)
    data = (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{f.name}"\r\nContent-Type: image/jpeg\r\n\r\n').encode() \
        + f.read_bytes() + f'\r\n--{b}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{b}--\r\n'.encode()
    return json.loads(call(base, "/upload/image", data, f"multipart/form-data; boundary={b}"))["name"]


def graph(prompt, seed, refs, name, w=5024, h=3360):
    g = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_image_pruned_bf16.safetensors", "weight_dtype": "default"}},
         "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_bf16.safetensors", "type": "minimax", "device": "default"}},
         "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_image_vae_fp16.safetensors"}},
         "4": {"class_type": "MiniMaxH3ImageConditioning", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "width": w, "height": h}},
         "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
         "6": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["4", 1],
                                                     "seed": seed, "steps": 6, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
         "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["3", 0]}},
         "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": name}}}
    for i, r in enumerate(refs):
        g[f"r{i}"] = {"class_type": "LoadImage", "inputs": {"image": r}}
        g["4"]["inputs"][f"images.image_{i}"] = [f"r{i}", 0]
    return g


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pod", required=True); ap.add_argument("--shots", required=True); ap.add_argument("--refs", required=True)
    ap.add_argument("--style-frame", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--ids", nargs="*"); ap.add_argument("--seed", type=int, default=1234); ap.add_argument("--suffix", default="")
    ap.add_argument("--front", action="store_true", help="put these shots at the front of the pod queue")
    ap.add_argument("--queue-only", action="store_true", help="queue the shots and exit; fetch later")
    a = ap.parse_args()
    base = f"https://{a.pod}-8188.proxy.runpod.net"; out = Path(a.out); (out / "png").mkdir(parents=True, exist_ok=True)
    shots = json.load(open(a.shots, encoding="utf8"))["shots"]
    if a.ids: shots = [s for s in shots if s["id"] in a.ids]
    todo = [s for s in shots if not (out / f"{s['id']}{a.suffix}.jpg").exists()]
    names = {}
    def ref(r):
        p = a.style_frame if r == "STYLE_FRAME" else str(Path(a.refs) / r.removeprefix("char-"))
        if p not in names: names[p] = upload(base, p)
        return names[p]
    queued = {}
    for s in todo:
        name = f"{s['id']}{a.suffix}"
        pid = json.loads(call(base, "/prompt", json.dumps({**({"front": True} if a.front else {}), "prompt": graph(s["prompt"], a.seed, [ref(r) for r in s["refs"]], name)}).encode()))["prompt_id"]
        queued[pid] = name
    print(f"queued {len(queued)} of {len(shots)} (seed {a.seed})", flush=True)
    if a.queue_only: return
    t0 = time.time(); log = []
    while queued:
        time.sleep(5)
        for pid, name in list(queued.items()):
            h = json.loads(call(base, f"/history/{pid}"))
            if pid not in h: continue
            st = h[pid].get("status", {})
            imgs = [i for o in h[pid]["outputs"].values() for i in o.get("images", [])]
            if st.get("status_str") == "error" or not imgs:
                if st.get("completed") or st.get("status_str") == "error":
                    print(name, "FAILED", json.dumps(st.get("messages", []))[-400:], flush=True); queued.pop(pid)
                continue
            i = imgs[0]
            png = call(base, "/view?" + urllib.parse.urlencode({"filename": i["filename"], "subfolder": i["subfolder"], "type": i["type"]}))
            (out / "png" / f"{name}.png").write_bytes(png)
            Image.open(out / "png" / f"{name}.png").convert("RGB").resize((1536, 1024), Image.LANCZOS).save(out / f"{name}.jpg", quality=90)
            ex = [m for m in st.get("messages", []) if m[0] == "execution_success"]
            log.append({"id": name, "done_at": round(time.time() - t0, 1)})
            queued.pop(pid); print(f"{name} done ({len(log)}/{len(log) + len(queued)}) +{time.time() - t0:.0f}s", flush=True)
    json.dump(log, open(out / f"run_log{a.suffix}_{int(t0)}.json", "w"), indent=1)


if __name__ == "__main__":
    main()
