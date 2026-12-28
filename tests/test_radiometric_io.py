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


# ------------------------------------------------- FrameScanner (Phase 5 fix)

LIVE_STRIDE = 19242        # GW192A default live radiometric stride (B)
LIVE_BLOCKS = 19           # 19 * 1002 = 19038 B of blocks + 204 B gap


def build_live_frame(plane_bytes, gap=b'\x00' * 204):
    """Live wire layout at the 19242-B stride: 19 header+payload blocks
    (19038 B) followed by a 204-B inter-frame gap.  The 96x96 plane is the
    first 18432 B of the stripped payload (rest = zero filler + gap)."""
    assert len(plane_bytes) == PLANE, len(plane_bytes)
    pay = plane_bytes + b'\x00' * (LIVE_BLOCKS * 1000 - PLANE)
    fr = b''.join(HDR + pay[i * 1000:(i + 1) * 1000]
                  for i in range(LIVE_BLOCKS))
    assert len(fr) == LIVE_BLOCKS * 1002, len(fr)
    return fr + gap


def distinct_planes(n):
    """n distinct in-band gray planes for round-trip comparison."""
    return [((np.arange(W * H) + 137 * i) % 4000 + 3000).astype('<u2')
            for i in range(n)]


def test_scanner_live_stride_whole():
    """Replay: whole-buffer feed of 19242-B-stride frames -> all decode."""
    sc = rio.FrameScanner()
    planes = distinct_planes(5)
    stream = b''.join(build_live_frame(p.tobytes()) for p in planes)
    out = sc.feed(stream)
    assert len(out) == 5, f'expected 5 frames, got {len(out)}'
    for got, want in zip(out, planes):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    assert sc.stride == LIVE_STRIDE, sc.stride
    assert len(sc.buf) == 0, f'buffer not drained: {len(sc.buf)} B'
    print('ok  FrameScanner: 5 live-stride frames (19242 B) -> exact planes')


def test_scanner_chunked_feed():
    """Frames split across small reads still decode exactly, no duplicates."""
    sc = rio.FrameScanner()
    planes = distinct_planes(4)
    stream = b''.join(build_live_frame(p.tobytes()) for p in planes)
    out = []
    for i in range(0, len(stream), 4096):
        out += sc.feed(stream[i:i + 4096])
    assert len(out) == 4, f'expected 4 frames, got {len(out)}'
    for got, want in zip(out, planes):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    print('ok  FrameScanner: 4096-B chunked feed -> exact planes, no dupes')


def test_scanner_leading_garbage():
    """Random junk (incl. stray header magics) before the stream is skipped."""
    sc = rio.FrameScanner()
    rng = np.random.default_rng(7)
    junk = rng.bytes(10240)
    for pos in (100, 5000, 9999):               # stray magics in the junk
        junk = junk[:pos] + HDR + junk[pos + 2:]
    planes = distinct_planes(3)
    stream = junk + b''.join(build_live_frame(p.tobytes()) for p in planes)
    out = sc.feed(stream)
    assert len(out) == 3, f'expected 3 frames, got {len(out)}'
    for got, want in zip(out, planes):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    assert sc.stride == LIVE_STRIDE
    print('ok  FrameScanner: leading garbage + stray magics -> clean lock')


def test_scanner_midstream_start():
    """Connecting mid-frame: the partial frame is skipped, the next full
    frame locks the stride (mid-block candidates fail the decode gate)."""
    sc = rio.FrameScanner()
    planes = distinct_planes(5)
    stream = b''.join(build_live_frame(p.tobytes()) for p in planes)
    out = sc.feed(stream[5000:])                # mid frame 0
    assert len(out) == 4, f'expected frames 1-4, got {len(out)}'
    for got, want in zip(out, planes[1:]):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    assert sc.stride == LIVE_STRIDE, sc.stride
    print('ok  FrameScanner: mid-stream start -> partial frame skipped, '
          'stride 19242 relocked')


