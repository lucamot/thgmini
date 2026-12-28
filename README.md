# thgmini

A small, open live-viewer for the GOYOJO/THG **GW192A**-class USB thermal
camera — and, more importantly, an open, documented path to **absolute
per-pixel temperature** from its raw USB flow, including the calibration
model, the vendor palette and the plug-in race needed on macOS.

![thgmini live UI while streaming](assets/ui_live.png)

*The rehauls UI with a synthetic radiometric frame: modern-light
Adwaita-style theme — slim header bar (status LED, alarm banner, connect /
stop), a canvas-centric stage with the results table and legend, and a
tabbed inspector (Image / Radiometry / Tools / Alarms / Capture).*

![vendor palette](assets/palette_thg.png)

*The `thg` palette, measured pixel-exact from the device's own rendered
legend bar (cold indigo → violet → red → orange → yellow → white-hot).*

## What it does

* Live preview rendered from the **raw 96×96 radiometric plane** (not the
  colorized UVC preview), ~12.5 fps.
* **Absolute temperatures** per pixel via a T⁴ radiance-balance model with two
  calibrated layers (`display` = what the vendor app shows, `record` = what
  its saved JPEGs store) and per-session anchoring (`--anchor-c`).
* Vendor palette (`thg`, default) + ironbow / rainbow / grayscale.
* OSD with Max/Min/Cen/Avg and crosshair spot markers, all labelled in °C.
* Emissivity / ambient / reflected-temperature controls, auto-scale,
  rotation (0/90/180/270°), horizontal & vertical mirror.
* "IR enhance": an open emulation of the vendor's detail-enhanced render,
  tuned against the vendor's own JPEGs.
* Save the current frame as JPG; optional lateral color/temperature legend.
* **Configurable save directory** for JPGs and MP4s (Capture section →
  *Save files to* + *Browse…*; remembered in `~/.thgmini.json`).  Every save
  reports the full path in the status line.
* **Record the live view to MP4** (Capture section → *Record video*; pipes the
  rendered frames to ffmpeg — needs `ffmpeg` on PATH; clip lands in
  `~/Downloads`).
* Shows the **connected camera's identity** (model profile, VID:PID, serial)
  in the header / status line.
* **Modern-light UI** (Adwaita-style): slim header bar, canvas-centric stage
  and a tabbed inspector.  Uses `ttkthemes` (arc theme) when installed and
  falls back to `clam` otherwise — no hard dependency.

## Supported cameras

| model | VID:PID | status |
|---|---|---|
| GOYOJO/THG GW192A | `37b4:0102` | tested, calibrated |
| other models of the family | — | supported via device profiles; see [docs/DEVICES.md](docs/DEVICES.md) |

Unknown devices that expose the family's vendor-interface signature are tried
with the GW192A layout and flagged "layout guessed" in the UI.

## Quick start

```
python3 -m venv .venv && .venv/bin/pip install numpy pillow pyusb
# optional, only for video recording: ffmpeg on PATH (brew install ffmpeg / apt install ffmpeg)
# optional, only for the modern theme: pip install ttkthemes (falls back to clam)
# libusb from the system package (macOS: brew install libusb;
# Linux: apt install libusb-1.0-0)
# Linux only: grant access to the camera (then replug it):
#   sudo cp udev/60-thgmini.rules /etc/udev/rules.d/
#   sudo udevadm control --reload
.venv/bin/python src/thgmini.py
```

### Platform support

The plug-in race, calibration and frame layout were developed and verified on
**macOS** (Apple Silicon, macOS 27, Python 3.15).  **Linux** is supported via
a direct-claim path — the kernel's UVC driver binds only interface 0, so the
vendor interface can be claimed without any race (see below); it needs the
udev rule for permissions.  Windows would first need a WinUSB/libusb driver
bound to the interface and is untested.  Bug reports and measurements from
other platforms are welcome (see [docs/DEVICES.md](docs/DEVICES.md)).

### Connecting on macOS (the plug-in race)

After enumeration macOS hands the camera to its system UVC component, so the
vendor interface must be won at plug-in time:

1. click **Connect camera** (status goes yellow, "armed"),
2. unplug the camera, wait ~2 s, plug it back in **directly into the
   machine** (extension cables cause half-enumeration and hung claims),
3. within a few seconds one racer thread claims the interface → status green,
   frames streaming, and the camera ID line appears.

It is a coin toss per replug; the app re-arms automatically. **Never kill
system processes (e.g. UVCAssistant) to “free” the device** — on this
hardware that has been observed to freeze the machine.

### Connecting on Linux (direct claim, no race)

The kernel's `uvcvideo` driver binds only interface 0, so interface 1 is free
and thgmini claims it directly — **plug the camera in, click Connect camera,
no replug needed**.  Two prerequisites:

1. `libusb-1.0-0` installed (`apt install libusb-1.0-0`);
2. a udev rule so your user may open the device (one-time):
   ```
   sudo cp udev/60-thgmini.rules /etc/udev/rules.d/
   sudo udevadm control --reload
   ```
   then replug the camera.  Without it the app reports
   *permission denied* instead of streaming.  Keep the rule's file number
   below 73 (see the comment inside it) — later-numbered rules set the
   `uaccess` tag after systemd's ACL builtin has already run, and the
   camera silently gets no ACL.

The device briefly re-enumerates right after plug-in (it first appears as
`37b4:0106` “Thermal Imager”, then as `37b4:0102`); the app waits for the
right mode to settle before claiming.

### Absolute temperature

Within a session the gray baseline drifts (~250 counts ≈ 6-7 °C on GW192A),
so absolute values need one anchor per session: point at something of known
temperature, read the vendor app's number for it, and pass it with
`--anchor-c` (GUI: calibration selector + ambient/emissivity controls).
Full derivation, certification numbers and limitations:
[docs/TEMPERATURE.md](docs/TEMPERATURE.md).

## Repository layout

```
src/        thgmini.py (GUI), devices.py (profiles), capture/decode tools
tools/      probe_device.py (new-model probe), make_assets.py, make_icons.py
tests/      test_offline.py (hardware-free self-tests)
docs/       TEMPERATURE.md, DEVICES.md, LEGAL.md
assets/     palette_thg.png, icons/ (app icon: png sizes, .ico, .icns)
udev/       60-thgmini.rules (Linux device-permission rule)
```

Run the self-tests (no camera needed):

```
.venv/bin/python tests/test_offline.py
```

## Legal

This project publishes original code and measurements taken from the hardware
and the device's own output; no third-party proprietary code, binaries or
user captures are included.  See [docs/LEGAL.md](docs/LEGAL.md).
All product and company names are used nominatively; trademarks belong to
their owners.  Thermal readings are indicative only — not medical or
safety-grade.

## License

MIT — see [LICENSE](LICENSE).