# thgmini — project status report

**Last updated: 2026-12-22.** Living document — update whenever a milestone or
roadmap step completes, starts, or changes scope (see [AGENTS.md](../AGENTS.md)).
Roadmap reference: [ROADMAP.md](ROADMAP.md) · detail:
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Done

- **Roadmap step 0 — module refactor (2026-12-22, branch `dev`):** pure
  radiometry/palette logic extracted into `src/thermal.py` (MODELS, L_env,
  T4, make_lut, THG_LUT_B64, FRAME/W/H/PLANE), re-exported from
  `thgmini.py`; stub modules `measure.py`, `scenes.py`, `radiometric_io.py`
  added with planned APIs documented. Behavior-preserving; `test_offline.py`
  green throughout.
- **Roadmap step 1 — quick wins (2026-12-22, branch `dev`):** °F/K display
  units (`thermal.to_unit`/`fmt_t`, Units selector; all OSD/marker/legend
  temps go through `fmt_t`, math stays °C) + `white_hot`/`black_hot`/`arctic`
  palettes and palette inversion. New `tests/test_thermal.py` green.
  *Live GW192A smoke check still pending (render path verified offline on
  synthetic frames); blocked by the camera's UVC-video-mode enumeration — see
  HANDOVER 2026-12-22 (late).*
- **Hardware bring-out:** GW192A-class USB thermal camera; raw radiometric bulk
  streaming on macOS (plug-in race) and Linux (direct claim + udev rule);
  UVC negotiation, frame resync, stream-health diagnostics.
- **Radiometric calibration:** T⁴ radiance-balance model, `display`/`record`
  layers, per-session anchoring, cross-scene certification (≤0.42 °C margin) —
  see [TEMPERATURE.md](TEMPERATURE.md).
- **GUI (live viewer):** raw-plane rendering ~12.5 fps, vendor `thg` palette +
  ironbow/rainbow/grayscale, OSD Max/Min/Cen/Avg + crosshair spot, emissivity/
  ambient/reflected controls, auto + manual scale, rotation/mirror, IR enhance,
  legend bar, camera identity display, status LED/FPS.
- **Capture:** JPG save, MP4 recording (ffmpeg pipe), configurable save
  directory with persistence (`~/.thgmini.json`).
- **Extensibility:** device-profile system (`src/devices.py`) + `probe_device.py`
  for new models; offline self-tests (`tests/test_offline.py`).
- **Planning (2026-12-22):** gap analysis vs. major thermal apps
  ([GAP_ANALYSIS.md](GAP_ANALYSIS.md)), detailed implementation plan for groups
  A/B/C/D/F ([IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)), desirable-path
  roadmap ([ROADMAP.md](ROADMAP.md)), agent instructions ([AGENTS.md](../AGENTS.md)).
- **RE of vendor app (THG Start.app) — strings/symbol level complete (2026-12-22):**
  - App = **rebranded HIKMICRO Viewer** (`PM_HIKMICROViewer_AppCmp_iOS`); SDK =
    **`HCUSBSDK`** (Hikvision USB SDK).
  - **Transport:** UVC (libuvc, statically linked) + custom **ISUSB** protocol
    (`CommHead{...}` + login/AES handshake).
  - **Mode-switch commands identified:** `USB_THERMOMETRY_MODE` (**2032 get /
    2033 set**) = video↔radiometric; `THERMOMETRY_STREAM_ENCODE_PARAM`
    (**2129/2130**) = `stream_with_raw`, `image_mode`, `temp_range_idx`,
    `raw_upload_interval`; `USB_SET_VIDEO_PARAM` / `SetAllVideoParam`.
  - **Radiometric frame format:** NOT plain u16 plane — `Raw Data Info Header`
    + `ifr_raw_pack_header` (bit-packed, `occupyBits`/`validBits`, separate
    `tmDataLen` temperature segment, `gainVal`, possibly compressed).
  - **Root cause of 0-frames bug:** thgmini never sends mode commands; camera
    stays in **UVC video** (YUY2/NV12) → `plane_of()` rejects payload. Even in
    radiometric mode, thgmini's frame parser assumption is wrong (bit-packed,
    not plain u16).
