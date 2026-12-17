"""Reassembly pass 3 (strict) - run after reasm_basic.py PASS=1 and PASS=2 + mark_taken.py.

For each carved file: start from its own start cluster and assume contiguity; decode; at the first cluster
whose MCUs look wrong (seam cost / thumbnail cost jump, or the decoder stops) try EVERY entropy-looking
cluster on the card (minus ones owned by finished files, taken.json) as the continuation, scoring pixel-edge
continuity with the MCU row above plus agreement with the file's own EXIF thumbnail. Splice the best, repeat.
Stops with missing_at=<file cluster> when nothing on the card plausibly continues the image.

Usage: NP=5 python3 -I reasm_strict.py OUTDIR carved1.JPG carved2.JPG ...
Writes OUTDIR/<name> (reassembled, same size as carved) and OUTDIR/<name>.json (mcus, status, runs, log).
COMPLETE = mcus == NMCU and status 2 (EOI exactly where expected). Then run thumbcheck.py on the output.
override.json in $JR_WORK forces a start chain: {"IMG_0033.JPG": {"pre": [11818], "next": 11899}}
(used when the head is right but the 2nd cluster is wrong and the seam is in the first MCU row, which this
search cannot score)."""
import sys, os, json, numpy as np, multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, jdec as jl, thumbsetup
S=config.scan()
CL=S['CL']; kind=S['kind']; data_off=S['data_off']; MAXC=S['maxc']
IMG=config.IMG
RAM=np.array(np.memmap(IMG,dtype=np.uint8,mode='r',offset=data_off,shape=(MAXC*CL,)))   # photo region in RAM (~2.2 GB on a 32 GB card)
def clus(n): return RAM[(n-2)*CL:(n-1)*CL].tobytes()
CANDS=np.nonzero((kind[:MAXC]==3)|(kind[:MAXC]==4))[0].astype(np.int32)
TAKEN=set(json.load(open(config.wpath('taken.json')))) if os.path.exists(config.wpath('taken.json')) else set()
def score(tail,startbit,pred,m0,refE,cands,nfollow,maxmcu):
    t=np.frombuffer(tail,dtype=np.uint8); pr=np.array(pred,dtype=np.int32); rE=np.ascontiguousarray(refE,dtype=np.float32)
    cc=np.ascontiguousarray(cands-2,dtype=np.int32); n=len(cc)
    sc=np.zeros(n); ts=np.zeros(n); nn=np.zeros(n,dtype=np.int32); st=np.zeros(n,dtype=np.int32)
    jl.L.score_cands(jl.ptr(t),len(t),startbit,jl.ptr(pr),m0,jl.MPR,jl.NMCU,jl.ptr(rE),jl.ptr(RAM),CL,MAXC-2,n,jl.ptr(cc),nfollow,maxmcu,jl.ptr(sc),jl.ptr(ts),jl.ptr(nn),jl.ptr(st))
    return sc,ts,nn,st
