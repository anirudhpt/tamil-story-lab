#!/usr/bin/env python3
"""Start, watch and stop RunPod pods that run MiniMax H3 in ComfyUI, for tools/h3_shots.py.

Each pod is an H100 with the latest ComfyUI, the VideoHelperSuite nodes and the H3 files h3_shots.py uses (the ref2va
model, the 4-step Lightning LoRA, the Qwen3-VL text encoder, the video and audio VAEs), downloaded from
huggingface.co/Comfy-Org/MiniMax-H3 to the pod's own disk (about 53 GB, 15-20 minutes). It is the setup of the
Jaṭāyu and Karthigai Deepam films. A pod shuts itself down after --idle minutes with nothing in ComfyUI's queue,
as a safety net; stop the pods yourself as soon as the clips are in.

  python tools/runpod_h3.py start 3 --name kooni-h3        # creates kooni-h3-1..3, writes tools/.runpod-pods.json
  python tools/runpod_h3.py status                         # boot state, balance, spend per hour
  python tools/runpod_h3.py urls                           # ComfyUI URLs of the ready pods, for h3_shots.py --pods
  python tools/runpod_h3.py stop                           # terminates the pods this tool started (only those)

The key is read from RUNPOD_API_KEY or from the file named by RUNPOD_KEY_FILE; it is never printed or stored here.
Only pods listed in tools/.runpod-pods.json are ever stopped: other pods on the account belong to other work.
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "out/.runpod-pods.json"
IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"
GPU = "NVIDIA H100 80GB HBM3"
UA = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}

BOOT = r'''#!/usr/bin/env bash
# MiniMax H3 pod (reference-to-video): latest ComfyUI + VideoHelperSuite + the H3 files on the container disk.
C=/root/ComfyUI; M=/root/models
mkdir -p /root/logs; (cd /root/logs && python3 -m http.server 19123 >/dev/null 2>&1 &)
exec > >(tee -a /root/logs/boot.log) 2>&1
echo "boot $(date)"; nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
mkdir -p $M/diffusion_models $M/text_encoders $M/vae $M/loras
H=https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main
declare -A SIZE=( [minimax_h3_ref2va_pruned_int8_convrot.safetensors]=20970379616 [qwen3vl_32b_minimax_h3_int8_convrot.safetensors]=27141342152
  [minimax_h3_video_vae_int8_convrot.safetensors]=2811065184 [minimax_h3_audio_vae_fp32.safetensors]=605254808
  [minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors]=1956193000 )
get() { n=$(basename "$1"); f="$2/$n"; want=${SIZE[$n]}
  [ "$(stat -c %s "$f" 2>/dev/null)" = "$want" ] && { echo "OK $n"; return; }
  rm -f "$f" "$f.part"; for i in 1 2 3; do wget -q -O "$f.part" "$1" && [ "$(stat -c %s "$f.part")" = "$want" ] && mv "$f.part" "$f" && echo "GOT $n" && return; echo "retry $n"; done; echo "FAILED $n"; }
get $H/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors $M/diffusion_models &
get $H/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors $M/text_encoders &
get $H/vae/minimax_h3_video_vae_int8_convrot.safetensors $M/vae &
get $H/vae/minimax_h3_audio_vae_fp32.safetensors $M/vae &
get $H/loras/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors $M/loras &
git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git $C 2>/dev/null || (cd $C && git pull)
cd $C && pip install -q -U -r requirements.txt
cd custom_nodes && (git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git 2>/dev/null || true)
pip install -q -r ComfyUI-VideoHelperSuite/requirements.txt
cd $C
cat > extra_model_paths.yaml <<YAML
local:
  base_path: $M
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  vae: vae
  loras: loras
YAML
wait $(jobs -p); echo MODELS_READY; ls -la $M/*/
# safety net: shut the pod down after IDLE minutes with an empty queue (the clock starts when the models are ready)
( last=$(date +%s); while sleep 60; do
    q=$(curl -s localhost:8188/queue | python3 -c "import sys,json; d=json.load(sys.stdin); print(len(d['queue_running'])+len(d['queue_pending']))" 2>/dev/null || echo 1)
    [ "$q" != "0" ] && last=$(date +%s)
    if [ $(( $(date +%s) - last )) -gt $(( IDLE * 60 )) ]; then echo "idle $IDLE min: stopping $(date)"; runpodctl remove pod $RUNPOD_POD_ID || runpodctl stop pod $RUNPOD_POD_ID; fi
  done ) &
python main.py --listen 0.0.0.0 --port 8188 --disable-auto-launch
'''


def key():
    if os.environ.get("RUNPOD_API_KEY"):
        return os.environ["RUNPOD_API_KEY"].strip()
    if os.environ.get("RUNPOD_KEY_FILE"):
        return Path(os.environ["RUNPOD_KEY_FILE"]).read_text().strip()
    sys.exit("set RUNPOD_API_KEY, or RUNPOD_KEY_FILE to a file holding the key")


def gql(query, variables=None):
    req = urllib.request.Request("https://api.runpod.io/graphql", data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers={**UA, "Authorization": f"Bearer {key()}"})
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=90).read())
    except urllib.error.HTTPError as e:
        sys.exit(f"RunPod {e.code}: {e.read().decode()[:400]}")
    if d.get("errors"):
        raise RuntimeError(json.dumps(d["errors"])[:600])
    return d["data"]


def state():
    return json.loads(STATE.read_text()) if STATE.exists() else []


def get(url, timeout=20):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def boot_state(pid):
    code, log = get(f"https://{pid}-19123.proxy.runpod.net/boot.log")
    if not code:
        return "starting"
    if "MODELS_READY" in log:
        return "ready" if get(f"https://{pid}-8188.proxy.runpod.net/queue")[0] == 200 else "models in, ComfyUI loading"
    if "FAILED" in log:
        return "a download FAILED (see boot.log)"
    return f"downloading ({log.count('GOT ') + log.count('OK ')}/5 files)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["start", "status", "urls", "stop"])
    ap.add_argument("count", nargs="?", type=int, default=1)
    ap.add_argument("--name", default="h3")
    ap.add_argument("--idle", type=int, default=20, help="minutes with an empty queue before a pod stops itself")
    ap.add_argument("--gpu", default=GPU)
    ap.add_argument("--disk", type=int, default=120)
    ap.add_argument("--cloud", default="COMMUNITY", choices=["COMMUNITY", "SECURE", "ALL"], help="COMMUNITY is the cheaper H100 ($2.69/h against $4.39 in Nov 2026)")
    a = ap.parse_args()
    pods = state()
    if a.action == "start":
        boot = base64.b64encode(BOOT.encode()).decode()
        for i in range(1, a.count + 1):
            inp = {"cloudType": a.cloud, "gpuCount": 1, "gpuTypeId": a.gpu, "volumeInGb": 0, "containerDiskInGb": a.disk,
                   "minVcpuCount": 4, "minMemoryInGb": 32, "name": f"{a.name}-{i}", "imageName": IMAGE,
                   "dockerArgs": "bash -c 'echo $BOOT | base64 -d > /boot.sh && bash /boot.sh'", "ports": "8188/http,19123/http",
                   "volumeMountPath": "/workspace", "env": [{"key": "BOOT", "value": boot}, {"key": "IDLE", "value": str(a.idle)}]}
            try:
                p = gql("mutation($i: PodFindAndDeployOnDemandInput) { podFindAndDeployOnDemand(input: $i) { id name costPerHr machine { gpuDisplayName } } }",
                        {"i": inp})["podFindAndDeployOnDemand"]
            except RuntimeError as e:
                print(f"{a.name}-{i}: not started: {e}")
                continue
            pods.append({"id": p["id"], "name": p["name"], "costPerHr": p["costPerHr"], "started": time.time()})
            STATE.write_text(json.dumps(pods, indent=1))
            print(f"started {p['name']} {p['id']} {p['machine']['gpuDisplayName']} ${p['costPerHr']}/h")
    elif a.action == "status":
        me = gql("query { myself { clientBalance currentSpendPerHr } }")["myself"]
        print(f"balance ${me['clientBalance']:.2f}, spending ${me['currentSpendPerHr']:.2f}/h")
        for p in pods:
            print(f"{p['name']} {p['id']}: {boot_state(p['id'])}, up {(time.time() - p['started']) / 60:.0f} min")
    elif a.action == "urls":
        print(",".join(f"https://{p['id']}-8188.proxy.runpod.net" for p in pods if boot_state(p["id"]) == "ready"))
    elif a.action == "stop":
        for p in pods:
            try:
                gql(f'mutation {{ podTerminate(input: {{podId: "{p["id"]}"}}) }}')
                print(f"terminated {p['name']} {p['id']}")
            except RuntimeError as e:
                print(f"{p['name']} {p['id']}: {e}")
        STATE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
