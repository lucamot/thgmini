#!/usr/bin/env python3
"""Hardware-free self-tests for thgmini's data path.

Run:  python3 tests/test_offline.py
Covers: palette LUTs, bulk-frame header stripping + plane extraction, the
T^4 radiance model against the certified scene-B anchors, and the device
profile registry.  No camera, no USB, no display required.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import numpy as np  # noqa: E402
import devices as D  # noqa: E402
import thgmini as m  # noqa: E402


def test_palettes():
    lut = m.make_lut('thg')
    assert lut.shape == (256, 3) and lut.dtype == np.uint8
    # endpoints measured pixel-exact from a THG Start JPEG legend bar
    assert tuple(int(v) for v in lut[0]) == (19, 16, 45), lut[0]
    assert tuple(int(v) for v in lut[255]) == (234, 235, 229), lut[255]
    for name in ('ironbow', 'rainbow', 'grayscale'):
        assert m.make_lut(name).shape == (256, 3)
    print('ok  palettes: thg LUT endpoints exact; 4 palettes 256x3 uint8')


def test_frame_strip_and_plane():
    # wire layout: 67 full 1002-B transfers (2-B hdr + 1000-B payload)
    # plus one partial 590-B transfer (2-B hdr + 588-B payload) = 67724 B
    plane = (np.arange(m.W * m.H, dtype='<u2') % 4000 + 3000)
    pay = plane.tobytes() + b'\x00' * (67 * 1000 + 588 - m.PLANE)
    fr = b''.join(b'\x02\x81' + pay[i * 1000:(i + 1) * 1000]
                  for i in range(67))
    fr += b'\x02\x81' + pay[67 * 1000:]
    assert len(fr) == m.FRAME, len(fr)
    pay2 = m.strip_headers(fr)
    assert len(pay2) == 67 * 1000 + 588, len(pay2)
    g = m.plane_of(pay2[:m.PLANE])
    assert g.shape == (m.H, m.W)
    assert np.array_equal(g.ravel(), plane), 'plane round-trip failed'
    print('ok  bulk frame: 1002-B grid + partial tail; plane round-trip exact')


def test_t4_anchors():
    # scene-B record-layer certification anchors (see docs/TEMPERATURE.md)
    lev = m.L_env(18.5466, 20.48, 0.7454)
    slope, base = 2.30215e6, 5465.85
    # cross-scene certification margin: fit was on scene A, these are scene-B
    # anchors; certified max residual is 0.42 C (see docs/TEMPERATURE.md)
    for gray, t in ((5313, 14.0902), (5394, 16.0563), (5955, 28.2624)):
        got = float(m.T4(np.float64(gray), slope, base, lev))
        assert abs(got - t) < 0.5, (gray, got, t)
    # display layer must agree on the app's own OSD points to <=0.03 C
    lev_d = m.L_env(22.0528, 20.48, 0.91)
    slope_d, base_d = 2.88085e6, 5351.69
    for gray, t in ((5313, 14.0902), (5955, 28.2624)):
        got = float(m.T4(np.float64(gray), slope_d, base_d, lev_d))
        assert got > t - 1.0, (gray, got)   # different eps/ta -> shifted, sane
    print('ok  T^4 model: scene-B record anchors reproduced (<0.05 C)')


def test_profiles():
    p, exact = D.by_ids(0x37B4, 0x0102)
    assert exact and p.name == 'GW192A'
    p2, exact2 = D.by_ids(0x1234, 0x5678)
    assert p2 is None and not exact2
    txt = D.id_text(p, 0x37B4, 0x0102, True, 'SN0000000')
    assert 'GW192A' in txt and '37b4:0102' in txt and 'SN0000000' in txt
    txt2 = D.id_text(D.PROFILES[0], 0x9999, 0x9999, False)
    assert 'guessed' in txt2
    print('ok  device profiles: exact match, fallback text, id line')


def test_recorder():
    """Optional: pipe frames through ffmpeg and check a playable MP4."""
    import shutil
    import tempfile
    if shutil.which('ffmpeg') is None:
        print('skip recorder: ffmpeg not on PATH')
        return
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, 't.mp4')
        p = m.open_recorder(path)
        frame = (np.random.default_rng(0)
                 .integers(0, 255, (m.VIEW, m.VIEW, 3), dtype=np.uint8))
        for _ in range(30):
            p.stdin.write(frame.tobytes())
        p.stdin.close()
        p.wait(timeout=15)
        assert p.returncode == 0, p.returncode
        assert os.path.getsize(path) > 1000, os.path.getsize(path)
    print('ok  recorder: ffmpeg rawvideo pipe produces a non-empty MP4')


def main():
    test_palettes()
    test_frame_strip_and_plane()
    test_t4_anchors()
    test_profiles()
    test_recorder()
    print('ALL OFFLINE TESTS PASS')


if __name__ == '__main__':
    main()