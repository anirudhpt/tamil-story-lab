"""Judge the voice with an OpenAI audio-input model. No GPU, no Hugging Face: only OPENAI_API_KEY.

    python -m tsl.listen.openai_judge config/listen_flood.json --base <folder with the audio> \\
        --out data/scores/audio/listen_openai.json [--model gpt-audio]
    python -m tsl.listen.score data/scores/audio/listen_openai.json --report reports/listen_openai.md

Same prompts and result format as the Qwen judge (pod_server.py), so score.py calibrates it the same
way: everything relative to the benchmark reel, and only trusted if it rates the flatter take lower.
Tamil is not a strong language for these models either; they judge tone, energy and pacing, not words.
Saves after every job and skips finished ones, so a stopped run resumes.
"""
import argparse
import base64
import concurrent.futures as cf
import threading
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from tsl.listen import pod_server as ps
from tsl.listen import local_run

URL = "https://api.openai.com/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
ASR_PROMPT = ("Transcribe this Tamil narration exactly as it is spoken, in Tamil script, word for word. "
              "Write what you hear, including any mispronounced words as they sound; do not correct or "
              "tidy the speech. Return ONLY JSON: {\"text\": \"...\"}")


def mp3_bytes(src, start=None, dur=None):
    """16 kHz mono mp3 (small upload). Uses ffmpeg on PATH or imageio-ffmpeg."""
    import shutil
    exe = shutil.which("ffmpeg")
    if not exe:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    out = os.path.join(tempfile.mkdtemp(), "a.mp3")
    cmd = [exe, "-y", "-loglevel", "error"] + (["-ss", str(start)] if start else []) + ["-i", src]
    cmd += (["-t", str(dur)] if dur else []) + ["-vn", "-ar", "16000", "-ac", "1", "-b:a", "48k", out]
    subprocess.run(cmd, check=True)
    return open(out, "rb").read()


def _post(req_url, body, headers):
    for i in range(5):
        req = urllib.request.Request(req_url, data=json.dumps(body).encode(), method="POST")
        for k, v in headers.items():
            req.add_header(k, v)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode(errors="replace")
            if e.code in (429, 500, 502, 503) and i < 4:
                time.sleep(15 * (i + 1))
                continue
            raise RuntimeError("HTTP %d: %s" % (e.code, msg))
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            if i < 4:
                time.sleep(15 * (i + 1))
                continue
            raise


def ask_gemini(key, model, clips, prompt, temp, max_tokens=900):
    """Gemini generateContent with inline mp3 parts. Thinking models count thinking in the output budget,
    so the budget is raised well above the answer length."""
    parts = [{"inline_data": {"mime_type": "audio/mp3", "data": base64.b64encode(c).decode()}} for c in clips]
    parts.append({"text": "You are a precise audio analyst. Answer in JSON only.\n\n" + prompt})
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temp, "maxOutputTokens": max(8192, max_tokens * 4),
                                 "responseMimeType": "application/json",
                                 "thinkingConfig": {"thinkingLevel": os.environ.get("GEMINI_THINKING", "low")}}}
    d = _post(GEMINI_URL % model, body, {"x-goog-api-key": key})
    cand = (d.get("candidates") or [{}])[0]
    txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought"))
    if not txt:
        raise RuntimeError("empty answer: %s" % json.dumps(d)[:300])
    return {"raw": txt, "json": ps._first_json(txt)}


def ask(key, model, clips, prompt, temp, max_tokens=900):
    if model.startswith("gemini"):
        return ask_gemini(key, model, clips, prompt, temp, max_tokens)
    content = [{"type": "input_audio", "input_audio": {"data": base64.b64encode(c).decode(), "format": "mp3"}}
               for c in clips] + [{"type": "text", "text": prompt}]
    body = {"model": model, "modalities": ["text"], "temperature": temp, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": "You are a precise audio analyst. Answer in JSON only."},
                         {"role": "user", "content": content}]}
    for i in range(5):
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST")
        req.add_header("Authorization", "Bearer " + key)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                txt = json.loads(r.read())["choices"][0]["message"]["content"] or ""
                return {"raw": txt, "json": ps._first_json(txt)}
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode(errors="replace")
            if e.code in (429, 500, 502, 503) and i < 4:
                time.sleep(10 * (i + 1))
                continue
            raise RuntimeError("HTTP %d: %s" % (e.code, msg))


