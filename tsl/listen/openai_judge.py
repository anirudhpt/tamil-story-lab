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


def ask(key, model, clips, prompt, temp, max_tokens=900):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", help="folder holding the audio (overrides the manifest's base)")
    ap.add_argument("--model", default=os.environ.get("OPENAI_AUDIO_MODEL", "gpt-audio"))
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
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
    for it in items:
        jobs = out["jobs"].setdefault(it["name"], {})
        emo = ", ".join(it.get("emotions") or []) or "not given; judge whether it suits a suspenseful folk tale"
        todo = [("judge", lambda: [ask(key, a.model, [full[it["name"]]], ps.JUDGE.format(emotions=emo, scale=ps.SCALE), 0.7)
                                   for _ in range(a.runs if it["role"] in ("test", "benchmark") else 2)])]
        if it["role"] in ("test", "benchmark"):
            hook = mp3_bytes(it["audio"], dur=8)
            todo.append(("hook", lambda: [ask(key, a.model, [hook], ps.HOOK.format(scale=ps.SCALE), 0.7, 200)
                                          for _ in range(3)]))
        if it["role"] == "test":
            for b in bench:
                t1, b1 = mp3_bytes(it["audio"], dur=60), mp3_bytes(b["audio"], dur=60)
                todo.append(("pair:" + b["name"], lambda t1=t1, b1=b1: {
                    "order_test_first": [ask(key, a.model, [t1, b1], ps.PAIR, 0.7, 200) for _ in range(2)],
                    "order_other_first": [ask(key, a.model, [b1, t1], ps.PAIR, 0.7, 200) for _ in range(2)]}))
        for label, fn in todo:
            if jobs.get(label, {}).get("status") == "done":
                continue
            t = time.time()
            try:
                jobs[label] = {"status": "done", "result": fn()}
            except Exception as e:
                jobs[label] = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
            jobs[label]["seconds"] = round(time.time() - t, 1)
            local_run.save(out, a.out)
            print("%-16s %-18s %s %.0f s %s" % (it["name"], label, jobs[label]["status"], jobs[label]["seconds"],
                                                jobs[label].get("error", "")), flush=True)


if __name__ == "__main__":
    main()
