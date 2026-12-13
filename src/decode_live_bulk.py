#!/usr/bin/env python3
"""Decode LIVE raw radiometric frames from the GW192A vendor bulk stream.

The camera's interface-1 bulk EP 0x81 carries, per 67724-byte frame:
  bytes 0..18431      : 96x96 u16-LE raw gray plane (RADIOMETRIC)
  bytes 18432..29057  : more gray/metadata (29 chunks of 1002 B, 2 B hdr)
  bytes 29058..34067  : 5 special marker chunks (0x80 filler + meta)
  bytes 34068..67723  : marker/padding structure (0x8080 every 501 samples)
Gray->degC uses the device calibration anchors embedded in vendor JPEGs
(id2 NDMP segment), fit as a quadratic through MaxT/CentT/MinT anchors.

Usage: python3 decode_live_bulk.py <bulk_raw.bin> [out_prefix]
"""
import sys, re, json, glob, os
import numpy as np
from PIL import Image

FRAME = 67724
W = H = 96
PLANE = W * H * 2  # 18432 bytes of u16 gray at frame start

def jpg_calibration(jpg):
    """Return quadratic coef gray->degC from a vendor JPEG's id2 anchors."""
    f = open(jpg, 'rb').read()
    cal = None
    for m in re.finditer(rb'\xff[\xe0-\xef]..NDMP', f):
        off = m.start()
        seglen = int.from_bytes(f[off+2:off+4], 'big')
        sid = int.from_bytes(f[m.start()+10:m.start()+12], 'little')
        if sid == 2:
            body = f[m.start()+8:off+2+seglen]
            if b'Radiometric' in body:
                cal = body[body.index(b'{'):].decode('utf-8', 'replace')
    if cal is None:
        sys.exit('no id2 calibration in JPEG')
    j = json.loads(cal)
    mr = {m['Type']: m for m in j['Radiometric']['TA']['Measure_Results'][0]['Rule_Result']}
    anchors = [(mr[t]['Gray'], mr[t]['Temperature']['d3'] / 10000.0)
               for t in ('MaxT', 'CentT', 'MinT') if t in mr]
    coef = np.polyfit([g for g, _ in anchors], [t for _, t in anchors], 2)
    return coef, anchors

def ironbow(T):
    t01 = (T - T.min()) / max(T.max() - T.min(), 1e-6)
    r = np.clip(1.5 - abs(4*t01 - 3), 0, 1)
    g = np.clip(1.5 - abs(4*t01 - 2), 0, 1)
    b = np.clip(1.5 - abs(4*t01 - 1), 0, 1)
    return (np.stack([r, g, b], -1) * 255).astype(np.uint8)

def main():
    path = sys.argv[1]
    prefix = sys.argv[2] if len(sys.argv) > 2 else path
    jpg = glob.glob(os.path.expanduser('~/Downloads/I_2026*NE_O*.jpg'))[0]
    coef, anchors = jpg_calibration(jpg)
    print('calibration anchors (gray->C):', [(g, round(t, 2)) for g, t in anchors])
    print('quad coef:', coef)

    data = open(path, 'rb').read()
    nframes = len(data) // FRAME
    # Each 1002-byte transfer = 2-byte header (02 81) + 1000 payload bytes.
    # Strip headers, then take the first PLANE payload bytes per frame.
    payloads = []
    bad = 0
    for n in range(nframes):
        fr = data[n*FRAME:(n+1)*FRAME]
        if fr[:2] != b'\x02\x81':
            bad += 1
        pay = b''.join(fr[i*1002+2:i*1002+1002] for i in range(FRAME//1002 + 1)
                       if i*1002 + 2 <= len(fr))
        payloads.append(pay[:PLANE])
    print(f'frames with misaligned start: {bad}/{nframes}')
    gray = np.frombuffer(b''.join(payloads), dtype='<u2')[:nframes*W*H].reshape(nframes, H, W)
    print(f'{nframes} frames, gray range {gray.min()}..{gray.max()}')

    T = np.polyval(coef, gray.astype(float))
    np.save(prefix + '.gray.npy', gray)
    np.save(prefix + '.T.npy', T)
    stats = [(g.min(), g.max(), t.min(), t.max(), t.mean())
             for g, t in zip(gray, T)]
    for i, (gmn, gmx, tmn, tmx, tme) in enumerate(stats):
        if i % 25 == 0 or i == nframes-1:
            print(f'frame {i:3d}: gray {gmn}..{gmx}  T {tmn:6.2f}..{tmx:6.2f} C mean {tme:6.2f}')
    # render first / mid / last
    for i in (0, nframes//2, nframes-1):
        g = gray[i].astype(float)
        g01 = (g - g.min()) / max(g.max() - g.min(), 1e-6)
        Image.fromarray((g01*255).astype(np.uint8)).resize((W*6, H*6), Image.NEAREST) \
            .save(f'{prefix}.f{i}.gray.png')
        Image.fromarray(ironbow(T[i])).resize((W*6, H*6), Image.NEAREST) \
            .save(f'{prefix}.f{i}.ironbow.png')
    # contact sheet of every 25th frame, ironbow
    idx = list(range(0, nframes, max(1, nframes//8)))[:8]
    sheet = np.concatenate([ironbow(T[i]) for i in idx], axis=1)
    Image.fromarray(sheet).save(f'{prefix}.sheet.png')
    print('wrote', f'{prefix}.gray.npy', f'{prefix}.T.npy', 'PNGs + sheet')

if __name__ == '__main__':
    main()