def test_scanner_stride_change_self_heals():
    """A stream that stops decoding (video mode) then returns to radiometric
    must rescan and relock the new stride."""
    sc = rio.FrameScanner()
    live = distinct_planes(2)
    sc.feed(b''.join(build_live_frame(p.tobytes()) for p in live))
    assert sc.stride == LIVE_STRIDE
    video = b''.join(build_frame(np.full(W * H, 30000, dtype='<u2').tobytes())
                     for _ in range(10))        # out-of-band, never decodes
    assert sc.feed(video) == [], 'video-mode data decoded as radiometric'
    planes = distinct_planes(3)
    out = sc.feed(b''.join(build_live_frame(p.tobytes()) for p in planes))
    assert len(out) == 3, f'expected 3 frames after recovery, got {len(out)}'
    for got, want in zip(out, planes):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    assert sc.stride == LIVE_STRIDE
    print('ok  FrameScanner: video-mode interlude -> rescan + relock')


def test_scanner_capture_layout_stride():
    """The 67724-B capture-file layout still decodes through the scanner
    (regression guard for the FRAME constant the capture tools use)."""
    sc = rio.FrameScanner()
    planes = distinct_planes(3)
    stream = b''.join(build_frame(p.tobytes()) for p in planes)
    out = sc.feed(stream)
    assert len(out) == 3, f'expected 3 frames, got {len(out)}'
    for got, want in zip(out, planes):
        assert np.array_equal(got, want.reshape(H, W)), 'plane mismatch'
    assert sc.stride == FRAME, sc.stride
    print('ok  FrameScanner: 67724-B capture layout -> exact planes')


def test_scanner_bounds_and_empty():
    """Short feeds are no-ops; an undecodable stream cannot grow unbounded."""
    sc = rio.FrameScanner()
    assert sc.feed(b'') == []
    assert sc.feed(HDR) == []
    rng = np.random.default_rng(1)
    sc.feed(rng.bytes(3 * sc.MAX_BUF))          # pure noise, nothing decodes
    assert len(sc.buf) <= sc.MAX_BUF, f'backlog unbounded: {len(sc.buf)} B'
    print('ok  FrameScanner: empty feeds safe, backlog bounded at MAX_BUF')


def test_scanner_last_meta():
    """Rich-stream frames carrying the full 33,792-B container expose the
    container metadata (frame counter) via ``last_meta``; the compact live
    stride (no container) leaves it None, and reset() clears it."""
    import struct
    import payload_meta as pm
    # compact live stride: no container in the frame -> last_meta stays None
    sc = rio.FrameScanner()
    sc.feed(b''.join(build_live_frame(p.tobytes())
                     for p in distinct_planes(2)))
    assert sc.last_meta is None
    # capture layout: stripped payload = container (plane inside) + filler
    pay = bytearray(pm.CONTAINER)
    pay[0:PLANE] = gray_plane().tobytes()
    struct.pack_into('<H', pay, pm.TRAILER_OFF + pm.TRAILER_COUNTER, 777)
    struct.pack_into('<I', pay, pm.METADATA_OFF + 0xd4, 60000)
    pay_full = bytes(pay) + b'\x00' * (67 * 1000 + 588 - pm.CONTAINER)
    fr = b''.join(HDR + pay_full[i * 1000:(i + 1) * 1000] for i in range(67))
    fr += HDR + pay_full[67 * 1000:]
    sc2 = rio.FrameScanner()
    out = sc2.feed(fr * 2)
    assert len(out) == 2, f'expected 2 frames, got {len(out)}'
    assert sc2.last_meta is not None, 'container metadata not exposed'
    assert sc2.last_meta.counter == 777, sc2.last_meta.counter
    assert sc2.last_meta.looks_initialised is True
    sc2.reset()
    assert sc2.last_meta is None
    print('ok  FrameScanner: last_meta exposes container counter; '
          'None on compact stride and after reset()')


def main():
    for fn in (test_roundtrip_exact,
               test_consistent_with_strip_plus_plane,
               test_wire_layout_and_partial_tail,
               test_video_mode_rejected,
               test_empty_and_truncated,
               test_all_zeros_rejected,
               test_never_raises_on_garbage,
               test_scanner_live_stride_whole,
               test_scanner_chunked_feed,
               test_scanner_leading_garbage,
               test_scanner_midstream_start,
               test_scanner_stride_change_self_heals,
               test_scanner_capture_layout_stride,
               test_scanner_last_meta,
               test_scanner_bounds_and_empty):
        fn()
    print('ALL RADIOMETRIC_IO TESTS PASS')


if __name__ == '__main__':
    main()