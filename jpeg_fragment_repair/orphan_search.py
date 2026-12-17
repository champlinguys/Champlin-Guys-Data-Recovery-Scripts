"""Step 3c: for each partial file, find which orphan clusters continue it, by sliding every orphan's MCU-mean
sequence along the file's thumbnail (per-MCU) via FFT cross-correlation, mean-removed (DC offset unknown).
Memory-bounded: orphans are streamed in batches of BATCH and only each orphan's best score/position is kept.
(The naive version kept an orphans x positions matrix = ~16 GB per worker and OOM-killed a 14 GB machine.)
Peak ~0.5 GB per proc at BATCH=64; ~1-5 min per file for 37k orphans.

Usage: python3 -I orphan_search.py '{"IMG_0031.JPG": [[hdr_cluster, hdr_cluster+1], anchor_end_mcu, hi_mcu]}'
  hdr clusters = first 2 clusters of the file (header + EXIF thumbnail); anchor_end_mcu = where its good data
  stops; hi_mcu optional (omit or null = end of image) to search only a gap.
Env: PROCS (3), BATCH (64), NWIN (600 MCUs compared; 250 also finds short orphans), LIMIT (test on N orphans).
READ THE RESULT: a true fragment shows up as a RUN of consecutive clusters whose positions increase
~700-1100 MCUs per cluster, with scores ~2.5-7. Isolated hits with score >= 12 are noise."""
import os, sys, json, time
os.environ.setdefault('OMP_NUM_THREADS', '1'); os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import numpy as np, multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, patch
M = np.load(config.wpath('orph_means.npy'), mmap_mode='r'); ST = np.load(config.wpath('orph_starts.npy'))
n = int(os.environ.get('NWIN', '600')); B = int(os.environ.get('BATCH', '64')); LIMIT = int(os.environ.get('LIMIT', '0'))
valid = np.nonzero(~np.isnan(M[:, :n, 0]).any(1))[0]
if LIMIT: valid = valid[:LIMIT]
def score_best(T, lo, hi, ch=0):
    R = T[lo:hi, ch]; Lr = len(R); L = 1 << int(np.ceil(np.log2(Lr + n)))
    FT = np.fft.rfft(R, L)
    cs = np.concatenate([[0], np.cumsum(R)]); cs2 = np.concatenate([[0], np.cumsum(R * R)])
    sT = (cs[n:] - cs[:-n])[None]; sT2 = (cs2[n:] - cs2[:-n])[None]
    best = np.empty(len(valid)); arg = np.empty(len(valid), np.int64)
    for b in range(0, len(valid), B):
        m = np.asarray(M[valid[b:b + B], :n, ch], np.float64)
        corr = np.fft.irfft(FT[None] * np.conj(np.fft.rfft(m, L, axis=1)), L, axis=1)[:, :Lr - n + 1]
        sM = m.sum(1)[:, None]; sM2 = (m * m).sum(1)[:, None]
        corr *= -2; corr += sT2; corr += sM2; d = sT - sM; d *= d; d /= n; corr -= d   # sum of squared mean-removed diff
        a = corr.argmin(1); arg[b:b + B] = a; best[b:b + B] = corr[np.arange(len(a)), a]
        del corr, d
    return arg + lo, np.sqrt(np.maximum(best / n, 0))
def work(item):
    name, spec = item; chain0, lo = spec[0], spec[1]; hi = spec[2] if len(spec) > 2 and spec[2] else None
    t0 = time.time()
    T = patch.thumb_per_mcu(patch.thumb_img(b''.join(patch.rc(c) for c in chain0))).astype(np.float64) - 128
    a, r = score_best(T, lo, hi or len(T))
    out = []
    for k in np.argsort(r)[:300]:   # refine the top 300 with chroma
        i = valid[k]; aa = a[k]
        mm = np.asarray(M[i, :n], np.float64); dd = T[aa:aa + n] - mm; dd -= dd.mean(0)
        out.append((float(np.sqrt((dd ** 2).mean(0) @ [1, .5, .5] / 2)), int(ST[i]), int(aa), float(r[k])))
    out.sort(); return name, out[:15], time.time() - t0
if __name__ == '__main__':
    targets = json.loads(sys.argv[1]); P = int(os.environ.get('PROCS', '3'))
    print('orphans', len(valid), 'batch', B, 'procs', P, 'window', n, flush=True)
    res = {}
    with mp.get_context('fork').Pool(min(P, len(targets))) as p:
        for name, out, dt in p.imap_unordered(work, targets.items()):
            res[name] = out
            print(name, f'{dt:.0f}s', [(round(r, 1), c, a) for r, c, a, _ in out[:10]], flush=True)
            json.dump(res, open(config.wpath('orphan_search_results.json'), 'w'), indent=1)
