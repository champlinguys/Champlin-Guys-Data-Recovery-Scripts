"""Step 3b: decode the first K MCUs of every orphan cluster (as if a fragment starts there) into per-MCU
mean Y/Cb/Cr -> $JR_WORK/orph_means.npy (n_orphans, K, 3; NaN where it didn't decode) + orph_starts.npy.
Orphans have no header: Huffman/quant tables come from $JR_REF (same camera => same tables).
The first DROP MCUs are discarded (wrong DC predictor). DC is relative, so matching later removes the mean.
Size: ~37k orphans x 990 x 3 float32 = ~450 MB. Use 6 procs; takes a few minutes.
Usage: python3 -I orphan_decode.py"""
import sys, os, json, numpy as np, multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, jdec as jl
S = config.scan(); CL = S['CL']; off = S['data_off']; MAXC = S['maxc']
RAM = np.memmap(config.IMG, dtype=np.uint8, mode='r', offset=off, shape=(MAXC * CL,))
K = 990; DROP = 10
jl.parse(open(config.REF, 'rb').read())
def dec(c):
    buf = RAM[(c - 2) * CL:c * CL].tobytes()          # this cluster + the next one
    n, st, pos, E, _ = jl.decode(buf, startbit=0, maxmcu=K + DROP)
    out = np.full((K, 3), np.nan, np.float32)
    if n > DROP + 50:
        m = min(n - DROP - 2, K); e = E[DROP:DROP + m]
        out[:m, 0] = (e[:, 66] + e[:, 67]) / 2; out[:m, 1] = e[:, 64]; out[:m, 2] = e[:, 65]
    return out
if __name__ == '__main__':
    runs = json.load(open(config.wpath('orphan_runs.json')))
    starts = [c for a, l in runs for c in range(a, a + l)]
    with mp.get_context('fork').Pool(int(os.environ.get('NP', '6'))) as p: R = p.map(dec, starts, chunksize=200)
    np.save(config.wpath('orph_means.npy'), np.stack(R)); np.save(config.wpath('orph_starts.npy'), np.array(starts))
    print('decoded', len(starts), 'orphans')
