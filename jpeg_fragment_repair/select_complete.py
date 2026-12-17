"""Copy every COMPLETE reassembly that also matches its own thumbnail (mean diff < 8, no bad rows)
to DEST, and write $JR_WORK/complete.json (source, runs, thumb diff).  Originals are never touched.
Usage: python3 -I select_complete.py DEST OUTDIR [OUTDIR ...]   (earlier OUTDIRs win ties)"""
import os, sys, json, glob, shutil
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, thumbcheck
dst = sys.argv[1]; os.makedirs(dst, exist_ok=True); best = {}
for d in sys.argv[2:]:
    for j in glob.glob(os.path.join(d, '*.json')):
        J = json.load(open(j))
        if J.get('mcus') == config.NMCU and J.get('status') == 2:
            p = j[:-5]; dd = thumbcheck.bands(p)
            if dd.mean() < 8 and (dd > 25).mean() == 0: best.setdefault(J['file'], (p, J, float(dd.mean())))
for f, (p, J, m) in sorted(best.items()):
    shutil.copyfile(p, os.path.join(dst, f)); print(f, 'fragments', len(J['runs']), 'thumb diff %.1f' % m)
print(len(best), 'complete files copied to', dst)
json.dump({f: dict(src=p, runs=J['runs'], thumbdiff=m) for f, (p, J, m) in best.items()},
          open(config.wpath('complete.json'), 'w'), indent=1)
