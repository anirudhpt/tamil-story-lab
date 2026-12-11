"""Audio test bench: measure a reel/Short's sound so the audio rubric is not scored blind.

    python -m tsl.audio_review path/to/audio_or_video.mp4 [--segments whisper.json] [--no-separate] [--no-emotion]

What it measures (each step is optional and reported as skipped if its package is missing):
  1. Loudness      integrated LUFS, loudness range, sample peak           (pyloudnorm)
  2. Voice vs music  split vocals from the rest, compare levels in 5 s windows (demucs)
  3. Pauses        every gap in the voice >= 0.3 s, speech share, longest unbroken run
  4. Delivery      pitch median/range, pitch movement, energy movement    (praat-parselmouth)
  5. Hook window   the same delivery numbers for the first 3 s and first 10 s
  6. Emotion       label + confidence per segment (emotion2vec+, NOT validated on Tamil)

It then proposes scores for the AUDIO_V1 criteria that can be measured (technical_mix, music,
pacing_pauses) and gives evidence, not scores, for hook_delivery and emotional_performance.
clarity_pronunciation, natural_spoken_tamil, sfx and audio_ending are left for a human listener.

Install on the machine that runs it:
    pip install pyloudnorm praat-parselmouth soundfile numpy demucs funasr modelscope
ffmpeg must be on PATH (or `pip install imageio-ffmpeg`).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

TARGET_LUFS = -14.0
PAUSE_MIN = 0.3
WINDOW = 5.0


def ffmpeg_bin():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def to_wav(src, dst, rate=44100, channels=2):
    subprocess.run([ffmpeg_bin(), "-y", "-loglevel", "error", "-i", src, "-vn",
                    "-ar", str(rate), "-ac", str(channels), dst], check=True)


def lufs(data, rate):
    import pyloudnorm as pyln
    if len(data) < rate * 0.5:
        return None
    v = pyln.Meter(rate).integrated_loudness(data)
    return None if not np.isfinite(v) else round(float(v), 1)


def loudness(path):
    import soundfile as sf
    data, rate = sf.read(path)
    out = {"integrated_lufs": lufs(data, rate),
           "sample_peak_dbfs": round(float(20 * np.log10(max(np.abs(data).max(), 1e-9))), 1),
           "duration_s": round(len(data) / rate, 1)}
    # short-term spread: 3 s windows, hop 1 s
    st = [lufs(data[i:i + 3 * rate], rate) for i in range(0, max(len(data) - 3 * rate, 1), rate)]
    st = [x for x in st if x is not None and x > -60]
    if st:
        out["loudness_range_lu"] = round(float(np.percentile(st, 95) - np.percentile(st, 10)), 1)
    return out


def separate(path, workdir):
    """Returns (vocals.wav, no_vocals.wav) using demucs two-stem mode."""
    subprocess.run([sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", "htdemucs",
                    "-o", workdir, path], check=True)
    base = os.path.splitext(os.path.basename(path))[0]
    d = os.path.join(workdir, "htdemucs", base)
    return os.path.join(d, "vocals.wav"), os.path.join(d, "no_vocals.wav")


def voice_vs_music(vocals, backing):
    import soundfile as sf
    v, rate = sf.read(vocals)
    m, _ = sf.read(backing)
    n = min(len(v), len(m))
    rows = []
    for i in range(0, n, int(WINDOW * rate)):
        a, b = lufs(v[i:i + int(WINDOW * rate)], rate), lufs(m[i:i + int(WINDOW * rate)], rate)
        if a is None or b is None or a < -50:
            continue  # no voice in this window
        rows.append({"t": round(i / rate, 1), "voice_lufs": a, "music_lufs": b, "gap_lu": round(a - b, 1)})
    gaps = [r["gap_lu"] for r in rows]
    return {
        "voice_lufs": lufs(v[:n], rate), "music_lufs": lufs(m[:n], rate),
        "median_gap_lu": round(float(np.median(gaps)), 1) if gaps else None,
        "worst_gap_lu": min(gaps) if gaps else None,
        "windows_voice_under_6lu_above_music": [r for r in rows if r["gap_lu"] < 6],
        "windows": rows,
    }


def prosody(voice_path, start=0.0, end=None):
    import parselmouth
    snd = parselmouth.Sound(voice_path)
    if end is not None or start:
        snd = snd.extract_part(from_time=start, to_time=min(end or snd.duration, snd.duration))
    if snd.duration < 0.5:
        return None
    pitch = snd.to_pitch(time_step=0.01, pitch_floor=70, pitch_ceiling=500)
    f0 = pitch.selected_array["frequency"]
    voiced = f0[f0 > 0]
    inten = snd.to_intensity(minimum_pitch=70, time_step=0.01)
    db = inten.values[0]
    out = {"duration_s": round(snd.duration, 2), "voiced_share": round(float(len(voiced) / max(len(f0), 1)), 2)}
    if len(voiced) > 20:
        st = 12 * np.log2(voiced / np.median(voiced))
        out.update({
            "pitch_median_hz": round(float(np.median(voiced)), 0),
            "pitch_range_semitones_p5_p95": round(float(np.percentile(st, 95) - np.percentile(st, 5)), 1),
            "pitch_sd_semitones": round(float(st.std()), 2),
        })
    loud = db[db > db.max() - 30]
    if len(loud):
        out["energy_sd_db"] = round(float(loud.std()), 1)
    return out, db, inten.xs()


def pauses(db, times):
    """Gaps where the voice sits >25 dB under its peak for at least PAUSE_MIN seconds."""
    quiet = db < (np.percentile(db, 95) - 25)
    gaps, start = [], None
    for t, q in zip(times, quiet):
        if q and start is None:
            start = t
        elif not q and start is not None:
            if t - start >= PAUSE_MIN:
                gaps.append({"start": round(float(start), 2), "end": round(float(t), 2), "len": round(float(t - start), 2)})
            start = None
    total = float(times[-1] - times[0]) if len(times) > 1 else 0
    silent = sum(g["len"] for g in gaps)
    edges = [float(times[0])] + [x for g in gaps for x in (g["start"], g["end"])] + [float(times[-1])]
    runs = [edges[i + 1] - edges[i] for i in range(0, len(edges) - 1, 2)]
    return {
        "count": len(gaps), "per_minute": round(len(gaps) / max(total / 60, 1e-9), 1),
        "speech_share": round(1 - silent / max(total, 1e-9), 2),
        "longest_pause_s": max([g["len"] for g in gaps], default=0),
        "longest_unbroken_speech_s": round(max(runs, default=0), 1),
        "pauses_over_0_7s": [g for g in gaps if g["len"] >= 0.7],
        "all": gaps,
    }


def emotion(voice16k, segments):
    from funasr import AutoModel
    import soundfile as sf
    model = AutoModel(model="iic/emotion2vec_plus_base", disable_update=True)
    data, rate = sf.read(voice16k)
    out = []
    for s in segments:
        clip = data[int(s["start"] * rate):int(s["end"] * rate)]
        if len(clip) < rate * 0.5:
            continue
        res = model.generate(clip.astype("float32"), granularity="utterance", extract_embedding=False)[0]
        i = int(np.argmax(res["scores"]))
        out.append({"start": s["start"], "end": s["end"], "label": res["labels"][i].split("/")[-1],
                    "confidence": round(float(res["scores"][i]), 2), "text": s.get("text", "")[:60]})
    return out


def propose_scores(r):
    """Scores only for what the numbers can support. None = needs a human listener."""
    s, why = {}, {}
    L = r.get("loudness", {})
    if L.get("integrated_lufs") is not None:
        off = abs(L["integrated_lufs"] - TARGET_LUFS)
        clip = L["sample_peak_dbfs"] > -0.1
        s["technical_mix"] = round(max(0.0, 0.5 - 0.1 * max(off - 1, 0) - (0.15 if clip else 0)), 2)
        why["technical_mix"] = "%.1f LUFS (target %.0f), peak %.1f dBFS%s" % (
            L["integrated_lufs"], TARGET_LUFS, L["sample_peak_dbfs"], ", clipping risk" if clip else "")
    V = r.get("voice_vs_music")
    if V and V.get("median_gap_lu") is not None:
        g, worst = V["median_gap_lu"], V["worst_gap_lu"]
        s["music"] = 1.0 if g >= 10 and worst >= 6 else 0.8 if g >= 8 and worst >= 3 else 0.5 if worst >= 0 else 0.2
        why["music"] = "voice sits %.1f LU over music on average, %.1f LU at worst%s" % (
            g, worst, "; VOICE DROWNED (hard rule)" if worst < 0 else "")
    P = r.get("pauses")
    if P:
        ok_run = P["longest_unbroken_speech_s"] <= 12
        has_beats = len(P["pauses_over_0_7s"]) >= max(1, r["loudness"]["duration_s"] / 30)
        s["pacing_pauses"] = 1.5 if ok_run and has_beats else 1.1 if ok_run or has_beats else 0.7
        why["pacing_pauses"] = "%d pauses (%.1f/min), %d of them 0.7 s+, longest unbroken speech %.1f s" % (
            P["count"], P["per_minute"], len(P["pauses_over_0_7s"]), P["longest_unbroken_speech_s"])
    for k in ("hook_delivery", "clarity_pronunciation", "emotional_performance",
              "natural_spoken_tamil", "sfx", "audio_ending"):
        s[k] = None
    return s, why


def review(src, segments=None, do_separate=True, do_emotion=True):
    r = {"file": os.path.basename(src), "skipped": {}}
    work = tempfile.mkdtemp(prefix="tsl_audio_")
    try:
        wav = os.path.join(work, "mix.wav")
        to_wav(src, wav)
        r["loudness"] = loudness(wav)
        voice = wav
        if do_separate:
            try:
                vocals, backing = separate(wav, work)
                r["voice_vs_music"] = voice_vs_music(vocals, backing)
                voice = vocals
            except Exception as e:
                r["skipped"]["voice_vs_music"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        r["voice_source"] = "separated vocals" if voice != wav else "full mix (pause and pitch numbers include music)"
        try:
            full, db, times = prosody(voice)
            r["delivery"] = full
            r["pauses"] = pauses(db, times)
            for name, end in (("hook_first_3s", 3.0), ("hook_first_10s", 10.0)):
                h = prosody(voice, 0.0, end)
                r[name] = h[0] if h else None
        except Exception as e:
            r["skipped"]["delivery"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        if do_emotion and segments:
            try:
                v16 = os.path.join(work, "voice16k.wav")
                to_wav(voice, v16, rate=16000, channels=1)
                r["emotion"] = emotion(v16, segments)
                r["emotion_note"] = "emotion2vec+ is not validated on Tamil; treat labels as hints."
            except Exception as e:
                r["skipped"]["emotion"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        elif do_emotion:
            r["skipped"]["emotion"] = "no --segments file given"
        r["proposed_scores"], r["score_reasons"] = propose_scores(r)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--segments", help="JSON list of {start, end, text} (e.g. from Whisper)")
    ap.add_argument("--no-separate", action="store_true")
    ap.add_argument("--no-emotion", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    segs = json.load(open(a.segments, encoding="utf-8")) if a.segments else None
    r = review(a.src, segs, not a.no_separate, not a.no_emotion)
    text = json.dumps(r, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text)
    brief = {k: v for k, v in r.items() if k not in ("voice_vs_music", "pauses", "emotion")}
    if "voice_vs_music" in r:
        brief["voice_vs_music"] = {k: v for k, v in r["voice_vs_music"].items() if k != "windows"}
    if "pauses" in r:
        brief["pauses"] = {k: v for k, v in r["pauses"].items() if k != "all"}
    if "emotion" in r:
        brief["emotion"] = r["emotion"]
    print(json.dumps(brief, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
