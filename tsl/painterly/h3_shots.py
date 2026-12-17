#!/usr/bin/env python3
"""Copied from anirudhpt/animation-pipeline tools/h3_shots.py (branch surasa, the Karthigai Deepam settings); changed to vertical 768x1344.
Animate a shot list with MiniMax H3 (ComfyUI) from one first frame per shot, on one or more pods at once.

Each shot is one H3 reference-to-video run (ref2va + the 4-step Lightning LoRA, CFG 1), with the shot's first frame
as reference <Picture 1> and as a guide pinned at frame 0. It is the Soora Samharam recipe
(docs/minimax-h3-guide.md, section 6) without the depth control: the first frames here are free repaints of the
animatic, so they do not line up with its depth pixel for pixel.

  python tools/h3_shots.py scripts/jatayu/painterly/shots.json --frames scripts/jatayu/keyframes-out/shots \
      --out scripts/jatayu/h3-out --pods https://<pod1>-8188.proxy.runpod.net,https://<pod2>-8188.proxy.runpod.net \
      --style "Painterly stylised 3D animation like the series Arcane ..." [--only s01c,s05f] [--seed 7] [--tag b]

shots.json: [{"id", "t0", "t1", "desc", optional "camera"}]. Output: <out>/<id>[_<tag>].mp4 at 1344x768, 24 fps; a shot
that already has its file is skipped. Each pod runs one shot at a time; shots are handed out from a shared queue.
"""
import argparse
import json
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
import os
W, H, FPS = (1344, 768, 24) if os.environ.get("H3_LANDSCAPE") else (768, 1344, 24)   # vertical 9:16 Reel; H3_LANDSCAPE=1 for 16:9 long-form


def frames_for(dur):  # H3 grid: 17k+5 frames at 24 fps, at least the shot's length
    n = max(73, round(dur * FPS))   # at least ~3 s (Deepam's shortest shots); H3 is trained on 124+ frames
    return n + (5 - n % 17) % 17


def workflow(anchor, prompt, n, seed, steps):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", "strength_model": 1.0}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "type": "minimax"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": anchor}},
        "11": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {"clip": ["3", 0], "prompt": prompt, "width": W, "height": H, "length": n, "ref_image_size": "match",
                                                                   "vae": ["4", 0], "audio_vae": ["5", 0], "ref_images.ref_image_0": ["6", 0]}},
        "12": {"class_type": "MiniMaxH3AddGuide", "inputs": {"positive": ["11", 0], "latent": ["11", 1], "frame_idx": 0, "vae": ["4", 0], "audio_vae": ["5", 0], "image": ["6", 0]}},
        "13": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "14": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "15": {"class_type": "BasicScheduler", "inputs": {"model": ["2", 0], "scheduler": "simple", "steps": steps, "denoise": 1.0}},
        "16": {"class_type": "BasicGuider", "inputs": {"model": ["2", 0], "conditioning": ["12", 0]}},
        "17": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["13", 0], "guider": ["16", 0], "sampler": ["14", 0], "sigmas": ["15", 0], "latent_image": ["11", 1]}},
        "18": {"class_type": "VAEDecode", "inputs": {"samples": ["17", 0], "vae": ["4", 0]}},
        "19": {"class_type": "VHS_VideoCombine", "inputs": {"images": ["18", 0], "frame_rate": FPS, "loop_count": 0, "filename_prefix": "h3_shots/h3", "format": "video/h264-mp4",
                                                           "pix_fmt": "yuv420p", "crf": 16, "save_metadata": False, "trim_to_audio": False, "pingpong": False, "save_output": True}},
    }


def fetch(url, params, out_path, tries=5):
    """Download a finished clip; the pod proxy sometimes drops the connection mid-file, so check the length and retry."""
    for t in range(tries):
        try:
            v = requests.get(f"{url}/view", headers=UA, params=params, timeout=600)
            n = int(v.headers.get("Content-Length", 0))
            if v.status_code == 200 and v.content and (not n or len(v.content) == n):
                Path(out_path).write_bytes(v.content)
                return
        except requests.RequestException:
            pass
        time.sleep(5 * (t + 1))
    raise RuntimeError(f"download failed {tries} times: {params['filename']}")


