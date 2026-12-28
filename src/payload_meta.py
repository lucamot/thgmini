#!/usr/bin/env python3
"""payload_meta — the verified GW192A ``dataType=1`` payload layout + frame
validity gate, ported from the iOS app (`thgmini_ios`:
`Sources/Transport/FrameParser.swift` PayloadMeta + `PAYLOAD_FORMAT.md`).

The camera streams a fixed **33,792-byte container** per frame (identical on
the macOS UVC-bulk and iOS ExternalAccessory transports):

    [0      ..< 18432]  96x96 little-endian u16 radiometric plane
    [18432  ..< 19200]  768-byte metadata block (width/height at +0x10/+0x12,
                        timestamp-ish u32 stamps at +0xd0/+0xd4/+0xf8)
    [19200  ..< 28416]  96x96 u8 luma (0.9998 correlated with the plane)
    [28416  ..< 33024]  4:2:0 chroma (all 0x80 neutral)
    [33024  ..< 33792]  768-byte trailer: ff ff ee ee magic, frame counter
                        at +0x14, luma max at +0x1a, plane max/min (u16) at
                        +0x1e/+0x20

Two things are ported from the iOS app:

* ``parse(payload)`` — extract the per-frame metadata (frame counter, trailer
  plane min/max, metadata stamps).  ``looks_initialised`` is true when the
  metadata stamp at +0xd4 == 60000, which holds on every initialised frame
  and is 0 on the degenerate "camera not initialised" frames seen right after
  a hot-plug.
* ``is_usable(plane, meta=None)`` — the validity gate the iOS app applies
  before rendering/using a frame: zero fraction ≤ 0.02, plane max > min,
  initialised metadata, and trailer cross-check (|trailer.planeMax −
  measuredMax| ≤ 64 and likewise for min).  ``meta=None`` (the compact live
  stream carries no container) falls back to the zero-fraction + range checks
  only; the gray-band sanity window in ``radiometric_io.plane_of`` remains
  the first gate on that path.

Pure logic (bytes/ndarray in, values out) — no USB, no GUI; exercised by
tests/test_payload_meta.py.
"""
import struct

# --- verified container layout (PAYLOAD_FORMAT.md, 2026-12-25) ---------------
CONTAINER = 33792        # bytes per dataType=1 payload container
PLANE_OFF = 0
PLANE_BYTES = 18432      # 96x96 u16-LE plane
METADATA_OFF = 18432
METADATA_BYTES = 768
LUMA_OFF = 19200
LUMA_BYTES = 9216
CHROMA_OFF = 28416
CHROMA_BYTES = 4608
TRAILER_OFF = 33024
TRAILER_BYTES = 768
TRAILER_MAGIC = b'\xff\xff\xee\xee'

# metadata-block field offsets (payload-relative)
META_WIDTH = 0x10        # u16 width (96)
META_HEIGHT = 0x12       # u16 height (96)
META_STAMP0 = 0xd0       # u32 timestamp-ish (changes on re-calibration)
META_STAMP1 = 0xd4       # u32 = 60000 on initialised frames, 0 when warm
META_STAMP2 = 0xf8       # u32 ≈ 5410 (stable-ish across frames)
INIT_STAMP1 = 60000      # the value stamp1 takes on every initialised frame

# trailer-field offsets (trailer-relative)
TRAILER_COUNTER = 0x14   # u16 running frame counter (+1 per frame)
TRAILER_YMAX = 0x1a      # u8 luma max (0..255)
TRAILER_PLANEMAX = 0x1e  # u16 plane max
TRAILER_PLANEMIN = 0x20  # u16 plane min

# --- validity-gate tolerances (EAManager.handleFrame, 25 Dec) -----------------
ZERO_FRACTION_MAX = 0.02  # degenerate warm-up frames are ~66 % exact zeros
TRAILER_TOL = 64          # trailer plane min/max must match the measured
                          # plane within this many gray counts


