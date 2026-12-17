#!/usr/bin/env python3
"""Vaikunta Ekadasi: animate the 23 chosen shots with MiniMax H3 on RunPod, then DELETE every pod, whatever happens.

  set RUNPOD_KEY_FILE=C:\\Users\\ani\\.runpod\\api_key
  python tsl/painterly/vaikunta_animate.py [--pods 2] [--max-minutes 110]

Steps: start the pods (tsl/painterly/runpod_h3.py boot script: ComfyUI + H3 ref2va on the pod's own disk), replace a pod
whose container shows no boot log within 8 minutes, give up on a pod that is not ready within 35 minutes, run
tsl/painterly/h3_shots.py in landscape (1344x768) on the ready pods, then terminate every pod this run started and
check through the API that none is left. Clips land in out/h3/vaikunta_anim/<id>.mp4. The key is never printed.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import runpod_h3 as rp  # noqa: E402

STYLE = ("Rich varnished oil painting with visible brush texture, warm saturated colours and deep contrast, like a polished "
         "Indian temple painting; the painted look, faces and costumes stay exactly the same in every frame. Everyone stays fully clothed.")


def log(m):
    print(time.strftime("%H:%M:%S"), m, flush=True)


def start_one(name, idle):
    import base64
    boot = base64.b64encode(rp.BOOT.encode()).decode()
    for cloud in ("COMMUNITY", "SECURE"):
        inp = {"cloudType": cloud, "gpuCount": 1, "gpuTypeId": rp.GPU, "volumeInGb": 0, "containerDiskInGb": 120,
               "minVcpuCount": 4, "minMemoryInGb": 32, "name": name, "imageName": rp.IMAGE,
               "dockerArgs": "bash -c 'echo $BOOT | base64 -d > /boot.sh && bash /boot.sh'", "ports": "8188/http,19123/http",
               "volumeMountPath": "/workspace", "env": [{"key": "BOOT", "value": boot}, {"key": "IDLE", "value": str(idle)}]}
        try:
            p = rp.gql("mutation($i: PodFindAndDeployOnDemandInput) { podFindAndDeployOnDemand(input: $i) { id name costPerHr machine { gpuDisplayName } } }",
                       {"i": inp})["podFindAndDeployOnDemand"]
        except RuntimeError as e:
            log(f"{name}: no {cloud} H100: {str(e)[:150]}")
            continue
        log(f"started {name} {p['id']} {cloud} ${p['costPerHr']}/h")
        return {"id": p["id"], "name": name, "cost": p["costPerHr"], "t": time.time(), "log_seen": False}
    return None


def kill(p):
    try:
        rp.gql(f'mutation {{ podTerminate(input: {{podId: "{p["id"]}"}}) }}')
        log(f"terminated {p['name']} {p['id']}")
    except Exception as e:
        log(f"terminate {p['id']} error: {str(e)[:200]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pods", type=int, default=2)
    ap.add_argument("--max-minutes", type=int, default=110)
    ap.add_argument("--shots", default=str(ROOT / "config/h3/vaikunta_animate_23.json"))
    ap.add_argument("--out", default=str(ROOT / "out/h3/vaikunta_anim"))
    a = ap.parse_args()
    rp.key()  # fail early if no key
    t0 = time.time()
    started = []
    try:
        live = []
        for i in range(a.pods):
            p = start_one(f"vaik-anim-{i + 1}", idle=10)
            if p:
                live.append(p)
                started.append(p)
        if not live:
            sys.exit("no H100 available")
        ready, replaced = [], 0
        while live:
            time.sleep(30)
            for p in list(live):
                st = rp.boot_state(p["id"])
                up = (time.time() - p["t"]) / 60
                if st != "starting":
                    p["log_seen"] = True
                if st == "ready":
                    log(f"{p['name']} ready after {up:.0f} min")
                    live.remove(p)
                    ready.append(p)
                elif (not p["log_seen"] and up > 8) or up > 35 or "FAILED" in st:
                    log(f"{p['name']} stuck ({st}, {up:.0f} min): deleting")
                    kill(p)
                    live.remove(p)
                    if replaced < 2 and not ready:
                        replaced += 1
                        q = start_one(p["name"] + "r", idle=10)
                        if q:
                            live.append(q)
                            started.append(q)
            if (time.time() - t0) / 60 > 45 and ready:
                break  # don't wait forever for a second pod
        if not ready:
            sys.exit("no pod became ready")
        for p in live:  # still booting after the cap: not worth paying for
            kill(p)
        urls = ",".join(f"https://{p['id']}-8188.proxy.runpod.net" for p in ready)
        env = dict(os.environ, H3_LANDSCAPE="1")
        left = a.max_minutes * 60 - (time.time() - t0)
        log(f"rendering on {len(ready)} pod(s), {left / 60:.0f} min left in the budget")
        try:
            subprocess.run([sys.executable, str(ROOT / "tsl/painterly/h3_shots.py"), a.shots, "--frames", str(ROOT), "--out", a.out,
                            "--pods", urls, "--style", STYLE, "--prefix", "vaik", "--pad", "0.3"], env=env, cwd=str(ROOT), timeout=max(60, left))
        except subprocess.TimeoutExpired:
            log("time budget reached: stopping the render")
    finally:
        for p in started:
            kill(p)
        time.sleep(10)
        try:
            ids = {p["id"] for p in started}
            mine = rp.gql("query { myself { clientBalance pods { id name desiredStatus } } }")["myself"]
            left = [x for x in mine["pods"] if x["id"] in ids]
            for x in left:
                kill(x)
            log(f"pods of this run still listed: {len(left)}; balance ${mine['clientBalance']:.2f}")
        except Exception as e:
            log(f"final check failed: {e}")
        done = sorted(Path(a.out).glob("*.mp4")) if Path(a.out).exists() else []
        log(f"clips: {len(done)} in {a.out}; wall time {(time.time() - t0) / 60:.0f} min")


if __name__ == "__main__":
    main()
