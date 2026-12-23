#!/usr/bin/env python3
"""Hardware-free tests for thermal.py pure logic (roadmap step 1: C.1, C.7).

Run:  python3 tests/test_thermal.py
Covers: extended palette set, palette inversion, °C/°F/K unit conversion and
formatting.  No camera, no USB, no display required.  The certified T^4
anchors stay in tests/test_offline.py (test_t4_anchors) and are not
duplicated here.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import numpy as np  # noqa: E402
import thermal as th  # noqa: E402

PALETTES = ('thg', 'ironbow', 'rainbow', 'grayscale',
            'white_hot', 'black_hot', 'arctic')


def test_palettes_extended():
    for name in PALETTES:
        lut = th.make_lut(name)
        assert lut.shape == (256, 3) and lut.dtype == np.uint8, name
    # thg endpoints unchanged (pixel-exact from the vendor legend bar)
    lut = th.make_lut('thg')
    assert tuple(int(v) for v in lut[0]) == (19, 16, 45), lut[0]
    assert tuple(int(v) for v in lut[255]) == (234, 235, 229), lut[255]
    # white_hot: cold end dark, hot end bright
    wh = th.make_lut('white_hot')
    assert wh[0].sum() < 30 and wh[255].sum() > 700, (wh[0], wh[255])
    # black_hot is the inverse ramp of white_hot
    bh = th.make_lut('black_hot')
    assert bh[0].sum() > 700 and bh[255].sum() < 30, (bh[0], bh[255])
    assert np.array_equal(bh, th.make_lut('white_hot', invert=True))
    # arctic: cold end blue-ish (b > r), hot end near-white
    ar = th.make_lut('arctic')
    assert int(ar[0][2]) > int(ar[0][0]), ar[0]
    assert ar[255].min() > 200, ar[255]
    print('ok  palettes: 7 names 256x3 uint8; white/black-hot inverse; '
          'thg endpoints exact')


def test_invert():
    for name in PALETTES:
        base = th.make_lut(name)
        inv = th.make_lut(name, invert=True)
        assert np.array_equal(inv, base[::-1]), name
        # endpoints swap under inversion
        assert np.array_equal(inv[0], base[255]) and \
            np.array_equal(inv[255], base[0]), name
    # inversion must not mutate the cached/vendor LUT
    th.make_lut('thg', invert=True)
    assert tuple(int(v) for v in th.make_lut('thg')[0]) == (19, 16, 45)
    print('ok  inversion: lut[::-1] for all palettes, non-mutating')


def test_units():
    # conversions (°C internally; display-only)
    assert th.to_unit(0.0, 'C') == 0.0
    assert th.to_unit(100.0, 'F') == 212.0
    assert th.to_unit(-40.0, 'F') == -40.0     # crossover point
    assert th.to_unit(0.0, 'K') == 273.15
    assert th.to_unit(-273.15, 'K') == 0.0
    # formatting
    assert th.fmt_t(22.5, 'C') == '22.5°C'
    assert th.fmt_t(22.5, 'F') == '72.5°F'
    assert th.fmt_t(100.0, 'F') == '212.0°F'
    assert th.fmt_t(25.0, 'K', 0) == '298 K'
    assert th.fmt_t(-5.0, 'C', 0) == '-5°C'
    # default unit is °C
    assert th.fmt_t(36.6) == '36.6°C'
    print('ok  units: C/F/K conversion + formatting (incl. -40 crossover)')


def test_fmt_dt():
    # differences scale by factor only (no offset), always signed
    assert th.fmt_dt(2.5) == '+2.5°C'
    assert th.fmt_dt(-2.5) == '-2.5°C'
    assert th.fmt_dt(0.0) == '+0.0°C'
    assert th.fmt_dt(1.0, 'F') == '+1.8°F'       # 1 °C = 1.8 °F (no +32)
    assert th.fmt_dt(-4.0, 'K') == '-4.0 K'      # 1 °C = 1 K
    assert th.fmt_dt(3.25, 'C', 2) == '+3.25°C'
    print('ok  units: fmt_dt signed differences (factor-only scaling)')


def main():
    test_palettes_extended()
    test_invert()
    test_units()
    test_fmt_dt()
    print('ALL THERMAL TESTS PASS')


if __name__ == '__main__':
    main()