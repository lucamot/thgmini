#!/usr/bin/env python3
"""radiometric_io — radiometric data I/O.

Live-frame decoding (implemented — mode-switch Phase 4, docs/MODE_SWITCH_PLAN.md):

  decode_frame(chunk) -> plane_u16 | None
      Decode one raw radiometric bulk chunk (as read from ep 0x81) into a 96x96
      u16 gray plane.  Strips the 2-byte-per-1002-B UVC transfer headers, then
      gates on the gray-band sanity window — which also rejects video-mode and
      corrupted payloads.  Returns None for anything that is not a valid
      radiometric plane; never raises.  `strip_headers` and `plane_of` are
      exposed too, so the live read loop can resync and the gray-band test can
      act as the fallback discriminator.

      Wire layout (verified empirically on the live GW192A in Phase 0): every
      1002 bytes is a 2-byte transfer header (observed ``02 81``) followed by
      1000 bytes of payload; the 96x96 u16-LE gray plane is the first 18432
      bytes of the stripped payload.  NOTE: MODE_SWITCH_PLAN.md originally
      proposed parsing a bit-packed ``ifr_raw_pack_header`` here (from iOS-app
      RE strings), but live probing showed a plain u16 plane — see HANDOVER.

  FrameScanner (Phase 5 read-loop fix) — stride-agnostic live frame scanner:
      finds frame starts (header magic + grid check + decode gate), learns the
      stride from the wire, and emits one plane per stride in steady state.
      The live stride (19242 B, sometimes 38484 B) differs from FRAME (67724
      B, the capture-file layout constant), which is what the old fixed-window
      read loop got wrong; see HANDOVER 2026-12-23 (Phase 5 fix).

Radiometric JPEG encode/decode (stub — filled in by step 6, Group D of
docs/ROADMAP.md).  Planned API (docs/IMPLEMENTATION_PLAN.md §5, decision D2 =
single-file JPEG with an embedded APP2 segment, vendor-style):

  encode(plane_u16, meta) -> bytes
      JPEG (via PIL) with an APP2 segment inserted right after SOI carrying a
      small JSON header (version, plane shape/dtype, calibration slope/base,
      eps/ta/refl, palette, unit, timestamp, camera ids, annotations) plus the
      raw 96x96 u16 LE gray plane.  Pure-Python marker writer; payload < 64 KB
      so one segment suffices.
  decode(path) -> (plane_u16, meta)
      Segment-scanning reader, generalized from src/decode_radiometric_jpg.py.
  T_from(plane, meta) -> °C array   (applies thermal.T4 with stored calib)
  list_gallery(dir) -> metadata + thumbnail paths
  Annotation helpers (D3 basic: text / rect / arrow overlays).
"""
import numpy as np

import payload_meta
from thermal import FRAME, W, H, PLANE


