"""Step 3d: score every cluster of the orphan run(s) around a hit, one by one, to see where a fragment really
starts/ends (positions should increase steadily; the first cluster usually lands just after the anchor end).
Usage: python3 -I run_scores.py IMG_0031.JPG HDR_CLUSTER ANCHOR_END_MCU HIT_CLUSTER [HIT_CLUSTER ...]
Slow-ish (pure python over positions): ~1 min per 30 clusters."""
import sys, os, json, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, patch
import orphan_search as of
name, hdr, lo = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); hits = [int(x) for x in sys.argv[4:]]
runs = json.load(open(config.wpath('orphan_runs.json'))); idx = {int(c): i for i, c in enumerate(of.ST)}; n = of.n
T = patch.thumb_per_mcu(patch.thumb_img(patch.rc(hdr, 2))).astype(np.float64) - 128
print('==', name, 'anchor ends at MCU', lo)
for h in hits:
    r = [r for r in runs if r[0] <= h < r[0] + r[1]][0]; print(' orphan run', r)
    for c in range(max(r[0], h - 30), r[0] + r[1]):
        i = idx.get(c)
        if i is None: print(' ', c, '(not an orphan start)'); continue
        m = np.asarray(of.M[i, :n], np.float64)
        if np.isnan(m[:, 0]).any(): print(' ', c, 'too short/undecodable'); continue
        best = None
        for a in range(lo, len(T) - n):
            dd = T[a:a + n] - m; dd -= dd.mean(0); s = float(np.sqrt((dd ** 2).mean(0) @ [1, .5, .5] / 2))
            if best is None or s < best[0]: best = (s, a)
        print(f'  {c}: score {best[0]:.1f} at MCU {best[1]}')
