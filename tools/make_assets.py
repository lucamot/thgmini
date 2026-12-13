#!/usr/bin/env python3
"""Regenerate assets/palette_thg.png (palette strip with degC ticks).

The strip itself is the embedded vendor LUT (extracted pixel-exact from a THG
Start JPEG legend bar — see docs/TEMPERATURE.md).  The tick row maps gray
counts to degrees Celsius through the *display* calibration layer so the asset
shows what a viewer sees; ticks are informational, not a measurement claim.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import thgmini as m  # noqa: E402

W, STRIP = 512, 48
lut = m.make_lut('thg')
img = np.zeros((STRIP, W, 3), np.uint8)
for x in range(W):
    img[:, x] = lut[min(255, x * 256 // W)]
im = Image.fromarray(img)
d = ImageDraw.Draw(im)

lev = m.L_env(22.0528, 20.48, 0.91)          # display-layer environment term
slope, base = m.MODELS['display']
g_lo = base + ((273.15 + 10.0) ** 4 - lev) / slope   # gray for 10 C
g_hi = base + ((273.15 + 35.0) ** 4 - lev) / slope   # gray for 35 C
for t in range(10, 36, 5):
    g = base + ((273.15 + t) ** 4 - lev) / slope
    x = int((g - g_lo) / (g_hi - g_lo) * (W - 1))
    x = max(0, min(W - 1, x))
    d.line([(x, STRIP - 8), (x, STRIP - 1)], fill=(0, 0, 0), width=1)
    d.text((x - 6, STRIP - 16), f'{t}', fill=(0, 0, 0))

out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   '..', 'assets', 'palette_thg.png')
im.save(out)
print(f'wrote {os.path.normpath(out)} ({im.size[0]}x{im.size[1]})')