#!/usr/bin/env python3
"""Runs ON a RunPod GPU pod (sent there by runpod_job.py). Stdlib only at start; installs the rest itself.

Models
  ASR    ai4bharat/indic-conformer-600m-multilingual (Tamil "ta", CTC and RNNT), in its own venv
         because its remote code predates transformers 5.
  Judge  Qwen/Qwen3-Omni-30B-A3B-Instruct, talker disabled (text out only), bf16, needs ~70 GB VRAM.

HTTP on :8000 (every request needs header X-Token = $POD_TOKEN)
  GET  /health              install/load state of both models + last log lines
  POST /upload  {name, ext, b64}               stores audio, makes a 16 kHz mono wav
  POST /job     {name, kind, ...}  -> {id}     kind: asr | judge | hook | pair
  GET  /result?id=...       {status, result|error}
  GET  /log                 full log

Safety: if nothing calls the server for IDLE_MIN minutes, or the pod has run MAX_MIN minutes,
it stops its own pod with runpodctl (best effort). The laptop client deletes the pod as well.
"""
import base64
import http.server
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid

PORT = 8000
WORK = "/workspace/tsl"
TOKEN = os.environ.get("POD_TOKEN", "")
QWEN = os.environ.get("QWEN_MODEL", "Qwen/Qwen3-Omni-30B-A3B-Instruct")
ASR_MODEL = os.environ.get("ASR_MODEL", "ai4bharat/indic-conformer-600m-multilingual")
IDLE_MIN = float(os.environ.get("IDLE_MIN", "20"))
MAX_MIN = float(os.environ.get("MAX_MIN", "100"))
START = time.time()
LAST_HIT = [time.time()]
LOG = []
STATE = {"qwen": "waiting", "asr": "waiting"}
JOBS = {}
Q = queue.Queue()
QWEN_OBJ = {}


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    LOG.append(line)


def sh(cmd, **kw):
    log("$", cmd if isinstance(cmd, str) else " ".join(cmd))
    p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, **kw)
    tail = (p.stdout + p.stderr)[-1500:]
    if p.returncode:
        log("FAILED rc=%d\n%s" % (p.returncode, tail))
        raise RuntimeError("command failed: %s" % tail[-400:])
    return p.stdout


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def to_wav(src, dst, rate=16000, start=None, dur=None):
    cmd = [ffmpeg(), "-y", "-loglevel", "error"]
    if start:
        cmd += ["-ss", str(start)]
    cmd += ["-i", src]
    if dur:
        cmd += ["-t", str(dur)]
    cmd += ["-vn", "-ar", str(rate), "-ac", "1", dst]
    subprocess.run(cmd, check=True)
    return dst


# ---------------------------------------------------------------- setup
def setup_qwen():
    try:
        STATE["qwen"] = "installing"
        sh([sys.executable, "-m", "pip", "install", "-q", "transformers>=5.2.0", "accelerate",
            "qwen-omni-utils", "soundfile", "librosa", "hf_transfer", "huggingface_hub"])
        os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
        STATE["qwen"] = "downloading"
        from huggingface_hub import snapshot_download
        t = time.time()
        path = snapshot_download(QWEN)
        log("qwen downloaded in %.0f s" % (time.time() - t))
        STATE["qwen"] = "loading"
        import torch
        from transformers import Qwen3OmniMoeForConditionalGeneration, Qwen3OmniMoeProcessor
        model = Qwen3OmniMoeForConditionalGeneration.from_pretrained(
            path, dtype=torch.bfloat16, device_map="cuda", attn_implementation="sdpa")
        try:
            model.disable_talker()
        except Exception as e:
            log("disable_talker:", e)
        QWEN_OBJ["model"] = model
        QWEN_OBJ["proc"] = Qwen3OmniMoeProcessor.from_pretrained(path)
        log("qwen ready, VRAM %.1f GB" % (torch.cuda.memory_allocated() / 1e9))
        STATE["qwen"] = "ready"
    except Exception as e:
        STATE["qwen"] = "error: %s" % str(e)[:300]
        log(traceback.format_exc())


