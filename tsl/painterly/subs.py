#!/usr/bin/env python3
"""Burnt-in Tamil subtitles + title cards for a Reel, as an ASS file (render with ffmpeg ass=..:fontsdir=assets/fonts, libass shaping).
  python -m tsl.painterly.subs <scribe.json> <reel config.json> <out.ass>
Subtitles: Scribe word timings grouped into short phrases (break at punctuation, >1.8 s or >24 letters), shown in a dark box at
about 2/3 height (as on the Onion Woman reel, above the platform's bottom UI). English loan words are written in Tamil script.
Cards: shot entries with a "card" field are shown big and centred for that shot."""
import json, sys

FIX = {'December': 'டிசம்பர்', '1st': 'ஒண்ணாம்', 'Current': 'கரண்ட்', 'Phone': 'போன்', 'Signal': 'சிக்னல்', 'motor': 'மோட்டார்',
       'torch': 'டார்ச்', 'trip': 'ட்ரிப்', 'செல்வ': 'செல்வம்', 'Mannu.': 'அண்ணன்.', '2015.': 'ரெண்டாயிரத்து பதினஞ்சு.', '10': 'பத்து', '2': 'ரெண்டு', 'முழிச்சூர்ல': 'முடிச்சூர்ல', 'கவிந்துரும்.': 'கவுந்துடும்.', 'Torch': 'டார்ச்', 'Motor': 'மோட்டார்', 'Trip': 'ட்ரிப்', 'ல': ''}

def ts(t):
    h, r = divmod(max(t, 0), 3600); m, s = divmod(r, 60)
    return f'{int(h)}:{int(m):02d}:{s:05.2f}'

def main(scribe, cfg, out, cards_only=False):
    words = [w for w in json.load(open(scribe, encoding='utf-8'))['words'] if w.get('type', 'word') == 'word']
    c = json.load(open(cfg, encoding='utf-8'))
    lines, cur = [], []
    for w in words:
        cur.append(w)
        txt = ' '.join(t for t in (FIX.get(x['text'], x['text']) for x in cur) if t)
        if w['text'][-1] in '.,?!…' or cur[-1]['end'] - cur[0]['start'] > 1.8 or len(txt) > 24:
            lines.append((cur[0]['start'], cur[-1]['end'], txt)); cur = []
    if cur: lines.append((cur[0]['start'], cur[-1]['end'], ' '.join(t for t in (FIX.get(x['text'], x['text']) for x in cur) if t)))
    ev = []
    for i, (a, b, t) in enumerate([] if cards_only else lines):
        nxt = lines[i + 1][0] if i + 1 < len(lines) else b + 0.6
        ev.append(f'Dialogue: 0,{ts(a)},{ts(min(b + 0.35, nxt))},Sub,,0,0,0,,{t.strip(".,")}')
    for s in c['shots']:
        if s.get('card'):
            ev.append(f"Dialogue: 1,{ts(s['t'])},{ts(s['t'] + s['dur'])},Card,,0,0,0,,{{\\fad(150,150)}}{s['card']}")
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Noto Sans Tamil,58,&H00FFFFFF,&H00FFFFFF,&H64000000,&H8C000000,1,0,0,0,100,100,0,0,3,14,0,2,90,90,620,1
Style: Card,Noto Sans Tamil,96,&H0060D8F5,&H00FFFFFF,&H00101820,&H96000000,1,0,0,0,100,100,0,0,1,5,4,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    open(out, 'w', encoding='utf-8').write(head + '\n'.join(ev) + '\n')
    print(out, len(lines), 'subtitle lines')

if __name__ == '__main__':
    main(*sys.argv[1:4], cards_only='--cards-only' in sys.argv)
