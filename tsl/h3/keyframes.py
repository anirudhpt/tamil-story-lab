#!/usr/bin/env python3
"""Photoreal keyframes for an H3 reel, the Deepam way (animation-pipeline reel-deepam/keyframes.py):
one reference portrait per character/prop, then one still per render, made as an image edit of
those references so faces stay the same. The keyframes later become the start (and end) guides of H3 clips.

  python -m tsl.h3.keyframes config/h3/flood_p1.json [ids ...] [--provider gemini|openai] [--model M]
        [--quality medium] [--refs-only] [--force] [--out out/h3/flood_p1/keys]

Keys: Gemini from GEMINI_API_KEY or ~/.gemini/api_key; OpenAI from OPENAI_API_KEY. Never put keys in the repo.
Output: <out>/ref_<name>.png and <out>/<shot id>.png at 864x1536 (9:16)."""
import argparse, base64, concurrent.futures as cf, io, json, os, re, sys, time
from pathlib import Path

import requests
from PIL import Image

NO_TEXT = (' A real photograph, not an illustration: natural lens rendering, true-to-life colour, real skin texture, '
           'no painted look, no text, no letters, no watermark, no border. Vertical 9:16 frame.')
LOOKS = {
    'photoreal': None,   # cfg['style'] + NO_TEXT
    'painted': ('Painted look: a rich hand-painted digital oil painting like a cinematic Indian storybook illustration, visible soft brush '
                'strokes, glowing warm lamp light against deep blue night, painterly rain, expressive but realistic proportions and faces, '
                'Chennai suburb in the December 2015 monsoon flood at night. No text, no letters, no watermark, no border. Vertical 9:16 frame.'),
    'chalk': ('Chalk-art look: drawn entirely in coloured chalk and pastel on a black chalkboard, visible chalk strokes and dusty smudges, '
              'bold white highlights, limited palette of white, sky blue, ochre yellow and brick red on black, simple expressive faces, '
              'rain as quick white chalk streaks, Chennai monsoon flood at night. No written words, no letters, no watermark, no border. '
              'Vertical 9:16 frame.'),
}
LOOK = None

USE_REF = ('Keep the art style of the reference pictures. The reference pictures show the people and things in this story. Everyone who appears must be the SAME person as in '
           'their reference: the same face, age, hair, skin tone and clothes. {legend} Create this new scene: ')


def gemini_key():
    k = os.environ.get('GEMINI_API_KEY')
    p = Path.home() / '.gemini' / 'api_key'
    return k or (p.read_text().strip() if p.exists() else None)


def pick_gemini_model(key):
    r = requests.get('https://generativelanguage.googleapis.com/v1beta/models?pageSize=200', headers={'x-goog-api-key': key}, timeout=60)
    r.raise_for_status()
    names = [m['name'].split('/')[-1] for m in r.json().get('models', [])
             if 'generateContent' in m.get('supportedGenerationMethods', []) and 'image' in m['name']]
    for want in ('flash-image', 'image'):
        hits = sorted(n for n in names if want in n and 'preview' not in n) or sorted(n for n in names if want in n)
        if hits: return hits[-1]
    sys.exit(f'no Gemini image model found in {names}')


