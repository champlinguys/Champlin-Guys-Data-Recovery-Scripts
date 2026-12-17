"""Step 1: classify every cluster of the card image and find where each carved file starts.

Writes $JR_WORK/scan.pkl: fat, kind[cluster] (0 other, 1 all-zero, 2 JPEG SOI, 3 entropy-coded-looking,
4 entropy + FFD9), starts{carved path: cluster}, data_off, CL, maxc.
`python3 scan.py --geom` only prints the FAT32 layout (instant)."""
import sys, os, glob, pickle, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

G = config.fat32_geometry()
if '--geom' in sys.argv:
    print(G); sys.exit()
CL = G['CL']; data_off = G['data_off']
fix = sorted(glob.glob(os.path.join(config.FIX, '*.[Jj][Pp][Gg]')))
heads = {open(f, 'rb').read(4096): f for f in fix}   # carved files begin exactly at a cluster: match first 4 KiB
with open(config.IMG, 'rb') as fh:
    fh.seek(G['fat_off']); fat = np.frombuffer(fh.read(G['fatsz'] * G['bps']), dtype='<u4') & 0x0FFFFFFF
nclus = (os.path.getsize(config.IMG) - data_off) // CL
kind = np.zeros(nclus + 2, dtype=np.uint8)
starts = {}
with open(config.IMG, 'rb') as fh:
    fh.seek(data_off); c = 2
    while True:
        buf = fh.read(CL * 1024)
        if not buf: break
        for k in range(0, len(buf), CL):
            blk = buf[k:k + CL]
            if blk[:4096] in heads: starts[heads[blk[:4096]]] = c
            if blk[:3] == b'\xff\xd8\xff': kind[c] = 2
            elif blk.count(0) == len(blk): kind[c] = 1
            else:
                # entropy-coded segment: every FF must be followed by 00, RSTn (D0-D7) or EOI (D9)
                ok = True; i = blk.find(b'\xff')
                while i != -1 and i < len(blk) - 1:
                    n = blk[i + 1]
                    if not (n == 0 or 0xD0 <= n <= 0xD7 or n == 0xD9): ok = False; break
                    i = blk.find(b'\xff', i + 2)
                kind[c] = (4 if b'\xff\xd9' in blk else 3) if ok else 0
            c += 1
jp = np.nonzero(np.isin(kind, [2, 3, 4]))[0]
maxc = int(jp.max()) + 105 if len(jp) else nclus   # photo region end (+margin); reasm loads clusters 2..maxc into RAM
pickle.dump(dict(fat=fat, kind=kind, starts=starts, data_off=data_off, CL=CL, maxc=maxc, geom=G),
            open(config.wpath('scan.pkl'), 'wb'))
print('geometry', G)
print('nclus', nclus, 'kinds', np.bincount(kind, minlength=5), 'maxc', maxc, f'({maxc * CL / 2**30:.2f} GiB to hold in RAM)')
print('FAT nonzero entries', int((fat[2:nclus + 2] != 0).sum()))
for f in fix:
    s = starts.get(f); print(os.path.basename(f), s, (hex(fat[s]) if s else 'NOT FOUND on image'))
