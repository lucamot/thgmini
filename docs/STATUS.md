# thgmini — project status report

**Last updated: 2026-12-28.** Living document — update whenever a milestone or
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
- **Roadmap step 2 — measurement tools (2026-12-23, branch
  `feat/measure-tools`):** group A.1–A.7 landed. Pure `src/measure.py`
  model (spot/box/line/delta/hot/cold tools, sensor-coordinate geometry via
  `map_pos`/`unmap_pos`, per-tool eps/ta/refl overrides = A.6, JSON presets =
  A.7, `AlarmConfig`/`check_alarms` pre-wired for step 3); GUI Tools panel +
  canvas drag interaction + results table with alarm column + preset
  save/apply/delete; `thermal.fmt_dt` for ΔT formatting. New
  `tests/test_measure.py` + `tools/smoke_measure_gui.py` (synthetic GUI
  smoke) + `tools/live_tool_check.py` (real camera: 4 tool values match the
  OSD EMA plane exactly). All seven suites green; live GUI smoke 300 frames.
  See HANDOVER 2026-12-23 (step 2).
- **Roadmap step 3 — alarms (2026-12-23, branch `feat/alarms`):** group
  B.1–B.4 landed. `AlarmConfig.retrigger_s` (sustained-trip re-buzz interval,
  caller-injected `now`, default 0 = pure edge); GUI **Alarms** section —
  global beep toggle + re-buzz gap (persisted as `alarm_bell`/
  `alarm_retrigger`), per-tool enable + ≥/≤ limit rows; feedback = beep on
  rising edge, red/blue results-table tags + armed-limit alarm cell, camera
  banner, alarm-coloured overlays/halo on canvas. New tests
  (`test_alarm_retrigger`, `test_delta_alarm`); GUI smoke + live check
  extended with alarm phases. All seven suites green; **live-verified on the
  GW192A: fires on rising edge, re-buzzes while tripped, clears/re-arms**.
  See HANDOVER 2026-12-23 (step 3).
- **Streaming-handling port from the iOS app (2026-12-28, branch
  `feat/stream-port`):** the GW192A streaming advances proven in
  `thgmini_ios` are ported into the Python/tkinter app —
  `src/stream_watchdog.py` (pure stall detector + soft/full-restart/give-up
  recovery ladder, iOS-mirrored offline tests), `src/payload_meta.py` (the
  verified 33,792-B container layout + frame validity gate),
  `FrameScanner.last_meta` (container frame-counter metadata on rich
  streams), and `Live` read-loop integration (watchdog-driven recovery
  instead of dying on the first stall/read error; live-verified: 14 s smoke,
  ~12.5 fps, container counters visible).  See HANDOVER 2026-12-28.
- **MCP server plan (2026-12-29, branch `docs/mcp-plan`):**
  [docs/MCP_PLAN.md](MCP_PLAN.md) — standalone headless MCP server (stdio,
  official `mcp` SDK as an optional extra) exposing the full technician
  surface (connect/identify, calibrate/anchor, snapshot/stats/sampling,
  measurement tools, alarms, capture/review) over the already-refactored
  modules. Milestones M0–M4 with exits, tests and guardrails.
- **MCP M0 — session + server skeleton (2026-12-29, branch
  `docs/mcp-plan`):** `src/session.py` (headless `Session`: camera
  list/connect/status/disconnect/set_mode; the macOS race and Linux direct
  claim are reused by *composing* `Live` — no extraction needed) +
  `src/mcp_server.py` (official `mcp` SDK 2.x `MCPServer`, stdio, tools
  registered over one Session; `mcp` stays optional via
  `requirements-mcp.txt`). `Live` now exposes its claimed handle
  (`self.dev`) — the only change to existing code. `tests/test_mcp.py`
  (fake USB bus + full MCP tool registry) green; live GW192A smoke OK.
- **MCP M1 — radiometry & imaging tools (2026-12-29, branch
  `docs/mcp-plan`):** `Session` M1 surface (`set_calibration`,
  `set_calib_layer`, `anchor` — `--anchor-c` re-basing, `set_unit`,
  `set_display`, `frame_stats`, `sample_point`/`sample_region`) + headless
  render path (`render_image`/`snapshot_png` mirroring `App.render`, legend
  composited into the PNG); MCP tools registered incl. `snapshot` as an
  image content block. `tests/test_mcp.py` +6 tests; live GW192A smoke
  (anchor → 29.97 °C, °F units, ironbow snapshot visually verified).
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
- **Phase 0 empirical probing — mode-switch mechanism found (2026-12-23, branch
  `feat/mode-switch`):** on the live GW192A the video↔radiometric switch is a
  **plain UVC control transfer, not ISUSB/login/AES**. A 34-byte "probe blob" on
  a UVC extension unit (`wIndex=1`, selector in `wValue` high byte) carries the
  mode in **bytes [2:4]** (`01 03`=radiometric, `02 02`=video); read via
  `GET_CUR(0xA1,0x81,0x0100,1,48)`, set via read-modify-write
  `SET_CUR(0x21,0x01,0x0100,1,blob)`. Radiometric direction is clean and decodes
  through `T4`/`L_env` to real temps (verified 22.4 °C). Video direction
  re-enumerates the device. The handover's `wIndex=(1<<8)|0x0a` addressing and
  "ISUSB 2033" assumption are corrected (see HANDOVER 2026-12-23 empirical).
  No product code yet; `tools/probe_mode.py` added.

