"""Reassembly passes 1 and 2 (run these BEFORE reasm_strict.py). Same idea as reasm_strict: assume the file is
contiguous, find the first cluster where the decoded image goes wrong, try every entropy-looking cluster on the
card as the continuation, splice the best. Differences:
  PASS=1 (default): pixel-edge continuity only. Splice if best < 0.7 x natural and < max(2.5 x baseline, 6).
          On the first job this alone fully rebuilt 26 of 36 photos.
  PASS=2: edge + TW x thumbnail cost (TW=0.3), more sensitive seam detection (2.2 x baseline),
          splice if best < 0.8 x natural. Rebuilt 4 more of the ones pass 1 got wrong.
No taken-list, no override, no "data missing" stop: it always splices the best candidate, so partial results
can contain wrong clusters - only COMPLETE + thumbcheck-clean outputs count.

Usage: PASS=1 NP=5 python3 -I reasm_basic.py OUTDIR carved*.JPG    (outputs: OUTDIR/<name> + <name>.json)"""
import sys, os, json, numpy as np, multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, jdec as jl, thumbsetup
PASS=int(os.environ.get('PASS','1'))
TW=float(os.environ.get('TW','0.3')) if PASS==2 else 0.0
DET=2.5 if PASS==1 else 2.2
S=config.scan()
CL=S['CL']; kind=S['kind']; data_off=S['data_off']; MAXC=S['maxc']
IMG=config.IMG
RAM=np.array(np.memmap(IMG,dtype=np.uint8,mode='r',offset=data_off,shape=(MAXC*CL,)))
def clus(n): return RAM[(n-2)*CL:(n-1)*CL].tobytes()
CANDS=np.nonzero((kind[:MAXC]==3)|(kind[:MAXC]==4))[0].astype(np.int32)
def score(tail,startbit,pred,m0,refE,cands,nfollow,maxmcu):
    t=np.frombuffer(tail,dtype=np.uint8); pr=np.array(pred,dtype=np.int32); rE=np.ascontiguousarray(refE,dtype=np.float32)
    cc=np.ascontiguousarray(cands-2,dtype=np.int32); n=len(cc)
    sc=np.zeros(n); ts=np.zeros(n); nn=np.zeros(n,dtype=np.int32); st=np.zeros(n,dtype=np.int32)
    jl.L.score_cands(jl.ptr(t),len(t),startbit,jl.ptr(pr),m0,jl.MPR,jl.NMCU,jl.ptr(rE),jl.ptr(RAM),CL,MAXC-2,n,jl.ptr(cc),nfollow,maxmcu,jl.ptr(sc),jl.ptr(ts),jl.ptr(nn),jl.ptr(st))
    return sc+TW*ts,nn,st
