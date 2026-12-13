#!/usr/bin/env python3
"""
live_thermo.py — live absolute-°C readout from a GW192A race capture.

Usage:
  python3 live_thermo.py <bulk.bin> [--atm C] [--refl C] [--eps E] [--prefix P]
                           [--mode record|display]

Two calibration layers (both T^4 radiance balance, see TA_RE.md):
  record  (default): matches the radiometric temps STORED in vendor JPEGs
            (MinT/CentT/MaxT anchors, eps 0.7454). slope 2.30215e6, b 5465.85.
  display : matches the temps the THG Start SCREEN shows (OSD labels,
            e.g. face ~34.5 C). Fit on scene-B OSD anchors (34.5/19.6/17.2,
            rms 0.02 C): eps 0.91 (user's app setting), slope 2.88085e6,
            baseGray 5351.69.
Env defaults = THG Start defaults (atm 22.0528, refl 20.48).
Prints center-spot / min / mean / max °C per sampled frame and writes
ironbow PNGs of the mean plane + first/mid/last frames.
"""
import os
import sys
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from certify import L_env, T4_of, A_SLOPE, A_B
import decode_live_bulk as dlb


def planes(data):
    """Blind-slice frames on the 67724-B grid, then VALIDATE each frame's gray
    plane; the transfer grid can drift mid-capture (dropped/short USB reads),
    so mis-sliced frames (gray 0..65535) are dropped instead of trusted."""
    n = len(data) // dlb.FRAME
    out = []
    for i in range(n):
        fr = data[i * dlb.FRAME:(i + 1) * dlb.FRAME]
        pay = b''.join(fr[k * 1002 + 2:k * 1002 + 1002]
                       for k in range(dlb.FRAME // 1002 + 1) if k * 1002 + 2 <= len(fr))
        g = np.frombuffer(pay[:dlb.PLANE], '<u2')
        if 3000 < g.mean() < 7000 and 1000 < g.min() and g.max() < 7500:
            out.append(g)
    return np.stack(out).reshape(len(out), 96, 96)


def main():
    a = sys.argv[1:]
    path = a[0]

    def opt(name, dflt):
        return float(a[a.index(name) + 1]) if name in a else dflt

    atm, refl, eps = opt('--atm', 22.0528), opt('--refl', 20.48), opt('--eps', 0.7454)
    prefix = a[a.index('--prefix') + 1] if '--prefix' in a else '/tmp/thermo'
    mode = a[a.index('--mode') + 1] if '--mode' in a else 'record'

    if mode == 'display':
        slope, b, eps = 2.88085e6, 5351.69, 0.91
    else:
        slope, b = A_SLOPE, A_B

    gray = planes(open(path, 'rb').read()).astype(float)
    lev = L_env(atm, refl, eps)

    # Per-session re-basing: the device NUC gray baseline drifts between
    # power cycles (~250 counts ~ several C), so a fixed calibration does
    # not transfer across sessions. --anchor-c T solves baseGray so that
    # frame 0's mean gray (an object filling the frame at known temperature)
    # maps to T.
    if '--anchor-c' in a:
        t_ref = float(a[a.index('--anchor-c') + 1])
        g_ref = gray[0].mean()
        b0 = b
        b = g_ref - ((t_ref + 273.15) ** 4 - lev) / slope
        print(f'anchored on frame0 mean gray {g_ref:.0f} = {t_ref:.2f} C: '
              f'baseGray {b0:.2f} -> {b:.2f}')

    T = T4_of(gray, slope, b, lev)
    n = T.shape[0]
    print(f'{n} frames | mode={mode} env atm={atm:.4f} refl={refl:.4f} eps={eps:.4f} '
          f'| model slope={slope:.6g} baseGray={b}')
    for i in range(0, n, max(1, n // 10)):
        f = T[i]
        print(f'  frame {i:3d}: spot(center) {f[48, 48]:6.2f}  min {f.min():6.2f}  '
              f'mean {f.mean():6.2f}  max {f.max():6.2f} C')
    m = T.mean(axis=0)
    Image.fromarray(dlb.ironbow(m)).resize((576, 576), Image.NEAREST).save(prefix + '.mean.png')
    for i in (0, n // 2, n - 1):
        Image.fromarray(dlb.ironbow(T[i])).resize((576, 576), Image.NEAREST) \
            .save(f'{prefix}.f{i}.png')
    print('wrote', prefix + '.mean.png', f'{prefix}.f*.png')


if __name__ == '__main__':
    main()