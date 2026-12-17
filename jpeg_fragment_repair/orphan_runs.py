"""Step 3a: list ORPHAN clusters = entropy-looking clusters (kind 3/4) in the photo region that no reassembly
(complete or partial) and no known-good recovered file ($JR_GOOD) owns. Contiguous orphans are grouped into
runs -> $JR_WORK/orphan_runs.json [[first_cluster, length], ...]. Missing pieces of partial files live here.
Usage: python3 -I orphan_runs.py OUTDIR [OUTDIR ...]"""
import os, sys, json, glob, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
S = config.scan(); CL = S['CL']; off = S['data_off']; kind = S['kind']; MAXC = S['maxc']
taken = set(); best = {}
for d in sys.argv[1:]:
    for j in glob.glob(os.path.join(d, '*.json')):
        J = json.load(open(j)); f = J['file']
        if f not in best or J['mcus'] >= best[f]['mcus']: best[f] = J
for J in best.values():
    for a, l in J['runs']: taken.update(range(a, a + l))
found = 0
if config.GOOD:   # good recovered files: locate start cluster by first 4 KiB, assume contiguous
    heads = {}
    for p in glob.glob(os.path.join(config.GOOD, '*')):
        if os.path.isfile(p): heads[open(p, 'rb').read(4096)] = os.path.getsize(p)
    with open(config.IMG, 'rb') as f:
        f.seek(off)
        for c in range(2, MAXC):
            b = f.read(CL)
            if b[:4096] in heads: taken.update(range(c, c + -(-heads[b[:4096]] // CL))); found += 1
ent = np.nonzero((kind[:MAXC] == 3) | (kind[:MAXC] == 4))[0]
orph = [int(x) for x in ent if int(x) not in taken]
runs = []
for x in orph:
    if runs and x == runs[-1][0] + runs[-1][1]: runs[-1][1] += 1
    else: runs.append([x, 1])
print('good files located', found, 'taken', len(taken), 'orphan clusters', len(orph), 'runs', len(runs))
json.dump(runs, open(config.wpath('orphan_runs.json'), 'w'))
