"""Tag video titles by topic (keyword rules, Tamil + English) and compare channel-normalised outlier scores.
Run: python -m tsl.topics"""
import csv,re,collections,statistics as st,sys
import os
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/'
rows=[r for r in csv.DictReader(open(R+'data/processed/videos.csv',encoding='utf-8')) if r['outlier']]
T={
 'live_news':r'hemalatha|missing|காணாம|ஹேமா|ஹேமலதா|செஞ்சி சிறுமி|சிறுமி|\d+-?வது நாள்|breaking|update|அப்டேட்|இன்று|today|latest news|செய்தி',
 'horror':r'பேய்|ஆவி|அமானுஷ|திகில்|ghost|horror|haunted|zombie|ஜாம்பி|சூனிய|மாந்திரீ|black magic|காட்டேரி|demon|devil|பிசாசு',
 'crime':r'கொலை|crime|murder|வழக்கு|case|கடத்த|kidnap|serial killer|கொள்ளை|robbery|heist|போலீஸ்|police|cbi|சிபிசிஐடி',
 'family':r'மருமக|மாமியார்|மனைவி|கணவ|husband|wife|daughter|அம்மா|அப்பா|மகன்|மகள்|family|குடும்ப|தங்கை|அண்ணன்|sister|brother|mother|father',
 'romance':r'காதல்|love|romantic|romance|lover|❤️|crush|கல்யாண|marriage|wedding',
 'kids_moral':r'moral|நீதி|kids|குழந்தைகள் கதை|cartoon|fairy',
 'mystery_facts':r'மர்ம|mystery|ரகசிய|secret|புதிர்|உலகின்|world.?s|உண்மை|facts|அதிசய|வரலாற்|history|ancient|பண்டைய',
 'disaster':r'disaster|விபத்து|accident|flood|வெள்ள|பூகம்ப|earthquake|tsunami|survival|தப்பி|plane crash|crash|titanic',
 'scifi':r'alien|ஏலியன்|robot|ரோபோ|time travel|டைம் டிராவல்|space|விண்வெளி|future|எதிர்கால|ai\b|superhero|சூப்பர் ஹீரோ',
 'money':r'கோடி|பணக்கார|rich|millionaire|billion|புதையல்|treasure|gold|தங்க|ஏழை|poor|lottery',
 'revenge_twist':r'பழிவாங்|revenge|twist|ட்விஸ்ட்|betray|துரோக|ஏமாற்|cheat',
 'animal':r'நாய்|dog|பாம்பு|snake|சிங்க|lion|யானை|elephant|animal|விலங்கு|குருவி|காகம்|bird|பறவை|shark|crocodile|முதலை',
}
for r in rows:
    t=r['title'].lower()
    r['tags']=[k for k,p in T.items() if re.search(p,t,re.I)]
    if 'live_news' in r['tags']: r['tags']=['live_news']  # news titles say 'twist', 'update' etc.
    r['o']=float(r['outlier'])
def stats(rs):
    if not rs: return None
    return st.median(r['o'] for r in rs), sum(r['label']=='hit' for r in rs)/len(rs), sum(r['label']=='flop' for r in rs)/len(rs)
print('untagged',sum(not r['tags'] for r in rows),'of',len(rows))
out=[]
for k in T:
    for fmt in ['all','long','short']:
        rs=[r for r in rows if fmt=='all' or r['format']==fmt]
        a=[r for r in rs if k in r['tags']]; b=[r for r in rs if k not in r['tags']]
        if len(a)<20: continue
        # within-channel: channels with >=3 tagged and >=3 untagged
        wins=tot=0;lifts=[]
        for ch in set(r['channel'] for r in a):
            ca=[r['o'] for r in a if r['channel']==ch]; cb=[r['o'] for r in b if r['channel']==ch]
            if len(ca)>=3 and len(cb)>=3:
                tot+=1; l=st.median(ca)/st.median(cb); lifts.append(l); wins+=l>1
        sa,sb=stats(a),stats(b)
        out.append((k,fmt,len(a),len(set(r['channel'] for r in a)),sa[0],sb[0],sa[1],sb[1],sa[2],sb[2],wins,tot,st.median(lifts) if lifts else None))
print('tag fmt n chans | med tagged vs rest | hit% | flop% | channels better/tested | median within-channel lift')
for o in out:
    print(f"{o[0]:14}{o[1]:6}{o[2]:5}{o[3]:4} | {o[4]:.2f} vs {o[5]:.2f} | {o[6]:.0%} vs {o[7]:.0%} | {o[8]:.0%} vs {o[9]:.0%} | {o[10]}/{o[11]} | {o[12] and round(o[12],2)}")
