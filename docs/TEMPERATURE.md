# Extracting absolute temperature from the GW192A flow

How the raw bytes coming off this camera become degrees Celsius, from the USB
descriptors up to the certified calibration layers.  Everything described here
was measured from the hardware itself and from the device's *own output*
(rendered frames and saved JPEG snapshots); no third-party code or binaries are
included with this project (see `LEGAL.md`).

![vendor palette](../assets/palette_thg.png)

---

## 1. Pipeline at a glance

```
USB iface 1 (class 0x0e / sub 0x02, bulk-IN ep 0x81)
   └─ transfers of 1002 B  =  2-B header (02 81) + 1000-B payload
        └─ frame = 67 full transfers + 1 partial 590-B transfer = 67724 B
             └─ payload[0:18432] = 96x96 little-endian u16 gray counts
                  └─ T^4 radiance balance  ->  absolute degC per pixel
                       └─ palette LUT (vendor palette or others) -> image + OSD
```

The UVC path (interface 0, what AVFoundation/ffmpeg/QuickTime see) carries
only a *colorized preview*; it carries **no** per-pixel radiometry (verified
empirically: correlation between UVC-decoded luma and the stored gray plane is
|r| <= 0.261).  All absolute temperatures come from the vendor bulk stream
below, or from the radiometric record embedded in the vendor app's JPEGs.

## 2. USB topology

| item | value |
|---|---|
| VID:PID | `37b4:0102` ("Camera"/"Camera", generic strings) |
| serial | per-unit serial string (descriptor index 3) |
| iface 0 | UVC video control, subclass 0x01, interrupt ep `0x83` |
| iface 1 | vendor interface, class `0x0e`, subclass `0x02`, bulk-IN ep `0x81`, maxpkt 512 |
| UVC | `bcdUVC = 0x0502`, `dwMaxPayloadTransferSize = 768`; 6 formats, 96-wide @ 25 fps |
| AVFoundation frame | 322 rows x 192 B (`2vuy`): rows 0-9 OSD, **144-239 main colorized image**, 240-299 gray previews, rest padding |

`system_profiler SPUSBDataType` shows the same ids on macOS.

## 3. macOS exclusivity and the plug-in race

After enumeration, macOS's `UVCAssistant` claims exclusive USB ownership of the
camera; a libusb `claim_interface` on interface 1 then fails with
`USBError(13, Access denied)`.  The working approach is a **plug-in race**:
arm N threads that poll for the device and attempt the claim, then unplug and
replug the camera; whichever thread claims interface 1 first owns the stream.

* The race is a coin toss per replug; thgmini re-arms automatically and retries.
* `claim_interface` can block *forever* inside IOKit on a marginal USB link;
  every claim therefore runs in a watchdog sub-thread (8 s timeout) and the
  race aborts after 12 hung claims.
* **Never kill `UVCAssistant` or any system process** to "free" the device —
  on this hardware that has been observed to freeze the whole machine
  (hard reboot required).  The race is the safe path; on Linux the interface
  can normally be claimed directly (a udev rule may be needed).

**Platform status:** the race described here is a **macOS-only** workaround.
On Linux the kernel's `uvcvideo` driver binds interface 0 only, so thgmini
claims interface 1 directly — no race, no replug (a udev rule, see
`udev/60-thgmini.rules`, is needed for permissions).  Everything else in this
document was verified on macOS; the Linux/Windows behaviour below is
theoretical and untested.
* Cables matter: extension cables and marginal ports cause half-enumeration
  and hung claims.  Plug the camera directly into the machine when possible.

## 4. Bulk frame layout (the radiometric source)

* Transfers arrive as 1002 B: a 2-byte header `02 81` followed by 1000 payload
  bytes.  At frame end the device emits one short transfer (590 B: 2-B header +
  588-B payload), so the frame period is `67*1002 + 590 = 67724 B`.
* `payload[0:18432]` of each frame is the **96x96 u16-LE gray plane** — the
  raw detector counts, i.e. the radiometric data.  The rest of the payload
  carries metadata chunks (also 1002-B framed).
* Sanity band for this family: gray means of a valid frame land roughly in
  3000-7000; thgmini validates every frame statistically before rendering.
* `capture_bulk.py` writes the raw capture; `tests/test_offline.py` round-trips
  a synthetic frame through the same header-stripping code.

## 5. The radiometric model: T^4 radiance balance

The device converts gray counts to temperature with a Stefan-Boltzmann
**radiance balance**:

```
lev = K(ta) - ((1 - eps)/eps) * (Kr(tr) - K(ta))          # background term, K^4
T   = (lev + slope * (gray - base))^(1/4) - 273.15       # object temperature, degC
```

with `K(t) = (t + 273.15)^4`, `ta` = ambient air temperature, `tr` = reflected
apparent temperature, `eps` = emissivity.  Only two scalars per calibration
layer are unknown (`slope`, `base`); they were fitted from anchor pairs
(gray count, temperature) taken from the vendor app's own saved record.

### 5.1 Two calibration layers (measured, not assumed)

The vendor app's **screen** and its **saved JPEG record** disagree on the same
scene (OSD showed Max 34.5 / Min 17.2 / Cen 19.6 while the JSON record in the
same file said 28.26 / 14.09 / 16.06).  Both layers were fitted:

| layer | slope | baseGray | eps | ta / refl | residuals |
|---|---|---|---|---|---|
| `record` (saved JSON) | 2.30215e6 | 5465.85 | 0.7454 | 18.5466 / 20.48 | rms 0.018 C (scene-A fit) |
| `display` (on-screen OSD) | 2.88085e6 | 5351.69 | 0.91 | 22.0528 / 20.48, 0.9 m | <= 0.024 C |

