#!/usr/bin/env python3
"""radiometric_io — radiometric JPEG encode/decode (stub).

Pure module, filled in by step 6 (Group D) of docs/ROADMAP.md.
Planned API (see docs/IMPLEMENTATION_PLAN.md §5, decision D2 = single-file
JPEG with an embedded APP2 segment, vendor-style):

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