"""Fetch the opening of each sampled video's captions (Tamil auto-captions preferred).

YouTube blocks caption requests from cloud IPs (it answers with a google.com/sorry bot
wall), so run this on a home connection:

    pip install youtube-transcript-api
    python -m tsl.transcripts --sample 6       # top-6 and bottom-6 per channel from videos.csv

Writes data/transcripts/<id>.json  {id, lang, kind, text_60s, text_full}.
Tamil Hollywood Times style uploads often carry a mislabelled English ASR track that is
gibberish; those are flagged `garbled` and left out of scoring.
"""
import argparse
import csv
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAMIL = re.compile(r"[஀-௿]")


def garbled(text):
    """Most Tamil story captions are Tamil script; a track that is mostly Latin is junk ASR."""
    letters = [c for c in text if c.isalpha()]
    return not letters or sum(bool(TAMIL.match(c)) for c in letters) / len(letters) < 0.5


def sample(per_channel):
    rows = list(csv.DictReader(open(os.path.join(ROOT, "data/processed/videos.csv"), encoding="utf-8")))
    picks = []
    for ch in sorted({r["channel"] for r in rows}):
        for fmt in ("long", "short"):
            x = sorted([r for r in rows if r["channel"] == ch and r["format"] == fmt],
                       key=lambda r: -float(r["outlier"]))
            if len(x) < 2 * per_channel:
                continue
            picks += [dict(r, group="high") for r in x[:per_channel]]
            picks += [dict(r, group="low") for r in x[-per_channel:]]
    return picks


def fetch(video_id, seconds=60):
    from youtube_transcript_api import YouTubeTranscriptApi
    t = YouTubeTranscriptApi().fetch(video_id, languages=["ta", "en-IN", "en"])
    snips = list(t.snippets)
    head = " ".join(s.text for s in snips if s.start < seconds)
    full = " ".join(s.text for s in snips)
    return {"id": video_id, "lang": t.language_code, "kind": "asr" if t.is_generated else "manual",
            "text_60s": head, "text_full": full, "garbled": garbled(head)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=6)
    a = ap.parse_args()
    out = os.path.join(ROOT, "data/transcripts")
    os.makedirs(out, exist_ok=True)
    picks = sample(a.sample)
    json.dump(picks, open(os.path.join(out, "_sample.json"), "w"), ensure_ascii=False, indent=0)
    for r in picks:
        path = os.path.join(out, r["id"] + ".json")
        if os.path.exists(path):
            continue
        try:
            rec = fetch(r["id"])
        except Exception as e:  # no captions, private, rate limited
            print("skip", r["id"], type(e).__name__)
            continue
        rec.update(group=r["group"], outlier=r["outlier"], channel=r["channel"], title=r["title"])
        json.dump(rec, open(path, "w"), ensure_ascii=False, indent=1)
        print("ok  ", r["id"], r["group"], "garbled" if rec["garbled"] else "")


if __name__ == "__main__":
    main()
