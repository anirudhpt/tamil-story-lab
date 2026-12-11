"""Machine listening on the laptop (CPU, no CUDA). Same manifest and result format as runpod_job.py.

Two steps, each in its own venv because the two models want different transformers versions:

  .venv-asr\\Scripts\\python -m tsl.listen.local_run asr   config/listen_flood.json --out data/scores/audio/listen_asr.json
  .venv-judge\\Scripts\\python -m tsl.listen.local_run judge config/listen_flood.json --out data/scores/audio/listen_judge.json
  python -m tsl.listen.local_run merge data/scores/audio/listen_asr.json data/scores/audio/listen_judge.json --out data/scores/audio/listen_flood.json
  python -m tsl.listen.score data/scores/audio/listen_flood.json --report reports/listen_flood.md

asr    AI4Bharat IndicConformer 600M (Tamil, CTC + RNNT) on every test and benchmark file.
judge  a small audio-language model (default Qwen/Qwen2.5-Omni-3B, thinker only = text out) listens to
       each file in <=30 s windows (what its audio encoder handles natively) and rates the voice; plus an
       8 s hook clip and a blind A/B against the benchmark (20 s each, both orders).
Both steps save after every file and skip what is already done, so a stopped run resumes.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

from tsl.listen import pod_server as ps
from tsl.listen import script_text

JUDGE_WIN = """You are a strict audio director for short Tamil storytelling Reels. This is excerpt {i} of {n}
({sec:.0f} seconds) of one narration. The narration is Tamil. Judge ONLY the voice: tone, emotion, energy,
pace, pauses, clarity, and whether it sounds like a real human or a text-to-speech voice. Ignore the words.
The story's intended emotions, in order: {emotions}.
{scale}
Return ONLY JSON:
{{"emotional_range": n, "emotion_fit": n, "pacing_and_pauses": n, "clarity": n,
"sounds_human_not_tts": n, "overall_delivery": n, "emotion_heard": "...", "issue": "..."}}"""


def load_items(manifest):
    man = json.load(open(manifest, encoding="utf-8"))
    mdir = os.path.join(os.path.dirname(os.path.abspath(manifest)), man.get("base", ""))
    for it in man["items"]:
        for k in ("audio", "asr_audio", "script"):
            if it.get(k):
                it[k] = it[k] if os.path.isabs(it[k]) else os.path.join(mdir, it[k])
                if not os.path.exists(it[k]):
                    raise SystemExit("missing file: " + it[k])
        if it.get("script"):
            part = script_text.parse(open(it["script"], encoding="utf-8").read())[it["part"]]
            it["emotions"], it["script_text"] = part["emotions"], part["text"]
    return man["items"]


def wav16(src, tmp, name, start=None, dur=None):
    dst = os.path.join(tmp, name + ".wav")
    return ps.to_wav(src, dst, start=start, dur=dur)


def load_out(path, items):
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    return {"items": items, "jobs": {}}


def save(out, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def run_asr(items, path):
    import soundfile as sf
    from transformers import AutoModel
    out = load_out(path, items)
    t = time.time()
    model = AutoModel.from_pretrained(ps.ASR_MODEL, trust_remote_code=True,
                                      token=os.environ.get("HF_TOKEN") or None)
    print("asr model loaded in %.0f s" % (time.time() - t), flush=True)
    tmp = tempfile.mkdtemp(prefix="tsl_asr_")
    for it in items:
        if it["role"] not in ("test", "benchmark"):
            continue
        if out["jobs"].get(it["name"], {}).get("asr", {}).get("status") == "done":
            continue
        t = time.time()
        try:
            x, rate = sf.read(wav16(it.get("asr_audio") or it["audio"], tmp, it["name"]), dtype="float32")
            res = {"status": "done", "result": ps.asr_transcribe(model, x, rate)}
        except Exception as e:
            res = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
        res["seconds"] = round(time.time() - t, 1)
        out["jobs"].setdefault(it["name"], {})["asr"] = res
        save(out, path)
        print("asr %-16s %s %.0f s" % (it["name"], res["status"], res["seconds"]), flush=True)


class Judge:
    def __init__(self, model_id, dtype, threads):
        import torch
        torch.set_num_threads(threads or os.cpu_count())
        from transformers import Qwen2_5OmniProcessor, Qwen2_5OmniThinkerForConditionalGeneration
        dt = {"bf16": torch.bfloat16, "fp32": torch.float32}[dtype]
        t = time.time()
        self.model = Qwen2_5OmniThinkerForConditionalGeneration.from_pretrained(model_id, torch_dtype=dt).eval()
        self.proc = Qwen2_5OmniProcessor.from_pretrained(model_id)
        print("judge %s loaded in %.0f s (%s)" % (model_id, time.time() - t, dtype), flush=True)

    def ask(self, wavs, prompt, temp=0.0, max_new=300, seed=0):
        import soundfile as sf
        import torch
        audios = [sf.read(w, dtype="float32")[0] for w in wavs]
        content = [{"type": "audio", "audio": w} for w in wavs] + [{"type": "text", "text": prompt}]
        conv = [{"role": "system", "content": [{"type": "text", "text": "You are a precise audio analyst. Answer in JSON only."}]},
                {"role": "user", "content": content}]
        text = self.proc.apply_chat_template(conv, add_generation_prompt=True, tokenize=False)
        try:
            inputs = self.proc(text=text, audio=audios, return_tensors="pt", padding=True)
        except TypeError:
            inputs = self.proc(text=text, audios=audios, return_tensors="pt", padding=True)
        inputs = inputs.to(self.model.dtype) if hasattr(inputs, "to") else inputs
        torch.manual_seed(seed)
        kw = dict(max_new_tokens=max_new, do_sample=temp > 0)
        if temp > 0:
            kw.update(temperature=temp, top_p=0.9)
        with torch.no_grad():
            ids = self.model.generate(**inputs, **kw)
        seq = ids.sequences if hasattr(ids, "sequences") else ids
        txt = self.proc.batch_decode(seq[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
        return {"raw": txt, "json": ps._first_json(txt)}


def run_judge(items, path, model_id, dtype, threads, ab_seconds=20):
    import soundfile as sf
    out = load_out(path, items)
    judge = Judge(model_id, dtype, threads)
    out["judge_model"] = model_id
    tmp = tempfile.mkdtemp(prefix="tsl_judge_")
    bench = [it for it in items if it["role"] == "benchmark"]
    wavs = {it["name"]: wav16(it["audio"], tmp, it["name"]) for it in items}
    for it in items:
        jobs = out["jobs"].setdefault(it["name"], {})
        emo = ", ".join(it.get("emotions") or []) or "not given; judge whether it suits a suspenseful folk tale"
        if jobs.get("judge", {}).get("status") != "done":
            t = time.time()
            try:
                x, rate = sf.read(wavs[it["name"]], dtype="float32")
                cuts = ps.split_points(x, rate, max_s=30.0, min_s=15.0)
                runs = []
                for i, (a, b) in enumerate(cuts):
                    w = os.path.join(tmp, "%s_w%d.wav" % (it["name"], i))
                    sf.write(w, x[a:b], rate)
                    p = JUDGE_WIN.format(i=i + 1, n=len(cuts), sec=(b - a) / rate, emotions=emo, scale=ps.SCALE)
                    r = judge.ask([w], p, temp=0.0)
                    r["window"] = [round(a / rate, 1), round(b / rate, 1)]
                    runs.append(r)
                    print("  %s window %d/%d %.0f s" % (it["name"], i + 1, len(cuts), time.time() - t), flush=True)
                jobs["judge"] = {"status": "done", "result": runs}
            except Exception as e:
                jobs["judge"] = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
            jobs["judge"]["seconds"] = round(time.time() - t, 1)
            save(out, path)
            print("judge %-16s %s %.0f s" % (it["name"], jobs["judge"]["status"], jobs["judge"]["seconds"]), flush=True)
        if it["role"] not in ("test", "benchmark"):
            continue
        if jobs.get("hook", {}).get("status") != "done":
            t = time.time()
            try:
                clip = wav16(it["audio"], tmp, it["name"] + "_hook", dur=8)
                runs = [judge.ask([clip], ps.HOOK.format(scale=ps.SCALE), temp=0.7, max_new=120, seed=s) for s in range(3)]
                jobs["hook"] = {"status": "done", "result": runs}
            except Exception as e:
                jobs["hook"] = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
            jobs["hook"]["seconds"] = round(time.time() - t, 1)
            save(out, path)
        if it["role"] != "test":
            continue
        for b in bench:
            label = "pair:" + b["name"]
            if jobs.get(label, {}).get("status") == "done":
                continue
            t = time.time()
            try:
                a1 = wav16(it["audio"], tmp, it["name"] + "_ab", dur=ab_seconds)
                b1 = wav16(b["audio"], tmp, b["name"] + "_ab", dur=ab_seconds)
                jobs[label] = {"status": "done", "result": {
                    "order_test_first": [judge.ask([a1, b1], ps.PAIR, temp=0.0, max_new=120)],
                    "order_other_first": [judge.ask([b1, a1], ps.PAIR, temp=0.0, max_new=120)]}}
            except Exception as e:
                jobs[label] = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:400])}
            jobs[label]["seconds"] = round(time.time() - t, 1)
            save(out, path)
            print("A/B %-16s %s %.0f s" % (it["name"], jobs[label]["status"], jobs[label]["seconds"]), flush=True)


def merge(paths, out_path):
    out = None
    for p in paths:
        d = json.load(open(p, encoding="utf-8"))
        if out is None:
            out = d
            continue
        for name, jobs in d["jobs"].items():
            out["jobs"].setdefault(name, {}).update(jobs)
        for k in ("judge_model",):
            if k in d:
                out[k] = d[k]
    save(out, out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["asr", "judge", "merge"])
    ap.add_argument("inputs", nargs="+", help="manifest (asr/judge) or result files (merge)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="Qwen/Qwen2.5-Omni-3B")
    ap.add_argument("--dtype", default="bf16", choices=["bf16", "fp32"])
    ap.add_argument("--threads", type=int, default=0)
    a = ap.parse_args()
    if a.step == "merge":
        return merge(a.inputs, a.out)
    items = load_items(a.inputs[0])
    if a.step == "asr":
        run_asr(items, a.out)
    else:
        run_judge(items, a.out, a.model, a.dtype, a.threads)


if __name__ == "__main__":
    main()
