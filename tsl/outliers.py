"""Label hits and flops by comparing each video with the same channel's own uploads.

outlier score = views / median views of the channel's other uploads of the same format
published within +-WINDOW days. Lifetime views favour older uploads, so the whole channel
is never the baseline.

Usage: python -m tsl.outliers   -> data/processed/videos.csv
"""
import csv
import datetime as dt
import glob
import json
import os
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINDOW_DAYS = 30
MIN_PEERS = 5
MIN_AGE_DAYS = 14          # younger uploads are still climbing; never label them
HIT, FLOP = 1.5, 0.6          # outlier score thresholds
SHORT_MAX_SECONDS = 180       # Shorts can run to 3 min since Oct 2024


def parse_date(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def load_rows():
    """All collected rows, newest file wins per video id; YouTube API rows beat scraped rows."""
    files = sorted(glob.glob(os.path.join(ROOT, "data/raw/channels/*.json"))) + \
        sorted(glob.glob(os.path.join(ROOT, "data/raw/youtube_api/*.json")))
    by_id = {}
    for f in files:
        for r in json.load(open(f, encoding="utf-8")):
            if r.get("v") is None or not r.get("d"):
                continue
            r["file"] = os.path.relpath(f, ROOT)
            by_id[r["id"]] = r
    return list(by_id.values())


def fmt(r):
    return "short" if (r.get("s") or 0) <= SHORT_MAX_SECONDS else "long"


def score(rows, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    for r in rows:
        r["format"] = fmt(r)
        r["pub"] = parse_date(r["d"])
        r["age_days"] = round((now - r["pub"]).total_seconds() / 86400, 1)
    out = []
    for r in rows:
        if r.get("live") or r["age_days"] < MIN_AGE_DAYS:
            continue
        same = [p for p in rows if p is not r and p.get("chid", p.get("h")) == r.get("chid", r.get("h"))
                and p["format"] == r["format"] and p["age_days"] >= MIN_AGE_DAYS]
        window = WINDOW_DAYS
        peers = [p for p in same if abs((p["pub"] - r["pub"]).days) <= window]
        while len(peers) < MIN_PEERS and window < 120 and len(same) >= MIN_PEERS:
            window *= 2
            peers = [p for p in same if abs((p["pub"] - r["pub"]).days) <= window]
        if len(peers) < 3:
            continue
        base = statistics.median(p["v"] for p in peers)
        s = r["v"] / base if base else None
        label = "hit" if s >= HIT else "flop" if s <= FLOP else "mid"
        out.append({
            "id": r["id"], "channel": r["ch"], "handle": r.get("h"), "format": r["format"],
            "title": r["title"], "published": r["pub"].date().isoformat(), "age_days": r["age_days"],
            "views": r["v"], "likes": r.get("l"), "comments": r.get("c"), "seconds": r.get("s"),
            "peers": len(peers), "window_days": window, "baseline_median": int(base),
            "outlier": round(s, 2), "label": label,
            "views_per_day": round(r["v"] / max(r["age_days"], 1)),
            "url": "https://www.youtube.com/watch?v=" + r["id"], "source": r["file"],
        })
    out.sort(key=lambda x: (x["channel"], -x["outlier"]))
    return out


def main():
    from . import config
    active = [c for c in config.creators() if c.get("platform", "youtube") == "youtube" and c.get("status") != "inactive"]
    keep = {c.get("handle", "").lower() for c in active} - {""}
    keep_ids = {c.get("channel_id") for c in active} - {None}
    rows = score([r for r in load_rows() if (r.get("h") or "").lower() in keep or r.get("chid") in keep_ids])
    path = os.path.join(ROOT, "data/processed/videos.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    c = Counter((r["channel"], r["label"]) for r in rows)
    for ch in sorted({r["channel"] for r in rows}):
        print("%-26s hit %2d  mid %2d  flop %2d" % (ch, c[(ch, "hit")], c[(ch, "mid")], c[(ch, "flop")]))
    print("wrote", os.path.relpath(path, ROOT), len(rows), "rows")


if __name__ == "__main__":
    main()