def assemble(chain,size): return b''.join(clus(c) for c in chain)[:size]
def endok(m0,n,st): return st==2 and m0+n==jl.NMCU
def search(buf,s,pos,E,k,used,natural):
    bb=(k*CL-s)*8
    m0=int(np.searchsorted(pos,bb,side='right')-1)
    if m0<jl.MPR+1: return None
    tail=buf[s+pos[m0]//8:k*CL]; startbit=int(pos[m0]%8)
    # DC predictors at start of m0: need raw quantized DC; recover by decoding prefix state
    n,st,p2,E2,pred=jl.decode(buf[s:],maxmcu=m0)
    refE=E[m0-jl.MPR:m0]
    c=CANDS[~np.isin(CANDS,np.array(sorted(used),dtype=np.int32))]
    if natural is not None: c=np.concatenate([[natural],c[c!=natural]]).astype(np.int32)
    sc,nn,st=score(tail,startbit,pred,m0,refE,c,1,200)
    ok=(nn>=80)|np.array([endok(m0,a,b) for a,b in zip(nn,st)])
    sc=np.where(ok,sc,1e9); top=np.argsort(sc)[:400]; c2=c[top]
    sc2,nn2,st2=score(tail,startbit,pred,m0,refE,c2,2,800)
    good=(nn2>=700)|np.array([endok(m0,a,b) for a,b in zip(nn2,st2)])
    sc2=np.where(good,sc2,1e9); o=np.argsort(sc2)
    res=[(int(c2[i]),round(float(sc2[i]),2),int(nn2[i]),int(st2[i])) for i in o[:4]]
    nat=None
    if natural is not None:
        j=np.nonzero(c2==natural)[0]
        nat=(round(float(sc2[j[0]]),2),int(nn2[j[0]]),int(st2[j[0]])) if len(j) else (1e9,int(nn[0]),int(st[0]))
    return m0,res,nat
def run(fname):
    lines=[]; b=os.path.basename(fname)
    def log(x): lines.append(x)
    d=open(fname,'rb').read(); size=len(d); N=-(-size//CL)
    start=S['starts'].get(fname) or S['starts'].get(os.path.abspath(fname))
    if start is None: start=next(v for k,v in S['starts'].items() if os.path.basename(k)==b)
    chain=list(range(start,start+N)); info=jl.parse(d)
    if TW: jl.set_thumb(thumbsetup.thumb_ycc(d[:CL*2]),TW)
    else: jl.set_thumb(None,0)
    k=1; base=None; it=0
    while it<30:
        buf=assemble(chain,N*CL); s=info['sos']; n,st,pos,E,_=jl.decode(buf[s:])
        if n==jl.NMCU and st==2: log('  complete: all MCUs decoded and EOI in place'); break
        c=jl.costs(E)+(TW*jl.tcosts(E) if TW else 0); byte=pos[:n]//8+s; cl=byte//CL
        if base is None:
            fr=[c[(cl==q)&(np.arange(n)>=jl.MPR)].mean() for q in range(1,cl[-1]+1) if ((cl==q)&(np.arange(n)>=jl.MPR)).any()][:10]
            base=float(np.median(fr)) if fr else 4.0
        stopc=int(pos[n]//8+s)//CL
        sus=None
        for q in range(k,stopc+1):
            m=c[(cl==q)&(np.arange(n)>=jl.MPR)]
            if q==stopc or (len(m)>20 and m.mean()>max(DET*base,6.0)): sus=q;break
        if sus is None: log('  nothing suspicious'); break
        if sus>=N: log(f'  ran past file size at cluster {sus}'); break
        it+=1
        r=search(buf,s,pos,E,sus,set(chain[:sus]),chain[sus])
        if r is None: log(f'  cluster {sus}: seam before 2nd MCU row, cannot search'); break
        m0,res,nat=r; best=res[0]
        log(f'  seam? file-cluster {sus} (disk {chain[sus]}) row {m0//jl.MPR}; natural={nat}; best={res[:3]}; base={base:.2f}')
        if best[0]!=chain[sus] and ((PASS==1 and best[1]<0.7*nat[0] and best[1]<max(2.5*base,6.0)) or (PASS==2 and best[1]<0.8*nat[0])):
            chain=chain[:sus]+list(range(best[0],best[0]+N-sus)); log(f'    -> splice to disk cluster {best[0]}')
        else: log('    -> keep natural')
        k=sus+1
    buf=assemble(chain,size); s=info['sos']; n,st,pos,E,_=jl.decode(buf[s:])
    runs=[];a=chain[0];p=a
    for q in chain[1:]:
        if q!=p+1: runs.append((a,p-a+1)); a=q
        p=q
    runs.append((a,p-a+1))
    ok= n==jl.NMCU and st==2
    log(f'  FINAL mcus {n}/{jl.NMCU} ({100*n/jl.NMCU:.1f}%) status {st} {"COMPLETE" if ok else ""} runs {runs}')
    return b,buf,n,st,runs,lines
if __name__=='__main__':
    out=sys.argv[1]; files=sys.argv[2:]
    with mp.get_context('fork').Pool(int(os.environ.get('NP','5'))) as pool:
        for b,buf,n,st,runs,lines in pool.imap_unordered(run,files):
            open(os.path.join(out,b),'wb').write(buf)
            json.dump(dict(file=b,mcus=int(n),status=int(st),runs=runs,log=lines),open(os.path.join(out,b+'.json'),'w'))
            print(b,'\n'+'\n'.join(lines),flush=True)