- **Radare2 disassembly (2026-12-22) — UVC/ISUSB wire protocol recovered:**
  - **VC_EXT_UNIT** (iface 0): Unit ID 10 (0x0a), GUID `41769ea2-04de-e347-8b2b-f4341aff003b`.
  - **UVC control transfer params** (from `DoControlDataSyncDetached` log):
    `byRequestType`, `byRequest` (SET_CUR=0x01/GET_CUR=0x81), `wValue=(selector<<8)`, `Sub-function` (Unit ID in low byte), `wIndex=(iface<<8)|unit`.
  - **ISUSB `CommHead`**: `wHeadLen, byHeadVersion, dwLength, dwCommand, dwDataLen, dwUserID, dwSessionID, byNumOfTransData`; `dwCommand` = tagUSB_* cmd ID.
  - **Login handshake**: `INTER_AES_KEY_REQ` → `INTER_LOGIN_INFO` → `INTER_ENCRYPT_AND_CHKSUM`.

## To do

Implementation of the roadmap, in order (steps 0–1 done on branch `dev`
as of 2026-12-22):

- [x] **Step 0** — module refactor: `thermal.py`, `measure.py`, `scenes.py`,
      `radiometric_io.py` (plan §1). *Gate: D1 confirmed — done 2026-12-22.*
- [x] **Step 1** — quick wins: °F/K units (C.7), extra palettes + inversion (C.1).
      *Done 2026-12-22; live smoke check **blocked** — the GW192A currently
      enumerates in UVC **video** mode (YUY2/NV12), so `Live` gets no decodable
      radiometric plane. Diagnosis in [HANDOVER.md](HANDOVER.md) (2026-12-22
      late entry). Diagnostic aid `tools/boot_listener.py` added (uncommitted).*
- [ ] **Step 2** — measurement tools: spots/box/line/delta, drag interaction,
      results table, local params, presets (A.1–A.7). *Core value step.*
- [ ] **Step 3** — alarms: above/below per tool, visual + beep (B).
- [ ] **Step 4** — display toolset: Span & Level, threshold mode, isotherms,
      histogram, scene presets (C.2–C.6).
- [ ] **Step 5** — advanced radiometry: emissivity material table, atmospheric
      τ + IR-window compensation (F). *Parallel track; regression-guarded.*
- [ ] **Step 6** — capture & review: radiometric JPEG save, gallery, re-edit,
      basic annotations, watermark (D.1–D.6). *Gate: D2 confirmed.*

**Active blocker (must clear before step-1 live smoke / step 2):**

- [ ] **Implement GW192A mode switch + radiometric frame parser** (from radare2 findings):
  1. Create `src/usb_protocol.py` — `ISUSBCommHead` pack/unpack, `build_thermometry_mode_set()`, `build_stream_encode_param()`, `parse_ifr_raw_pack_header()` (bit-packing + temp segment).
  2. Extend `src/devices.py` — `set_thermometry_mode(dev, mode)` + `set_stream_encode_param(dev, params)` via pyusb `ctrl_transfer` on VC_EXT_UNIT (iface 0, unit 10): `bmRequestType=0x21`, `bRequest=0x01`, `wValue=(0x01<<8)`, `wIndex=(1<<8)|0x0a`.
  3. Modify `src/thgmini.py` `Live._connect_direct` — send mode switch after claiming iface 1, before streaming.
  4. Update `src/radiometric_io.py` — replace `strip_headers`/`plane_of` with `ifr_raw_pack_header` parser.
  5. Test on live camera (re-plug, re-arm `tools/boot_listener.py` with >60 s patience).

## To be done

Deferred by decision or optional — not scheduled:

- **Group E — reporting & data export** (CSV/JSON/Excel export, PDF reports,
  temporal plots): deferred 2026-12-22.
- **Group G — platform & device** (Windows validation, mobile app, full
  settings persistence, i18n, firmware updates, more calibrated models):
  deferred 2026-12-22. Only the minimal persistence needed by A/C/D/F is
  included in those steps.
- **Step 7 (optional stretch)** — radiometric-video sidecar `.npz`, time-lapse
  (D.7–D.8): only after step 6; full radiometric video container out of scope.
- **Pending decisions:** D2 radiometric format (embedded `APP2` segment vs.
  sidecar `*.json`+`*.bin`) — confirm before step 6; D3 annotation scope
  (basic) and D5 isotherm approach (numpy) assumed unless overridden.