def assemble(chain,size): return b''.join(clus(c) for c in chain)[:size]
def search(buf,s,pos,E,k,exclude,natural,eb,tb):
    m0=int(np.searchsorted(pos,(k*CL-s)*8,side='right')-1)
    if m0<jl.MPR+1: return None
    tail=buf[s+pos[m0]//8:k*CL]; startbit=int(pos[m0]%8)
    _,_,_,_,pred=jl.decode(buf[s:],maxmcu=m0)
    refE=E[m0-jl.MPR:m0]
    c=CANDS[~np.isin(CANDS,np.array(sorted(exclude),dtype=np.int32))]
    c=np.concatenate([[natural],c[c!=natural]]).astype(np.int32)
    sc,ts,nn,st=score(tail,startbit,pred,m0,refE,c,1,200)
    end=(st==2)&(m0+nn==jl.NMCU)
    comb=np.where((nn>=80)|end, sc/eb+ts/tb, 1e9)
    c2=c[np.argsort(comb)[:400]]
    if natural not in c2: c2=np.concatenate([[natural],c2]).astype(np.int32)
    sc,ts,nn,st=score(tail,startbit,pred,m0,refE,c2,2,800)
    end=(st==2)&(m0+nn==jl.NMCU)
    comb=np.where((nn>=700)|end, sc/eb+ts/tb, 1e9)
    o=np.argsort(comb)
    res=[dict(c=int(c2[i]),comb=round(float(comb[i]),2),edge=round(float(sc[i]/eb),2),th=round(float(ts[i]/tb),2),n=int(nn[i]),st=int(st[i])) for i in o[:4]]
    j=int(np.nonzero(c2==natural)[0][0]); nat=dict(c=int(natural),comb=round(float(comb[j]),2),edge=round(float(sc[j]/eb),2),th=round(float(ts[j]/tb),2),n=int(nn[j]),st=int(st[j]))
    return m0,res,nat
def run(fname):
    lines=[]; b=os.path.basename(fname)
    def log(x): lines.append(x)
    d=open(fname,'rb').read(); size=len(d); N=-(-size//CL)
    start=S['starts'].get(fname) or S['starts'].get(os.path.abspath(fname))
    if start is None:
        start=next(v for k,v in S['starts'].items() if os.path.basename(k)==b); chain=list(range(start,start+N))
    OV=json.load(open(config.wpath('override.json'))) if os.path.exists(config.wpath('override.json')) else {}
    if b in OV:
        pre=OV[b]['pre']; nxt=OV[b]['next']; chain=pre+list(range(nxt,nxt+N-len(pre)))
        d=b''.join(clus(c) for c in chain[:3]); log(f'  override start chain {pre} then {nxt}')
    info=jl.parse(d)
    jl.set_thumb(thumbsetup.thumb_ycc(d[:CL*2]),1.0)
    own=set(chain); exclude_base=(TAKEN-own)
    k=1; eb=tb=None; it=0; missing_at=None
    while it<60:
        buf=assemble(chain,N*CL); s=info['sos']; n,st,pos,E,_=jl.decode(buf[s:])
        if n==jl.NMCU and st==2: log('  complete: all MCUs decoded and EOI in place'); break
        ec=jl.costs(E); tc=jl.tcosts(E); byte=pos[:n]//8+s; cl=byte//CL; idx=np.arange(n)
        if eb is None:
            fr=[(ec[(cl==q)&(idx>=jl.MPR)].mean(),tc[(cl==q)&(idx>=jl.MPR)].mean()) for q in range(1,cl[-1]+1) if ((cl==q)&(idx>=jl.MPR)).sum()>50][:10]
            eb=float(np.median([a for a,_ in fr])) if fr else 4.0; tb=float(np.median([b2 for _,b2 in fr])) if fr else 6.0
            eb=max(eb,2.0); tb=max(tb,3.0)
        comb=ec/eb+tc/tb
        stopc=int(pos[n]//8+s)//CL
        sus=None
        for q in range(k,stopc+2):
            m=comb[(cl==q)&(idx>=jl.MPR)]
            if q>=stopc or (len(m)>50 and m.mean()>4.0): sus=q;break
        if sus is None: log('  nothing suspicious'); break
        if sus>=N: log(f'  ran past file size at cluster {sus}'); break
        it+=1
        r=search(buf,s,pos,E,sus,exclude_base|set(chain[:sus]),chain[sus],eb,tb)
        if r is None: log(f'  cluster {sus}: seam before 2nd MCU row, cannot search'); missing_at=sus; break
        m0,res,nat=r; best=res[0]
        log(f'  seam? file-cluster {sus} (disk {chain[sus]}) row {m0//jl.MPR}; natural={nat}; best={res[:3]}')
        if best['c']==chain[sus] or nat['comb']<=best['comb']*1.15:
            log('    -> keep natural'); k=sus+1; continue
        if best['th']>3.0 or best['comb']>6.0:
            log('    -> no plausible continuation on the card: data missing from here'); missing_at=sus; break
        chain=chain[:sus]+list(range(best['c'],best['c']+N-sus)); log(f"    -> splice to disk cluster {best['c']}")
        k=sus+1
    buf=assemble(chain,size)
    if missing_at is not None: buf=buf[:missing_at*CL]
    s=info['sos']; n,st,pos,E,_=jl.decode(buf[s:])
    runs=[];a=chain[0];p=a
    for q in chain[1:(missing_at if missing_at else len(chain))]:
        if q!=p+1: runs.append((a,p-a+1)); a=q
        p=q
    runs.append((a,p-a+1))
    ok= n==jl.NMCU and st==2
    log(f'  FINAL mcus {n}/{jl.NMCU} ({100*n/jl.NMCU:.1f}%) status {st} {"COMPLETE" if ok else ""} runs {runs} missing_at={missing_at}')
    return b,buf,n,st,runs,lines,missing_at
if __name__=='__main__':
    out=sys.argv[1]; files=sys.argv[2:]
    with mp.get_context('fork').Pool(int(os.environ.get('NP','5'))) as pool:
        for b,buf,n,st,runs,lines,miss in pool.imap_unordered(run,files):
            open(os.path.join(out,b),'wb').write(buf)
            json.dump(dict(file=b,mcus=int(n),status=int(st),runs=runs,log=lines,missing_at=miss),open(os.path.join(out,b+'.json'),'w'))
            print(b,'\n'+'\n'.join(lines),flush=True)
