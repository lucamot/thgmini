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

Radiometric JPEG encode/decode (implemented — MCP M3; D2 = single-file JPEG
with an embedded APP2 segment, vendor-style; roadmap step 6 / Group D adds
the gallery UI + annotations on top):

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
import os

import numpy as np

import payload_meta
from thermal import FRAME, W, H, PLANE, T4, L_env, MODELS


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
    HDRS = (b'\x02\x80', b'\x02\x81')        # live header toggles 0x80/0x81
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

    def _hdr(self, buf: bytes, i: int) -> bool:
        """A valid transfer header at offset i (0x02 0x80 or 0x02 0x81)."""
        return buf[i:i + 2] in self.HDRS

    def _find_start(self, lo):
        """First validated frame start at offset >= lo.

        A candidate must carry a valid transfer-header magic, the header grid
        at +1002/+2004 (kills random magics in the payload/gap regions), and
        decode through the gray-band gate.  A mid-frame candidate sitting
        exactly on a block boundary could in principle pass all three, but
        that can only happen for the first frame after a mid-stream connect;
        stride learning then self-heals within a frame or two (the old
        0..64-B shift scan had the same residual risk).  Returns
        ``(offset, plane)`` or ``(-1, None)``; never raises.  """
        buf = self.buf
        pos = lo
        while True:
            idx0 = buf.find(b'\x02\x80', pos)
            idx1 = buf.find(b'\x02\x81', pos)
            cands = [i for i in (idx0, idx1) if i >= 0]
            if not cands or min(cands) + self.DECODE_MIN > len(buf):
                return -1, None
            idx = min(cands)
            if (self._hdr(buf, idx + self.BLOCK)
                    and self._hdr(buf, idx + 2 * self.BLOCK)):
                g = decode_frame(bytes(buf[idx:idx + FRAME]))
                if g is not None:
                    return idx, g
            pos = idx + 1

# ---------------------------------------------------------- radiometric JPEG
# D2 (docs/IMPLEMENTATION_PLAN.md §5): one portable file — a normal viewable
# grayscale JPEG whose APP2 segment (inserted right after SOI, vendor NDMP
# style) carries a JSON meta header + the raw 96x96 u16-LE gray plane.
# Payload < 64 KB, so a single marker segment suffices.

ENC_MAGIC = b'THMGRAD1'          # payload tag: ours, not the vendor NDMP's


def _app2(payload: bytes) -> bytes:
    """FFE2 marker + 16-bit segment length (incl. the length bytes) + payload."""
    return b'\xff\xe2' + (len(payload) + 2).to_bytes(2, 'big') + payload


def encode(plane_u16, meta: dict, annotate=None) -> bytes:
    """Viewable grayscale JPEG of `plane_u16` + embedded APP2 (meta + plane).

    `meta` is stored verbatim as JSON (calibration slope/base, eps/ta/refl,
    palette, unit, timestamp, camera ids, annotations — the caller decides
    the schema); the raw plane follows it so decode() is lossless.
    `annotate` is an optional baked-in text label (D.5 basic).
    """
    import io
    import json
    from PIL import Image, ImageDraw
    plane = np.asarray(plane_u16, dtype='<u2')
    lo, hi = int(plane.min()), int(plane.max())
    view = ((plane.astype(float) - lo) / max(hi - lo, 1)
            * 255).astype(np.uint8)
    img = Image.fromarray(view)
    if annotate:
        img = img.convert('RGB')          # L-mode can't take RGB ink
        d = ImageDraw.Draw(img)
        d.text((6, img.height - 18), str(annotate), fill=(255, 255, 0),
               stroke_width=1, stroke_fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=92)
    jpeg = buf.getvalue()
    js = json.dumps(meta, sort_keys=True).encode('utf-8')
    payload = (ENC_MAGIC + len(js).to_bytes(4, 'big') + js
               + plane.reshape(-1).tobytes())
    return jpeg[:2] + _app2(payload) + jpeg[2:]


def _find_app2(blob: bytes) -> int:
    """Offset of our APP2 payload (the magic right after marker+length), or -1."""
    off = 0
    while True:
        off = blob.find(b'\xff\xe2', off)
        if off < 0:
            return -1
        if blob[off + 4:off + 4 + len(ENC_MAGIC)] == ENC_MAGIC:
            return off + 4
        off += 2


def decode(path: str):
    """`(plane_u16, meta)` from a radiometric JPEG; `(None, None)` for plain
    ones (no APP2 with our magic).  Never raises on a missing/odd segment."""
    import json
    with open(path, 'rb') as f:
        blob = f.read()
    i = _find_app2(blob)
    if i < 0:
        return None, None
    m = len(ENC_MAGIC)
    n = int.from_bytes(blob[i + m:i + m + 4], 'big')
    js = blob[i + m + 4:i + m + 4 + n]
    rest = blob[i + m + 4 + n:]
    if len(rest) < PLANE:
        return None, None
    plane = np.frombuffer(rest[:PLANE], '<u2').reshape(H, W).copy()
    return plane, json.loads(js.decode('utf-8'))


def is_radiometric(path: str) -> bool:
    """Cheap probe: our APP2 magic lives right after SOI, so a 1 KiB read is
    enough (gallery listings stat + probe without a full decode)."""
    with open(path, 'rb') as f:
        head = f.read(1024)
    return _find_app2(head) >= 0


def T_from(plane, meta: dict):
    """°C plane from a stored plane + meta (the calibration it was saved
    with — re-editing is lossless in temperature terms)."""
    slope = meta.get('slope')
    b = meta.get('b')
    if slope is None or b is None:
        slope, b = MODELS.get(meta.get('calib', 'display'), MODELS['display'])
    return T4(np.asarray(plane, dtype=float), slope, b,
              L_env(meta.get('ta', 22.0528), meta.get('refl', 20.48),
                    meta.get('eps', 0.91)))


def list_gallery(dirpath: str):
    """Gallery entries for the save dir: dicts with name/path/mtime/size/
    radiometric, newest-first (the names carry a %Y%m%d_%H%M%S timestamp)."""
    out = []
    for name in sorted(os.listdir(dirpath), reverse=True):
        if not name.lower().endswith(('.jpg', '.jpeg')):
            continue
        p = os.path.join(dirpath, name)
        st = os.stat(p)
        out.append({'name': name, 'path': p, 'mtime': st.st_mtime,
                    'size': st.st_size, 'radiometric': is_radiometric(p)})
    return out