def strip_headers(fr):
    """Drop the 2-byte UVC transfer header that starts every 1002-byte block.

    `fr` may span more (or less) than one frame; a trailing partial block is
    kept, matching the live wire layout.  Pure bytes -> bytes.
    """
    return b''.join(fr[k * 1002 + 2:k * 1002 + 1002]
                    for k in range(FRAME // 1002 + 1) if k * 1002 + 2 <= len(fr))


def plane_of(pay):
    """Interpret the first PLANE bytes of a stripped payload as a 96x96 u16
    gray plane, gated by the gray-band sanity window (mean 3000-7000,
    min > 1000, max < 7500) that rejects video-mode / corrupted payloads.
    Returns None when the input is too short or fails the window."""
    if len(pay) < PLANE:
        return None
    g = np.frombuffer(pay[:PLANE], '<u2')
    if 3000 < g.mean() < 7000 and g.min() > 1000 and g.max() < 7500:
        return g.reshape(H, W)
    return None


def decode_frame(chunk):
    """Decode one raw radiometric bulk chunk into a 96x96 u16 gray plane, or
    None if it is not a valid radiometric frame.  Never raises: malformed,
    truncated and video-mode payloads all return None."""
    return plane_of(strip_headers(chunk))


# ---------------------------------------------------------------- live scanner

class FrameScanner:
    """Stride-agnostic live frame scanner for the read loop.

    The GW192A's live radiometric stride is 19242 B — *not* the FRAME (67724
    B) capture-file layout constant — so a fixed-window loop drifts past its
    resync window and spins on ``del buf[:2]`` (~7.3 s/frame; see HANDOVER
    2026-12-23 Phase 5).  This scanner instead:

    1. finds frame starts by transfer-header magic (``02 81``) + a 3-block
       header-grid check (kills mid-frame false positives) + the gray-band
       decode gate;
    2. learns the stride from two consecutive starts;
    3. runs a cheap steady state: decode one stride-sized window per frame.

    Any constant stride works (19242 B live, 67724 B capture layout); a broken
    stride (mode change, corruption) drops back to a rescan, so it self-heals.
    When the stream carries the full 33,792-B container (rich/committed
    state), the last emitted frame's container metadata (frame counter,
    trailer plane min/max — see payload_meta.py, ported from the iOS app)
    is exposed as ``FrameScanner.last_meta`` for diagnostics; the compact
    live stride leaves it None.
    Pure logic — no USB, no GUI — exercised offline by
    tests/test_radiometric_io.py.

    Usage::

        sc = FrameScanner()
        for plane in sc.feed(chunk):      # planes, as they complete
            ...
    """

    MAGIC = b'\x02\x81'                   # 2-B UVC transfer header
    BLOCK = 1002                         # header + payload block size
    # raw bytes a candidate start needs before it can decode: the 96x96 u16
    # plane (PLANE B of stripped payload) needs ceil(PLANE/1000) full blocks
    DECODE_MIN = (PLANE + 999) // 1000 * 1002      # = 19 * 1002 = 19038
    MAX_BUF = 2 * 1024 * 1024           # cap on an undecodable backlog

    def __init__(self):
        self.buf = bytearray()
        self.stride = None      # learned frame stride; None until two starts
        self._learn = False     # True: frame emitted at 0, hunting the next start
        # PayloadMeta of the last emitted frame, when the stream carries the
        # full 33,792-B container (rich/committed state; the compact 19,242-B
        # live stream carries no container and leaves this None).  Diagnostic
        # only — the frame counter / trailer fields from payload_meta.
        self.last_meta = None

    def reset(self):
        self.buf.clear()
        self.stride = None
        self._learn = False
        self.last_meta = None

    def feed(self, data):
        """Append raw ep-0x81 bytes; return the list of planes completed."""
        self.buf += bytes(data)
        out = []
        while True:
            if self.stride is not None and not self._learn:
                if len(self.buf) >= self.stride:
                    win = bytes(self.buf[:self.stride])
                    g = decode_frame(win)
                    if g is not None:
                        out.append(g)
                        if self.stride >= payload_meta.CONTAINER:
                            # Rich stream: the frame may carry the full
                            # container — expose its metadata for diagnostics.
                            self.last_meta = payload_meta.parse(
                                strip_headers(win))
                        del self.buf[:self.stride]
                        continue
                    self.stride = None    # stride broke (mode change / noise)
                else:
                    break                 # waiting for a full frame
            if self._learn:
                j, _ = self._find_start(self.DECODE_MIN)
                if j < 0:
                    break                 # not enough stream data yet
                self.stride = j
                self._learn = False
                del self.buf[:j]
                continue
            j, g = self._find_start(0)
            if j < 0:
                if len(self.buf) > self.MAX_BUF:   # video-mode stream: bound it
                    del self.buf[:len(self.buf) - self.DECODE_MIN]
                break
            del self.buf[:j]
            out.append(g)
            self._learn = True
        return out

    def _find_start(self, lo):
        """First validated frame start at offset >= lo.

        A candidate must carry the transfer-header magic, the header grid at
        +1002/+2004 (kills random magics in the payload/gap regions), and
        decode through the gray-band gate.  A mid-frame candidate sitting
        exactly on a block boundary could in principle pass all three, but
        that can only happen for the first frame after a mid-stream connect;
        stride learning then self-heals within a frame or two (the old
        0..64-B shift scan had the same residual risk).  Returns
        ``(offset, plane)`` or ``(-1, None)``; never raises.  """
        buf = self.buf
        pos = lo
        while True:
            idx = buf.find(self.MAGIC, pos)
            if idx < 0 or idx + self.DECODE_MIN > len(buf):
                return -1, None
            if (buf[idx + self.BLOCK:idx + self.BLOCK + 2] == self.MAGIC
                    and buf[idx + 2 * self.BLOCK:idx + 2 * self.BLOCK + 2]
                    == self.MAGIC):
                g = decode_frame(bytes(buf[idx:idx + FRAME]))
                if g is not None:
                    return idx, g
            pos = idx + 1