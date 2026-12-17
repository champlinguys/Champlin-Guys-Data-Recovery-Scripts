"""Decoder self-test + seam-cost baseline on a known-good photo ($JR_REF). Must report n == NMCU and status 2 (EOI).
The cost percentiles are what a *true* seam looks like on this camera; wrong continuations score far higher."""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, jdec as jl, jcoef as jc, numpy as np
d = open(config.REF, 'rb').read()
info = jl.parse(d); s = info['sos']; n, st, pos, E, pr = jl.decode(d[s:]); c = jl.costs(E)
print('geometry', config.WIDTH, 'x', config.HEIGHT, 'MPR', jl.MPR, 'ROWS', jl.ROWS, 'NMCU', jl.NMCU)
print('decoded', n, 'MCUs, status', st, 'OK' if (n == jl.NMCU and st == 2) else '<-- DECODER PROBLEM')
print('edge cost mean %.2f  p50/p90/p99' % c[jl.MPR:].mean(), np.round(np.percentile(c[jl.MPR:], [50, 90, 99]), 2))
ci = jc.parse(d); m, st2, co, p2, _ = jc.decode(d[ci['sos']:], maxmcu=jc.NMCU + 1)
end = ci['sos'] + p2[m] // 8          # the real EOI; carved/rebuilt files may carry junk after it
print('coef round trip bit-exact:', jc.encode(co[:m]) == d[ci['sos']:end],
      f'(scan ends at byte {end}, {len(d) - end - 2} bytes of trailing junk after EOI)')
