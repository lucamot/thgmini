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