def run(url, wf, out_path, timeout=2400):
    for t in range(4):  # the proxy sometimes answers with an empty error page: try again before giving up
        try:
            r = requests.post(f"{url}/prompt", headers=UA, json={"prompt": wf, "client_id": str(uuid.uuid4())}, timeout=60)
            if r.status_code == 200:
                break
            err = r.text[:1500] or f"HTTP {r.status_code}"
            if r.text.strip().startswith("{"):  # a real ComfyUI validation error: no point retrying
                raise RuntimeError(err)
        except requests.RequestException as e:
            err = str(e)[:300]
        time.sleep(5 * (t + 1))
    else:
        raise RuntimeError(err)
    pid = r.json()["prompt_id"]
    t = time.time()
    while time.time() - t < timeout:
        try:
            h = requests.get(f"{url}/history/{pid}", headers=UA, timeout=60).json()
        except Exception:
            time.sleep(5)
            continue
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(json.dumps(st.get("messages", []))[-1500:])
            for o in h[pid].get("outputs", {}).values():
                for it in o.get("gifs", []) + o.get("videos", []):
                    fetch(url, {"filename": it["filename"], "subfolder": it.get("subfolder", ""), "type": it.get("type", "output")}, out_path)
                    return
            if st.get("completed"):
                raise RuntimeError("finished without a video output")
        time.sleep(4)
    raise TimeoutError(pid)


def prompt_for(shot, style):
    return ("<Picture 1> is the first frame of this shot: keep its place, characters, costumes, light and colour grade exactly, as one continuous camera take. "
            f"{style} Natural, weighty motion, no morphing, no cuts. Shot: {shot['desc']} "
            f"Camera: {shot.get('camera', 'a very slow, gentle push-in with slight parallax; every figure stays fully in frame from the first frame to the last')}. A clean image with no text or lettering.")


def worker(url, q, a, style, log):
    while True:
        try:
            shot = q.get_nowait()
        except queue.Empty:
            return
        sid = shot["id"]
        out = Path(a.out) / (f"{sid}_{a.tag}.mp4" if a.tag else f"{sid}.mp4")
        if out.exists():  # finished meanwhile (another run, or a clip fetched by hand)
            continue
        t = time.time()
        try:
            anchor = Path(a.out) / "anchors" / f"{sid}.png"
            anchor.parent.mkdir(parents=True, exist_ok=True)
            src = Path(shot["frame"]) if shot.get("frame") else Path(a.frames) / f"{shot.get('start', sid)}.png"   # a shot may start from another shot's keyframe (B40 from B01)
            # scale to cover the H3 size, then centre-crop
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", str(anchor)], check=True)
            for k in range(4):  # the upload can also meet an empty proxy error page
                try:
                    with open(anchor, "rb") as f:
                        name = requests.post(f"{url}/upload/image", headers=UA, files={"image": (f"{a.prefix}_{sid}.png", f)}, data={"overwrite": "true"}, timeout=300).json()["name"]
                    break
                except (requests.RequestException, ValueError, KeyError):
                    if k == 3:
                        raise
                    time.sleep(5 * (k + 1))
            n = frames_for(shot["t1"] - shot["t0"] + a.pad)
            run(url, workflow(name, prompt_for(shot, style), n, a.seed, a.steps), out)
            log(f"{sid} ok {n} frames in {time.time() - t:.0f}s on {url.split('//')[1][:6]}")
        except Exception as e:  # report and carry on with the other shots
            log(f"{sid} FAILED on {url.split('//')[1][:6]}: {str(e)[:300]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots")
    ap.add_argument("--frames", required=True, help="folder with <id>.png first frames")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pods", required=True, help="comma-separated ComfyUI base URLs")
    ap.add_argument("--style", required=True)
    ap.add_argument("--only")
    ap.add_argument("--tag", default="")
    ap.add_argument("--prefix", default="shot", help="name prefix for uploads on the pod")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--pad", type=float, default=0.3, help="seconds rendered beyond each shot's length")
    a = ap.parse_args()
    shots = json.loads(Path(a.shots).read_text())
    if a.only:
        want = set(a.only.split(","))
        shots = [s for s in shots if s["id"] in want]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    todo = [s for s in shots if not (Path(a.out) / (f"{s['id']}_{a.tag}.mp4" if a.tag else f"{s['id']}.mp4")).exists() and (Path(s["frame"]) if s.get("frame") else Path(a.frames) / f"{s['id']}.png").exists()]
    q = queue.Queue()
    for s in sorted(todo, key=lambda s: s["t0"] - s["t1"]):  # longest first
        q.put(s)
    lock = threading.Lock()

    def log(m):
        with lock:
            print(time.strftime("%H:%M:%S"), m, flush=True)

    urls = [u.rstrip("/") for u in a.pods.split(",") if u]
    log(f"{len(todo)} shot(s) on {len(urls)} pod(s)")
    ts = [threading.Thread(target=worker, args=(u, q, a, a.style, log)) for u in urls]
    [t.start() for t in ts]
    [t.join() for t in ts]
    log("done")


if __name__ == "__main__":
    main()
