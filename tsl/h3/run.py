"""MiniMax H3 on one RunPod GPU, driven from the laptop.

    python -m tsl.h3.run up                         # create the pod, wait until ComfyUI + models are ready
    python -m tsl.h3.run stills config/h3/flood_p1.json --out out/h3/flood_p1
    python -m tsl.h3.run shots  config/h3/flood_p1.json --out out/h3/flood_p1 [--only S01,S02] [--seed 7]
    python -m tsl.h3.run down                       # delete the pod (ALWAYS run this at the end)

The pod id is kept in out/h3/pod.json. Keys never go in the repo: RunPod key from env RUNPOD_API_KEY or
~/.runpod/api_key. ComfyUI is reached through https://<pod>-8188.proxy.runpod.net with a browser User-Agent.

Graphs follow animation-pipeline docs/minimax-h3-guide.md:
  stills  H3 T2I: fl2va + fl2v turbo 8-step LoRA, res_multistep/simple, BasicGuider (CFG 1), LTXVSeparateAVLatent -> VAEDecode
  shots   R2V: ref2va + ref2v turbo 4-step LoRA, MiniMaxH3ReferenceToVideo with the shot's reference stills as
          <Picture N>, 4 steps, 24 fps, 768x1344 portrait, H3 audio discarded (we have our own mix)
Prompts are positive-only (no negative prompt exists) and never mention text/titles/captions (H3 draws them).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
API = os.environ.get("RUNPOD_REST", "https://rest.runpod.io/v1")
IMAGE = os.environ.get("H3_IMAGE", "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404")
GPUS = ["NVIDIA H100 80GB HBM3", "NVIDIA H100 PCIe", "NVIDIA H100 NVL", "NVIDIA H200",
        "NVIDIA A100-SXM4-80GB", "NVIDIA A100 80GB PCIe"]
POD_FILE = os.path.join("out", "h3", "pod.json")
W, H, FPS = 768, 1344, 24


def key():
    k = os.environ.get("RUNPOD_API_KEY")
    if not k:
        p = os.path.expanduser("~/.runpod/api_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    if not k:
        sys.exit("No RunPod key (env RUNPOD_API_KEY or ~/.runpod/api_key)")
    return k


def http(method, url, body=None, headers=None, raw=False, timeout=120):
    data = None
    h = {"User-Agent": UA}
    h.update(headers or {})
    if body is not None and not isinstance(body, bytes):
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    elif isinstance(body, bytes):
        data = body
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
        return b if raw else (json.loads(b) if b else {})


# ---------- pod ----------

def up(a):
    boot = base64.b64encode(open(os.path.join(HERE, "boot.sh"), "rb").read()).decode()
    cmd = "echo $BOOT_B64 | base64 -d > /boot.sh && bash /boot.sh; sleep infinity"
    last = None
    for cloud in ("SECURE", "COMMUNITY"):
        body = {"name": "tsl-h3", "imageName": IMAGE, "gpuTypeIds": GPUS, "gpuCount": 1, "cloudType": cloud,
                "containerDiskInGb": 200, "volumeInGb": 0, "ports": ["8188/http", "19123/http"],
                "env": {"BOOT_B64": boot}, "dockerStartCmd": ["bash", "-c", cmd]}
        try:
            pod = http("POST", API + "/pods", body, {"Authorization": "Bearer " + key()})
            break
        except urllib.error.HTTPError as e:
            last = f"{e.code} {e.read()[:400]}"
            print("create on", cloud, "failed:", last, flush=True)
    else:
        sys.exit("could not create a pod: " + str(last))
    os.makedirs(os.path.dirname(POD_FILE), exist_ok=True)
    info = {"id": pod["id"], "costPerHr": pod.get("costPerHr"), "gpu": pod.get("machine", {}).get("gpuTypeId"),
            "created": time.time()}
    json.dump(info, open(POD_FILE, "w"))
    print("pod", info, flush=True)
    wait_ready(info["id"], a.ready_min)


def pod_id():
    return json.load(open(POD_FILE))["id"]


def base(pid=None):
    return f"https://{pid or pod_id()}-8188.proxy.runpod.net"


def wait_ready(pid, limit_min=45):
    t0, last = time.time(), ""
    logu = f"https://{pid}-19123.proxy.runpod.net/boot.log"
    while time.time() - t0 < limit_min * 60:
        try:
            log = http("GET", logu, raw=True, timeout=30).decode(errors="replace")
            tail = log.strip().splitlines()[-1] if log.strip() else ""
            if tail != last:
                print(f"{time.time() - t0:5.0f}s  {tail[:150]}", flush=True)
                last = tail
            if "MODELS_READY" in log:
                print("ready", flush=True)
                return
            if "FAILED" in log:
                sys.exit("boot FAILED:\n" + log[-3000:])
        except Exception:
            pass
        time.sleep(20)
    sys.exit(f"pod not ready after {limit_min} min (it is still running: run `down`)")


def down(a):
    pid = pod_id()
    for i in range(5):
        try:
            http("DELETE", f"{API}/pods/{pid}", headers={"Authorization": "Bearer " + key()})
            print("pod", pid, "deleted", flush=True)
            info = json.load(open(POD_FILE))
            print(f"ran {(time.time() - info['created']) / 60:.0f} min at ${info.get('costPerHr')}/h", flush=True)
            os.remove(POD_FILE)
            return
        except Exception as e:
            print("delete failed:", e, flush=True)
            time.sleep(5 * (i + 1))
    print("!!! COULD NOT DELETE POD", pid, "- delete it at https://console.runpod.io/pods", flush=True)


# ---------- comfy ----------

def upload(path):
    bnd = uuid.uuid4().hex
    name = os.path.basename(path)
    body = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
            f"Content-Type: image/png\r\n\r\n").encode() + open(path, "rb").read() + \
           f"\r\n--{bnd}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{bnd}--\r\n".encode()
    r = http("POST", base() + "/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={bnd}"})
    return r["name"]


def queue_and_get(wf, out_path, timeout=1800):
    r = http("POST", base() + "/prompt", {"prompt": wf, "client_id": uuid.uuid4().hex})
    pid, t0 = r["prompt_id"], time.time()
    while time.time() - t0 < timeout:
        h = http("GET", f"{base()}/history/{pid}")
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(json.dumps(st.get("messages", []))[-1500:])
            for o in h[pid].get("outputs", {}).values():
                for it in o.get("images", []) + o.get("videos", []) + o.get("gifs", []):
                    q = urllib.parse.urlencode({"filename": it["filename"], "subfolder": it.get("subfolder", ""),
                                                "type": it.get("type", "output")})
                    open(out_path, "wb").write(http("GET", f"{base()}/view?{q}", raw=True, timeout=600))
                    return time.time() - t0
            if st.get("completed"):
                raise RuntimeError("finished without output")
        time.sleep(3)
    raise TimeoutError(pid)


BANNED = r"\b(title|caption|subtitle|label|lettering|text|logo|words?|fade|signage|sign)\b"


def clean(p):
    bad = re.findall(BANNED, p, re.I)
    if bad:
        raise SystemExit(f"prompt names {bad}: H3 would draw lettering. Rephrase: {p[:120]}")
    return p


def t2i_graph(prompt, w, h, seed, steps):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "type": "minimax"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 0], "text": prompt}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0] if steps > 10 else ["2", 0], "conditioning": ["5", 0]}},
        "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "10": {"class_type": "BasicScheduler", "inputs": {"model": ["1", 0] if steps > 10 else ["2", 0], "scheduler": "simple", "steps": steps, "denoise": 1.0}},
        "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["8", 0], "guider": ["7", 0], "sampler": ["9", 0], "sigmas": ["10", 0], "latent_image": ["6", 0]}},
        "12": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["11", 0]}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["4", 0]}},
        "14": {"class_type": "SaveImage", "inputs": {"images": ["13", 0], "filename_prefix": "tsl/still"}},
    }


def frames_for(sec):
    n = max(124, round(sec * FPS))
    return n + (5 - n % 17) % 17


def r2v_graph(prompt, refs, n, seed, steps):
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "type": "minimax"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "11": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {"clip": ["3", 0], "prompt": prompt, "width": W, "height": H, "length": n,
                                                                     "ref_image_size": "match", "vae": ["4", 0], "audio_vae": ["5", 0]}},
        "13": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "14": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "15": {"class_type": "BasicScheduler", "inputs": {"model": ["2", 0], "scheduler": "simple", "steps": steps, "denoise": 1.0}},
        "16": {"class_type": "BasicGuider", "inputs": {"model": ["2", 0], "conditioning": ["11", 0]}},
        "17": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["13", 0], "guider": ["16", 0], "sampler": ["14", 0], "sigmas": ["15", 0], "latent_image": ["11", 1]}},
        "18": {"class_type": "VAEDecode", "inputs": {"samples": ["17", 0], "vae": ["4", 0]}},
        "19": {"class_type": "CreateVideo", "inputs": {"images": ["18", 0], "fps": FPS}},
        "20": {"class_type": "SaveVideo", "inputs": {"video": ["19", 0], "filename_prefix": "tsl/shot", "format": "mp4", "codec": "h264"}},
    }
    for i, name in enumerate(refs):
        wf[str(30 + i)] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf["11"]["inputs"][f"ref_images.ref_image_{i}"] = [str(30 + i), 0]
    return wf


def stills(a):
    cfg = json.load(open(a.config, encoding="utf-8"))
    os.makedirs(os.path.join(a.out, "refs"), exist_ok=True)
    for rid, r in cfg["refs"].items():
        if a.only and rid not in a.only.split(","):
            continue
        for k in range(a.variants):
            seed = a.seed + k
            p = os.path.join(a.out, "refs", f"{rid}_s{seed}.png")
            if os.path.exists(p) and not a.force:
                continue
            prompt = clean(f"{r['prompt']} {cfg['style']}")
            w, h = r.get("size", [W, H])
            secs = queue_and_get(t2i_graph(prompt, w, h, seed, a.steps), p)
            print(f"{rid} seed {seed}: {secs:.0f}s -> {p}", flush=True)


def shots(a):
    cfg = json.load(open(a.config, encoding="utf-8"))
    os.makedirs(os.path.join(a.out, "shots"), exist_ok=True)
    chosen = cfg.get("chosen_refs", {})
    up_cache = {}
    for s in cfg["shots"]:
        if a.only and s["id"] not in a.only.split(","):
            continue
        p = os.path.join(a.out, "shots", f"{s['id']}_s{a.seed}.mp4")
        if os.path.exists(p) and not a.force:
            continue
        refs, tags = [], {}
        for rid in s.get("refs", []):
            f = os.path.join(a.out, "refs", chosen.get(rid, f"{rid}_s{a.seed}.png"))
            if f not in up_cache:
                up_cache[f] = upload(f)
            refs.append(up_cache[f])
            tags[rid] = f"<Picture {len(refs)}>"
        body = s["prompt"]
        for rid, tag in tags.items():
            body = body.replace("{" + rid + "}", tag)
        lead = " ".join(f"{t} is the reference for the {cfg['refs'][rid]['role']}: keep exactly this face, build, "
                        f"hair and clothing." if cfg['refs'][rid].get('kind') == 'person' else
                        f"{t} is the reference for the {cfg['refs'][rid]['role']}: keep its exact look."
                        for rid, t in tags.items())
        prompt = clean(f"{lead} {cfg['style']} Vertical 9:16 frame. Camera: {s['camera']}. {body} "
                       f"One continuous shot, natural motion, no morphing.")
        n = frames_for(s.get("render_s", 5))
        secs = queue_and_get(r2v_graph(prompt, refs, n, a.seed, a.steps), p)
        print(f"{s['id']}: {n} frames in {secs:.0f}s -> {p}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["up", "stills", "shots", "down", "status"])
    ap.add_argument("config", nargs="?")
    ap.add_argument("--out", default="out/h3/flood_p1")
    ap.add_argument("--only", default="")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--variants", type=int, default=2)
    ap.add_argument("--steps", type=int, default=0, help="0 = default (stills 30, shots 4)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ready-min", type=float, default=45)
    a = ap.parse_args()
    if a.cmd == "up":
        up(a)
    elif a.cmd == "down":
        down(a)
    elif a.cmd == "status":
        wait_ready(pod_id(), 1)
    elif a.cmd == "stills":
        a.steps = a.steps or 30
        stills(a)
    else:
        a.steps = a.steps or 4
        shots(a)


if __name__ == "__main__":
    import urllib.parse  # noqa: F401  (used in queue_and_get)
    main()