- **UI rehaul (2026-12-28, branch `feat/ui-rehaul`):** modern-light,
  Adwaita-style GUI. New `src/theme.py`: palette tokens + `apply(root)`
  layering named ttk styles over the first available ttkthemes theme
  (`arc` preferred, `clam` fallback; ttkthemes optional). Layout rebuilt as
  a slim header bar (status LED, alarm banner, connect/stop), a
canvas-centric stage (preview + legend + results table) and a tabbed
  inspector (Image / Radiometry / Tools / Alarms / Capture). Behaviour
  preserved — every attribute name pinned by `tools/smoke_measure_gui.py`
  survives; the results table is now actually packed (it was orphaned on
  `dev`); armed tool mode shows an accent button style. New
  `tests/test_theme.py` + `tools/ui_screenshot.py`; README hero/caption
  refreshed. All suites + GUI smokes green.

## To do

Implementation of the roadmap, in order (steps 0–1 done on branch `dev`
as of 2026-12-22):

- [x] **Step 0** — module refactor: `thermal.py`, `measure.py`, `scenes.py`,
      `radiometric_io.py` (plan §1). *Gate: D1 confirmed — done 2026-12-22.*
- [x] **Step 1** — quick wins: °F/K units (C.7), extra palettes + inversion (C.1).
      *Done 2026-12-22; live smoke check **unblocked** by the mode-switch work
      (branch `feat/mode-switch`): a fresh GW192A plug-in comes up radiometric;
      `_set_mode` flips video→radiometric if needed (fail-through). Phase 5
      end-to-end validation PASSES, and the read-loop performance defect is
      **fixed** (2026-12-23, `d00e999`): stride-agnostic `FrameScanner`
      replaces the fixed-`FRAME` window — live GUI smoke: **250 frames / ~18 s
      ≈ 12.5 fps sustained** (was ~7.3 s/frame), temp mean 22.80 °C, sanity OK.
      The live stride is state-dependent (19242 B or 38484 B observed); the
      scanner learns it from the wire.*
- [x] **Step 2** — measurement tools: spots/box/line/delta, drag interaction,
      results table, local params, presets (A.1–A.7). *Core value step.
      **Done 2026-12-23** (branch `feat/measure-tools`): pure `measure.py`
      model + GUI integration + `tests/test_measure.py`; live-verified against
      the OSD plane (`tools/live_tool_check.py`). See HANDOVER 2026-12-23
      (step 2).*
- [x] **Step 3** — alarms: above/below per tool, visual + beep (B).
      *Done 2026-12-23 (branch `feat/alarms`): `retrigger_s` re-buzz interval,
      per-tool limit UI, beep + table tags + banner + canvas halo; live
      fire/re-buzz/re-arm verified. See HANDOVER 2026-12-23 (step 3).*
- [~] **Step 4** — display toolset: Span & Level, threshold mode, isotherms,
      histogram, scene presets (C.2–C.6). *Started 2026-12-23: branch
      `feat/display-tools` cut from `dev`; scope recon done (plan §4), no code
      yet — see HANDOVER 2026-12-23 (step 4 start).*
- [ ] **Step 5** — advanced radiometry: emissivity material table, atmospheric
      τ + IR-window compensation (F). *Parallel track; regression-guarded.*
- [ ] **Step 6** — capture & review: radiometric JPEG save, gallery, re-edit,
      basic annotations, watermark (D.1–D.6). *Gate: D2 confirmed.*

**MCP server milestones ([MCP_PLAN.md](MCP_PLAN.md), branch
`docs/mcp-plan`):**

- [x] **M0** — headless `Session` + MCP server skeleton (camera
      list/connect/status/disconnect/set_mode); `tests/test_mcp.py`; live
      GW192A smoke. *Done 2026-12-29 (`73544c7`).*
- [x] **M1** — radiometry & imaging tools (calibration, anchor, units,
      display, snapshot, frame stats, point/region sampling).
      *Done 2026-12-29 (`b3e763e`).*