* Scene-A record anchors: gray 5609 -> 25.7228 C, 5455 -> 22.3641 C,
  5213 -> 16.7936 C.
* **Cross-scene certification (no refit)** against a second vendor JPEG
  (scene B): anchors 5313 -> 14.0902, 5394 -> 16.0563, 5955 -> 28.2624 give
  residuals +0.151 / +0.129 / +0.204 / +0.419 C.  End-to-end against a live
  capture of the same scene: <= ~0.4 C.
* thgmini defaults to the `display` layer (what the vendor app shows on screen)
  and offers `record` in the calibration selector.

### 5.2 Per-session baseline drift — why you must anchor

The gray **baseline shifts between power cycles** by ~250 counts
(≈ 6-7 C).  Absolute temperature is therefore only meaningful per session:

1. point the camera at something of known temperature (a person's face ~33-35 C
   works; ice water 0 C works even better),
2. read the vendor app's own number for that object in the same session,
3. feed it to `live_thermo.py --anchor-c <known C>`, which re-solves `baseGray`
   so the anchored pixel matches, then converts the whole plane.

Demo: with `--anchor-c 21.5` on a face scene, the face reads ~34 C, matching
the vendor app.  Without anchoring, cross-session absolute values are off by
the drift amount — this is a property of the hardware, not of this software.

## 6. The vendor JPEG record (second radiometric source)

The vendor app's saved JPEGs embed an NDMP container with segments id1..id6;
segment **id5** holds the same 96x96 u16-LE gray plane (body offset 90,
seglen 18908).  `decode_radiometric_jpg.py` extracts it and writes
`<file>.gray.png` + `<file>.T.npy`.  The id2 JSON carries the calibration
anchors (Min/Cent/Avg/Max gray->temperature pairs) plus env/refl/eps — that is
where the `record`-layer anchors in §5.1 come from.  The visible 1080x1080
image in those JPEGs is an interpolated *render* (the vendor's "IR enhance"
detail-enhanced view); the radiometric truth is still the 96x96 plane inside.

## 7. The vendor palette (extraction method)

The `thg` palette is not guessed: it was measured **pixel-exact from the
colour legend bar inside a THG Start JPEG snapshot** of this camera:

1. find the dark border rows of the rendered frame (rows where the whole row is
   near-black with a long dark run) — these bound the legend bar
   (y 83-125, x 285, length ~503 in that snapshot);
2. take the middle row, trim 4 px of black border at each end;
3. flip it (the bar is drawn hot->cold left->right);
4. resample to 256 entries (per-channel `np.interp`);
5. embed as base64 in `thgmini.py` (`THG_LUT_B64`) so the single-file app stays
   portable.

Measured endpoints: cold `[19, 16, 45]` (indigo), mid `[208, 67, 48]`,
hot `[234, 235, 229]` (near-white).  `tools/make_assets.py` regenerates
`assets/palette_thg.png` (strip + degC ticks through the display layer).
Because the bar belongs to the device's own rendered output, anyone owning the
camera can re-extract it; the embedded copy is a convenience, documented here
so its provenance is unambiguous.

## 8. "IR enhance" emulation (what it is, what it isn't)

The vendor's enhance behaviour is proprietary.
thgmini's `IR enhance` toggle is an **emulation** tuned against the vendor
JPEG: light denoise at sensor scale (`GaussianBlur(0.4)`) -> 4x Lanczos ->
`UnsharpMask(radius=2, percent=150, threshold=0)` -> bicubic to the view.
`threshold=0` is essential: any threshold erases the low-contrast facial
features before amplification.  The vendor's crispness comes mostly from a
crisp silhouette plus moderate internal contrast — their interior is actually
*softer* than the enhanced render; do not chase their laplacian-variance
number (it is inflated by OSD text and legend).

## 9. Tools and reproduction

| tool | purpose |
|---|---|
| `src/thgmini.py` | live GUI: race, decode, calibrate, palette, OSD, save JPG |
| `src/capture_bulk.py` | CLI race + raw bulk capture to `.bin` |
| `src/live_thermo.py` | offline decode of a capture: `--mode display\|record`, `--anchor-c T` |
| `src/decode_radiometric_jpg.py` | extract the gray plane from vendor JPEGs |
| `src/ta_model.py`, `src/certify.py` | anchor fits + cross-scene certification |
| `tools/probe_device.py` | descriptor dump + bulk-geometry probe for new models |
| `tests/test_offline.py` | hardware-free self-tests (LUT, frame strip, T^4 anchors, profiles) |

Example session decode (after a race capture to `/tmp/test.bin`):

```
python3 src/live_thermo.py /tmp/test.bin --mode display --anchor-c 21.5
```

## 10. Accuracy expectations and limitations

* Relative temperature within a session: excellent (model rms 0.018-0.024 C on
  anchors; plane noise dominates elsewhere).
* Absolute temperature: needs the per-session anchor (§5.2); expect ~0.3-0.5 C
  cross-scene agreement with the vendor app's record layer, better on the
  display layer when anchored to the app's own screen values.
* The UVC/AVFoundation path never yields radiometry — don't try to calibrate
  from QuickTime/ffmpeg frames.
* Gray-plane metadata chunks beyond the first 18432 bytes are undocumented;
  this project only uses the plane.
* Adding other camera models: see `DEVICES.md`.