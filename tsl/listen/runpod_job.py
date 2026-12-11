"""Run machine listening on a RunPod GPU pod, from the laptop. The pod is ALWAYS deleted at the end.

    python -m tsl.listen.runpod_job config/listen_flood.json --out data/scores/audio/listen_flood.json

Keys (never in the repo, never in chat):
  RunPod  env RUNPOD_API_KEY, or the file  %USERPROFILE%\\.runpod\\api_key  (~/.runpod/api_key)
  HF      env HF_TOKEN, or the token `huggingface-cli login` saved. Needed because the AI4Bharat
          model is gated: accept its terms on huggingface.co first.

The manifest lists audio files with a role:
  test        the reel being scored (script + part let ASR check pronunciation)
  benchmark   the hit reel every score is calibrated against
  voice_check the test's voice track alone (no music)
  low_anchor  an older, flatter voice take of the same part: the judge should rank it below the
              voice_check, or it is not discriminating
Cost: one 80 GB GPU for ~30-45 min (model download ~65 GB, then about a minute per job).
"""
import argparse
import base64
import gzip
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

API = "https://rest.runpod.io/v1"
IMAGE = "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04"
GPUS = ["NVIDIA A100 80GB PCIe", "NVIDIA A100-SXM4-80GB", "NVIDIA H100 80GB HBM3",
        "NVIDIA H100 PCIe", "NVIDIA H100 NVL", "NVIDIA RTX PRO 6000 Blackwell Server Edition"]
HERE = os.path.dirname(os.path.abspath(__file__))


def read_key(env, path):
    v = os.environ.get(env)
    if v:
        return v.strip()
    p = os.path.expanduser(path)
    if os.path.exists(p):
        return open(p).read().strip()
    return None


