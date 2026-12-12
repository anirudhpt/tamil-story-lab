#!/usr/bin/env python3
"""Cut the H3 clips to the voice timeline (config/h3/<reel>.json cut list, repeats allowed: a repeated id continues its clip).
  python -m tsl.painterly.assemble_reel config/h3/flood_p1.json --clips <h3-out> --frames <keyframes> --audio <mix.mp3> --out <reel.mp4> [--prefer b]
A cut with no clip falls back to its keyframe with a slow push. Output 1080x1920, 30 fps, H.264 + AAC."""
import argparse, json, subprocess, tempfile
from pathlib import Path

W, H, FPS = 1080, 1920, 30
ap = argparse.ArgumentParser()
ap.add_argument('cfg'); ap.add_argument('--clips', required=True); ap.add_argument('--frames', required=True)
ap.add_argument('--audio', required=True); ap.add_argument('--out', required=True); ap.add_argument('--prefer', default='')
a = ap.parse_args()
c = json.load(open(a.cfg, encoding='utf-8'))
work = Path(tempfile.mkdtemp()); used, parts, missing = {}, [], []
enc = ['-an', '-c:v', 'libx264', '-crf', '17', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-r', str(FPS)]
for k, s in enumerate(c['shots']):
    sid, dur = s['id'], s['dur']
    clip = next((Path(a.clips) / f'{sid}_{t}.mp4' for t in a.prefer.split(',') if t and (Path(a.clips) / f'{sid}_{t}.mp4').exists()), Path(a.clips) / f'{sid}.mp4')
    p = work / f'{k:03d}.mp4'; off = used.get(sid, 0.0); used[sid] = off + dur
    nf = round(dur * FPS)
    if clip.exists():
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{off:.3f}', '-i', str(clip), '-vf',
                        f'scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=2', '-frames:v', str(nf), *enc, str(p)], check=True)
    else:
        missing.append(sid)
        z = f"zoompan=z='1+0.08*on/{nf}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={nf}:s={W}x{H}:fps={FPS}"
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-i', str(Path(a.frames) / f'{sid}.png'), '-vf',
                        f'crop=ih*9/16:ih,scale={W*2}:-2,{z},setsar=1', '-frames:v', str(nf), *enc, str(p)], check=True)
    parts.append(p)
(work / 'list.txt').write_text(''.join(f"file '{p}'\n" for p in parts))
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(work / 'list.txt'), '-i', a.audio, '-map', '0:v', '-map', '1:a',
                '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', a.out], check=True)
print(a.out, 'stills for:', ','.join(missing) or 'none')
