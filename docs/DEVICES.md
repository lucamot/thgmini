# Adding another camera model

thgmini is driven by **device profiles** (`src/devices.py`).  A profile is a
plain dataclass describing everything the software needs; adding a model should
be a few lines plus measurements, not a rewrite.

## Profile schema

| field | meaning |
|---|---|
| `name` | marketing/model name shown in the UI |
| `vid`, `pid` | USB vendor/product id (exact match key) |
| `iface` | vendor interface number to claim (GW192A: 1) |
| `bulk_ep` | bulk-IN endpoint of that interface (GW192A: 0x81) |
| `frame_size` | bytes per radiometric frame on the wire (GW192A: 67724) |
| `plane_off` | offset of the gray plane inside the frame payload (GW192A: 0) |
| `plane_shape` | (rows, cols) of the radiometric plane (GW192A: 96x96) |
| `plane_dtype` | element dtype (GW192A: `<u2`) |
| `uvc_rows` | rows of the UVC 322x192 frame with the colorized main image |
| `calib` | `{'display': (slope, base), 'record': (slope, base)}` |
| `notes` | anything else a contributor measured |

Matching order: exact `(vid, pid)` first; otherwise any device exposing a
video-class interface (0x0e) with subclass 0x02 gets the first profile's
layout as a **guess**, and the UI says "layout guessed" so nobody mistakes it
for a certified match.

## Procedure for a model you don't own

1. **Descriptors**: plug the camera in, run
   `python3 tools/probe_device.py`.  Record VID:PID, interface classes,
   endpoints, string descriptors.  If the id matches a profile you're done —
   just test it.
2. **Bulk geometry**: run `python3 tools/probe_device.py --capture-sec 5
   --out p.bin`.  On macOS this wins the plug-in race (same as thgmini); on
   Linux the interface claims directly (needs `udev/60-thgmini.rules` for
   permissions).  The probe reports the
   transfer size,
   infers the frame size and plane statistics, and prints a draft
   `DeviceProfile(...)` literal.  If the inference misses, inspect `p.bin`
   manually: the gray plane is a repeating block of `rows*cols*2` bytes whose
   values sit in a sane detector band (~3000-7000 for this family).
3. **Plane sanity**: decode one frame and check the image looks like a thermal
   picture (not noise, not offset rows).  `src/decode_live_bulk.py` shows the
   layout it expects for GW192A.
4. **Calibration layers**: with the vendor app installed on *some* device of
   that model, capture a vendor JPEG snapshot and a raw bulk capture of the
   *same scene*, then:
   * extract the plane from the JPEG (`src/decode_radiometric_jpg.py`) and its
     JSON anchors (Min/Cent/Avg/Max gray->C pairs) — that's the `record`
     layer; fit `slope`, `base` from >= 2 anchors (`src/ta_model.py` shows the
     fit);
   * read the vendor app's on-screen OSD numbers for the same scene; fit the
     `display` layer against the live capture;
   * certify cross-scene with a second JPEG (no refit), like
     `src/certify.py` does for GW192A.
5. **Per-session drift check**: power-cycle and re-measure one anchor; record
   the gray baseline shift in `notes` so users know whether `--anchor-c` is
   mandatory (on GW192A it is: ~250 counts between power cycles).
6. **Send a PR** with the new profile entry, the measured constants, and the
   certification numbers.  No third-party binaries or user captures in the PR —
   measurements and code only (see `LEGAL.md`).

## What is *not* per-device

The T^4 radiance-balance *structure* (`docs/TEMPERATURE.md` §5) and the
vendor-palette *extraction method* (§7) are family-wide; only the scalars
(`slope`, `base`, eps/ta defaults) and the geometry are per-model.