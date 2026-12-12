#!/usr/bin/env python3
"""Stills animatic: each keyframe held for its slot on the voice timeline with a slow push or drift (like reel-deepam/animatic.py).
  python -m tsl.painterly.stills_animatic config/h3/flood_p1.json data/h3/painterly_keys <audio.mp3> <out.mp4>"""
import json, subprocess, sys
from PIL import Image

cfg, keys, audio, out = sys.argv[1:5]
c = json.load(open(cfg, encoding='utf-8'))
import os
W, H, FPS = int(os.environ.get("AW", 720)), int(os.environ.get("AH", 1280)), 30
N = round(c['duration'] * FPS)
cache = {}
def img(i):
    if i not in cache: cache[i] = Image.open(f'{keys}/{i}.jpg').convert('RGB').resize((int(W * 1.15), int(H * 1.15)), Image.LANCZOS)
    return cache[i]
shots = c['shots']
ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                       '-i', audio, '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-crf', '22', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                       '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', out], stdin=subprocess.PIPE)
for f in range(N):
    t = f / FPS
    k = max(j for j, s in enumerate(shots) if s['t'] <= t + 1e-6)
    s = shots[k]; p = min(1, (t - s['t']) / max(s['dur'], 0.1))
    im = img(s['id']); bw, bh = im.size
    z = 1.0 + 0.10 * p if k % 2 == 0 else 1.10 - 0.10 * p          # alternate push in / pull out
    cw, ch = bw / (1.15 * z) * 1.0, bh / (1.15 * z)
    dx = (k % 3 - 1) * 0.03 * bw * p                                  # slight drift
    x0 = (bw - cw) / 2 + dx; y0 = (bh - ch) / 2
    fr = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((W, H), Image.BILINEAR)
    ff.stdin.write(fr.tobytes())
ff.stdin.close(); ff.wait()
print(out)
