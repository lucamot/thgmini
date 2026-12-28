#!/usr/bin/env python3
"""Offline tests for payload_meta — the ported GW192A container layout +
frame validity gate (thgmini_ios PAYLOAD_FORMAT.md / EAManager.handleFrame).

Synthetic 33,792-byte containers are built byte-exact from the verified
layout (plane + metadata block + trailer with known counter/min/max) and
parsed back; clean, degenerate (camera-not-initialised) and trailer-mismatch
frames are checked against the validity gate.  No camera or USB needed.

Run:  python3 tests/test_payload_meta.py
"""
import os
import struct
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import numpy as np
import payload_meta as pm
from payload_meta import (CONTAINER, PLANE_BYTES, METADATA_OFF, TRAILER_OFF,
                          TRAILER_MAGIC, parse, plane_stats, is_usable)


def clean_plane(vmin=5548, vmax=5691):
    """96x96 u16 plane inside the gray band, with a smooth min..max ramp
    (mirrors the 25 Dec EA capture: min 5548, max 5691)."""
    g = np.linspace(vmin, vmax, 96 * 96).astype('<u2')
    g = g.reshape(96, 96)
    g[0, 0] = vmin
    g[-1, -1] = vmax
    return g


def build_container(plane, counter=42, stamp1=60000, stamp0=25160,
                    stamp2=5410, plane_max=None, plane_min=None, y_max=226):
    """Assemble a byte-exact 33,792-B container around ``plane``."""
    pay = bytearray(CONTAINER)
    pay[0:PLANE_BYTES] = np.asarray(plane, '<u2').tobytes()
    # metadata block: width/height + stamps
    struct.pack_into('<HH', pay, METADATA_OFF + 0x10, 96, 96)
    struct.pack_into('<I', pay, METADATA_OFF + 0xd0, stamp0)
    struct.pack_into('<I', pay, METADATA_OFF + 0xd4, stamp1)
    struct.pack_into('<I', pay, METADATA_OFF + 0xf8, stamp2)
    # trailer: magic + counter + yMax + plane max/min
    pay[TRAILER_OFF:TRAILER_OFF + 4] = TRAILER_MAGIC
    g = np.asarray(plane)
    struct.pack_into('<H', pay, TRAILER_OFF + 0x14, counter)
    pay[TRAILER_OFF + 0x1a] = y_max
    struct.pack_into('<H', pay, TRAILER_OFF + 0x1e,
                     int(g.max()) if plane_max is None else plane_max)
    struct.pack_into('<H', pay, TRAILER_OFF + 0x20,
                     int(g.min()) if plane_min is None else plane_min)
    assert len(pay) == CONTAINER
    return bytes(pay)


def test_parse_clean_container():
    plane = clean_plane()
    meta = parse(build_container(plane, counter=1143))
    assert meta is not None, 'clean container did not parse'
    assert meta.counter == 1143, meta.counter
    assert meta.plane_min == int(plane.min()), (meta.plane_min, plane.min())
    assert meta.plane_max == int(plane.max()), (meta.plane_max, plane.max())
    assert meta.y_max == 226
    assert (meta.stamp0, meta.stamp1, meta.stamp2) == (25160, 60000, 5410)
    assert meta.looks_initialised is True
    print('ok  parse: clean container -> counter/stamps/trailer fields exact')


def test_parse_too_short_and_none():
    assert parse(b'\x00' * (CONTAINER - 1)) is None
    assert parse(b'') is None
    assert parse(None) is None
    print('ok  parse: short/None payloads return None (never raise)')


def test_gate_clean_frame():
    plane = clean_plane()
    meta = parse(build_container(plane))
    assert is_usable(plane, meta) is True
    print('ok  gate: clean initialised frame with consistent trailer -> usable')


def test_gate_degenerate_warmup_frame():
    # 65.7 % exact zeros, flat-ish rest, metadata stamps zero (the
    # "camera not initialised" signature from the 24 Dec capture).
    plane = np.zeros((96, 96), '<u2')
    plane.reshape(-1)[:3000] = np.linspace(3000, 10377, 3000).astype('<u2')
    meta = parse(build_container(plane, stamp1=0, stamp0=0, stamp2=0))
    assert meta is not None and meta.looks_initialised is False
    assert is_usable(plane, meta) is False
    print('ok  gate: degenerate warm-up frame (zeros + stamp1=0) -> unusable')


def test_gate_trailer_mismatch():
    plane = clean_plane()
    meta = parse(build_container(plane, plane_max=int(plane.max()) + 200))
    assert meta.looks_initialised is True          # metadata fine...
    assert is_usable(plane, meta) is False         # ...but trailer disagrees
    meta2 = parse(build_container(plane, plane_min=int(plane.min()) - 64))
    assert is_usable(plane, meta2) is True         # 64 = exactly at tolerance
    print('ok  gate: trailer plane max/min cross-checked within +/-64')


def test_gate_without_meta():
    # Compact live stream: no container -> zero-fraction + range checks only.
    plane = clean_plane()
    assert is_usable(plane, None) is True
    zeros = np.zeros((96, 96), '<u2')
    assert is_usable(zeros, None) is False          # all-zero plane
    flat = np.full((96, 96), 5000, '<u2')
    assert is_usable(flat, None) is False           # max == min
    print('ok  gate: meta=None falls back to zero-fraction + range checks')


def test_plane_stats():
    plane = np.zeros((96, 96), '<u2')
    plane[0, 0] = 1
    zf, vmin, vmax, mean = plane_stats(plane)
    assert zf == (96 * 96 - 1) / (96 * 96), zf
    assert (vmin, vmax) == (0, 1)
    assert abs(mean - 1 / (96 * 96)) < 1e-9
    # raw-bytes input path
    zf2, _, _, _ = plane_stats(plane.astype('<u2').tobytes())
    assert zf2 == zf
    zf3, vmin3, vmax3, _ = plane_stats(np.full((4,), 7, '<u2'))
    assert (zf3, vmin3, vmax3) == (0.0, 7, 7)
    print('ok  plane_stats: zeros/min/max/mean on arrays and raw bytes')


def main():
    test_parse_clean_container()
    test_parse_too_short_and_none()
    test_gate_clean_frame()
    test_gate_degenerate_warmup_frame()
    test_gate_trailer_mismatch()
    test_gate_without_meta()
    test_plane_stats()
    print('all payload_meta tests passed (7 cases)')


if __name__ == '__main__':
    main()