def par(fns, workers=4):
    """Run independent API calls at once (each answer takes minutes with thinking models)."""
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        return [f.result() for f in [ex.submit(fn) for fn in fns]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", help="folder holding the audio (overrides the manifest's base)")
    ap.add_argument("--model", default=os.environ.get("OPENAI_AUDIO_MODEL", "gpt-audio"))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--workers", type=int, default=6, help="jobs run at once")
    a = ap.parse_args()
    if a.model.startswith("gemini"):
        key = os.environ.get("GEMINI_API_KEY")
        kf = os.path.join(os.path.expanduser("~"), ".gemini", "api_key")
        if not key and os.path.exists(kf):
            key = open(kf, encoding="utf-8").read().strip()
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set and ~/.gemini/api_key is missing")
    else:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("OPENAI_API_KEY is not set")
    man = a.manifest
    if a.base:
        m = json.load(open(a.manifest, encoding="utf-8"))
        m["base"] = os.path.abspath(a.base)
        man = os.path.join(tempfile.mkdtemp(), "manifest.json")
        json.dump(m, open(man, "w", encoding="utf-8"), ensure_ascii=False)
    items = local_run.load_items(man)
    out = local_run.load_out(a.out, items)
    out["judge_model"] = a.model
    bench = [it for it in items if it["role"] == "benchmark"]
    full = {it["name"]: mp3_bytes(it["audio"]) for it in items}
    pending = []
    for it in items:
        jobs = out["jobs"].setdefault(it["name"], {})
        emo = ", ".join(it.get("emotions") or []) or "not given; judge whether it suits a suspenseful folk tale"
        todo = [("judge", lambda it=it, emo=emo: par([lambda: ask(key, a.model, [full[it["name"]]], ps.JUDGE.format(emotions=emo, scale=ps.SCALE), 0.7)
                                   for _ in range(a.runs if it["role"] in ("test", "benchmark") else 2)]))]
        if it["role"] in ("test", "benchmark"):
            hook = mp3_bytes(it["audio"], dur=8)
            todo.append(("hook", lambda hook=hook: par([lambda: ask(key, a.model, [hook], ps.HOOK.format(scale=ps.SCALE), 0.7, 200)
                                          for _ in range(3)])))
        if it["role"] == "test" and a.model.startswith("gemini"):
            # Gemini knows Tamil: its transcript stands in for IndicConformer in the confusable-letter check
            # (score.py reads it as the "ctc" text). Voice track when there is one, so music does not mask words.
            asr_src = it.get("asr_audio") or it["audio"]
            # Two independent transcripts fill score.py's two decoder slots, so a letter flag counts only when
            # both transcripts heard the same swap.
            def asr_job(src=asr_src):
                clip = mp3_bytes(src)
                tx = [(r.get("json") or {}).get("text", "") for r in
                      par([lambda t=t: ask(key, a.model, [clip], ASR_PROMPT, t, 4000) for t in (0.0, 0.4)])]
                return {"ctc": tx[0], "rnnt": tx[1], "engine": a.model}
            todo.append(("asr", asr_job))
        if it["role"] == "test":
            for b in bench:
                t1, b1 = mp3_bytes(it["audio"], dur=60), mp3_bytes(b["audio"], dur=60)
                todo.append(("pair:" + b["name"], lambda t1=t1, b1=b1: {
                    "order_test_first": par([lambda: ask(key, a.model, [t1, b1], ps.PAIR, 0.7, 200) for _ in range(2)]),
                    "order_other_first": par([lambda: ask(key, a.model, [b1, t1], ps.PAIR, 0.7, 200) for _ in range(2)])}))
        for label, fn in todo:
            if jobs.get(label, {}).get("status") != "done":
                pending.append((it["name"], jobs, label, fn))
    lock = threading.Lock()

    def run(job):
        name, jobs, label, fn = job
        t = time.time()
        try:
            res = {"status": "done", "result": fn()}
        except Exception as e:
            res = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
        res["seconds"] = round(time.time() - t, 1)
        with lock:
            jobs[label] = res
            local_run.save(out, a.out)
        print("%-16s %-18s %s %.0f s %s" % (name, label, res["status"], res["seconds"], res.get("error", "")), flush=True)

    print("%d jobs to run, %d at once" % (len(pending), a.workers), flush=True)
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(run, pending))

if __name__ == "__main__":
    main()
