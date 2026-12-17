"""Coefficient-level JPEG repair: keep real data bit-exact, realign floating fragments, fill gaps from the EXIF thumbnail.

repair(): anchor (the file's own leading good data) is decoded to coefficients; each floating fragment
(entropy data found elsewhere on the card, no header) is decoded at the best of 8 bit offsets, its first
`drop` MCUs discarded (they decode with the wrong DC predictor), placed at the MCU index where its DC means best
match the thumbnail, DC-offset corrected (absolute DC is unknown after a gap), then nudged by pixel-edge cost.
Everything still unfilled is the upscaled thumbnail, DCT-encoded with the file's own quant tables."""
import sys, io, os, subprocess, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, jcoef as jc
from PIL import Image
from scipy.fft import dctn, idctn
MPR=jc.MPR; ROWS=jc.ROWS; NMCU=jc.NMCU
_S=config.scan(); CL=_S['CL']; OFF=_S['data_off']
IMG=config.IMG
def rc(c,n=1):
    """read n clusters starting at cluster number c"""
    with open(IMG,'rb') as f: f.seek(OFF+(c-2)*CL); return f.read(CL*n)
def thumb_img(hdr):
    b=subprocess.run(['exiftool','-b','-ThumbnailImage','-'],input=hdr,capture_output=True).stdout
    return Image.open(io.BytesIO(b))
