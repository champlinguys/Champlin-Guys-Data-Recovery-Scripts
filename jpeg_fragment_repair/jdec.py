"""ctypes wrapper for build/jdec.so: decode MCUs to edge/DC features, seam + thumbnail costs, candidate scoring."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import ctypes, struct, numpy as np
L=ctypes.CDLL(config.lib('jdec.so'))
P=ctypes.c_void_p
def ptr(a): return a.ctypes.data_as(P)
MPR=config.MPR; ROWS=config.ROWS; NMCU=config.NMCU; ES=68
L.set_rows(ROWS)
L.decode.argtypes=[P,ctypes.c_int,ctypes.c_int,P,ctypes.c_int,P,P,P]
L.cost_each.argtypes=[P,ctypes.c_int,ctypes.c_int,P]
L.score_cands.argtypes=[P,ctypes.c_int,ctypes.c_int,P,ctypes.c_int,ctypes.c_int,ctypes.c_int,P,P,ctypes.c_long,ctypes.c_int,ctypes.c_int,P,ctypes.c_int,ctypes.c_int,P,P,P,P]
def parse(d):
    i=2; info={}
    while True:
        m=d[i+1]; Ln=struct.unpack('>H',d[i+2:i+4])[0]; seg=d[i+4:i+2+Ln]
        if m==0xC4:
            j=0
            while j<len(seg):
                tc,th=seg[j]>>4,seg[j]&15; bits=seg[j+1:j+17]; n=sum(bits); vals=seg[j+17:j+17+n]
                L.set_table((0 if tc==0 else 2)+th,bytes(bits),bytes(vals).ljust(256,b'\0')); j+=17+n
        if m==0xDB:
            j=0
            while j<len(seg):
                assert seg[j]>>4==0; L.set_qt(seg[j]&15,bytes(seg[j+1:j+65])); j+=65
        if m==0xDA: info['sos']=i+2+Ln; info['hdr']=d[:i+2+Ln]; break
        i+=2+Ln
    return info
def decode(buf,startbit=0,pred=(0,0,0),maxmcu=NMCU+1):
    b=np.frombuffer(buf,dtype=np.uint8)
    pos=np.zeros(maxmcu+1,dtype=np.int32); E=np.zeros((maxmcu+1)*ES,dtype=np.float32)
    pr=np.array(pred,dtype=np.int32); st=ctypes.c_int(0)
    n=L.decode(ptr(b),len(b),startbit,ptr(pr),maxmcu,ptr(pos),ptr(E),ctypes.byref(st))
    return n,st.value,pos[:n+1],E[:n*ES].reshape(n,ES),tuple(int(x) for x in pr)
def costs(E):
    n=len(E); out=np.zeros(n); L.cost_each(ptr(np.ascontiguousarray(E)),n,MPR,ptr(out)); return out

L.set_thumb.argtypes=[P,ctypes.c_int,ctypes.c_int,ctypes.c_float]
L.thumb_each.argtypes=[P,ctypes.c_int,ctypes.c_int,P]
_TH=None
def set_thumb(ycc,wt):
    global _TH
    if ycc is None: L.set_thumb(None,160,120,ctypes.c_float(0)); _TH=None; return
    _TH=np.ascontiguousarray(ycc,dtype=np.float32); L.set_thumb(ptr(_TH),_TH.shape[1],_TH.shape[0],ctypes.c_float(wt))
def tcosts(E):
    n=len(E); out=np.zeros(n); L.thumb_each(ptr(np.ascontiguousarray(E)),n,MPR,ptr(out)); return out