def to_916(data):
    img = Image.open(io.BytesIO(data)).convert('RGB')
    w, h = img.size
    if w / h > 9 / 16: cw = round(h * 9 / 16); img = img.crop(((w - cw) // 2, 0, (w - cw) // 2 + cw, h))
    else: ch = round(w * 16 / 9); img = img.crop((0, (h - ch) // 2, w, (h - ch) // 2 + ch))
    return img.resize((864, 1536), Image.LANCZOS)


def small_ref(p):
    """Refs go up as 576x1024 JPEGs: 2 MB PNG uploads kept getting dropped mid-upload."""
    buf = io.BytesIO(); Image.open(p).convert('RGB').resize((576, 1024), Image.LANCZOS).save(buf, 'JPEG', quality=90)
    return buf.getvalue()


def gen_gemini(prompt, refs, key, model):
    parts = [{'text': prompt}]
    for p in refs:
        parts.append({'inline_data': {'mime_type': 'image/jpeg', 'data': base64.b64encode(small_ref(p)).decode()}})
    body = {'contents': [{'parts': parts}],
            'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '9:16'}}}
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    for attempt in range(4):
        r = requests.post(url, headers={'x-goog-api-key': key}, json=body, timeout=600)
        if r.status_code in (429, 500, 503): time.sleep(15 * (attempt + 1)); continue
        break
    if r.status_code != 200: raise RuntimeError(f'{r.status_code} {r.text[:300]}')
    for c in r.json().get('candidates', []):
        for part in c.get('content', {}).get('parts', []):
            d = part.get('inlineData') or part.get('inline_data')
            if d: return base64.b64decode(d['data'])
    raise RuntimeError(f'no image in reply: {r.text[:300]}')


def gen_openai(prompt, refs, quality, model):
    key = {'Authorization': f'Bearer {os.environ["OPENAI_API_KEY"]}'}
    if refs:
        files = [('image[]', (Path(p).stem + '.jpg', small_ref(p), 'image/jpeg')) for p in refs]
        r = requests.post('https://api.openai.com/v1/images/edits', timeout=600, headers=key, files=files,
                          data={'model': model, 'prompt': prompt, 'size': '1024x1536', 'quality': quality})
    else:
        r = requests.post('https://api.openai.com/v1/images/generations', timeout=600, headers=key,
                          json={'model': model, 'prompt': prompt, 'size': '1024x1536', 'quality': quality})
    if r.status_code != 200: raise RuntimeError(f'{r.status_code} {r.text[:300]}')
    return base64.b64decode(r.json()['data'][0]['b64_json'])


def shot_prompt(shot, cfg, refnames):
    """Replace {name} tags with 'the boy (reference picture 2)' and add camera + look."""
    def sub(m):
        n = m.group(1)
        if n not in refnames: return ''
        return f"(reference picture {refnames.index(n) + 1})"
    body = re.sub(r' ?\{(\w+)\}', lambda m: (' ' + sub(m)) if sub(m) else '', shot['prompt'])
    legend = ' '.join(f"Reference picture {i + 1} is the {cfg['refs'][n].get('role', n)}." for i, n in enumerate(refnames))
    lead = USE_REF.format(legend=legend) if refnames else ''
    tail = LOOKS[LOOK] if LOOK and LOOKS.get(LOOK) else cfg['style'] + NO_TEXT
    return f"{lead}{shot.get('camera', '')}. {body} {tail}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('config'); ap.add_argument('ids', nargs='*')
    ap.add_argument('--provider', default='gemini', choices=['gemini', 'openai'])
    ap.add_argument('--model'); ap.add_argument('--quality', default='medium')
    ap.add_argument('--out'); ap.add_argument('--refs-only', action='store_true'); ap.add_argument('--force', action='store_true')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--look', default='photoreal', choices=list(LOOKS))
    a = ap.parse_args()
    global LOOK; LOOK = a.look
    cfg = json.loads(Path(a.config).read_text(encoding='utf-8'))
    out = Path(a.out or f'out/h3/{Path(a.config).stem}/keys'); out.mkdir(parents=True, exist_ok=True)

    if a.provider == 'gemini':
        key = gemini_key() or sys.exit('no Gemini key (GEMINI_API_KEY or ~/.gemini/api_key)')
        model = a.model or pick_gemini_model(key)
        gen = lambda p, refs: gen_gemini(p, refs, key, model)
    else:
        model = a.model or 'gpt-image-2.6-sunburst'
        gen = lambda p, refs: gen_openai(p, refs, a.quality, model)
    print('provider', a.provider, 'model', model, flush=True)

    def make(path, prompt, refs):
        if path.exists() and not a.force: return f'skip {path.name}'
        to_916(gen(prompt, refs)).save(path)
        (path.with_suffix('.txt')).write_text(prompt, encoding='utf-8')
        return f'ok {path.name}'

    # 1. one reference portrait per character / prop (generated, not edited)
    reftail = NO_TEXT if a.look == 'photoreal' else ' ' + LOOKS[a.look]
    jobs = [(out / f'ref_{n}.png', r['prompt'].replace('sharp face detail', 'clear face detail') + reftail, []) for n, r in cfg['refs'].items()
            if not a.ids or f'ref_{n}' in a.ids]
    run(jobs, make, a.workers)
    if a.refs_only: return

    # 2. one keyframe per unique render, edited from its references
    seen, jobs = set(), []
    for s in cfg['shots']:
        if s['id'] in seen or (a.ids and s['id'] not in a.ids): continue
        seen.add(s['id'])
        names = [n for n in s.get('refs', []) if (out / f'ref_{n}.png').exists()]
        jobs.append((out / f"{s['id']}.png", shot_prompt(s, cfg, names), [out / f'ref_{n}.png' for n in names]))
    run(jobs, make, a.workers)


def run(jobs, make, workers):
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(make, *j): j[0].name for j in jobs}
        for f in cf.as_completed(futs):
            try: print(f.result(), flush=True)
            except Exception as e: print('FAILED', futs[f], e, flush=True)


if __name__ == '__main__':
    main()