- [x] **M2** — measurement tools, presets, alarms, alarm events
      (add/move/shape/delta-ref tools, read_table, per-tool + global alarms,
      alarm_events drain, tool presets in `~/.thgmini.json`) + libusb
      shutdown hardening (atexit disconnect, backend keepalive, read-loop
      stop guards, disconnect-before-finalisation in `mcp_server.main`).
      *Done 2026-12-29 (`2c43ce9`).*
- [x] **M3** — capture & review (JPG / radiometric JPG / MP4 / gallery):
      `save_jpg`, `save_radiometric_jpg` (D2 single-file JPEG with APP2:
      JSON meta + raw plane), `record_start/stop` (ffmpeg pipe + pump
      thread), `list_saves`, `read_save` (re-analysis over the stored
      plane). *Done 2026-12-29 (`4a93d28`).*
- [x] **M4** — resources, prompts, scenes/materials, README + smoke tool:
      `src/scenes.py` filled in (SCENES/MATERIALS/apply/material_eps),
      `set_annotation`/`set_material`/`apply_scene`/`list_scenes`/`list_materials`,
      resources `thgmini://status|tools|calibration`,
      prompts `inspect_electrical_panel`/`inspect_hvac_vent`/`moisture_scan`,
      `tools/mcp_smoke.py` end-to-end live runbook.
      *Done 2026-12-28 (`799c870`).*

**Radiometric IO robustness fix:** `FrameScanner._find_start` now accepts
live transfer headers `0x0280` **and** `0x0281` (the camera toggles the
second header byte); previously `0x0280` streams timed out on connect.

**Active blocker (must clear before step-1 live smoke / step 2):**

- [~] **Implement GW192A mode switch + radiometric frame parser** — phased plan:
      **[MODE_SWITCH_PLAN.md](MODE_SWITCH_PLAN.md)**. **Phase 0 (mechanism)**
      resolved empirically (2026-12-23): the mode switch is a plain UVC
      probe-blob control (`wIndex=1`, mode in blob bytes [2:4]) — **not** ISUSB/
      login/AES (see HANDOVER 2026-12-23 empirical + USB_PROTOCOL_RE.md).
      **Phase 1 done (2026-12-23, `a90c9de`):** `src/usb_protocol.py` +
      `tests/test_usb_protocol.py`.  **Phase 2 done (2026-12-23, `64cbae1`):**
      `src/devices.py` `get/set_thermometry_mode`.  **Phase 3 done
      (2026-12-23, `e60e251`):** `Live._set_mode` in `thgmini.py` (replaces the
      buggy `_negotiate`; wired into `_run` for both connection paths;
      fail-through; mock-tested in `tests/test_set_mode.py`; live-validated).
      **Phase 4 done (2026-12-23, `7ec7f9f`):** `radiometric_io.decode_frame()`
      — live-verified strip-header → 96×96 `<u2` plane decode (the plan's
      `ifr_raw_pack_header` bit-packing hypothesis is **disproved** by live
      capture); re-exported from `thgmini.py`, read loop uses it; new
      `tests/test_radiometric_io.py`.
      **Phase 5 done (2026-12-23, `d00e999`):** live end-to-end validation
      PASSES and the read-loop performance defect is **fixed**.  Root cause
      (earlier 2026-12-23 investigation): the live frame stride is **not**
      `FRAME = 67724` (a capture-file-layout constant) — it is state-dependent
      (**19242 B** measured in the morning; **38484 B** observed later the same
      day), so the fixed-window loop drifted past its resync window and spun on
      `del buf[:2]` (~7.3 s/frame after the first).  Fix: stride-agnostic
      `radiometric_io.FrameScanner` (magic + grid check + decode gate → learns
      stride from the wire → steady-state one-window decode; self-heals on
      stride break; backlog bounded) — no hard-coded stride, `FRAME` untouched.
      +7 offline resync tests; all six suites green.  **Live:** 10/10 frames in
      0.9 s (417 KB/s), temp mean 22.80 °C, sanity OK; GUI smoke (`--arm`):
      250 frames / ~18 s ≈ **12.5 fps sustained**, render loop kept up.  The
      38484-B state carries an extra undecodable raw gray region at +20040
      (secondary readout, correctly ignored) — whether it is a usable second
      frame is an open question for group F, not blocking.  Also confirmed:
      **`set_configuration()` corrupts the radiometric stream**
      (`/tmp/diag_align.py`); thgmini's `_connect_direct` correctly avoids it —
      never call it before streaming.  *Note: the radare2/ISUSB path in the
      original plan is superseded for the mode switch; ISUSB remains mapped for
      other commands if ever needed.*

      **Blocker cleared — step 2 (measurement tools) and step 3 (alarms)
      landed 2026-12-23; step 4 (display toolset, C.2–C.6) is next.**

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