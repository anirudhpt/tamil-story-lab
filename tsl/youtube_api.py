"""Collect a channel's uploads (long-form AND Shorts) with exact stats from the YouTube Data API v3.

Quota: playlistItems.list and videos.list cost 1 unit per call (50 videos each), so
100 videos from 40 channels is about 200 units of the free 10,000/day.

Usage:
    python -m tsl.youtube_api --max 100            # every creator in config/creators.yaml
    python -m tsl.youtube_api --handle madangowri  # one channel
Writes data/raw/youtube_api/<date>_<handle>.json (list of normalized video rows).
"""
import argparse
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request

from . import config
from .keys import youtube_key

API = "https://www.googleapis.com/youtube/v3/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get(endpoint, **params):
    params["key"] = youtube_key()
    url = API + endpoint + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def channel_info(handle=None, channel_id=None):
    q = {"part": "snippet,statistics,contentDetails"}
    if channel_id:
        q["id"] = channel_id
    else:
        q["forHandle"] = "@" + handle.lstrip("@")
    items = _get("channels", **q).get("items", [])
    if not items:
        raise ValueError("channel not found: %s" % (handle or channel_id))
    return items[0]


def iso_duration_seconds(s):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def uploads(channel, max_videos=100):
    pl = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while len(ids) < max_videos:
        q = {"part": "contentDetails", "playlistId": pl, "maxResults": 50}
        if token:
            q["pageToken"] = token
        page = _get("playlistItems", **q)
        ids += [i["contentDetails"]["videoId"] for i in page.get("items", [])]
        token = page.get("nextPageToken")
        if not token:
            break
    ids = ids[:max_videos]
    rows = []
    for i in range(0, len(ids), 50):
        page = _get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for v in page.get("items", []):
            sn, st = v["snippet"], v.get("statistics", {})
            secs = iso_duration_seconds(v["contentDetails"].get("duration"))
            rows.append({
                "id": v["id"],
                "title": sn["title"],
                "desc": (sn.get("description") or "")[:300],
                "ch": sn["channelTitle"],
                "chid": sn["channelId"],
                "h": channel.get("snippet", {}).get("customUrl", "").lstrip("@"),
                "v": int(st["viewCount"]) if "viewCount" in st else None,
                "l": int(st["likeCount"]) if "likeCount" in st else None,
                "c": int(st["commentCount"]) if "commentCount" in st else None,
                "s": secs,
                "d": sn["publishedAt"],
                "live": sn.get("liveBroadcastContent") != "none" or "liveStreamingDetails" in v,
                "lang": sn.get("defaultAudioLanguage"),
                "source": "youtube_api",
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--handle")
    ap.add_argument("--max", type=int, default=100)
    a = ap.parse_args()
    creators = [{"handle": a.handle}] if a.handle else config.creators()
    out_dir = os.path.join(ROOT, "data/raw/youtube_api")
    os.makedirs(out_dir, exist_ok=True)
    today = dt.date.today().isoformat()
    for c in creators:
        if c.get("platform", "youtube") != "youtube" or c.get("status") == "inactive":
            continue
        ch = channel_info(c.get("handle"), c.get("channel_id"))
        rows = uploads(ch, a.max)
        path = os.path.join(out_dir, "%s_%s.json" % (today, c.get("handle") or ch["id"]))
        json.dump(rows, open(path, "w"), ensure_ascii=False, indent=0)
        print("%-28s %4d videos -> %s" % (c.get("handle"), len(rows), os.path.relpath(path, ROOT)))


if __name__ == "__main__":
    main()