class PayloadMeta:
    """Per-frame metadata parsed from a 33,792-byte container.

    Attributes: ``counter`` (u16 running frame counter), ``y_max`` (luma
    max), ``plane_max``/``plane_min`` (u16, as declared by the trailer),
    ``stamp0``/``stamp1``/``stamp2`` (metadata u32 stamps), and the
    ``looks_initialised`` property (``stamp1 == 60000``).
    """

    __slots__ = ('counter', 'y_max', 'plane_max', 'plane_min',
                 'stamp0', 'stamp1', 'stamp2')

    def __init__(self, counter, y_max, plane_max, plane_min,
                 stamp0, stamp1, stamp2):
        self.counter = counter
        self.y_max = y_max
        self.plane_max = plane_max
        self.plane_min = plane_min
        self.stamp0 = stamp0
        self.stamp1 = stamp1
        self.stamp2 = stamp2

    @property
    def looks_initialised(self):
        """True when metadata stamp1 == 60000 — false on the degenerate
        'camera not initialised' frames streamed right after a hot-plug."""
        return self.stamp1 == INIT_STAMP1

    def __repr__(self):
        return ('PayloadMeta(counter=%d yMax=%d plane=%d..%d '
                'stamps=%d/%d/%d)' % (self.counter, self.y_max,
                                      self.plane_min, self.plane_max,
                                      self.stamp0, self.stamp1, self.stamp2))


def parse(payload):
    """Return a ``PayloadMeta`` for ``payload`` bytes, or ``None`` when the
    payload is shorter than the full container.  Never raises."""
    if payload is None or len(payload) < CONTAINER:
        return None
    p = bytes(payload)
    t = TRAILER_OFF
    m = METADATA_OFF
    (counter,) = struct.unpack_from('<H', p, t + TRAILER_COUNTER)
    y_max = p[t + TRAILER_YMAX]
    (plane_max,) = struct.unpack_from('<H', p, t + TRAILER_PLANEMAX)
    (plane_min,) = struct.unpack_from('<H', p, t + TRAILER_PLANEMIN)
    (stamp0,) = struct.unpack_from('<I', p, m + META_STAMP0)
    (stamp1,) = struct.unpack_from('<I', p, m + META_STAMP1)
    (stamp2,) = struct.unpack_from('<I', p, m + META_STAMP2)
    return PayloadMeta(counter, y_max, plane_max, plane_min,
                       stamp0, stamp1, stamp2)


def plane_stats(plane):
    """Return ``(zero_fraction, vmin, vmax, mean)`` for a plane — a numpy
    u16 array (96x96 or flat) or raw bytes.  Never raises."""
    import numpy as np
    if isinstance(plane, (bytes, bytearray, memoryview)):
        plane = np.frombuffer(bytes(plane), dtype='<u2')
    g = np.asarray(plane)
    n = g.size
    if n == 0:
        return (1.0, 0, 0, 0.0)
    zeros = int(np.count_nonzero(g == 0))
    return (zeros / n, int(g.min()), int(g.max()), float(g.mean()))


def is_usable(plane, meta=None):
    """The iOS validity gate (``EAManager.handleFrame``): a frame is usable
    when the plane has ≤ 2 % exact zeros, max > min, and — when container
    metadata is available — initialised metadata plus a consistent trailer
    (declared plane min/max within ``TRAILER_TOL`` of the measured ones).

    ``meta=None`` means the compact live stream (no container): the
    zero-fraction + range checks still apply, and the gray-band sanity
    window in ``radiometric_io.plane_of`` is the first gate there.
    """
    zero_frac, vmin, vmax, _ = plane_stats(plane)
    if zero_frac > ZERO_FRACTION_MAX or vmax <= vmin:
        return False
    if meta is None:
        return True
    if not meta.looks_initialised:
        return False
    return (abs(meta.plane_max - vmax) <= TRAILER_TOL
            and abs(meta.plane_min - vmin) <= TRAILER_TOL)