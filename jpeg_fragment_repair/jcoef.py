"""ctypes wrapper for build/jcoef.so: bit-exact coefficient decode / re-encode of the scan."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import ctypes, struct, numpy as np
L=ctypes.CDLL(config.lib('jcoef.so')); P=ctypes.c_void_p
def ptr(a): return a.ctypes.data_as(P)
L.decode_coefs.argtypes=[P,ctypes.c_int,ctypes.c_int,P,ctypes.c_int,P,P,P]
L.encode.argtypes=[P,ctypes.c_int,P,ctypes.c_long]; L.encode.restype=ctypes.c_long
MPR=config.MPR; ROWS=config.ROWS; NMCU=config.NMCU
ZZ=np.array([0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63])
def parse(d):
    i=2; info={'qt':{}}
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
                info['qt'][seg[j]&15]=np.frombuffer(seg[j+1:j+65],dtype=np.uint8).astype(np.float64); j+=65   # zigzag order
        if m==0xDA: info['sos']=i+2+Ln; info['hdr']=d[:i+2+Ln]; break
        i+=2+Ln
    return info
def decode(buf,startbit=0,pred=(0,0,0),maxmcu=NMCU):
    b=np.frombuffer(buf,dtype=np.uint8); co=np.zeros((maxmcu+1)*256,dtype=np.int16); pos=np.zeros(maxmcu+2,dtype=np.int32)
    pr=np.array(pred,dtype=np.int32); st=ctypes.c_int(0)
    n=L.decode_coefs(ptr(b),len(b),startbit,ptr(pr),maxmcu,ptr(co),ptr(pos),ctypes.byref(st))
    return n,st.value,co[:n*256].reshape(n,4,64),pos[:n+1],tuple(int(x) for x in pr)
def encode(co):
    co=np.ascontiguousarray(co,dtype=np.int16); cap=len(co)*256*4+1024; out=np.zeros(cap,dtype=np.uint8)
    n=L.encode(ptr(co),len(co),ptr(out),cap)
    if n<0: raise RuntimeError(f'encode error {n}')
    return out[:n].tobytes()
