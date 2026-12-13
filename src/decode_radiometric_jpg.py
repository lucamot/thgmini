#!/usr/bin/env python3
"""Extract the radiometric 96x96 plane + temperatures from a GW192A
vendor-app JPEG (THG Start / Thermal Master snapshot, 'I_<ts>_NE_O_*.jpg').

The JPEG carries NDMP APP2 segments (MicroSensorSDK / InfiRay family):
  id0 asset+resource map, id1 palette, id2 calibration/device info,
  id3 tag notes, id4 capabilities, id5 RADIOMETRIC raw plane, id6 misc.
The id5 segment holds the raw plane as u16 GRAY counts (LE).
The id2 JSON has Measure_Results anchors: gray -> T(d3/10000 degC).
T(gray) is fit as a quadratic through the MaxT/CentT/MinT anchors.
Usage: python3 decode_radiometric_jpg.py <file.jpg>
"""
import sys, re, glob
import numpy as np
from PIL import Image

def segments(f):
    out = {}
    for m in re.finditer(rb'\xff[\xe0-\xef]..NDMP', f):
        off = m.start()
        seglen = int.from_bytes(f[off+2:off+4], 'big')
        body = f[off+8:off+seglen+4-4+0]  # payload after marker+len+4? compute below
        body = f[m.start()+8:off+2+seglen]
        sid = int.from_bytes(f[m.start()+10:m.start()+12], 'little')
        out.setdefault(sid, []).append(body)
    return out

def main(path):
    f = open(path, 'rb').read()
    segs = segments(f)
    # calibration JSON: segment id2 containing '"Radiometric"'
    cal = None
    for b in segs.get(2, []):
        if b'Radiometric' in b:
            cal = b[b.index(b'{'):].decode('utf-8', 'replace')
    import json
    j = json.loads(cal)
    mr = {m['Type']: m for m in j['Radiometric']['TA']['Measure_Results'][0]['Rule_Result']}
    anchors = [(mr[t]['Gray'], mr[t]['Temperature']['d3'] / 10000.0)
               for t in ('MaxT', 'CentT', 'MinT') if t in mr]
    raw = None
    for b in segs.get(5, []):
        for s in range(0, 2000, 2):
            if (len(b) - s) < 96 * 96 * 2: continue
            a = np.frombuffer(b[s:s+96*96*2], dtype='<u2')
            if a.min() < 4000 or a.max() > 7000: continue
            g = a[:96*96].reshape(96, 96).astype(int)
            raw = g; break
        if raw is not None: break
    if raw is None: sys.exit('no raw plane found')
    coef = np.polyfit([g for g, _ in anchors], [t for _, t in anchors], 2)
    T = np.polyval(coef, raw)
    np.save(path + '.T.npy', T)
    t01 = (T - T.min()) / max(T.max() - T.min(), 1e-6)
    r = np.clip(1.5 - abs(4*t01 - 3), 0, 1)
    g2 = np.clip(1.5 - abs(4*t01 - 2), 0, 1)
    b = np.clip(1.5 - abs(4*t01 - 1), 0, 1)
    Image.fromarray((np.stack([r, g2, b], -1) * 255).astype(np.uint8)) \
        .resize((96*6, 96*6), Image.NEAREST).save(path + '.ironbow.png')
    Image.fromarray((t01*255).astype(np.uint8)) \
        .resize((96*6, 96*6), Image.NEAREST).save(path + '.gray.png')
    print(f'gray {raw.min()}..{raw.max()}  T {T.min():.2f}..{T.max():.2f} C (mean {T.mean():.2f})')
    print('anchors (gray->C):', [(g, round(t, 2)) for g, t in anchors])
    print('wrote', path + '.ironbow.png', path + '.gray.png', path + '.T.npy')

if __name__ == '__main__':
    main(sys.argv[1])
