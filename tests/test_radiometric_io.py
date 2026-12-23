#!/usr/bin/env python3
"""Offline tests for radiometric_io.decode_frame (mode-switch Phase 4).

Synthetic radiometric frames are built the way the live GW192A wire lays them
out — a 2-byte transfer header (``02 81``) + 1000-byte payload per 1002-byte
block, with the 96x96 u16-LE gray plane in the first 18432 bytes of the
stripped payload — decoded, and compared against the input plane.  Malformed,
truncated and video-mode inputs must return None instead of raising.  No camera
or pyusb needed.

Run:  python3 tests/test_radiometric_io.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import numpy as np
import radiometric_io as rio
from thermal import FRAME, W, H, PLANE

HDR = b'\x02\x81'          # 2-B UVC transfer header observed on the live wire


def build_frame(plane_bytes, header=HDR):
    """Reproduce the live 1002-B wire layout: interleave the 2-B header with
    1000-B payload chunks.  67 full blocks + one 590-B partial tail = FRAME."""
    assert len(plane_bytes) == PLANE, len(plane_bytes)
    pay = plane_bytes + b'\x00' * (67 * 1000 + 588 - PLANE)
    fr = b''.join(header + pay[i * 1000:(i + 1) * 1000] for i in range(67))
    fr += header + pay[67 * 1000:]
    assert len(fr) == FRAME, len(fr)
    return fr


def gray_plane():
    """96x96 u16 plane inside the gray-band sanity window (as test_offline)."""
    return (np.arange(W * H, dtype='<u2') % 4000 + 3000).astype('<u2')


def test_roundtrip_exact():
    plane = gray_plane()
    got = rio.decode_frame(build_frame(plane.tobytes()))
    assert got is not None, 'valid frame decoded to None'
    assert got.shape == (H, W), got.shape
    assert np.array_equal(got, plane.reshape(H, W)), 'plane round-trip mismatch'
    print('ok  decode_frame: synthetic frame -> exact input plane')


def test_consistent_with_strip_plus_plane():
    fr = build_frame(gray_plane().tobytes())
    assert np.array_equal(rio.decode_frame(fr),
                          rio.plane_of(rio.strip_headers(fr)))
    print('ok  decode_frame: equals strip_headers -> plane_of pipeline')


def test_wire_layout_and_partial_tail():
    fr = build_frame(gray_plane().tobytes())
    assert len(fr) == FRAME, len(fr)
    pay = rio.strip_headers(fr)
    assert len(pay) == 67 * 1000 + 588, len(pay)   # partial tail preserved
    print('ok  strip_headers: 67 full blocks + 590-B partial tail = 67588 B')


def test_video_mode_rejected():
    # video-mode payloads sit far above the gray band (observed mean ~26k-46k)
    fr = build_frame(np.full(W * H, 30000, dtype='<u2').tobytes())
    assert rio.decode_frame(fr) is None, 'video-mode payload not rejected'
    print('ok  decode_frame: video-mode (out-of-band) payload -> None')


def test_empty_and_truncated():
    assert rio.decode_frame(b'') is None
    short = build_frame(gray_plane().tobytes())[:200]
    assert rio.decode_frame(short) is None
    print('ok  decode_frame: empty / truncated input -> None')


def test_all_zeros_rejected():
    assert rio.decode_frame(build_frame(bytes(PLANE))) is None
    print('ok  decode_frame: all-zero plane -> None (gray-band gate)')


def test_never_raises_on_garbage():
    rng = np.random.default_rng(42)
    cases = [b'', b'\x00', b'\xff' * FRAME, bytes(PLANE), rng.bytes(FRAME),
             build_frame(gray_plane().tobytes())[:1000],
             build_frame(np.full(W * H, 65535, dtype='<u2').tobytes())]
    for c in cases:
        r = rio.decode_frame(c)                 # must not raise
        assert r is None or isinstance(r, np.ndarray), type(r)
    print('ok  decode_frame: no raise on malformed / garbage input')


def main():
    for fn in (test_roundtrip_exact,
               test_consistent_with_strip_plus_plane,
               test_wire_layout_and_partial_tail,
               test_video_mode_rejected,
               test_empty_and_truncated,
               test_all_zeros_rejected,
               test_never_raises_on_garbage):
        fn()
    print('ALL RADIOMETRIC_IO TESTS PASS')


if __name__ == '__main__':
    main()