def unzig(q): o=np.zeros(64); o[jc.ZZ]=q; return o.reshape(8,8)
def blocks_from_plane(p):  # (H,W) -> (H/8,W/8,8,8)
    H,W=p.shape; return p.reshape(H//8,8,W//8,8).transpose(0,2,1,3)
def thumb_canvas(th,qt):
    """DCT-encode the upscaled thumbnail into an MCU coefficient array"""
    y,cb,cr=[np.asarray(c,dtype=np.float64) for c in th.convert('YCbCr').resize((MPR*16,ROWS*8),Image.BICUBIC).split()]
    cb=cb.reshape(ROWS*8,MPR*8,2).mean(2); cr=cr.reshape(ROWS*8,MPR*8,2).mean(2)
    out=np.zeros((NMCU,4,64),dtype=np.int16)
    for ci,(p,q) in enumerate([(y,qt[0]),(cb,qt[1]),(cr,qt[1])]):
        B=dctn(blocks_from_plane(p-128),axes=(2,3),norm='ortho')
        Q=np.rint(B/unzig(q)).reshape(B.shape[0],B.shape[1],64)[:,:,jc.ZZ]  # zigzag order
        if ci==0:
            Q=Q.reshape(ROWS,MPR,2,64); out[:,0]=Q[:,:,0].reshape(-1,64); out[:,1]=Q[:,:,1].reshape(-1,64)
        else: out[:,ci+1]=Q.reshape(-1,64)
    return out
def thumb_per_mcu(th):
    t=np.asarray(th.convert('YCbCr'),dtype=np.float64); h,w,_=t.shape
    m=np.arange(NMCU); r=m//MPR; c=m%MPR
    ty=np.minimum(((r*8+4)*h/(ROWS*8)).astype(int),h-1); tx=np.minimum(((c*16+8)*w/(MPR*16)).astype(int),w-1)
    return t[ty,tx]   # (NMCU,3)
def mcu_means(co,qt):
    y=(co[:,0,0]+co[:,1,0])/2*qt[0][0]/8+128; cb=co[:,2,0]*qt[1][0]/8+128; cr=co[:,3,0]*qt[1][0]/8+128
    return np.stack([y,cb,cr],1)
def place_float(co,T,qt,lo,hi,canvas_px=None):
    """find absolute MCU index a (lo<=a<=hi) and DC offsets for a floating fragment by thumbnail matching"""
    n=len(co); M=mcu_means(co,qt); sub=np.arange(0,n,max(1,n//4000))
    best=None
    for a in range(lo,min(hi,NMCU-n)+1):
        r=T[a+sub]-M[sub]; med=np.median(r,0); cost=np.abs(r-med).mean(0)@[1,.5,.5]
        if best is None or cost<best[0]: best=(cost,a,med)
    cost,a,med=best
    off=np.rint([med[0]/(qt[0][0]/8),med[1]/(qt[1][0]/8),med[2]/(qt[1][0]/8)]).astype(int)
    return a,off,cost
def edge_cost(canvas,qt,a,seg,offY):
    """pixel edge mismatch between first row of seg (placed at a) and the row above in canvas, Y only"""
    k=min(len(seg),MPR); idx=a+np.arange(k); above=idx-MPR; ok=above>=0
    def toppix(blocks,q,row):
        b=np.zeros((len(blocks),64)); b[:,jc.ZZ]=blocks*q; B=idctn(b.reshape(-1,8,8),axes=(1,2),norm='ortho'); return B[:,row,:]
    s=seg[:k].astype(np.float64).copy(); s[:,0:2,0]+=offY
    cur=np.concatenate([toppix(s[ok,0],qt[0],0),toppix(s[ok,1],qt[0],0)],1)
    ab=canvas[above[ok]].astype(np.float64)
    up=np.concatenate([toppix(ab[:,0],qt[0],7),toppix(ab[:,1],qt[0],7)],1)
    return np.abs(cur-up).mean()
def repair(name,hdr,anchor_bytes,floats,outpath,trust_end=None,drop=10):
    """hdr: file bytes containing header; anchor_bytes: stream bytes of the leading good part (starting at file offset 0);
       floats: list of bytes buffers for post-gap fragments (cluster-aligned data, no header)."""
    info=jc.parse(hdr); qt=info['qt']; s=info['sos']
    th=thumb_img(hdr[:65536]); T=thumb_per_mcu(th)
    canvas=thumb_canvas(th,qt); filled=np.zeros(NMCU,bool); rep=[]
    n,st,co,pos,_=jc.decode(anchor_bytes[s:])
    if trust_end is not None: n=min(n,trust_end)
    if st not in (0,2) and n<NMCU: n=max(0,n-2)   # last MCUs before a bad stop can be junk
    canvas[:n]=co[:n]; filled[:n]=True; rep.append(f'real data MCUs 0..{n} ({100*n/NMCU:.1f}%)')
    lo=n
    for fb in floats:
        bestf=None
        for sb in range(8):
            m,st2,c2,_,_=jc.decode(fb,startbit=sb)
            if bestf is None or m>bestf[0]: bestf=(m,st2,c2)
        m,st2,c2=bestf; c2=c2[drop:m-2]
        a,off,cost=place_float(c2,T,qt,lo,NMCU-len(c2))
        # refine with pixel edges
        cands=[]
        for da in range(-3,4):
            for dy in range(-4,5):
                aa=a+da
                if aa<lo or aa+len(c2)>NMCU: continue
                cands.append((edge_cost(canvas,qt,aa,c2,off[0]+dy),aa,dy))
        ec,aa,dy=min(cands); off=off.copy(); off[0]+=dy
        c2=c2.copy(); c2[:,0:2,0]+=off[0]; c2[:,2,0]+=off[1]; c2[:,3,0]+=off[2]
        canvas[aa:aa+len(c2)]=c2; filled[aa:aa+len(c2)]=True
        rep.append(f'floating fragment {len(c2)} MCUs placed at {aa} (row {aa//MPR}), DC offset {off.tolist()}, thumb fit {cost:.1f}, edge {ec:.1f}')
        lo=aa+len(c2)
    rep.append(f'thumbnail-filled MCUs: {int((~filled).sum())} ({100*(~filled).mean():.1f}%)')
    data=jc.encode(canvas)
    open(outpath,'wb').write(hdr[:s]+data+b'\xff\xd9')
    return rep,filled