def setup_asr():
    try:
        STATE["asr"] = "installing"
        if not os.path.exists("/asr/bin/python"):
            sh([sys.executable, "-m", "venv", "--system-site-packages", "/asr"])
        sh(["/asr/bin/pip", "install", "-q", "transformers==4.46.3", "onnxruntime-gpu", "onnx",
            "soundfile", "imageio-ffmpeg", "huggingface_hub<0.30"])
        STATE["asr"] = "loading"
        warm = os.path.join(WORK, "warm.json")
        json.dump({"wav": None}, open(warm, "w"))
        sh(["/asr/bin/python", __file__, "--asr-worker", warm, warm + ".out"], timeout=1800)
        STATE["asr"] = "ready"
    except Exception as e:
        STATE["asr"] = "error: %s" % str(e)[:300]
        log(traceback.format_exc())


def setup():
    os.makedirs(WORK, exist_ok=True)
    sh([sys.executable, "-m", "pip", "install", "-q", "imageio-ffmpeg", "numpy"])
    threading.Thread(target=setup_asr, daemon=True).start()
    setup_qwen()


# ---------------------------------------------------------------- ASR (runs in /asr venv)
def split_points(x, rate, max_s=20.0, min_s=6.0):
    """Cut long audio at its quietest 30 ms frame between min_s and max_s into each chunk."""
    import numpy as np
    hop = int(0.03 * rate)
    n = len(x) // hop
    rms = np.array([np.sqrt(np.mean(x[i * hop:(i + 1) * hop] ** 2) + 1e-12) for i in range(n)])
    db = 20 * np.log10(rms)
    cuts, start = [0], 0
    while (n - start) * hop > max_s * rate:
        lo, hi = start + int(min_s / 0.03), start + int(max_s / 0.03)
        i = lo + int(np.argmin(db[lo:hi]))
        cuts.append(i)
        start = i
    cuts.append(n)
    return [(a * hop, b * hop) for a, b in zip(cuts[:-1], cuts[1:]) if b > a]


def asr_transcribe(model, x, rate):
    """x: mono float32 at 16 kHz. Returns {"ctc", "rnnt", "chunks"} for Tamil."""
    import torch
    res = {"chunks": []}
    cuts = split_points(x, rate)
    for mode in ("ctc", "rnnt"):
        texts = []
        for k, (a, b) in enumerate(cuts):
            seg = torch.from_numpy(x[a:b]).unsqueeze(0)
            with torch.no_grad():
                t = model(seg, "ta", mode)
            t = str(t[0] if isinstance(t, (list, tuple)) else t)
            texts.append(t)
            if mode == "ctc":
                res["chunks"].append({"start": round(a / rate, 2), "end": round(b / rate, 2), "ctc": t})
            else:
                res["chunks"][k]["rnnt"] = t
        res[mode] = " ".join(texts)
    return res


def asr_worker(inp, out):
    import numpy as np
    import soundfile as sf
    import torch
    from transformers import AutoModel
    tok = os.environ.get("HF_TOKEN") or None
    model = AutoModel.from_pretrained(ASR_MODEL, trust_remote_code=True, token=tok)
    job = json.load(open(inp))
    if not job.get("wav"):
        json.dump({"ok": True}, open(out, "w"))
        return
    x, rate = sf.read(job["wav"], dtype="float32")
    res = asr_transcribe(model, x, rate)
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False)


# ---------------------------------------------------------------- Qwen judge
def _first_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except Exception:
            return None


