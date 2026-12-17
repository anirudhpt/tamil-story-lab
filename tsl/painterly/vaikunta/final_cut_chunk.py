import subprocess,re,sys,json
SRC=json.load(open('/home/user/tamil-story-lab/data/h3/vaikunta_final_still_sources.json'))
from PIL import Image
W,H,FPS=1280,720,24
ci,cn=int(sys.argv[1]),int(sys.argv[2])
A='/home/user/tamil-story-lab/data/h3/vaikunta_anim/'
TRIM={'B1-12':2.6,'B3-12':3.6,'B3-30':3.0,'B5-01':2.0,'B7-11':3.6,'B4-01':4.3}
IDS='B1-04 B1-10 B1-12 B2-02 B2-16 B2-21 B3-08 B3-12 B3-21 B3-30 B4-01 B4-19 B4-24 B5-01 B5-12 B5-13 B6-21 B6-25 B6-38 B7-11 B7-24 B8-05'.split()  # B5-15 failed review: stays a still
ANIM={i:TRIM.get(i,99) for i in IDS}
L=[];cur=None
for line in open('/tmp/av2/list2.txt'):
    m=re.match(r"file '(.*)'",line)
    if m: cur=m.group(1)
    m=re.match(r"duration ([\d.]+)",line)
    if m: L.append((cur,float(m.group(1))))
N=len(L); a=ci*N//cn; b=(ci+1)*N//cn
t=0.0;fr=0;plan=[]
for k,(p,d) in enumerate(L):
    n=round((t+d)*FPS)-fr; t+=d; fr+=n; plan.append(n)
ff=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-c:v','libx264','-crf','20','-preset','veryfast','-pix_fmt','yuv420p',f'/tmp/av2/fchunk{ci}.mp4'],stdin=subprocess.PIPE)
def still_frames(im,bw,bh,n,k,mode):
    for j in range(n):
        q=j/max(n-1,1); q=q*q*(3-2*q)
        if mode=='pre': z=1.08-0.08*q; dx=0
        else:
            z=1.0+0.08*q if k%2==0 else 1.08-0.08*q
            dx=(k%3-1)*0.025*bw*q
        cw,ch=bw/(1.12*z),bh/(1.12*z)
        x0=max(0,min(bw-cw,(bw-cw)/2+dx)); y0=(bh-ch)/2
        ff.stdin.write(im.crop((int(x0),int(y0),int(x0+cw),int(y0+ch))).resize((W,H),Image.BILINEAR).tobytes())
for k in range(a,b):
    p,d=L[k]; n=plan[k]; sid=p.split('/')[-1][:-4]
    im=Image.open(p).convert('RGB').resize((int(W*1.12),int(H*1.12)),Image.BILINEAR); bw,bh=im.size
    if sid in ANIM:
        m=min(n,round(ANIM[sid]*FPS))
        dec=subprocess.run(['ffmpeg','-v','error','-i',A+sid+'.mp4','-vf',f'scale={W}:-2,crop={W}:{H}','-r',str(FPS),'-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True).stdout
        fs=len(dec)//(W*H*3); m=min(m,fs)
        still_frames(im,bw,bh,n-m,k,'pre')
        ff.stdin.write(dec[:m*W*H*3])
        print(ci,k,sid,'anim',m,'of',n,flush=True)
    else:
        # full 3:2 still, 16:9 window anchored near the top so heads are never cut; gentle 5% move
        full=Image.open(f'/home/user/tamil-story-lab/data/h3/{SRC[sid]}/{sid}.jpg').convert('RGB')
        S=1408; full=full.resize((S,round(full.height*S/full.width)),Image.BILINEAR); fh=full.height
        for j in range(n):
            q=j/max(n-1,1); q=q*q*(3-2*q)
            z=1.0+0.05*q if k%2==0 else 1.05-0.05*q
            w=S/z; h=w*9/16
            if h>fh: h=fh; w=h*16/9
            dx=(k%3-1)*0.015*S*q
            x0=max(0,min(S-w,(S-w)/2+dx)); y0=0.15*(fh-h)
            ff.stdin.write(full.crop((int(x0),int(y0),int(x0+w),int(y0+h))).resize((W,H),Image.BILINEAR).tobytes())
ff.stdin.close(); ff.wait(); print('done',ci,flush=True)
