"""Fetch sampled captions through TranscriptAPI (transcriptapi.com) when YouTube blocks your IP.

    python -m tsl.transcripts_paid            # uses data/transcripts/_sample.json from tsl.transcripts

Key: env var TRANSCRIPTAPI_KEY, or a file transcriptapi_key.txt in the repo root (git-ignored).
Writes data/transcripts/<id>.json in the same shape as tsl.transcripts; skips files that exist.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

from .transcripts import ROOT, garbled, sample

API = "https://transcriptapi.com/api/v2/youtube/transcript"


def key():
    k = os.environ.get("TRANSCRIPTAPI_KEY")
    p = os.path.join(ROOT, "transcriptapi_key.txt")
    if not k and os.path.exists(p):
        k = open(p, encoding="utf-8").read().strip()
        if "=" in k:
            k = k.split("=", 1)[1].strip().strip("'\"")
    if not k:
        sys.exit("No TranscriptAPI key: set TRANSCRIPTAPI_KEY or create transcriptapi_key.txt")
    return k


def segments(payload):
    """Accept the common response shapes: list, or dict with transcript/segments/data."""
    if isinstance(payload, list):
        return payload
    for k in ("transcript", "segments", "data", "captions"):
        v = payload.get(k)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            return segments(v)
    return []


def fetch(video_id, k, seconds=60):
    url = API + "?" + urllib.parse.urlencode({"video_url": video_id, "format": "json"})
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + k})
    with urllib.request.urlopen(req, timeout=60) as r:
        payload = json.load(r)
    segs = segments(payload)
    start = lambda s: float(s.get("start", s.get("offset", s.get("start_time", 0))) or 0)
    head = " ".join(s.get("text", "") for s in segs if start(s) < seconds)
    full = " ".join(s.get("text", "") for s in segs)
    lang = payload.get("language") or payload.get("lang") if isinstance(payload, dict) else None
    return {"id": video_id, "lang": lang, "kind": "transcriptapi", "text_60s": head,
            "text_full": full, "garbled": garbled(head), "source": "transcriptapi"}


def main():
    k = key()
    out = os.path.join(ROOT, "data/transcripts")
    sp = os.path.join(out, "_sample.json")
    picks = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else sample(6)
    ok = bad = skip = 0
    for r in picks:
        path = os.path.join(out, r["id"] + ".json")
        if os.path.exists(path):
            continue
        try:
            rec = fetch(r["id"], k)
        except Exception as e:
            skip += 1
            print("skip", r["id"], type(e).__name__, str(e)[:120])
            if "402" in str(e) or "401" in str(e):
                break
            continue
        if not rec["text_60s"]:
            skip += 1
            print("empty", r["id"])
            continue
        rec.update(group=r["group"], outlier=r["outlier"], channel=r["channel"], title=r["title"])
        json.dump(rec, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        bad += rec["garbled"]
        ok += not rec["garbled"]
        time.sleep(0.3)
    print("ok %d  garbled %d  skipped %d" % (ok, bad, skip))


if __name__ == "__main__":
    main()