def qwen_ask(audios, prompt, runs=1, temp=0.0, max_new=900):
    import torch
    from qwen_omni_utils import process_mm_info
    model, proc = QWEN_OBJ["model"], QWEN_OBJ["proc"]
    content = [{"type": "audio", "audio": a} for a in audios] + [{"type": "text", "text": prompt}]
    conv = [{"role": "user", "content": content}]
    text = proc.apply_chat_template(conv, add_generation_prompt=True, tokenize=False)
    au, im, vi = process_mm_info(conv, use_audio_in_video=False)
    inputs = proc(text=text, audio=au, images=im, videos=vi, return_tensors="pt", padding=True,
                  use_audio_in_video=False).to(model.device).to(model.dtype)
    outs = []
    for i in range(runs):
        torch.manual_seed(1000 + i)
        kw = dict(return_audio=False, thinker_return_dict_in_generate=True, use_audio_in_video=False,
                  thinker_max_new_tokens=max_new)
        if temp > 0:
            kw.update(thinker_do_sample=True, thinker_temperature=temp, thinker_top_p=0.9)
        else:
            kw.update(thinker_do_sample=False)
        try:
            res = model.generate(**inputs, **kw)
        except (TypeError, ValueError) as e:
            log("generate kwargs refused (%s); retrying with defaults" % str(e)[:120])
            res = model.generate(**inputs, return_audio=False, thinker_return_dict_in_generate=True,
                                 use_audio_in_video=False)
        ids = res[0] if isinstance(res, tuple) else res
        seq = ids.sequences if hasattr(ids, "sequences") else ids
        txt = proc.batch_decode(seq[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True,
                                clean_up_tokenization_spaces=False)[0]
        outs.append({"raw": txt, "json": _first_json(txt)})
    return outs


SCALE = ("Score from 1 to 10 with these anchors: 1-2 poor (flat, robotic, rushed or unclear); "
         "4 below average; 5 acceptable but forgettable; 7 good professional narration; "
         "9-10 exceptional, a voice that would stop a scrolling viewer. Use the whole scale; do not default to 7 or 8.")

JUDGE = """You are a strict audio director for short Tamil storytelling Reels (Instagram and YouTube Shorts).
The narration is in Tamil. Judge ONLY the voice performance and sound: tone, emotion, energy, pace, pauses,
clarity and naturalness. Do not judge the story, and do not translate it.
Intended emotions, in order: {emotions}.
{scale}
Return ONLY this JSON:
{{"emotional_range": n, "emotion_fit": n, "hook_energy_first_5s": n, "pacing_and_pauses": n,
"clarity": n, "sounds_human_not_tts": n, "overall_delivery": n,
"emotions_heard": [{{"t": "m:ss", "emotion": "..."}}],
"weak_moments": [{{"t": "m:ss", "issue": "..."}}],
"tts_artifacts": ["..."], "verdict": "one sentence"}}"""

HOOK = """This is the first seconds of a Tamil storytelling Reel. A viewer is scrolling fast.
Judge only the voice: would its energy, urgency and tone make the viewer stop and keep listening?
{scale}
Return ONLY JSON: {{"hook_stop_power": n, "energy": n, "urgency": n, "why": "one sentence"}}"""

PAIR = """You will hear two Tamil story narrations, Audio 1 then Audio 2. Ignore the words and the story;
compare only the voice performance: emotional expressiveness, energy, pacing, and how human it sounds.
Return ONLY JSON: {"more_gripping": 1 or 2, "margin": 0-3 (0 = equal, 3 = night and day),
"more_human": 1 or 2, "why": "one sentence"}"""


def run_job(job):
    kind, name = job["kind"], job["name"]
    wav = os.path.join(WORK, name + ".wav")
    if kind == "asr":
        inp = os.path.join(WORK, name + ".asr.json")
        json.dump({"wav": wav}, open(inp, "w"))
        sh(["/asr/bin/python", __file__, "--asr-worker", inp, inp + ".out"], timeout=3600)
        return json.load(open(inp + ".out", encoding="utf-8"))
    if STATE["qwen"] != "ready":
        raise RuntimeError("qwen not ready: " + STATE["qwen"])
    if kind == "judge":
        emo = ", ".join(job.get("emotions") or []) or "not given; judge whether it suits a suspenseful folk tale"
        return qwen_ask([wav], JUDGE.format(emotions=emo, scale=SCALE), runs=job.get("runs", 3), temp=0.7)
    if kind == "hook":
        clip = to_wav(wav, os.path.join(WORK, name + ".hook.wav"), dur=job.get("seconds", 8))
        return qwen_ask([clip], HOOK.format(scale=SCALE), runs=job.get("runs", 3), temp=0.7, max_new=200)
    if kind == "pair":
        other = os.path.join(WORK, job["other"] + ".wav")
        sec = job.get("seconds", 60)
        a = to_wav(wav, os.path.join(WORK, name + ".p.wav"), dur=sec)
        b = to_wav(other, os.path.join(WORK, job["other"] + ".p.wav"), dur=sec)
        return {"order_test_first": qwen_ask([a, b], PAIR, runs=2, temp=0.7, max_new=200),
                "order_other_first": qwen_ask([b, a], PAIR, runs=2, temp=0.7, max_new=200)}
    raise ValueError("unknown kind " + kind)


def worker():
    while True:
        jid = Q.get()
        job = JOBS[jid]
        if job["kind"] != "asr":
            while STATE["qwen"] not in ("ready",) and not STATE["qwen"].startswith("error"):
                time.sleep(5)
        else:
            while STATE["asr"] not in ("ready",) and not STATE["asr"].startswith("error"):
                time.sleep(5)
        job["status"] = "running"
        t = time.time()
        try:
            job["result"] = run_job(job["spec"])
            job["status"] = "done"
        except Exception as e:
            job["status"], job["error"] = "error", "%s: %s" % (type(e).__name__, str(e)[:500])
            log(traceback.format_exc())
        job["seconds"] = round(time.time() - t, 1)
        log("job", jid, job["kind"], job["spec"]["name"], job["status"], job["seconds"], "s")


def watchdog():
    while True:
        time.sleep(30)
        idle = (time.time() - LAST_HIT[0]) / 60
        age = (time.time() - START) / 60
        if idle > IDLE_MIN or age > MAX_MIN:
            log("watchdog: idle %.0f min, age %.0f min -> stopping pod" % (idle, age))
            pid = os.environ.get("RUNPOD_POD_ID")
            if pid:
                subprocess.run(["runpodctl", "stop", "pod", pid])
            return


class H(http.server.BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        LAST_HIT[0] = time.time()
        if TOKEN and self.headers.get("X-Token") != TOKEN:
            self._send(403, {"error": "bad token"})
            return False
        return True

    def log_message(self, *a):
        pass

    def do_GET(self):
        if not self._auth():
            return
        if self.path.startswith("/health"):
            return self._send(200, {"state": STATE, "uptime_min": round((time.time() - START) / 60, 1),
                                    "queue": Q.qsize(), "log": LOG[-8:]})
        if self.path.startswith("/log"):
            return self._send(200, {"log": LOG})
        if self.path.startswith("/result"):
            jid = self.path.split("id=")[-1]
            j = JOBS.get(jid)
            return self._send(200 if j else 404, j or {"error": "no such job"})
        self._send(404, {"error": "?"})

    def do_POST(self):
        if not self._auth():
            return
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path.startswith("/upload"):
            name = re.sub(r"[^\w.-]", "_", data["name"])
            src = os.path.join(WORK, name + "." + data.get("ext", "mp3"))
            open(src, "wb").write(base64.b64decode(data["b64"]))
            to_wav(src, os.path.join(WORK, name + ".wav"))
            return self._send(200, {"ok": True, "name": name})
        if self.path.startswith("/job"):
            jid = uuid.uuid4().hex[:10]
            JOBS[jid] = {"id": jid, "kind": data["kind"], "spec": data, "status": "queued"}
            Q.put(jid)
            return self._send(200, {"id": jid})
        self._send(404, {"error": "?"})


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--asr-worker":
        return asr_worker(sys.argv[2], sys.argv[3])
    os.makedirs(WORK, exist_ok=True)
    threading.Thread(target=setup, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    log("server on :%d" % PORT)
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