def call(method, url, key=None, body=None, token=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "tsl-listen/1.0")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    if token:
        req.add_header("X-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def create_pod(key, token, hf, image, gpus):
    server = base64.b64encode(gzip.compress(open(os.path.join(HERE, "pod_server.py"), "rb").read())).decode()
    cmd = ("python -c \"import os,base64,gzip;open('/srv.py','wb').write(gzip.decompress("
           "base64.b64decode(os.environ['SERVER_B64'])))\" && python /srv.py")
    env = {"POD_TOKEN": token, "SERVER_B64": server}
    if hf:
        env["HF_TOKEN"] = hf
    last = None
    for cloud in ("SECURE", "COMMUNITY"):
        body = {"name": "tsl-listen", "imageName": image, "gpuTypeIds": gpus, "gpuCount": 1,
                "cloudType": cloud, "containerDiskInGb": 160, "volumeInGb": 0,
                "ports": ["8000/http"], "env": env, "dockerStartCmd": ["bash", "-c", cmd]}
        try:
            pod = call("POST", API + "/pods", key, body)
            print("pod", pod.get("id"), cloud, pod.get("machine", {}).get("gpuTypeId", ""),
                  "cost/hr:", pod.get("costPerHr"), flush=True)
            return pod
        except urllib.error.HTTPError as e:
            last = "%s %s" % (e.code, e.read()[:400])
            print("create on", cloud, "failed:", last, flush=True)
    raise SystemExit("could not create a pod: " + str(last))


def delete_pod(key, pid):
    for i in range(5):
        try:
            call("DELETE", "%s/pods/%s" % (API, pid), key)
            print("pod %s deleted" % pid, flush=True)
            return True
        except Exception as e:
            print("delete failed (%s), retrying" % e, flush=True)
            time.sleep(5 * (i + 1))
    print("!!! COULD NOT DELETE POD %s: delete it at https://console.runpod.io/pods" % pid, flush=True)
    return False


def wait_ready(base, token, limit_min):
    t0, last = time.time(), ""
    while time.time() - t0 < limit_min * 60:
        try:
            h = call("GET", base + "/health", token=token, timeout=30)
            s = json.dumps(h["state"])
            if s != last:
                print("%4.0f s  %s" % (time.time() - t0, s), flush=True)
                last = s
            st = h["state"]
            done = lambda x: x == "ready" or x.startswith("error")
            if done(st["qwen"]) and done(st["asr"]):
                return h
        except Exception:
            pass
        time.sleep(15)
    raise TimeoutError("pod not ready after %d min" % limit_min)


def resolve(path, base_dir):
    return path if os.path.isabs(path) else os.path.join(base_dir, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--out", required=True)
    ap.add_argument("--image", default=IMAGE)
    ap.add_argument("--ready-min", type=float, default=40)
    ap.add_argument("--max-min", type=float, default=90, help="hard stop for the whole run")
    ap.add_argument("--keep", action="store_true", help="do not delete the pod (debugging only)")
    a = ap.parse_args()

    key = read_key("RUNPOD_API_KEY", "~/.runpod/api_key")
    if not key:
        raise SystemExit("No RunPod key: set RUNPOD_API_KEY or save it in ~/.runpod/api_key")
    hf = read_key("HF_TOKEN", "~/.cache/huggingface/token")
    if not hf:
        print("warning: no HF token; the gated AI4Bharat model will fail to download", flush=True)
    man = json.load(open(a.manifest, encoding="utf-8"))
    mdir = os.path.dirname(os.path.abspath(a.manifest))
    items = man["items"]
    mdir = os.path.join(mdir, man.get("base", ""))
    for it in items:
        for k in ("audio", "asr_audio", "script"):
            if it.get(k):
                it[k] = resolve(it[k], mdir)
                if not os.path.exists(it[k]):
                    raise SystemExit("missing file: " + it[k])

    token = secrets.token_hex(16)
    pod = create_pod(key, token, hf, a.image, man.get("gpus", GPUS))
    pid, t0 = pod["id"], time.time()
    base = "https://%s-8000.proxy.runpod.net" % pid
    out = {"pod": {"id": pid, "costPerHr": pod.get("costPerHr")}, "items": items, "jobs": {}}
    try:
        h = wait_ready(base, token, a.ready_min)
        out["ready_state"] = h["state"]
        print("ready after %.1f min" % ((time.time() - t0) / 60), flush=True)

        jobs = {}
        bench = [it["name"] for it in items if it["role"] == "benchmark"]
        from tsl.listen import script_text
        for it in items:
            ext = it["audio"].rsplit(".", 1)[-1]
            call("POST", base + "/upload", token=token, timeout=300,
                 body={"name": it["name"], "ext": ext, "b64": base64.b64encode(open(it["audio"], "rb").read()).decode()})
            asr_name = it["name"]
            if it.get("asr_audio") and it["asr_audio"] != it["audio"]:
                asr_name = it["name"] + "_voice"
                call("POST", base + "/upload", token=token, timeout=300,
                     body={"name": asr_name, "ext": it["asr_audio"].rsplit(".", 1)[-1],
                           "b64": base64.b64encode(open(it["asr_audio"], "rb").read()).decode()})
            emotions = []
            if it.get("script"):
                part = script_text.parse(open(it["script"], encoding="utf-8").read())[it["part"]]
                emotions, it["script_text"] = part["emotions"], part["text"]
            if it["role"] in ("test", "benchmark"):
                specs = [("asr", {"name": asr_name, "kind": "asr"}),
                         ("judge", {"name": it["name"], "kind": "judge", "emotions": emotions, "runs": 3}),
                         ("hook", {"name": it["name"], "kind": "hook", "seconds": 8, "runs": 3})]
            else:  # voice_check / low_anchor: only the judge, for the discrimination check
                specs = [("judge", {"name": it["name"], "kind": "judge", "emotions": emotions, "runs": 2})]
            if it["role"] == "test":
                specs += [("pair:" + b, {"name": it["name"], "kind": "pair", "other": b, "seconds": 60}) for b in bench]
            for label, spec in specs:
                jid = call("POST", base + "/job", token=token, body=spec)["id"]
                jobs[jid] = (it["name"], label)
            print("queued", it["name"], flush=True)

        pending = set(jobs)
        while pending and time.time() - t0 < a.max_min * 60:
            time.sleep(10)
            for jid in list(pending):
                r = call("GET", base + "/result?id=" + jid, token=token, timeout=60)
                if r["status"] in ("done", "error"):
                    name, label = jobs[jid]
                    out["jobs"].setdefault(name, {})[label] = {k: r.get(k) for k in ("status", "result", "error", "seconds")}
                    print("%-22s %-14s %s %ss" % (name, label, r["status"], r.get("seconds")), flush=True)
                    pending.discard(jid)
                    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if pending:
            print("!!! %d jobs unfinished at the time limit" % len(pending), flush=True)
        try:
            out["pod_log"] = call("GET", base + "/log", token=token)["log"][-200:]
        except Exception:
            pass
    finally:
        out["minutes"] = round((time.time() - t0) / 60, 1)
        if pod.get("costPerHr"):
            out["approx_cost_usd"] = round(float(pod["costPerHr"]) * out["minutes"] / 60, 2)
        json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if not a.keep:
            delete_pod(key, pid)
        print("ran %.1f min, approx $%s. Results: %s" % (out["minutes"], out.get("approx_cost_usd", "?"), a.out))


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    main()
