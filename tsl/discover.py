"""Verify the picked creators and find Tamil story channels the list missed (YouTube Data API).

    python -m tsl.discover --verify      # check each config creator exists and is active
    python -m tsl.discover --search      # keyword search for more channels (100 quota units per query)

A channel qualifies when it has >= MIN_SUBS subscribers and uploaded within the last ACTIVE_DAYS.
Search results are written to data/raw/discover/<date>.csv for a human (or Claude) to accept into
config/creators.yaml; nothing is added automatically, because search also returns kids songs,
TV-channel clips and lyric videos that are not story content.
"""
import argparse
import csv
import datetime as dt
import os

from . import config
from .youtube_api import _get, channel_info

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIN_SUBS = 50_000
ACTIVE_DAYS = 60
QUERIES = [
    "தமிழ் கதை", "tamil story", "tamil true story", "உண்மை சம்பவம்", "tamil crime story",
    "tamil horror story", "பேய் கதை", "movie explained in tamil", "tamil voice over",
    "tamil emotional story", "tamil mystery explained", "tamil love story series",
]
SKIP_WORDS = ("rhymes", "kids song", "lyric", "songs", "tv", "news", "music")


def last_upload(ch):
    pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    try:
        items = _get("playlistItems", part="contentDetails", playlistId=pl, maxResults=1).get("items", [])
    except Exception:  # channels with no public uploads return 404
        return None
    return items[0]["contentDetails"].get("videoPublishedAt") if items else None


def describe(ch):
    st = ch.get("statistics", {})
    last = last_upload(ch)
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last.replace("Z", "+00:00"))).days if last else None
    return {
        "channel_id": ch["id"], "title": ch["snippet"]["title"],
        "handle": ch["snippet"].get("customUrl", "").lstrip("@"),
        "subs": int(st.get("subscriberCount", 0)), "videos": int(st.get("videoCount", 0)),
        "days_since_upload": age,
        "qualifies": int(st.get("subscriberCount", 0)) >= MIN_SUBS and age is not None and age <= ACTIVE_DAYS,
    }


def verify():
    for c in config.creators():
        if c.get("platform") != "youtube":
            continue
        try:
            d = describe(channel_info(c.get("handle"), c.get("channel_id")))
            print("%-28s %9d subs  last upload %4s d ago  %s" % (
                c["name"], d["subs"], d["days_since_upload"], "OK" if d["qualifies"] else "CHECK"))
        except Exception as e:
            print("%-28s NOT FOUND (%s)" % (c["name"], e))


def search():
    known = {c.get("channel_id") for c in config.creators()} | {c.get("handle", "").lower() for c in config.creators()}
    found = {}
    for q in QUERIES:
        res = _get("search", part="snippet", q=q, type="channel", relevanceLanguage="ta",
                   regionCode="IN", maxResults=25)
        for it in res.get("items", []):
            cid = it["snippet"]["channelId"]
            if cid in known or cid in found:
                continue
            title = it["snippet"]["title"].lower()
            if any(w in title for w in SKIP_WORDS):
                continue
            found[cid] = q
    rows = []
    ids = list(found)
    for i in range(0, len(ids), 50):
        for ch in _get("channels", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).get("items", []):
            d = describe(ch)
            if d["handle"].lower() in known:
                continue
            d["query"] = found[ch["id"]]
            rows.append(d)
    rows.sort(key=lambda r: -r["subs"])
    out = os.path.join(ROOT, "data/raw/discover")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, dt.date.today().isoformat() + ".csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["channel_id"])
        w.writeheader()
        w.writerows(rows)
    print("%d new channels, %d qualify -> %s" % (len(rows), sum(r["qualifies"] for r in rows), os.path.relpath(path, ROOT)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--search", action="store_true")
    a = ap.parse_args()
    if a.verify:
        verify()
    if a.search:
        search()
