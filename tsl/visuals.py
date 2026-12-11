"""Measure how a short story video is cut and moves, so the visuals rubric is tested, not guessed.

Usage:
    python -m tsl.visuals <video.mp4> [more.mp4 ...] --out data/scores/visuals/  [--sheets]

Per video it writes <id>.json with:
  shots           shot list (start, end, seconds) from PySceneDetect (content + adaptive, merged)
  cut metrics     cuts per 10 s, median / mean / max shot length, shot-length spread, first-cut time,
                  cuts in the first 3 s
  motion          optical-flow magnitude split into camera motion (global, from a fitted similarity
                  transform) and subject motion (what is left), share of near-static seconds,
                  zoom-in/out and pan share (the "Ken Burns" signature)
  look            brightness, contrast, saturation, warmth per shot, and how much they jump shot to shot
                  (a proxy for style consistency); letterbox bars (a 16:9 clip pasted into 9:16)
  text            share of sampled frames with burnt-in text (EasyOCR, Tamil + English) and where it sits
With --sheets it also saves a contact sheet: one frame from the middle of every shot, for a human/vision read.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np


# ---------- shots ----------

def detect_shots(path: str) -> tuple[list[tuple[float, float]], float, float]:
    from scenedetect import open_video, SceneManager
    from scenedetect.detectors import ContentDetector, AdaptiveDetector

    def run(det):
        v = open_video(path)
        sm = SceneManager()
        sm.auto_downscale = True
        sm.add_detector(det)
        sm.detect_scenes(v, show_progress=False)
        return [s[0].seconds for s in sm.get_scene_list()][1:], v.duration.seconds, v.frame_rate

    cuts_c, dur, fps = run(ContentDetector(threshold=27.0, min_scene_len=6))
    cuts_a, _, _ = run(AdaptiveDetector(min_scene_len=6))
    cuts = sorted(set(round(c, 2) for c in cuts_c + cuts_a))
    merged: list[float] = []
    for c in cuts:  # two detectors on the same cut land a frame or two apart
        if not merged or c - merged[-1] > 0.25:
            merged.append(c)
    edges = [0.0] + merged + [dur]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)], dur, fps


def cut_metrics(shots, dur):
    lens = np.array([e - s for s, e in shots])
    cuts = [s for s, _ in shots[1:]]
    return {
        "duration_s": round(dur, 2),
        "n_shots": len(shots),
        "cuts_per_10s": round(10 * len(cuts) / dur, 2) if dur else 0,
        "shot_median_s": round(float(np.median(lens)), 2),
        "shot_mean_s": round(float(lens.mean()), 2),
        "shot_max_s": round(float(lens.max()), 2),
        "shot_cv": round(float(lens.std() / lens.mean()), 2) if lens.mean() else 0,
        "first_cut_s": round(cuts[0], 2) if cuts else round(dur, 2),
        "cuts_first_3s": sum(1 for c in cuts if c < 3),
        "cuts_per_10s_first_15s": round(10 * sum(1 for c in cuts if c < 15) / min(15, dur), 2),
        "share_shots_over_5s": round(float((lens > 5).mean()), 2),
    }


# ---------- frame sampling ----------

def sample_frames(path: str, fps_out: float = 6.0, width: int = 240):
    cap = cv2.VideoCapture(path)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30
    step = max(1, int(round(src_fps / fps_out)))
    i = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i % step == 0:
            h, w = fr.shape[:2]
            small = cv2.resize(fr, (width, int(h * width / w)))
            yield i / src_fps, small, fr
        i += 1
    cap.release()


def letterbox(frame) -> float:
    """Share of frame height that is flat black bars top+bottom."""
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    rows = g.mean(axis=1) < 12
    rows_std = g.std(axis=1) < 4
    flat = rows & rows_std
    h = len(flat)
    top = next((i for i in range(h) if not flat[i]), h)
    bot = next((i for i in range(h) if not flat[h - 1 - i]), h)
    return (top + bot) / h


# ---------- motion ----------

def motion_pair(prev, cur):
    pg = cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY)
    cg = cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY)
    flow = cv2.calcOpticalFlowFarneback(pg, cg, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    h, w = pg.shape
    diag = math.hypot(h, w)
    mag = np.linalg.norm(flow, axis=2)
    ys, xs = np.mgrid[0:h:8, 0:w:8]
    src = np.stack([xs.ravel(), ys.ravel()], 1).astype(np.float32)
    dst = src + flow[ys.ravel(), xs.ravel()]
    M, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=1.0)
    if M is None:
        return dict(total=mag.mean() / diag, cam=0.0, subj=mag.mean() / diag, scale=1.0, tx=0.0, ty=0.0)
    pred = (src @ M[:, :2].T) + M[:, 2]
    resid = np.linalg.norm(dst - pred, axis=1)
    cam = np.linalg.norm(pred - src, axis=1)
    scale = math.hypot(M[0, 0], M[1, 0])
    return dict(total=float(mag.mean() / diag), cam=float(cam.mean() / diag), subj=float(resid.mean() / diag),
                scale=float(scale), tx=float(M[0, 2] / w), ty=float(M[1, 2] / h))


# ---------- look ----------

def look(frame):
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB).astype(np.float32)
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV).astype(np.float32)
    L = lab[..., 0] * 100 / 255
    return dict(bright=float(L.mean()), contrast=float(L.std()), sat=float(hsv[..., 1].mean() / 255),
                warm=float((lab[..., 2] - 128).mean()))


def hist(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    return cv2.normalize(h, h).flatten()


# ---------- main ----------

def analyse(path: str, out_dir: Path, sheets: bool, ocr=None) -> dict:
    vid = Path(path).stem
    shots, dur, fps = detect_shots(path)
    res = {"id": vid, "file": str(path), "fps": round(float(fps), 2)}
    res.update(cut_metrics(shots, dur))

    frames = list(sample_frames(path))
    shot_of = lambda t: next((k for k, (s, e) in enumerate(shots) if s <= t < e), len(shots) - 1)
    mot, looks, hists, lb = [], {}, {}, []
    shot_mid = {}
    prev = None
    for t, small, full in frames:
        k = shot_of(t)
        if prev is not None and prev[0] == k:  # never measure motion across a cut
            m = motion_pair(prev[1], small)
            m["t"] = t
            mot.append(m)
        prev = (k, small)
        looks.setdefault(k, []).append(look(small))
        hists.setdefault(k, []).append(hist(small))
        lb.append(letterbox(small))
        s, e = shots[k]
        if k not in shot_mid or abs(t - (s + e) / 2) < abs(shot_mid[k][0] - (s + e) / 2):
            shot_mid[k] = (t, full)

    if mot:
        tot = np.array([m["total"] for m in mot]) * 1000
        cam = np.array([m["cam"] for m in mot]) * 1000
        subj = np.array([m["subj"] for m in mot]) * 1000
        sc = np.array([m["scale"] for m in mot])
        tx = np.abs(np.array([m["tx"] for m in mot]))
        res.update({
            "motion_total": round(float(tot.mean()), 2),
            "motion_camera": round(float(cam.mean()), 2),
            "motion_subject": round(float(subj.mean()), 2),
            "subject_share": round(float(subj.mean() / max(tot.mean(), 1e-6)), 2),
            "static_share": round(float((tot < 0.5).mean()), 2),
            "zoom_share": round(float((np.abs(sc - 1) > 0.002).mean()), 2),
            "pan_share": round(float((tx > 0.002).mean()), 2),
            "kenburns_share": round(float(((np.abs(sc - 1) > 0.002) | (tx > 0.002)).mean()
                                          * (subj < 0.6).mean()), 2),
        })
    per_shot = []
    for k, (s, e) in enumerate(shots):
        L = looks.get(k)
        if not L:
            continue
        per_shot.append({kk: float(np.mean([x[kk] for x in L])) for kk in L[0]})
    if per_shot:
        arr = {kk: np.array([p[kk] for p in per_shot]) for kk in per_shot[0]}
        res.update({f"{kk}_mean": round(float(v.mean()), 3) for kk, v in arr.items()})
        res.update({f"{kk}_jump": round(float(np.abs(np.diff(v)).mean()), 3) if len(v) > 1 else 0.0
                    for kk, v in arr.items()})
    keys = sorted(hists)
    if len(keys) > 1:
        hs = [np.mean(hists[k], axis=0) for k in keys]
        d = [cv2.compareHist(hs[i].astype(np.float32), hs[i + 1].astype(np.float32), cv2.HISTCMP_BHATTACHARYYA)
             for i in range(len(hs) - 1)]
        allm = np.mean(hs, axis=0).astype(np.float32)
        dg = [cv2.compareHist(h.astype(np.float32), allm, cv2.HISTCMP_BHATTACHARYYA) for h in hs]
        res["palette_jump"] = round(float(np.mean(d)), 3)       # neighbour shots
        res["palette_spread"] = round(float(np.mean(dg)), 3)    # every shot vs the video's average look
    res["letterbox_share"] = round(float(np.median(lb)), 2)

    if ocr is not None:
        hits, pos = 0, []
        samp = [f for f in frames if abs((f[0] * 2) - round(f[0] * 2)) < 0.05][::1]  # ~2 fps
        samp = samp[:: max(1, len(samp) // 60)]
        for t, _, full in samp:
            h = full.shape[0]
            small = cv2.resize(full, (480, int(h * 480 / full.shape[1])))
            boxes = ocr.detect(small, min_size=12, text_threshold=0.75)[0][0]
            boxes = [b for b in boxes if (b[1] - b[0]) * (b[3] - b[2]) > 0.002 * small.size / 3]
            if boxes:
                hits += 1
                pos.append(float(np.mean([(b[2] + b[3]) / 2 for b in boxes]) / small.shape[0]))
        res["text_share"] = round(hits / max(1, len(samp)), 2)
        res["text_y"] = round(float(np.median(pos)), 2) if pos else None

    res["shots"] = [(round(s, 2), round(e, 2)) for s, e in shots]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{vid}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    if sheets and shot_mid:
        make_sheet([shot_mid[k][1] for k in sorted(shot_mid)], [shot_mid[k][0] for k in sorted(shot_mid)],
                   out_dir / "sheets" / f"{vid}.jpg")
    return res


def make_sheet(frames, times, path: Path, cols: int = 8, w: int = 160):
    tiles = []
    for fr, t in zip(frames, times):
        h = int(fr.shape[0] * w / fr.shape[1])
        tile = cv2.resize(fr, (w, h))
        cv2.putText(tile, f"{t:.1f}s", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
        tiles.append(tile)
    h = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--out", default="data/scores/visuals")
    ap.add_argument("--sheets", action="store_true")
    ap.add_argument("--ocr", action="store_true")
    a = ap.parse_args()
    ocr = None
    if a.ocr:
        import easyocr
        ocr = easyocr.Reader(["en"], gpu=False, verbose=False)  # detector only; script-agnostic, so Tamil text counts too
    for v in a.videos:
        try:
            r = analyse(v, Path(a.out), a.sheets, ocr)
            print(r["id"], {k: r[k] for k in ("n_shots", "cuts_per_10s", "shot_median_s", "motion_total",
                                               "subject_share") if k in r})
        except Exception as e:  # keep going over a batch
            print("FAIL", v, e)


if __name__ == "__main__":
    main()
