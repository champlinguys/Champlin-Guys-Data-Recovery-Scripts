"""After a reasm.py pass: collect clusters owned by COMPLETE reassemblies -> $JR_WORK/taken.json,
so the next reasm.py pass never offers them as continuations for other files.
Usage: python3 -I mark_taken.py OUTDIR [OUTDIR ...]"""
import os, sys, json, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
taken = set(); good = set()
for d in sys.argv[1:]:
    for j in glob.glob(os.path.join(d, '*.json')):
        J = json.load(open(j))
        if J.get('mcus') == config.NMCU and J.get('status') == 2:
            for a, l in J['runs']: taken.update(range(a, a + l))
            good.add(J['file'])
json.dump(sorted(taken), open(config.wpath('taken.json'), 'w'))
print(len(good), 'complete files', len(taken), 'clusters taken')
