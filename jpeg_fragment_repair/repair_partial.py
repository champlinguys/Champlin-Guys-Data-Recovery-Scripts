"""Step 4: build the final partial repairs: anchor + placed floating fragments + thumbnail fill.
jobs.json: {"IMG_0031.JPG": {"anchor": [[32982,24]], "floats": [[[60887,32]], [[63685,39]], [[63810,30]], [[65538,6]]]}}
  anchor = cluster runs of the file's own good start (header first); each float = list of runs read as one
  continuous byte stream, in image order. Try variants (e.g. a run starting 1 cluster later) under different
  names and keep the one with lower "thumbnail-filled" % / edge cost.
Usage: python3 -I repair_partial.py jobs.json OUTDIR [NAME ...]"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch
def chain_bytes(runs): return b''.join(patch.rc(c) for a, l in runs for c in range(a, a + l))
jobs = json.load(open(sys.argv[1])); out = sys.argv[2]; only = sys.argv[3:]; os.makedirs(out, exist_ok=True)
rep = {}
for name, j in jobs.items():
    if only and name not in only: continue
    a = chain_bytes(j['anchor']); fl = [chain_bytes(f) for f in j.get('floats', [])]
    r, _ = patch.repair(name, a, a, fl, os.path.join(out, name))
    rep[name] = r; print(name); print('  ' + '\n  '.join(r), flush=True)
    json.dump(rep, open(os.path.join(out, 'report.json'), 'w'), indent=1)
