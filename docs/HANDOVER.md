# HANDOVER — living document, updated every session

> Instructions: [AGENTS.md](../AGENTS.md). Update this file at the end of every
> work session so the next agent/person can continue cold. Prefer short,
> factual, dated bullet entries; refresh the top sections, keep old entries.

## 2026-12-28 (UI rehaul) — modern-light theme + layout rebuild

**Current focus:** UI rehaul landed and merged into `dev` (fast-forward,
`8078be8`); `dev` is ahead of `origin/dev` — push pending (the gh credential
helper fails from the agent shell).

**What changed:**

- `src/theme.py` (new): Adwaita-ish light tokens (`BG/CARD/HEADER/TEXT/MUTED/
  ACCENT/SEL_BG`), `ui_font`, and `apply(root)` which registers the named
  ttk styles (header bar, muted captions, card frames, tabbed inspector,
  armed tool buttons, results table) over the first available ttkthemes
  theme — `arc` preferred, `clam` fallback. `ttkthemes` is installed in
  `.venv` and is an *optional* dependency.
- `src/thgmini.py`: layout rebuilt — slim header bar (LED + status/fps/dev +
  on-demand alarm banner left; Connect/Stop right), canvas-centric stage
  (preview canvas + legend + now-packed results table), tabbed inspector
  notebook (Image/Radiometry/Tools/Alarms/Capture). The collapsible
  `_section` helper is gone; tool-mode buttons are ttk with an accent
  `ToolOn.TButton` style when armed; alarm banner repacks into the header.
  All attribute names pinned by `tools/smoke_measure_gui.py` survive.
- `tests/test_theme.py` (new) and `tools/ui_screenshot.py` (new; captures
  the window via ffmpeg `-window_id`; the optional `--clean` flag produces
  the README hero shot).
- README: hero image + caption regenerated, ttkthemes documented as optional.

**Gotchas:**

- This X server (GNOME Shell on `:0`) returns **black** for root-region
  x11grab/PIL grabs; capture the app window with ffmpeg
  `-window_id <root.winfo_id()>` instead.
- Tk 9: ttk widgets take `foreground`, not `fg`, and `cget('foreground')`
  returns a color object — compare with `str(...)`.
- `ttkthemes` degrades gracefully: `theme.apply` falls back to `clam`.

**How to verify:** `.venv/bin/python tests/test_theme.py`;
`.venv/bin/python tools/smoke_measure_gui.py`;
`.venv/bin/python tools/live_tool_check.py` (needs the camera);
`.venv/bin/python tools/ui_screenshot.py /tmp/ui.png` for a visual check.

## 2026-12-28 (branch tidy) — mcp-plan merged into dev

**Current focus:** housekeeping — nothing in flight.

**What changed:**

- `docs/mcp-plan` (M0–M4, 11 commits) merged into `dev` (fast-forward, no
  conflicts); `dev` now carries the full MCP subsystem.
- Temporary branches removed locally: `docs/mcp-plan`, `docs/feature-planning`
  (both fully merged). Remote `feat/*` cleanup was pushed manually by Luca.
- Both suites green on dev: `tests/test_offline.py` + `tests/test_mcp.py`.

**Gotchas:** `git fetch/push` from the agent shell fails on the gh credential
helper ("could not read Password … No such device or address") — pushes were
done manually. Expect to push/hand-push from a normal terminal.

## 2026-12-28 (mcp M4) — polish & extras landed

**Current focus:** M0–M4 complete; `main` untouched; next would be README
section + pushing the branch (out of scope for now).

**What changed (branch `docs/mcp-plan`):**

- `src/scenes.py` — filled in the stub: `SCENES` (general/electrical/hvac/
  moisture/mechanical), `MATERIALS` (skin/rubber/painted_wall/drywall/wood/
  water/concrete/brick/glossy_metal), `apply(scene)` / `material_eps(name)`.
- `src/session.py` — M4 extras: `set_annotation` (text label baked into saved
  JPGs + stored in radiometric meta), `set_material` (eps from table),
  `apply_scene` (palette/scale/enhance + eps/ta/refl), `list_scenes`,
  `list_materials`.
- `src/mcp_server.py` — M4 tool wrappers (set_annotation, set_material,
  apply_scene, list_scenes, list_materials) + 3 resources
  (`thgmini://status|tools|calibration`) + 3 prompts
  (`inspect_electrical_panel`, `inspect_hvac_vent`, `moisture_scan`).
- `tools/mcp_smoke.py` — new scripted end-to-end live runbook
  (connect → scene → material → tools → alarm → snapshot → saves → read_save
  → resources → prompt → disconnect).
- `src/radiometric_io.py` — robustness: `FrameScanner._find_start` accepts
  live headers `0x0280` **and** `0x0281` (camera toggles the second byte);
  `0x0280` streams previously timed out on connect.

**Gotchas:** the radiometric-IO header-byte toggle (0x80/0x81) bit live
connect after the camera was left in a different header state; the scanner
now accepts both.

**How to verify:** `.venv/bin/python tests/test_mcp.py` (16 checks);
full suite loop over `tests/test_*.py` (10 green); live runbook
`.venv/bin/python tools/mcp_smoke.py` (25/25 PASS on GW192A).

## 2026-12-29 (mcp M3) — capture & review landed

## 2026-12-29 (mcp M3) — capture & review landed

**Current focus:** executing `docs/MCP_PLAN.md` — M0+M1+M2+M3 done;
**M4 next**: resources/prompts, `set_material`/`apply_scene`/`annotate`,
README section + `tools/mcp_smoke.py` acceptance.

**What changed (branch `docs/mcp-plan`, commit `4a93d28`):**

- `src/radiometric_io.py` — D2 encode/decode implemented: `encode()`
  (viewable grayscale JPEG + APP2 right after SOI: JSON meta + raw
  96×96 u16-LE plane, <64 KB → single segment), `decode()` →
  `(plane, meta)` / `(None, None)` for plain JPEGs, `is_radiometric()`
  (1 KiB probe), `T_from()` (stored calibration), `list_gallery()`.
- `src/session.py` — M3 surface: `outdir()` (shared `~/.thgmini.json`
  'outdir'), `save_jpg(overlay)`, `save_radiometric_jpg()`,
  `record_start()`/`record_stop()` (ffmpeg rawvideo pipe via
  `open_recorder`, GUI parity) with a ~25 Hz **pump thread** that ticks
  `_refresh` so frames reach the pipe without a caller (the GUI's
  `App.tick()` role), `_rec_feed()` per new plane, `list_saves()`,
  `read_save(path)` (radiometric → meta + stats + current tools
  re-evaluated over the stored plane; plain JPG → file info).
  `render_image(refresh=False)` added so `_rec_feed` cannot recurse via
  `_need_plane` (bit me once: RecursionError).
- `src/mcp_server.py` — M3 wrappers: `save_jpg`, `save_radiometric_jpg`,
  `record_start`, `record_stop`, `list_saves`, `read_save`.
- `tests/test_mcp.py` — +`test_capture_and_review` (lossless plane
  round-trip, `T_from` == live T, record frame count ≥ 1, gallery probe
  flags only the rad file, read_save re-analysis with a tool).
  15 checks; all 10 suites green. Live GW192A smoke: 18-frame MP4,
  rad JPEG re-opened with stats + spot value == centre pixel.

**Gotchas:**

- `_rec_feed` must render from the cached plane (`refresh=False`):
  going through `_need_plane` → `_refresh` → `_rec_feed` recurses.
- Without the pump thread, `record_stop` reports 0 frames when nothing
  polls between start/stop (headless has no GUI tick).
- `read_save` accepts a full path or a bare name inside the save dir.

**How to verify:** `.venv/bin/python tests/test_mcp.py` (15 checks);
full suite loop over `tests/test_*.py` (10 green); live smoke =
connect → save_jpg/save_radiometric_jpg → record_start/stop →
list_saves → read_save.

## 2026-12-29 (mcp M2) — measurement tools, alarms, presets landed

**Current focus:** executing `docs/MCP_PLAN.md` — M0+M1+M2 done; **M3
(capture & review) next**: `save_jpg`, `save_radiometric_jpg`,
`record_start/stop` (via `open_recorder`), `list_saves`, `read_save`.

**What changed (branch `docs/mcp-plan`, commit `2c43ce9`):**

- `src/session.py` — M2 surface: `_add_tool`/`add_tool` (display coords →
  sensor via `_unrot_pos`; `None,None` = frame-centre auto-place),
  `select_tool`, `_disp_delta`, rotation-aware `move_tool`, `set_tool_end`,
  `set_tool_rect`, `set_tool_refs` (delta→two tool ids), `set_tool_params`
  (per-tool eps/ta/refl overrides), `remove_tool`, `clear_tools`,
  `list_tools`, `read_table` (rows: id/kind/label/selected/alarm/value_c/
  value + min/max/min_c/max_c/area; calls `_need_plane()` first so values
  always match the current plane), `set_alarm` (per-tool, validate-then-
  commit), `alarm_events` (drains the queue; **calls `_refresh()` first** so
  a poll never misses an edge), `set_alarm_globals` (beep/retrigger),
  `save_preset`/`apply_preset`/`list_presets`/`delete_preset` via
  `~/.thgmini.json["tool_presets"]` (same store as the GUI).
- `src/mcp_server.py` — MCP tool wrappers for the whole M2 surface
  (`add_tool`, `select_tool`, `move_tool`, `set_tool_end`, `set_tool_rect`,
  `set_tool_refs`, `set_tool_params`, `remove_tool`, `clear_tools`,
  `list_tools`, `read_table`, `set_alarm`, `set_alarm_globals`,
  `alarm_events`, presets). `main()` now owns the Session and disconnects
  in a `finally` before interpreter finalisation.
- `tests/test_mcp.py` — +`test_tools_and_table`, +`test_alarms` (incl.
  preset round-trip). 14 checks; all 10 suites green.
- **Shutdown segfault/abort fixed** (pre-existing, surfaced by the M2 live
  smoke): a connected `Session` exiting could segfault (exit 139) or abort
  (exit 134) in libusb teardown. Root cause: the daemon read thread can be
  mid-`dev.read`/`_full_restart` while libusb's context is finalised
  (weakref.finalize hook fires even before/around user atexit, so an
  atexit-only join does not always win the race). Fixes: `atexit.register(
  self.disconnect)`; libusb backend keepalive (`usb.backend.libusb1.
  get_backend()` held on the Session — note `usb.backend` is **not** an
  attribute of the `usb` module); `if self.stop.is_set(): return` guards in
  `_read_loop`'s read-error branch and the watchdog tick; two-stage join
  (5 s + 8 s) in `disconnect`; and `mcp_server.main()` disconnecting in a
  `finally` (the decisive fix — 8/8 clean exit-0 smokes after it).
- Live GW192A smoke (M2): connect → frame_stats (max 35.9 / min 18.3 °C) →
  spot+box tools → `set_tool_rect` → `set_alarm` → `alarm_events` →
  `snapshot` (ImageContent) + `snapshot_png` (210 KB PNG) → preset
  save/apply/list/delete → `read_table` (2 rows) → disconnect. Clean.
- Gotchas: MCP tool args are keyword-only in practice — `call_tool(name,
  None)` raises UnexpectedToolError, always pass a dict; a smoke helper's
  own `name=` kwarg collides with tool params named `name` (rename the
  helper param); `set_tool_rect` takes sensor-space `tool_id,r0,c0,r1,c1`
  (not display x/y/w/h).

**How to verify:** `.venv/bin/python tests/test_mcp.py` and the other 9
suites; live: the M2 smoke recipe above (`Session` + `create_server` +
`asyncio.run(srv.call_tool(...))`), ending with `sess.disconnect()`.

**Next steps:** M3 capture & review (`save_jpg`, `save_radiometric_jpg`,
`record_start/stop`, `list_saves`, `read_save`), then M4 (scenes/materials/
annotations + resources/prompts + `tools/mcp_smoke.py` + README).

## 2026-12-29 (mcp M1) — radiometry & imaging tools landed

**Current focus:** executing `docs/MCP_PLAN.md` — M0 + M1 done; M2
(measurement tools, alarms, presets) next.

**What changed (branch `docs/mcp-plan`, commit after M0):**

- `src/session.py` — M1 surface: `set_calibration` (eps/ta/refl, validated),
  `set_calib_layer` (display/record), `anchor` (live_thermo `--anchor-c`
  re-basing on the frame mean; clears with `t_c=None`), `set_unit` (C/F/K),
  `set_display` (palette/invert/autoscale+manual scale/enhance/rot/mirrors/
  legend — validate-then-commit so a rejected call changes nothing),
  `frame_stats`, `sample_point` / `sample_region` (displayed coords, mapped
  back to sensor space through `_unrot_pos`), and the headless render path:
  `render_image()` / `snapshot_png()` mirror `App.render` (LUT → rotate/
  mirror → IR-enhance → markers/OSD/tools → legend composited into a 64-px
  right gutter since a snapshot is one self-contained PNG). Display-range
  smoothing (1/99 percentile + 0.9/0.1 EMA) moved into `_refresh`, exactly
  like the GUI's per-tick render.
- Gotchas found while building it:
  - EMA holds the previous scale: `anchor` and `set_calib_layer` reset
    `self.ema` (big re-bases must not blend across). `set_calibration`
    (eps/ta/refl) keeps the EMA — small perturbations converge.
  - `set_display` originally applied `lo`/`hi` before validating the pair;
    now validate-then-commit.
  - Tool drawing is **duplicated** headlessly in `session.py` (mirror of
    `App._draw_tools` without selection handles). Keep both in sync when
    touching overlays.
- `src/mcp_server.py` — M1 tools registered: `set_calibration`,
  `set_calib_layer`, `anchor`, `set_unit`, `set_display`, `snapshot`
  (returns an `Image` content block; `overlay=False` = bare thermal image),
  `frame_stats`, `sample_point`, `sample_region`. Optional tool params use
  `X | None = None` annotations (pydantic infers Optional).
- `tests/test_mcp.py` — +6 tests (calibration validation, calib layer /
  units, exact-anchor on a uniform plane, display validation, snapshot PNG
  size/legend gutter + MCP image content, sampling incl. rotation-aware
  geometry). All 10 suites green.
- Live GW192A smoke: connect → anchor(30 °C) → mean 29.97 °C (EMA lag, as
  expected) → frame_stats/sample_point/sample_region/set_unit(F)/
  set_display(ironbow)/snapshot PNG all sane; snapshot visually verified
  (markers, OSD, °F legend ticks).

**State of the tree:** branch `docs/mcp-plan`; commits `2607ac9`, `73544c7`,
`f19a430` + the M1 code/docs commit. Not pushed. `main` untouched.

**Next steps:**

1. **M2:** measurement tools & alarms — add/move/set-end/set-rect/remove/
   clear, `read_table`, `set_tool_params`, presets, alarm limits/retrigger,
   `alarm_events` (state is pre-wired: `self.mgr`, `self.tool_vals`, alarm
   fields).
2. Then M3 (capture/review: save JPG, record start/stop, gallery) → M4
   (scenes/materials/annotations, resources/prompts), per `MCP_PLAN.md`.

**How to verify:**

```
.venv/bin/python tests/test_mcp.py       # expect: ALL MCP TESTS PASS
for t in tests/test_*.py; do .venv/bin/python "$t"; done
```

## 2026-12-29 (mcp M0) — MCP milestone M0 landed

**Current focus:** executing `docs/MCP_PLAN.md` — M0 (session + server
skeleton) done; M1 (radiometry/snapshot) next.

**What changed (branch `docs/mcp-plan`, commit `73544c7`):**

- New `src/session.py` — headless `Session` (M0: `camera_list`,
  `camera_connect`, `camera_status`, `camera_disconnect`, `set_mode`).
  The claim/race is reused by **composing `Live`** (it is already
  headless: out-deque + status callback + on_done) — the planned
  "claim extraction" from `Live._race` turned out unnecessary; zero
  duplication, macOS race comes free. `usb` is injectable for offline
  tests (`Session(usb=FakeUSB)`); prefs shared with the GUI
  (`~/.thgmini.json`). Alarm/tool/capture state is pre-wired for M2/M3.
- New `src/mcp_server.py` — `create_server(session)` builds the official
  `mcp` SDK 2.x `MCPServer` (FastMCP-style `@server.tool`, stdio via
  `server.run('stdio')`). Note: **`mcp.server.fastmcp` is gone in mcp 2.x**
  — use `from mcp.server.mcpserver import MCPServer, Image`. `mcp` stays
  optional (`requirements-mcp.txt`); GUI + suites never import it.
- `src/thgmini.py` — `Live` exposes its claimed handle (`self.dev`, set in
  `_run` after the claim). Only change to existing code; behavior-
  preserving (all 10 suites green).
- New `tests/test_mcp.py` — fake USB bus (probe-blob ctrl transfers +
  synthetic 1002-B wire frames) drives Session through the real Live read
  loop and the MCP tool registry via `asyncio.run(server.call_tool(...))`.

**State of the tree:** branch `docs/mcp-plan`; commits `2607ac9` (plan) +
`73544c7` (M0). Not pushed. `main` untouched. `mcp==2.4.1` installed in
`.venv`.

**Next steps (in order):**

1. **M1:** headless radiometry + imaging — `set_calibration`,
   `anchor`, `set_unit`, `set_display`, `snapshot` (rendered PNG via the
   headless render path), `frame_stats`, `sample_point`, `sample_region`.
   Session already has `_refresh()` (EMA plane + tool values + alarm
   events) as the data-path hook.
2. **M2:** measurement tools, per-tool overrides, presets, alarms,
   `alarm_events`.
3. Then M3 (capture/review) → M4 (resources/prompts), per MCP_PLAN.md.

**Gotchas:**

- mcp 2.x API: `MCPServer` (not `FastMCP`), tools return dicts → JSON
  text blocks; images via the `Image` helper class (M1's snapshot).
- `FakeDev.read` must raise `usb.core.USBTimeoutError('...')` **with an
  argument** (pyusb 1.3 `USBError.__init__` requires strerror) and loop
  its buffer — an exhausted stream otherwise triggers the watchdog
  full-restart ladder.
- `devices.find(usb)`/`Live._run(usb, usbutil)` take the usb *module*
  (they do `usb.core.find`), not `usb.core` — the Session seam returns
  `(module, util)`.
- Live smoke on this box: camera present (37b4:0102, sn EA4522267);
  `camera_connect` works headless while no GUI runs.

**How to verify:**

```
.venv/bin/python tests/test_mcp.py       # expect: ALL MCP TESTS PASS
.venv/bin/python tests/test_offline.py   # expect: ALL OFFLINE TESTS PASS
```

## 2026-12-29 (mcp plan) — MCP server plan written

**Current focus:** planning an MCP server that lets an agent drive the
camera like a technician. Planning only — no code yet.

**What changed:**

- Added `docs/MCP_PLAN.md` — full plan: locked decisions (standalone
  headless server, stdio transport, official `mcp` SDK as an optional
  extra), tool/resource inventory in 7 technician groups, milestones
  M0–M4, tests/guardrails/out-of-scope.
- `docs/STATUS.md` — new Done entry + last-updated bump.

**State of the tree:** branch `docs/mcp-plan` cut from `dev`
(`1540198`); one docs commit. `main` untouched.

**Next steps (in order):**

1. **M0:** extract the claim/race helper from `Live._race`/`_connect_direct`
   into a reusable headless connect path; boot `src/mcp_server.py` with
   `camera_list/connect/status/disconnect`; `tests/test_mcp.py` with a mock
   device; add the `mcp` optional extra (requirements).
2. **M1:** headless Session read loop + `snapshot`/`frame_stats`/
   `sample_point`/`set_calibration`/`set_display`.
3. Then M2 (tools/alarms) → M3 (capture/review) → M4 (resources/prompts),
   per `docs/MCP_PLAN.md`.

**Gotchas:**

- One pyusb claim per session: the MCP server and the GUI are mutually
  exclusive while the camera is connected (decided 2026-12-29).
- `mcp` must stay optional — GUI + all test suites must run without it
  (AGENTS.md no-heavy-deps rule).
- The macOS plug-in race lives inside `Live._race`; M0's extraction is the
  only planned change to existing code — keep it behavior-preserving and
  re-run the live GUI smoke after.

**How to verify:**

```
.venv/bin/python tests/test_offline.py    # expect: ALL OFFLINE TESTS PASS
```

## 2026-12-28 (stream port) — camera-streaming advancements ported from thgmini_ios

**Current focus:** porting the streaming-handling advances from the Swift iOS
app (`~/tmp/thgmini_ios`) into this project, on branch **`feat/stream-port`**
(cut from `dev` @ `bd15bed`).

**What changed:** four commits on `feat/stream-port`:

- `b3c85d1` **`src/stream_watchdog.py`** + `tests/test_stream_watchdog.py` —
  pure port of the iOS `StreamWatchdog`: phases healthy/recovering/failed,
  actions none/softRestart/fullRestart/giveUp; hint timeout (2.5 s), stall
  timeout (6 s), recovery grace (8 s), full-restart cap (3); valid-frame
  resets, read-failure ladder, session-start reset/keep semantics.  The 12
  offline tests mirror `tools/stream_watchdog_tests.swift` one-for-one.
- `6fc2210` **`src/payload_meta.py`** + `tests/test_payload_meta.py` — port of
  the iOS `PayloadMeta` + `EAManager.handleFrame` validity gate: the verified
  33,792-B `dataType=1` container layout (plane / metadata / luma / chroma /
  trailer), frame counter, trailer plane min/max, metadata stamps, and
  `looks_initialised` (stamp1 == 60000).  `is_usable()` implements the zero-
  fraction (≤2 %) + range + trailer cross-check (±64) gate.
- `8a38863` **`src/radiometric_io.py`** — `FrameScanner.last_meta`: when a
  frame's stride ≥ 33,792 B (rich/committed stream), the stripped payload is
  parsed into `PayloadMeta` and exposed for diagnostics; compact 19,242-B
  live frames leave it `None`.  New test covers both paths.
- `635e4ea` **`src/thgmini.py`** — the `Live` read loop now runs the
  watchdog: ~1 Hz tick drives the "camera busy" hint, soft restart (re-check
  radiometric mode via `_set_mode`), full restart (`_full_restart()` —
  release/re-claim interface 1, bounded 10 s) and give-up prompt; read
  errors climb the same ladder instead of killing the stream.  Recovered
  streams log "stream recovered"; periodic logs show the container frame
  counter when present.  `_status` routes the new messages.

**State of the tree:** merged into **`dev`** 2026-12-28 (merge commit; the
only conflict was this file — both HANDOVER top sections kept, newest first);
`feat/stream-port` and `feat/display-tools` branches removed after merging.
Working tree clean.

**Gotchas learned:**

- The live GW192A stream *does* carry the full 33,792-B container in the rich
  state (smoke test: live stride ≥ 33,792 B, container frame counter ticking
  5351→5355 over 14 s) — so `last_meta` works on live streaming, not just
  capture files.  (The GUI app may be holding interface 1 — a second claimer
  gets EBUSY until it exits.)
- `payload_meta.parse` tolerates short/None payloads (returns `None`) — the
  compact live frames must not raise.
- `dev_find(usb)` expects the **usb package**, not `usb.core` (smoke scripts
  must `import usb` and pass that).
- The watchdog's soft restart doubles as the video-mode self-heal: it re-runs
  `_set_mode`, which flips a stuck 8-bit-video camera back to radiometric.

**How to verify:**

```
.venv/bin/python tests/test_stream_watchdog.py   # 12 cases, iOS-mirrored
.venv/bin/python tests/test_payload_meta.py      # 7 cases
.venv/bin/python tests/test_radiometric_io.py    # + last_meta case
.venv/bin/python tests/test_offline.py           # regression
```

plus the live smoke (camera attached, 37b4:0102): a headless `Live` run
streamed ~12.5 fps for 14 s with container counters visible and no watchdog
action (healthy link).

**Next steps:** resume the roadmap with **step 4 — display toolset**
(`feat/display-tools`, scoped in the entry below); the watchdog should prove
its worth in the field first if possible (e.g. NUC-stall recovery on a real
calibration event).

## 2026-12-23 (step 4 start) — display toolset scoped; branch cut, no code yet

- Roadmap step 4 (display toolset, C.2–C.6) **started**: cut branch
  `feat/display-tools` from `dev` @ `bd15bed`. Scoping/recon only this
  session — **no code written**, working tree clean.
- Scope (plan §4): **C.2** Span & Level (third scale mode auto / lo–hi /
  span+level), **C.3** threshold mode (mask + highlight colour), **C.4**
  isotherms (numpy band-boundary lines, no skimage), **C.5** histogram
  (`np.histogram` overlay marking the lo/hi window), **C.6** scene presets
  (`src/scenes.py` is still a stub with the planned API: `SCENES` dict +
  `apply(scene) -> dict of App vars`; user scenes persist in prefs under
  `scenes`). C.1/C.7 already done in step 1. Exit: each toggles live,
  tests green.
- Recon findings for the next session:
  - Scale path lives in `render()` (`src/thgmini.py` ~L919): `self.autoscale`
    checkbox → `np.percentile(T,[1,99])` with EMA smoothing into
    `self.range`, else `[self.lo.get(), self.hi.get()]`. C.2 replaces the
    checkbox with a mode selector; Span/Level spinboxes go next to Scale
    Lo/Hi in the Radiometry section (~L489).
  - Threshold/isotherm overlays slot into `render()` right after
    `rgb = lut[idx]`, **before** rotation/enhance (plan C.3/C.4); reuse the
    step-3 alarm colours (red above / blue below) for the threshold
    highlight, dark 1-px lines for isotherms.
  - Tests: extend `tests/test_thermal.py` per plan C.8 — span/level → lo/hi
    mapping, threshold-mask pixel count on a synthetic array, isotherm
    boundary bands, histogram sum/peak.
- Suggested build order (same as steps 2–3): pure functions + tests first
  (`thermal.py` / `scenes.py`), then GUI wiring + prefs persistence, then a
  smoke tool, then docs.

## 2026-12-23 (branch tidy) — feature stack merged into dev; temp branches removed

- Fast-forwarded **`dev`** to the full feature stack — history is fully linear
  (`dev` → `feat/mode-switch` → `feat/measure-tools` → `feat/alarms`), so the
  merge is conflict-free with **no merge commits**. `dev` is now at `a21f17e`,
  which also carries Luca's parallel `added ir enhancement analysis` commit
  (`docs/IR_ENHANCEMENT.md`).
- Deleted the local temp branches `feat/mode-switch`, `feat/measure-tools`,
  `feat/alarms` (all fully merged — `git branch -d` only removes merged tips).
  Kept `main` (default branch) and `docs/feature-planning` (fully merged;
  remove with `git branch -d docs/feature-planning` if not needed).
- **Remote not touched** — no GitHub auth in this environment (`git ls-remote`
  fails). Per local remote-tracking refs, `origin` already had everything up
  to `bed285c` (`origin/feat/alarms`), but `origin/dev` was still at `4409068`
  and origin lacks `a21f17e`. When convenient (and after verifying with
  `git ls-remote origin`): `git push origin dev` then
  `git push origin --delete feat/mode-switch feat/measure-tools feat/alarms`.
- **Next:** roadmap step 4 — display toolset (C.2–C.6), as per the step-3
  entry below. Working tree clean on `dev`.

## 2026-12-23 (step 3) — alarms (group B) implemented; step 3 DONE

**Current focus:** roadmap step 3 — alarms B.1–B.4 on branch `feat/alarms`
(cut from `feat/measure-tools` @ `79d6755`).

**What changed:** `src/measure.py`, `src/thgmini.py`, `tests/test_measure.py`,
`tools/smoke_measure_gui.py`, `tools/live_tool_check.py` — commits `0af5111`
(model+tests) + `fbdfeb9` (GUI+smoke), then this docs commit.

- **`src/measure.py` (B.2):** `AlarmConfig` gains `retrigger_s` — with
  `retrigger_s > 0` a sustained trip re-fires every `retrigger_s` seconds
  ("keep alarming until it clears") and re-crossings inside that window are
  muted; default `0` keeps the pure edge-triggered behaviour of step 2.
  `update()`/`check_alarms()` take a caller-injected `now=` timestamp — the
  pure model still never reads the clock, so all existing callers/tests stay
  backward compatible.
- **`src/thgmini.py` GUI integration (B.1/B.3):** left-panel **Alarms**
  section (collapsible via the existing `_section` helper): global **Beep on
  alarm** toggle + **re-buzz gap** spinbox, persisted to prefs as
  `alarm_bell`/`alarm_retrigger` (unknown-key-preserving `_load_prefs`/`_save_prefs`
  from step 2 carry them); the gap is synced onto every tool's `retrigger_s`
  in `tick()` — one source of truth, no per-tool clock games. Plus one
  compact row per tool (enable checkbox, ≥/≤ limit entries in °C, blank =
  side off, garbage input reverts to the last valid value). Feedback channels:
  `root.bell()` on rising edge/re-buzz (only when a tripped tool has
  `alarm.beep`), results-table row tags (red = above, blue = below) + alarm
  cell (`ALARM` while tripped, else the armed limit e.g. `≥30`), camera-
  section warning banner listing tripped alarms (hidden when clear,
  change-guarded), alarm-coloured tool overlays + halo ring on the canvas.
  Alarm rows rebuild when the tool set changes (`_alarm_gen` bumped by
  preset apply / clear-all); labels refresh cheaply every tick.
- **Tests (B.4):** `tests/test_measure.py` +`test_alarm_retrigger` (rate
  limiting, sustained re-buzz, muted re-crossing inside the gap) and
  +`test_delta_alarm` (delta alarm triggers on the Δ value only); the preset
  round-trip now covers `retrigger_s` (via `asdict`).
- **Smoke tools:** `tools/smoke_measure_gui.py` gained a deterministic
  alarm-UI phase — `root.after`/`root.bell` patched, EMA bypassed, synthetic
  cold/hot frames driven through the real `tick()`: rows built per tool,
  armed-limit cell, beep-once-per-trip, sustained no-re-buzz, banner show/
  hide, cooldown-muted re-crossing, row-widget edits (incl. invalid revert),
  global beep toggle, below-side blue tags/fg, prefs persistence. `tools/
  live_tool_check.py` gained a real-camera alarm phase (fire on rising edge,
  sustained re-buzz at gap 1.5 s, clear/re-arm).

**Verification:** all **seven** suites green (`test_offline`, `test_thermal`,
`test_measure`, `test_usb_protocol`, `test_devices_mode`, `test_set_mode`,
`test_radiometric_io`); `tools/smoke_measure_gui.py` → `GUI SMOKE PASS`;
`tools/live_tool_check.py` → `LIVE TOOL CHECK PASS` on the real GW192A —
alarm fired on rising edge (beep + red tag + banner), re-buzzed 1× in 2.4 s
(gap 1.5 s), cleared above the limit and re-fired below it (tool values
unchanged: spot=27.26 box=25.49 delta=+1.77 hot=34.93). Step-3 exit
criterion met: **edge-triggered alarm fires/re-arms, tests green**.

**Tree state:** branch `feat/alarms`; commits this session: `0af5111`
(measure.py retrigger + tests), `fbdfeb9` (GUI alarm integration + smoke
extensions), then this docs commit. Working tree clean after the docs commit.
Not pushed. Note: `docs/IR_ENHANCEMENT.md` (vendor RE research note) was
found **staged from an earlier session**; it is unrelated to step 3, so it was
unstaged and left untracked — commit or discard it deliberately.

**Next steps (in order):**

1. **Roadmap step 4 — display toolset (group C):** Span & Level, threshold
   mode, isotherms, histogram, scene presets (C.2–C.6). The Alarms section
   pattern (collapsible `_section` + compact rows) is the template for the
   new Display controls; note `ctl` is a plain non-scrollable frame — keep
   new panels compact.
2. Optional: interactive human pass on palette/invert/units in the live GUI
   (closes the step-1 polish guardrail).
3. Settle decision **D2** (radiometric file format) before step 6.
4. Non-blocking group-F follow-up: is the 38484-state raw gray region a
   second usable frame (→ double fps)?

**Gotchas (this session):**

- `ttk.Label` does **not** accept `-fg` (only `tk.Label` does) — the gray
  hint label in the Alarms section uses `tk.Label`; same for any future
  coloured tk-widget text (the alarm banner `alarm_lbl` is `tk.Label`).
- The `edit` tool rejects overlapping blocks in one call; the alarm table
  helpers (`_alarm_cell`/`_alarm_lim`/`_update_alarm_banner`) live in the big
  block inserted after `Clear all tools` — don't re-add them near
  `_fmt_table_val`.
- Smoke-test determinism: patch `app.root.after = lambda ms, fn=None: None`
  and drive `app.tick()` manually; set `app.ema = None` before each render to
  bypass EMA smoothing; build synthetic gray with the **app's own**
  `L_env(ta, refl, eps)` (defaults 22.0528/20.48/0.91) so T⁴ round-trips
  within u16 quantization (~0.2 °C).
- `_apply_preset`/`_clear_tools` replace the tool set → bump `_alarm_gen` so
  the per-tool alarm rows rebuild (the row sig is `(ids, gen)`).

## 2026-12-23 (step 2) — measurement tools (group A) implemented; step 2 DONE

**Current focus:** roadmap step 2 — measurement tools A.1–A.7 on branch
`feat/measure-tools` (cut from `feat/mode-switch` @ `e920f87`).

**What changed:** `src/measure.py`, `src/thermal.py`, `src/thgmini.py`,
`tests/test_measure.py`, `tests/test_thermal.py`, `tools/smoke_measure_gui.py`,
`tools/live_tool_check.py` — commits `a05c908` + `d2b541a`.

- **`src/measure.py` (new, pure — no tkinter/numpy/camera):** the measurement
  model.  `map_pos`/`unmap_pos` (pure copies of the GUI `_rot_pos`/`_unrot_pos`,
  exact inverses — the GUI now delegates to them), `Tool` (kind spot/box/line/
  delta/hot/cold; geometry in **sensor coordinates**; optional per-tool
  eps/ta/refl override = A.6; `has_local()`), `ToolValue` (t + min/max/avg +
  area), `AlarmConfig` (above/below threshold + edge/latch/beep state — the
  step-3 alarm hook, already exercised offline), `MeasurementManager` (add/
  remove/move/resize, `set_local`, `values(T, gray, params)` → `{id:
  ToolValue}`, `check_alarms`, presets `to_dict`/`from_dict` = A.7, raises
  `ValueError` on corrupt preset data).  Values read the **EMA-smoothed °C
  plane** the OSD markers use (same array as the display); a tool with a local
  override is recomputed from raw gray via `L_env`/`T4` imported from
  `thermal` (no duplication of the radiometric math).
- **`src/thermal.py`:** added `fmt_dt(dt_c, unit, dec)` — signed ΔT formatter
  (factor-only scaling: 1 °C = 1 K, 1 °C = 1.8 °F; no offset).
- **`src/thgmini.py` GUI integration:** left-panel **Tools** section (Select/
  Spot/Box/Line + Hot/Cold/Δ modes, preset Save/Apply/Delete), canvas
  press/motion/release bindings, results table with an **alarm** column,
  `_set_tool_mode`/`_motion`/`_release`/`_disp`/`_refresh_table` handlers,
  tool overlays in `render()` (hot/cold replace the static Max/Min markers),
  `tick()` advances `mgr.check_alarms(self.tool_vals)` + refreshes the table
  every frame.  `_load_prefs`/`_save_prefs` refactored to preserve unknown
  keys (e.g. `tool_presets`) across saves.  Degenerate-draw rules: plain
  click → default 8×8 box; zero-length line → removed.
- **Tests:** new `tests/test_measure.py` (standalone, offline): transform
  round-trips over all rot/mirror combos, tool CRUD, move clamping, box
  invariance under rotation, spot/box/line/delta values on a synthetic °C
  plane, hot/cold track + re-anchor, A.6 local overrides (+clearing), alarm
  thresholds/one-rising-edge-per-trip, A.7 preset JSON round-trip,
  `from_dict` corruption handling.  `tests/test_thermal.py` +`fmt_dt` cases.
- **Tools (reusable verification aids, committed):**
  `tools/smoke_measure_gui.py` — synthetic-frame GUI smoke (no camera): click/
  drag creation, rotation invariance, render with all tool kinds, table sync,
  preset round-trip, alarm cell.  `tools/live_tool_check.py` — real-camera
  check: connects the GW192A, places 4 tools via the real click path, verifies
  every value against `app.ema` **exactly** (the plane the OSD reads), plus a
  90°-rotation render pass.

**Verification:** all **seven** suites green (`test_offline`, `test_thermal`,
`test_measure`, `test_usb_protocol`, `test_devices_mode`, `test_set_mode`,
`test_radiometric_io`); `tools/smoke_measure_gui.py` → `GUI SMOKE PASS`;
`tools/live_tool_check.py` → `LIVE TOOL CHECK PASS` on the real camera
(spot/box/delta/hot values == OSD plane to 1e-9; e.g. spot=27.11 box=24.09
delta=+3.02 hot=34.41); GUI `--arm` smoke: 300 frames streamed, EXIT=0.
Step-2 exit criteria met: ≥2 tools live ✓, values match OSD ✓, presets
round-trip ✓.

**Tree state:** branch `feat/measure-tools`; commits this session:
`a05c908` (measure.py model + thermal.fmt_dt + tests), `d2b541a` (GUI
integration + tools/ smoke scripts), then this docs commit.  Working tree
clean after the docs commit.  Not pushed.

**Next steps (in order):**

1. **Roadmap step 3 — alarms (group B):** edge-triggered above/below per tool
   + visual + beep.  `AlarmConfig` + `check_alarms` already exist and are
   wired into `tick()`; step 3 adds the GUI controls (per-tool threshold
   inputs in the table), the beep, and the visual alarm state.
2. Optional: interactive human pass on palette/invert/units in the live GUI
   (closes the step-1 polish guardrail).
3. Settle decision **D2** (radiometric file format) before step 6.
4. Non-blocking group-F follow-up: is the 38484-state raw gray region a
   second usable frame (→ double fps)?

**Gotchas (this session):**

- **Tool values are exact against `app.ema`**, not a raw `T4(gray)`
  recomputation — the EMA smoothing makes them differ by ~0.03 °C on a live
  frame.  `tools/live_tool_check.py` compares against `app.ema` for that
  reason.  If you change the EMA blend, tool values change with it.
- In fake canvas events, **`ev.x` is the column axis** (`ev_of(row, col) =
  Ev(col*UP+2, row*UP+2)`); getting this backwards puts a "box" reference
  click outside the box.
- `_apply_preset` **replaces `app.mgr`** — re-fetch tool references by kind
  afterwards (the smoke test does).
- Local eps override only bites when `ta ≠ refl` (both feed `L_env`).
- u16 gray ⇒ T⁴ round-trip error ≈0.2 °C — tolerance ~0.5 in GUI smokes.
- `measure.py` stays pure: radiometric params are passed in by the caller,
  never read from GUI globals; no tkinter/numpy imports.

**How to verify:**
```
.venv/bin/python tests/test_offline.py       # expect ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py
.venv/bin/python tests/test_measure.py       # expect ALL MEASURE TESTS PASS
.venv/bin/python tests/test_usb_protocol.py
.venv/bin/python tests/test_devices_mode.py
.venv/bin/python tests/test_set_mode.py
.venv/bin/python tests/test_radiometric_io.py
.venv/bin/python tools/smoke_measure_gui.py  # expect GUI SMOKE PASS
# live (camera connected):
.venv/bin/python tools/live_tool_check.py    # expect LIVE TOOL CHECK PASS
```

## 2026-12-23 (Phase 5 fix) — stride-agnostic FrameScanner read loop; Phase 5 CLEARED

**What changed:** `src/radiometric_io.py` (`FrameScanner`), `src/thgmini.py`
(`_read_loop` rewired), `tests/test_radiometric_io.py` (+7 offline cases) —
commit `d00e999`.

- **The fix:** `radiometric_io.FrameScanner` — pure, stride-agnostic live
  frame scanner.  Finds frame starts via the transfer-header magic (`02 81`)
  + a 3-block header-grid check (+1002/+2004, kills mid-frame false
  positives) + the gray-band decode gate; **learns the stride from two
  consecutive starts**; steady state = decode one stride-sized window per
  frame.  Self-heals on stride break (mode change / corruption → rescan +
  relock); backlog bounded at `MAX_BUF` (2 MiB).  `thgmini._read_loop` now
  just feeds the scanner (video-mode warning + 25-frame logging kept).  No
  hard-coded stride — `FRAME = 67724` stays untouched (capture-file layout).
- **Live-validated (pre-commit):** `/tmp/live_scanner_check.py` — GW192A
  `37b4:0102`, mode radiometric, 384840 B / 420 reads in 0.9 s → **10/10
  frames**, leftover buf 0 B, 417 KB/s; gray mean 5374.1, temp mean
  **22.80 °C** (19.51–33.85) over 92160 px, sanity OK, EXIT=0.
- **GUI smoke check PASSED (real app):** `timeout 22 .venv/bin/python
  src/thgmini.py --arm` → `iface 1 claimed — streaming`, camera GW192A ·
  `37b4:0102` · sn EA4522267, **250 frames in ~18 s ≈ 12.5 fps sustained**
  (old loop: ~7.3 s/frame after the first ≈ 0.14 fps), render loop kept up
  (`hb main alive live=0q/1q`, no backlog), no crash.  This also closes the
  step-1 live-smoke guardrail for the read/render path.
- **Tests:** +7 `FrameScanner` cases in `tests/test_radiometric_io.py`
  (5-frame 19242-B live-stride replay, 4096-B chunked feed, leading garbage
  + stray magics, mid-stream start, video-mode interlude rescan/relock,
  67724-B capture-layout regression guard, empty feeds + `MAX_BUF` bound).
  **All six suites green.**

**Stride variability finding (important):** the camera was in a **38484-B
stride state** during this session's validation (the morning's
investigation measured 19242 B — the camera's stride is *state-dependent*,
not fixed).  38484 = 2×19242, but it is **not** two old-format frames:
`[19 blocks = 19038 B framed plane (decodes ✓)] [1002 B zero block]
[18432 B raw gray region at +20040 — secondary readout, last 4 rows
zeroed, mean ≈5219, fails the decode gate → ignored] [12 B transition
ending `02 82`]`.  The scanner learned 38484 from the wire and produced
valid radiometry regardless — **this is exactly what validated the
stride-agnostic design** (handles both states; no hard-coding either).
Open question for later (group F territory, not blocking step 2): whether
the raw region is a usable second frame (would double fps).

**Tree state:** branch `feat/mode-switch`, HEAD `d00e999` (+ this docs
commit), working tree clean.  Camera connected, radiometric, idle.

**Next steps (in order):**

1. **Roadmap step 2 — measurement tools** (A.1–A.7): `src/measure.py`
   Tool/MeasurementManager model first (pure, offline-testable), then
   canvas interaction, render integration, results table, presets.
   Critical path — alarms (step 3) and capture (step 6) hang off it.
2. Interactive palette/invert/units click-through in the live GUI (the
   step-1 guardrail is closed for the read/render path; the controls were
   verified offline on synthetic frames — a human pass is still nice).
3. Optional: characterize the 38484-state raw region (second frame?) and
   whether the stride state can be forced back to 19242 (mode/reset
   experiments); scratch scripts: `/tmp/diag_stride.py`, `/tmp/diag_region.py`,
   `/tmp/diag_planes.py`, `/tmp/diag_raw2.py`, `/tmp/live_scanner_check.py`.

**Gotchas (this session):**
- **The live stride varies with camera state (19242 vs 38484 B).**  Never
  hard-code either; `FrameScanner` learns it.  The 38484 state carries an
  undecodable raw gray region at +20040 (zeros in rows 92–95) — the decode
  gate correctly rejects it.
- `decode_frame`'s window is `FRAME` (67724) bytes but only the first
  19038 B (19 blocks) matter for the plane — extra bytes are harmless.
- Transition bytes differ per state (`02 80`/`02 83` at 19242-stride;
  `02 82` at the end of a 38484 stride) — don't scan for them.
- GUI smoke: `--arm` auto-connects 300 ms after launch; status log at
  `/tmp/thgmini_status.log`; `timeout` kill → exit 124 is expected.

**How to verify:**
```
.venv/bin/python tests/test_offline.py     # expect ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py
.venv/bin/python tests/test_usb_protocol.py
.venv/bin/python tests/test_devices_mode.py
.venv/bin/python tests/test_set_mode.py
.venv/bin/python tests/test_radiometric_io.py
# live end-to-end (camera connected):
.venv/bin/python /tmp/live_scanner_check.py    # expect 10/10 frames, sane °C
timeout 22 .venv/bin/python src/thgmini.py --arm   # GUI smoke; check
# tail /tmp/thgmini_status.log for "streaming: N frames" at ~12.5 fps
```

## 2026-12-23 (Phase 5 investigation) — read-loop resync/alignment performance bug root-caused; live frame stride found

**What changed:** no product code changed this session — investigation only, via scratch scripts in `/tmp`.

- **Phase 5 end-to-end validation PASSED** (`/tmp/live_phase5.py`): found GW192A `37b4:0102` exact match / claimed iface 1 / current mode radiometric / read 285420 bytes in 310 reads (12.9s) → **decoded 3/5 frames** / gray mean=5364.1 min=5290 max=5860 / temp mean=22.53 °C min=20.46 max=35.48 (27648 px over 3 frames) / sanity: OK - plausible room temperature / EXIT=0.
- **The read-loop spin IS a real defect in `thgmini._read_loop`** (confirmed byte-for-byte identical replica in `/tmp/diag_logic.py`): `decode_frame` hits every **19242** bytes in a fresh capture, but the loop consumes `FRAME = 67724` — not a multiple of 19242 → misalignment beyond the `range(0, 64, 2)` resync window (max 63 B, even offsets) → `del buf[:2]` spin (~147k attempts / ~7.3 s per frame after the first). `/tmp/diag_framesize.py` A/B on one 300654-B capture: `FRAME=67724 → 4 frames, 13773 del[:2]-spins, 22.59 s`; `FRAME=19242 → 15 frames, 0 spins, 0.00 s`.
- **TRUE LIVE STRIDE = 19242 B** (`/tmp/diag_hits.py`): exhaustive scan of every even shift on a fresh 140706-B capture (36492 shifts in 1.78 s) → hits `[0, 19242, 38484, 57726]`, deltas exactly `[19242, 19242, 19242]`. `decode_frame` succeeds every 19242 bytes.
- **19242 is the camera's DEFAULT persistent stride** (`/tmp/diag_reset.py`, invasive USB bus reset): pre-reset cap=231906 hits=12 common deltas [(19242, 11)]; post-reset `dev.reset()` + re-claim + radiometric re-check cap=251148 hits=13 common deltas [(19242, 12)]. So 19242 is NOT a transient state — it's the device's default.
- **`set_configuration()` corrupts the radiometric bulk stream** (`/tmp/diag_align.py`, 4-way matrix × 140 KB capture each, shifts 0..2004): `clean` (detach+claim) → HIT shift=0 gray=5368.3; `mode_get` (thgmini's actual path) → HIT shift=0 gray=5368.1; `set_config` → NO HIT (band=`C`, mean=5305 [0,60000]); `both` → NO HIT (band=`C`). Thgmini's `_connect_direct` correctly avoids `set_configuration()` — confirmed by reading `src/thgmini.py` L218-292. **Never call `set_configuration()` before streaming.**
- **Frame format confirmed** (`/tmp/diag_struct.py`): `02 81` headers on a 1002-B grid `0, 1002, …, 19038` (19 blocks), then a gap to `38484` (delta 19446) with transition `00 00 00 00 02 83 02 80` at ~19236–19241 immediately before the next frame at 19242. Open arithmetic: 19×1002=19038; 19242−19038=204; 19242−18432(PLANE)=810; 19446=19242+204.
- **`FRAME = 67724` provenance**: first commit `7e9778b:src/thgmini.py:27` — `FRAME = 67724  # bytes per bulk frame in the capture file layout`. `grep -rn "19242" src docs tests tools` → **zero hits**. `docs/TEMPERATURE.md` L69-80: "67×1002 + 590 = 67724 B" — attributed to `capture_bulk.py`.
- **`capture_bulk.py` recovered from commit `6d8b522`** (`git show 6d8b522:src/capture_bulk.py`): macOS/Linux bulk dumper; does **full UVC probe+commit** (`SET_CUR` probe wValue=0x0100 **plus commit** wValue=0x0200) before dumping; writes `/tmp/bulk_raw.bin`; logs to `/tmp/race.log`. Thgmini's `_set_mode`/`_connect_direct` do NOT do a commit — they flip the mode blob only. The 67724-B rich capture-file layout likely comes from the committed/negotiated state; today's live stream is the 19242-B compact stream.
- **No surviving capture files**: repo `find` for `*.bin`/`*.raw`/`*.cap` >50k → none; `/tmp/ins.bin` only 4 bytes; nothing in `~/Downloads`.

**Tree state:** branch `feat/mode-switch`, 10 commits beyond `dev`, HEAD `751ea42`, working tree clean (all product work committed). Camera currently connected and radiometric (`37b4:0102`, serial `EA4522267`, port `1-4`). All six test suites green (`test_offline`, `test_thermal`, `test_usb_protocol`, `test_devices_mode`, `test_set_mode`, `test_radiometric_io`).

**Next steps (in order):**

1. **Decide the fix** with the user (read-loop made stride-agnostic vs `FRAME` change vs camera/state issue) — investigation is done, no code yet.
2. **Implement as one logical change** (stride-agnostic read loop recommended: try `decode_frame` on any FRAME-sized window, resync by scanning, keep `del buf[:2]` fallback).
3. **Add an offline multi-frame resync test** (replay capture logic over a static buffer with hits every 19242 B).
4. **Re-run all six suites** — keep everything green.
5. **Commit** as `thgmini: <what changed>`, then a docs-only commit referencing the new code hash.
6. **Re-run `/tmp/live_phase5.py`** — confirm throughput closer to raw stream rate (~466 KB/s, ~7 fps burst).
7. **Document Phase 5** in `docs/HANDOVER.md` + `docs/STATUS.md`; update `docs/MODE_SWITCH_PLAN.md` Phase 5 status.
8. **Optional cleanup:** scratch artifacts in `/tmp` (`capture_frame.py`, `live_phase5.py`, `diag_*.py`, `probe_mode.py`, logs); `tools/probe_mode.py` `gone()` uses non-existent pyusb `Device.is_attached`.

**Gotchas (this session):**
- `usb.core.Context()` does not exist in pyusb — use module-level `usb.core.find`.
- `dev.reset()` re-enumeration: iface 1 can be EBUSY ~44 s post-reset; poll patiently.
- Writing the video blob re-enumerates into a transitional state — radiometric direction only.
- `decode_frame` returns numpy array — use `is not None`, never truthiness.
- `FRAME`/`67724` is load-bearing across `thermal.py`, `radiometric_io.py`, `thgmini.py`, `decode_live_bulk.py`, `live_thermo.py`, `devices.py`, `tests/test_offline.py`, `TEMPERATURE.md`, `DEVICES.md` — any stride change must be scoped carefully, not blind. Capture-file tools (`decode_live_bulk.py`, `live_thermo.py`) use their **own** `dlb.FRAME = 67724`; only the live path (`thermal.FRAME` → `radiometric_io` → `thgmini._read_loop`) is affected.
- `tests/test_offline.py` fixture builds a **67724-B** synthetic frame ("67 full blocks + 590-B partial") and asserts `len(fr) == m.FRAME` — encodes the capture-file layout, not the live wire size. Changing `thermal.FRAME` requires updating this fixture.
- `devices.frame_size: int = 67724` is declared but **not read anywhere** in product code (only `tools/probe_device.py` scans it).

**How to verify:**
```
.venv/bin/python tests/test_offline.py     # expect ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py
.venv/bin/python tests/test_usb_protocol.py
.venv/bin/python tests/test_devices_mode.py
.venv/bin/python tests/test_set_mode.py
.venv/bin/python tests/test_radiometric_io.py
# live end-to-end (camera connected):
.venv/bin/python /tmp/live_phase5.py       # expect decoded >=1 frames, sane °C
```

## 2026-12-23 (Phase 4) — radiometric_io.decode_frame() live frame decoder

**What changed:** `src/radiometric_io.py` + `src/thgmini.py` +
`tests/test_radiometric_io.py` (new), commit `7ec7f9f`.

- Added pure `decode_frame(chunk)` to `radiometric_io.py` — decodes one raw
  ep-0x81 bulk chunk into a 96×96 u16 gray plane, or `None` if it is not a
  valid radiometric frame (**never raises**).  `strip_headers` / `plane_of`
  moved here (byte-identical) and exposed, so the read loop can resync and the
  gray band remains the fallback discriminator.
- **The plan's `ifr_raw_pack_header` bit-packing hypothesis is disproved by
  live capture:** the real GW192A radiometric stream is a plain `<u2` plane once
  the 2-B `02 81` header every 1002 B is stripped (plane = first 18432 B of the
  stripped payload).  Verified on a real captured frame (gray mean ≈5370,
  range 5292–5878; T4 mean 22.69 °C, min 20.5 / max 35.9).  The module
  docstring records the deviation from `MODE_SWITCH_PLAN.md`.  *(Nuance: the
  bit-packed `ifr_raw_pack_header` from RE is the vendor app's ISUSB raw-upload
  format — a different path; thgmini's UVC bulk capture is the plain plane.)*
- `thgmini.py` now imports/re-exports `strip_headers` / `plane_of` /
  `decode_frame` from `radiometric_io` (local defs removed); the read loop
  calls `decode_frame(bytes(buf[shift:shift+FRAME]))` — behaviour identical.
  `tests/test_offline.py` untouched and still green (re-exports preserved).
- `tests/test_radiometric_io.py`: synthetic frames built on the live wire
  layout (header `02 81`, 67×1002-B blocks + 590-B partial tail) → decode →
  exact plane round-trip; consistency with the `strip_headers`→`plane_of`
  pipeline; wire-layout / partial-tail length; video-mode (out-of-band) →
  `None`; empty/truncated → `None`; all-zero → `None`; no raise on garbage.
  All green (+ full six-suite regression).

**Live-validated:** the decode path is verified against a real captured frame
(above).  The full live end-to-end (mode switch → stream → decode → render) is
Phase 5.

**Next:** Phase 5 — live end-to-end validation on the GW192A (thgmini, or
`tools/boot_listener.py 300`; patience >60 s for the post-boot EBUSY).

## 2026-12-23 (Phase 3) — Live._set_mode wired into the connection flow

**What changed:** `src/thgmini.py` + `tests/test_set_mode.py`, commit `e60e251`.

- Replaced the buggy `Live._negotiate()` (wrote bytes [0:2] — already `01 00`
  in *both* modes — plus a spurious `0x0200` "commit", so it never flipped the
  real indicator) with `Live._set_mode(dev)`, built on
  `devices.get/set_thermometry_mode`:
  - **Fast path:** read the probe blob; if already `radiometric` (normal on a
    fresh plug-in) return True with **no write**.
  - **Switch path:** if stuck in video mode, flip the indicator via
    `set_thermometry_mode`, settle 0.25 s, verify by reading the blob back;
    retry up to 3×.
  - **Fail-through:** never raises (device calls wrapped defensively); on
    failure logs `radiometric mode not confirmed — reading anyway` and lets
    `_read_loop` proceed.
- Wired into `_run()` — the single convergence point for both the macOS `_race`
  and Linux `_connect_direct` paths — so one call site covers both.  Dropped
  the `usb` arg (the switch is ep0-only).
- `tests/test_set_mode.py`: stateful `ModeMockDev` (GET returns the current
  blob, SET applies the write) — no camera needed.  Covers the no-op fast path,
  video→radiometric switch + verify, indicator-only bytes [2:4] changing, and
  three fail-through cases (write rejected / undecodable blob / unexpected
  exception).  All green (+ full regression).

**Live-validated:** `_set_mode` → True on the real GW192A (fast path, already
radiometric); mode stays radiometric; clean dispose.  The switch path is covered
by the mock tests + Phase 2's live `set_thermometry_mode`.

**Next:** Phase 4 — `radiometric_io.decode_frame()` (strip the 1002-B headers →
96×96 `<u2` plane → T4), reusing the module-level `strip_headers`/`plane_of`
already in `thgmini.py`.

## 2026-12-23 (Phase 2) — devices.py thermometry-mode helpers + mock tests

**What changed:** `src/devices.py` + `tests/test_devices_mode.py`, commit
`64cbae1`.  Two pure fail-through helpers built on `usb_protocol`:

- `get_thermometry_mode(dev, timeout=1000)` — GET_CUR the probe blob →
  `parse_mode`; returns `'radiometric'`/`'video'` or `None` on any device
  error (EBUSY/timeout/stall) or undecodable blob.  Never raises.
- `set_thermometry_mode(dev, mode, timeout=1000)` — read-modify-write of the
  mode indicator (GET → `set_mode` → SET_CUR); `True` on ack, `False` on any
  device error.  An unknown mode name raises `ValueError` up front (fail-fast,
  before any device I/O).

`tests/test_devices_mode.py` uses a `MockDev` that records `ctrl_transfer`
calls — no camera/pyusb needed.  Covers decode, addressing (unit 1, selector
0x01, len 48), read-modify-write (only bytes [2:4] change), graceful None/False
on device errors, fail-fast ValueError.  All green (plus full regression).

**Live-validated:** `get_thermometry_mode` → `radiometric` on the real GW192A;
`set_thermometry_mode(dev,'radiometric')` → True, device stays radiometric,
reads work on the same handle.  Gotcha: a read *immediately* after a write can
transiently return `None` (device settling) — Phase 3 should settle/retry on
the same handle after switching.

**Next:** Phase 3 — `Live._set_mode()` in `src/thgmini.py`.  Replace the buggy
`_negotiate()` (writes bytes [0:2] — already `01 00` in both modes — plus a
spurious `0x0200` "commit", so it never actually flips the mode) with
`devices.set_thermometry_mode`, wired into both connection paths, fail-through,
verify-by-observation.

## 2026-12-23 (Phase 1) — usb_protocol.py module + offline tests

**What changed:** `src/usb_protocol.py` (new pure module) +
`tests/test_usb_protocol.py` (new offline suite), commit `a90c9de`. Implements
the probe-blob mode control found empirically:

- `mode_indicator(mode)` — `'radiometric'`→`01 03`, `'video'`→`02 02`;
  `ValueError` on unknown names.
- `parse_mode(blob)` — mode name from blob bytes [2:4], graceful `None` for
  empty/short/unknown blobs (also accepts `bytearray`).
- `set_mode(blob, mode)` — read-modify-write copy with bytes [2:4] replaced
  (input never mutated); `ValueError` on bad mode / short blob.
- UVC addressing constants (`BM_REQ_IN/OUT`, `BREQ_GET_CUR/SET_CUR`,
  `W_VALUE`, `W_INDEX`, `GET_LEN`, `BLOB_LEN`, `MODE_OFF`) as the single source
  of truth for `devices.py`.

Pure bytes in/out — no pyusb/tkinter. The test suite uses the golden radio/video
blobs captured from the live camera (asserts 34 B, differ only at [2,3]).
`test_usb_protocol.py` + `test_offline.py` + `test_thermal.py` all green.

**Next:** Phase 2 — `src/devices.py` `get_thermometry_mode(dev)` /
`set_thermometry_mode(dev, mode)` built on the usb_protocol constants + the
detach_kernel_driver recipe; then Phase 3 `Live._set_mode()` in `thgmini.py`.

## 2026-12-23 (empirical probing) — mode-switch mechanism found on the live camera; simpler than the ISUSB assumption

**Current focus:** Phase 0 empirical probing of the live GW192A (camera present:
`37b4:0102`, serial `EA4522267`, port `1-4`). Goal: find the real UVC
video ↔ radiometric control surface and reconcile it with the RE'd ISUSB protocol.

**Headline: the mode switch works via a plain UVC control transfer — NO ISUSB
framing, NO login, NO AES.** The THG Start app's ISUSB protocol (login/AES/
CommHead, fully mapped in [USB_PROTOCOL_RE.md](USB_PROTOCOL_RE.md)) is *not* the
device's mode control surface. The real surface is a 34-byte "probe blob" on a
UVC extension unit:

- **Addressing:** `wIndex=1` (or `0x0101`; high byte ignored), selector in the
  `wValue` high byte. **Not** the handover's `wIndex=(1<<8)|0x0a` (unit 0x0a) —
  that returns `Entity not found` on this firmware.
- **Read mode:** `GET_CUR(0xA1, 0x81, wValue=0x0100, wIndex=1, wLength=48)` →
  34-byte blob. **Bytes [2:4] = mode indicator:** `01 03` = RADIOMETRIC,
  `02 02` = VIDEO. Rest is device state (contains `c8 ef`, `d0 07`, tail
  `03 01 00 01`).
- **Set mode:** read-modify-write — GET_CUR → set bytes [2:4] to the target
  indicator → `SET_CUR(0x21, 0x01, wValue=0x0100, wIndex=1, data=<34-B blob>)`.
  The radio and video blobs differ **only** in bytes [2:4], so this is
  device-agnostic.
- **Radiometric direction (thgmini's need):** clean switch, no re-enumeration;
  bulk stream flips VIDEO→RADIO and decodes through `T4`/`L_env` to real room
  temps — verified **22.4 °C [19.9, 32.3]** (eps=0.91, ta=22, refl=20,
  `display` model).
- **Video direction:** triggers device re-enumeration (PID stays `0102`; string
  descriptors briefly unreadable); clean video needs uvcvideo to re-bind and
  negotiate — with uvcvideo detached the camera lands in a degraded "state C"
  (gray band + corrupted pixels). Not needed for thgmini.

**Other confirmed findings:**
- **No bulk-OUT endpoint** (only `0x83` interrupt-IN maxpkt 16 + `0x81` bulk-IN
  maxpkt 512) → all control is over ep0.
- **uvcvideo blocks ep0** (`EBUSY`) while it holds either interface. Root-free
  workaround: `d.set_configuration()` → `d.detach_kernel_driver(0)` →
  `d.detach_kernel_driver(1)` → `usb.util.claim_interface(d, 1)`. After
  `d.reset()` uvcvideo re-binds both interfaces and the camera comes up in clean
  video.
- **Boot state:** first cold plug-in came up RADIOMETRIC (uvcvideo had bound only
  iface 0); `d.reset()` → uvcvideo binds both → video. Blob bytes [2:4] report
  the mode reliably.
- **Radiometric decode chain confirmed on live data:** strip the `02 81` header
  every 1002 B → 96×96 `<u2` plane (first 18432 B of the 67724 B frame) →
  `T4(gray, slope, b, L_env(ta, refl, eps))`.

**Corrections to earlier assumptions (this session):**
- Handover control addressing (`wIndex=(1<<8)|0x0a`, unit 0x0a on iface 0) is
  **wrong** on this firmware → `Entity not found`. Real surface is `wIndex=1`.
- Handover's "ISUSB 2033 mode switch" is **not needed** — mode is a simple
  probe-blob control. (ISUSB/login/AES stay mapped in USB_PROTOCOL_RE.md for
  other commands; out of scope here.)
- The earlier "SET_CUR accepts any payload, no stream change" sweep used lengths
  0/1/3/27/31/41 — never the 34-byte blob — which is why it never switched mode.

**Tree state:** branch `feat/mode-switch` (cut from `dev` @ `4409068`). No
product code yet — findings + `tools/probe_mode.py` + doc updates. Camera is
currently in clean radiometric (~22 °C). `tests/test_offline.py` +
`tests/test_thermal.py` unchanged/green.

**Next steps (in order):**

1. **Phase 1:** `src/usb_protocol.py` — pure module: probe-blob mode indicator
   parse/build (bytes [2:4]) + `tests/test_usb_protocol.py` (offline).
2. **Phase 2:** `src/devices.py` — `get_thermometry_mode(dev)` /
   `set_thermometry_mode(dev, mode)` using `wIndex=1` addressing + the
   detach_kernel_driver recipe.
3. **Phase 3:** `Live._set_mode()` in `thgmini.py` wired into both connection
   paths, verify-by-observation (blob bytes [2:4] / stream class), retry,
   **fail-through** (no regression of current behavior).
4. **Phase 4:** `radiometric_io.decode_frame()` — encapsulate strip-header →
   plane → T4 (keep `plane_of` as fallback discriminator).
5. **Phase 5:** live validation with thgmini (mode switch + radiometric render).

**Gotchas (new this session):**
- Mode switch = probe-blob SET_CUR on `wIndex=1` (not unit 0x0a, not ISUSB).
- ep0 control is `EBUSY` while uvcvideo is bound → `detach_kernel_driver()`
  first (root-free; `sudo`/sysfs unusable — no password/TTY).
- Writing the video blob re-enumerates the device; the radio blob is clean.
- After `d.reset()` uvcvideo re-binds → camera comes up video; thgmini must
  detach uvcvideo + set radiometric.
- `devices.find()` has no `timeout` kwarg; pyusb `Device` has no `is_attached`.
- Camera has no battery: unplug = power cycle; `d.reset()` is the fast
  replug-equivalent for a clean state.

**How to verify:**
```
.venv/bin/python tests/test_offline.py     # expect ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect ALL THERMAL TESTS PASS
# live mode probe (camera connected, uvcvideo detached):
.venv/bin/python tools/probe_mode.py --baseline
```

## 2026-12-23 — mode-switch implementation plan written

**Current focus:** turn the recovered UVC/ISUSB protocol into shipped code.
No code written yet — planning only this session.

**What changed:** new **`docs/MODE_SWITCH_PLAN.md`** — the phased
implementation plan for the GW192A mode switch + radiometric frame parser
(Phase 0: radare2 to close the remaining unknowns — CommHead layout,
UVC selector value, XML payload schema, login-mandatory?; Phase 1:
`src/usb_protocol.py` pure module + `tests/test_usb_protocol.py`; Phase 2:
`src/devices.py` `get/set_thermometry_mode` + `set_stream_encode_param`;
Phase 3: `Live._set_mode` in `thgmini.py` wired into **both** connection
paths with fail-through so nothing regresses; Phase 4: `ifr_raw_pack_header`
parser in `radiometric_io.py`; Phase 5: live validation with
`tools/boot_listener.py`). STATUS.md blocker section now links to the plan.

**Tree state:** branch `dev` (2 docs commits ahead of origin); plan + doc
updates uncommitted at time of writing. `tools/boot_listener.py` still
untracked. Camera physically absent — Phase 0–4 are all doable offline.

**Next steps (in order):**

1. Cut `feat/mode-switch` from `dev`; commit this plan.
2. **Phase 0:** radare2 pass on the anchors listed in the plan table
   (`0x10224b64f` ConvertData, `0x102407310` Excute, `0x10223714c`
   DoControlDataSyncDetached call site, `0x102239336` PackageSendData);
   record recovered constants in `docs/CAMERA_PROTOCOL.md` or an appendix to
   the plan.
3. Phase 1: `src/usb_protocol.py` + tests (pure, no camera).
4. Phases 2–4 offline; Phase 5 when the camera is back.

**Gotchas:** all previous-session gotchas still apply (boot EBUSY ~44 s,
camera dies on unplug, `02 81` framing in both modes, selector 0x01 is an
*assumption* until Phase 0 confirms it, login/AES requirement unknown).

**How to verify:** `.venv/bin/python tests/test_offline.py` +
`tests/test_thermal.py` green (unchanged this session); new
`tests/test_usb_protocol.py` once Phase 1 lands.

---

## 2026-12-22 (radare2 disassembly session) — UVC/ISUSB wire protocol recovered; ready to implement mode switch

**Current focus:** implement the GW192A mode switch (UVC video → radiometric) and the bit-packed radiometric frame parser in thgmini.

**Radare2 disassembly findings (this session):**

*UVC control surface (VC_EXT_UNIT):*
- Extension Unit descriptor at iface 0: `bUnitID=0x0a` (10), GUID `41769ea2-04de-e347-8b2b-f4341aff003b`, `bNumControls=1`, `bControlSize=3`, `bmControls=0x000000`.
- This is the **vendor-specific control unit** — mode switches go here via `SET_CUR`/`GET_CUR` on the extension unit.

*`CUsbDriverLibuvc::DoControlDataSyncDetached` log format (at 0x10223714c):*
```
"CUsbDriverLibuvc::DoControlDataSyncDetached[%s] byRequestType[0x%02x], byRequest[0x%02x], wValue[0x%04x], Sub-function[0x%02x], wIndex[0x%04x], dwDataLen[%d], iLen[%d], Data[0x%02x...]"
```
→ The UVC control transfer uses: `byRequestType`, `byRequest` (SET_CUR=0x01/GET_CUR=0x81), `wValue=(ControlSelector<<8)`, `Sub-function` (low byte of wIndex), `wIndex=(Interface<<8)|UnitID`.

*ISUSB `CommHead` (from `CUsbProtocolISUSB::PackageSendData` at 0x102239336):*
```
CommHead{ wHeadLen, byHeadVersion, dwLength, dwCommand, dwDataLen, dwUserID, dwSessionID, byNumOfTransData }
```
- `dwCommand` = the `tagUSB_*` command ID (2033 for THERMOMETRY_MODE set).
- Login handshake: `INTER_AES_KEY_REQ` → `INTER_LOGIN_INFO` → `INTER_ENCRYPT_AND_CHKSUM`.

*Mode-switch command IDs (from typeinfo/vtable at 0x102407200+):*
- **2032/2033**: `USB_THERMOMETRY_MODE` (get/set) — video ↔ radiometric
- **2129/2130**: `THERMOMETRY_STREAM_ENCODE_PARAM` — `stream_with_raw`, `image_mode`, `temp_range_idx`, `raw_upload_interval`
- 2030/2031: `THERMOMETRY_BASIC_PARAM`
- 2034/2035: `THERMOMETRY_REGIONS`
- 2011: `SYSTEM_DEVICE_INFO`

*`ConvertData<USB_THERMOMETRY_MODE>` serializer (at 0x10224b64f):*
- Serializes the mode payload to XML (TinyXML) → sent via ISUSB `CommHead` + UVC control transfer on VC_EXT_UNIT.

*Radiometric frame format (confirmed):*
- `Raw Data Info Header` (`IMAGE_RAW_DATA_MAGIC_HEAD`) → `ifr_raw_pack_header{w,h,headerSize,totalLen,rawTotLen,tmDataLen,gainVal,occupyBits,validBits,...}` → **bit-packed** raw (`occupyBits`/`validBits`) + **separate temperature segment** (`tmDataLen`) + `gainVal` → possibly compressed (`unCompress`/`BareBlock`).

**Implementation plan (next steps, in order):**

1. **Create `src/usb_protocol.py`** — pure Python module (no tkinter/USB):
   - `ISUSBCommHead` dataclass + `pack()`/`unpack()` (little-endian).
   - `build_thermometry_mode_set(mode: int)` → returns (ISUSB payload bytes, UVC control params).
   - `build_stream_encode_param(stream_with_raw=1, image_mode=..., temp_range_idx=..., raw_upload_interval=...)`.
   - `parse_ifr_raw_pack_header(buf: bytes)` → `IfrRawPackHeader` with bit-packing decode + temperature segment extraction.

2. **Extend `src/devices.py`** — add `set_thermometry_mode(dev, mode)` and `set_stream_encode_param(dev, params)` using pyusb `ctrl_transfer` on the VC_EXT_UNIT (interface 0, unit 10):
   - `bmRequestType=0x21` (Class|Interface|Out), `bRequest=0x01` (SET_CUR), `wValue=(selector<<8)`, `wIndex=(1<<8)|0x0a`, `data=ISUSB_payload`.
   - Selector for THERMOMETRY_MODE: likely 0x01 (first control in extension unit).

3. **Modify `src/thgmini.py` `Live._connect_direct` / `_negotiate`**:
   - After claiming iface 1, call `set_thermometry_mode(dev, RADIOMETRIC_MODE=1)` + `set_stream_encode_param(...)`.
   - Verify stream changes from ~346 KB/s (video) to ~846 KB/s (radiometric) and `plane_of()` passes.

4. **Update `src/radiometric_io.py`** with `ifr_raw_pack_header` parser; replace `strip_headers`/`plane_of` logic.

5. **Test on live camera** (re-plug, re-arm `tools/boot_listener.py` with >60 s patience).

**Tree state:** branch `dev`, no product code changes yet. Strings artifacts at `/tmp/main.strings` etc. `tools/boot_listener.py` untracked. Camera physically absent.

**Gotchas:**
- The camera boots in UVC video mode; mode switch **must** be sent before streaming.
- `uvcvideo` binds iface 0 — but we only need iface 1 for bulk IN; control transfers on iface 0 (VC_EXT_UNIT) should work even with `uvcvideo` bound.
- `DoControlDataSyncDetached` "Sub-function" = low byte of `wIndex` — for VC_EXT_UNIT this is the Unit ID (0x0a).
- Radiometric frames are **not** a plain u16 plane — bit-packing + temp segment must be decoded.
- Camera dies on USB unplug (no battery).

## 2026-12-22 (RE + disassembly decision) — RE complete at strings level; pivoting to radare2 disassembly for exact wire bytes

**Current focus:** finish the protocol implementation by recovering the **exact UVC control-transfer bytes** and ISUSB login/handshake sequence needed to switch the GW192A into radiometric mode and parse its bit-packed frames.

**Decision:** The strings/symbol-level RE of `THG Start.app` is complete and fully mapped (see prior session entry). The remaining unknowns are **code immediates** (UVC `byRequestType`/`byRequest`/`wValue`/`wIndex` for `DoControlDataSyncDetached`, ISUSB `CommHead` byte layout, `dwCommand` for cmd 2033, AES handshake). **REA/Ghidra timed out** on the 98 MB binary. **Pivoting to radare2** (available, fast, full timing control) to disassemble the mode-switch code paths.

**What's known (from strings/symbols, prior session):**
- App = HIKMICRO Viewer (`PM_HIKMICROViewer_AppCmp_iOS`), SDK = `HCUSBSDK`.
- Transport = UVC (libuvc, statically linked) + ISUSB (`CommHead{...}` + login/AES).
- Mode switch: `USB_THERMOMETRY_MODE` (cmd **2032 get / 2033 set**) + `THERMOMETRY_STREAM_ENCODE_PARAM` (**2129/2130**).
- Radiometric frames: `Raw Data Info Header` + `ifr_raw_pack_header` (bit-packed, `occupyBits`/`validBits`, separate `tmDataLen` temperature segment, `gainVal`, possibly compressed).
- Device detection: `USB_THERMAL_UVC_V20_TYPE` / `USB_ACS_ISUSB_TYPE` (VID 0x37B4, PID 0x0102/0x0106).

**What we still need (disassembly targets):**
1. `ConvertData<USB_THERMOMETRY_MODE>` at **`0x10224b65f`** (log string: "ConvertData<USB_THERMOMETRY_MODE>, send buffer n...") → trace to `CUsbDriverLibusb::DoControlDataSyncDetached` to extract the literal `byRequestType`/`byRequest`/`wValue`/`Sub-function`/`wIndex`/`dwDataLen`.
2. Mangled `CUsbCommandConfig<2033, tagUSB_THERMOMETRY_MODE>::Excute` at **`0x102407310`** (or `0x1067a1869`/`0x1067a1896`) → ISUSB `dwCommand` for 2033.
3. Command-name table at **`0x102242761`** ("BASIC_PARAM USB_THERMOMETRY_MODE...") → enumerate all cmd IDs near it.
4. `CUsbProtocolISUSB::PackageSendData` / `CheckHeadValid` / `ConvertData<INTER_*>` → `CommHead` struct layout, login (`INTER_AES_KEY_REQ`), AES handshake.

**radare2 anchors confirmed working:**
- Binary loads (exit 0), string search fast; "encrypted data" errors are benign (opaque sections skipped).
- r2pipe available in `.venv` for scripted analysis.

**Tree state:** branch `dev`, no product code changes. Strings artifacts at `/tmp/main.strings` etc. `tools/boot_listener.py` untracked. Camera physically absent.

**Next actions (in order):**
1. Disassemble the four anchors above with radare2/r2pipe; extract control bytes, CommHead layout, login sequence.
2. Write a Python prototype `set_thermometry_mode()` (pyusb + ISUSB `CommHead` builder + login stub) in `src/devices.py` or a new `src/usb_protocol.py`.
3. Implement `ifr_raw_pack_header` parser in `src/radiometric_io.py` (bit-packing + `tmDataLen` temp segment).
4. Test on camera once re-plugged (re-arm `tools/boot_listener.py` with >60 s patience).

**Gotchas:** `DoControlDataSyncDetached` logs `byRequestType[0x%02x], byRequest[0x%02x], wValue[0x%04x], Sub-function[0x%02x], wIndex[0x%04x]` — these exact format strings are in the binary and will reveal the values at the call sites. The ISUSB `dwCommand` is the `tagUSB_*` cmd ID (2033), but the `CommHead` framing (version/length/check) must be right. Camera dies on USB unplug (no battery).

## 2026-12-22 (RE session) — reverse-engineered THG Start.app: camera protocol mapped

**Current focus:** RE of the official vendor app (`Applications/THG Start.app`,
decrypted iOS IPA) to learn how it drives the camera — motivated by the 0-frames
live bug. **Analysis only; no product code changed.**

**Headline: the app is a rebranded HIKMICRO Viewer; the camera protocol is fully
mapped (strings/symbol level).**

- **THG Start** (`com.guardExpert.otherStart`) = **HIKMICRO Viewer** (build path
  `PM_HIKMICROViewer_AppCmp_iOS`, symbol `ods_HIKMICROViewer_Abstract_THG_Start`,
  Flutter channel `hikChannel`, Bonjour `_hik_micro._tcp`). Camera SDK =
  **`HCUSBSDK`** (Hikvision USB SDK; namespaces `HCUSBSDK::AccessCommand`,
  `CUsbProtocol*`, `CUsbDriverLibuvc`).
- **Transport:** UVC (libuvc) + a custom **ISUSB protocol** on top. ISUSB frame =
  `CommHead{wHeadLen, byHeadVersion, dwLength, dwCommand, dwDataLen, dwUserID,
  dwSessionID, byNumOfTransData}` + payload; login (`tagUSB_USER_LOGIN_INFO`) +
  AES key exchange (`INTER_AES_KEY_REQ`, `INTER_ENCRYPT_AND_CHKSUM`).
- **Commands:** `CUsbCommandConfig<cmdId, tagUSB_*>` (~558 IDs recovered).
  **Mode-switch commands identified:** **`USB_THERMOMETRY_MODE` (2032 get /
  2033 set)** = video↔radiometric; **`INTER_THERAML_THERMOMETRY_STREAM_ENCODE_PARAM`
  (2129/2130)** = radiometric stream config (`stream_with_raw`, `image_mode`,
  `temp_range_idx`, `raw_upload_interval`); `USB_SET_VIDEO_PARAM` /
  `CUsbDriverLibuvc::InitGetStream/SetAllVideoParam` (format/res/fps).
- **Radiometric frame = NOT a plain u16 plane:** a `Raw Data Info Header`
  (`IMAGE_RAW_DATA_MAGIC_HEAD`, `Decompose_Raw_Data_Info_Header`) +
  **`ifr_raw_pack_header{w,h,headerSize,totalLen,rawTotLen,tmDataLen,gainVal,
  occupyBits,validBits,viType,zoom…}`** — **bit-packed** raw (`occupyBits`/
  `validBits`) + a **separate temperature-data segment** (`tmDataLen`) +
  `gainVal`, possibly compressed (`unCompress`). Super-resolved 96×96→192×256
  via TSR/NPU (`AISuperResHelper`).

**Root cause of the 0-frames bug (confirmed):** thgmini never sends the mode
commands, so the camera stays in **UVC video** (YUY2/NV12) → `plane_of()` →
`None` → 0 frames. And even in radiometric mode the "plain 96×96 u16 plane at a
fixed offset" assumption is **wrong** — the real format is bit-packed raw + a
temperature-data segment. **Fixing live capture = implement ISUSB + login +
mode-switch + a Raw-Data-Info-Header parser (substantial work).**

**Tree state:** branch `dev`, **no code changes** (pure RE). Strings artifacts
(regenerable): `/tmp/main.strings` (308k lines, main 98 MB binary),
`/tmp/app.strings` (Dart), `/tmp/chi.strings`. `tools/boot_listener.py` still
untracked. Camera is **physically absent** (re-plug needed for live tests).

**Next steps (need user direction):** (1) **disassemble** (REA/Ghidra/otool) the
mode commands' `Excute()` + `CUsbDriverLibuvc::DoControlDataSyncDetached` to
recover the **exact UVC control bytes** (byRequestType/byRequest/wValue/wIndex),
CommHead byte layout, login sequence, and `THERMOMETRY_MODE`/`temp_ctrl_cfg`
values; (2) **implement** the ISUSB mode-switch + frame parser in thgmini; (3)
optionally write a full `docs/CAMERA_PROTOCOL.md` reference.

**Gotchas:** the exact control-transfer bytes are code immediates, **not** in
strings — only disassembly recovers them; the command IDs (2032/2033, 2129/2130)
are `dwCommand` values, **not** UVC request codes. Some protocol details are
**[inferred]** (login requirement, transport endpoint). The app also bundles
HCNetSDK + SADP/ISAPI activation XML — those are the **network/IP-camera** path,
not USB. `C_HI_Framework` is a UI module manager, **not** the camera SDK (red
herring, ruled out).

## 2026-12-22 (late) — live-camera debugging: GW192A is in UVC **video** mode, not radiometric

**Current focus:** the camera connects and `iface 1` *can* be claimed in the
settled state, but `Live` decodes **zero frames** (`live=0q`). Diagnosed why
the `0x81` bulk stream carries no decodable radiometric plane. **Root cause
identified: the camera is streaming UVC *video* (8-bit YUY2/NV12-class), not
the radiometric 96×96 u16 plane.** Also discovered that after a full
power-cycle `iface 1` is **EBUSY for ~44 s** and the camera then
**disconnected**. No product code changed — this was pure diagnosis.

**What changed (branch `dev`, UNCOMMITTED):**

- Added `tools/boot_listener.py` — diagnostic tool (stdlib + pyusb + numpy, no
  GUI, no root). Waits for an unplug, then for re-enumeration, claims iface 1
  at t=0 and logs a timestamped timeline of the bulk stream (bytes/sec +
  radiometric-vs-video classification). Tolerates the 0106→0102 re-enumeration.
  **Not product code**; safe to delete or keep as a bring-out aid.

**Findings (this session):**

*The device is dual-mode — this is the smoking gun:*

- The full config descriptor (wTotalLength=396, read via iface 0) contains
  **two `VS_EXT_UNIT` descriptors on iface 1 that embed ASCII pixel-format
  names**: `1b 24 04 01 05 59 55 59 32 …` = **"YUY2"** and
  `1b 24 04 02 01 4e 56 31 32 …` = **"NV12"** — both 8-bit UVC video formats
  (exactly what iOS/AVFoundation and generic UVC hosts use for preview).
  Plus 5× `subtype-0x05` format descriptors (indices 1,2,3,4,8,9) and a
  `06 24 0d` compression ext. So the camera is **dual-mode**: UVC video *or*
  radiometric (thgmini). It is currently in **video** mode.
- iface 0 = VideoControl (class 0x0e sub 0x01, 5 endpoints, isochronous
  `0x83` maxpkt 1288, `VC_EXT_UNIT` GUID `41769ea2-04de-e347-8b2b-f4341aff003b`);
  iface 1 = VideoStreaming/vendor (class 0x0e sub 0x02, bulk IN `0x81` maxpkt
  512). `bcdUVC = 0x0502` (UVC 1.10).

*The current stream is video, not radiometric:*

- Steady **~346,350 B/s** on `0x81`; per-second counts differ by exactly
  **1002** → the stream is framed as 1002-B transfers with a `02 81` header at
  offsets 0, 1002, 2004, … (the *same vendor framing* as the documented
  radiometric layout — framing alone does **not** imply radiometric).
- But the stripped payload is **not** the gray plane: `plane_of()` → `None`;
  first 18432 B as u16 have mean ≈ 26000, min ≈ 0–9, max ≈ 65532–65535
  (full-range / 8-bit-like), and **no** 18432-B window in a frame lands in the
  3000–7000 gray band. That is video data in vendor framing.
- Expected radiometric rate ≈ 67,724 B × ~12.5 fps ≈ **846 KB/s**; observed
  346 KB/s → wrong mode.

*Software knobs all ruled out (done without root):*

- `Live._negotiate()` is a **NO-OP**: it reads the 48-B probe
  `01 00 02 02 80 1a 06 00 … c8 ef … 03 01 00 01`, sets `buf[0]=1, buf[1]=0`
  (already those values) and writes it back. Stream is byte-identical with and
  without it.
- Probe/commit byte sweep (commit `buf[0]`∈{0..5}, `buf[1]`∈{0,1,2} via
  `0x21/0x01` wValue 0x0100 probe + 0x0200 commit): **every case still streams
  video.** Mode is *not* selectable via VS_PROBE_COMMIT bytes.
- `set_configuration(1)` → **EBUSY** (kernel: "interface 0 claimed by uvcvideo
  while 'python' sets config #1").
- `detach_kernel_driver(1)`: no kernel driver bound to iface 1.1; `uvcvideo`
  binds only `1-4:1.0` (iface 0). `uvcvideo` refcount **0** → no V4L2 consumer
  is streaming; the video on `0x81` is the **camera firmware** streaming on its
  own. Persistent `uvcvideo 1-4:1.0: Non-zero status (-32)` (EPIPE) on the
  status-completion handler after each enumeration.

*Enumeration / power:*

- The camera re-enumerates `0106 "Thermal Imager"` → `0102 "Camera"` on some
  boots (13:44, 15:51); most boots go straight to `0102`. The PID does **not**
  determine the mode (radiometric worked on a plain `0102` at 14:43).
- The camera has **no battery / power button** — it dies when unplugged
  (user-confirmed), so replug = full power cycle.

*NEW — boot behaviour (via `tools/boot_listener.py`, this session):*

- After a **full power-cycle** (unplug → ~3 s → replug): the camera enumerates
  as `0102` (addr 40, port 4) but **iface 1 is `EBUSY` for ~44 s** — the
  listener could not claim it even once.
- At ~44 s after re-plug the camera **disconnected** ("No such device"); it was
  then completely absent (no device, no `/dev/video*`, interfaces unbound).
  **Unclear whether the user unplugged it or the firmware crashed / power-cycled
  on its own — confirm with the user.**
- Contrast: in the *settled* state (camera plugged a while) iface 1 was freely
  claimable and streamed video at 346 KB/s. So **boot ≠ settled**.
- Earlier, right after the 16:26:41 re-enumeration, a **transient** was caught
  where the camera emitted slow (~1.25 KB/s) `02 81`-framed data before
  settling back into the 346 KB/s video stream.

*Radiometric demonstrably worked before:*

- Status-log history: at **14:43** streaming worked ("streaming: 25 frames" →
  "500 frames"), so this camera/firmware *can* produce radiometric frames.
  Something changed since then (mode/state), not the code.

**State of the tree:** branch `dev`; `tools/boot_listener.py` is new and
**uncommitted** (diagnostic aid); **no product code changed** this session.
`tests/test_offline.py` + `tests/test_thermal.py` still green (untouched).
Not pushed. `main` untouched.

**Open questions:**

1. Why is iface 1 **EBUSY for ~44 s** after boot? (Firmware init holding the
   interface? uvcvideo? a stale handle from a previous process?)
2. Did the camera disconnect because the user unplugged it, or did it crash /
   power-cycle on its own?
3. Does iface 1 become claimable if we wait **> 44 s**? Does the camera ever
   boot *radiometric*, or does it always default to video?
4. What puts the camera into radiometric mode — a vendor control on the
   `VC_EXT_UNIT` (GUID `41769ea2-…`), the iOS/GOYOJO app, or a camera setting?
5. What was different at the 14:43 success (camera state / firmware / session)?

**Next steps (in order):**

1. **Re-run `tools/boot_listener.py`**, but after re-plug **wait > 60 s** to see
   whether iface 1 frees up and what the boot stream looks like once it does.
   Confirm with the user whether the ~44 s disconnect was manual or a crash.
2. **Test the uvcvideo hypothesis (needs root):** unbind `uvcvideo` from
   `1-4:1.0` (or blacklist it), replug, and see whether the camera boots
   *radiometric*. If yes, the fix is to keep uvcvideo off the device (or switch
   mode) before claiming.
3. **Dig the vendor control surface:** the `VC_EXT_UNIT` GUID `41769ea2-…` and
   the VS_EXT_UNITs "YUY2"/"NV12" are the likely mode-switch surface; compare
   against what the GOYOJO/InfiRay app sends if a USB capture is available.
4. **Check the vendor app:** does GOYOJO / THG Start expose a "radiometric /
   measure mode" that must be enabled before thgmini can see the plane?
5. Once a live radiometric stream is restored: finish the **step-1 live smoke
   check** (palette/invert/units), then proceed to **step 2** (measurement
   tools, plan §A.1–A.7).

**Gotchas (new this session):**

- **The camera is dual-mode and is currently in UVC video mode.** thgmini has
  **no mode-switch logic** — it assumes the camera is already radiometric. A
  mode guard/switch is a candidate follow-up (see next steps).
- **After boot, iface 1 is EBUSY for ~44 s** — don't conclude "camera broken"
  from one early failed claim; wait and retry.
- The `02 81` framing is the vendor *transfer* framing and appears in **both**
  modes; the **payload** is what differs (gray plane vs video). Don't infer
  radiometric from `02 81` alone.
- `plane_of()`'s gray band (3000–7000, min>1000, max<7500) is a good
  discriminator: video payload is full-range u16 (min ~0, max ~65535) and fails
  it; radiometric passes.
- **Never kill `UVCAssistant` / system processes** to free the device (freezes
  the machine). `tools/boot_listener.py` is an ordinary user process — safe to
  kill.
- `devices.find()` / claim helpers need the `usb` package (not just
  `usb.core`); `Endpoint` objects are not iterable; a direct
  `GET_DESCRIPTOR(0x24)` on iface 1 stalls (pipe error) — read the whole config
  descriptor via iface 0 instead.

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect: ALL THERMAL TESTS PASS
# boot capture (run first, then unplug/replug; wait >60 s after re-plug):
.venv/bin/python tools/boot_listener.py 300
```

---

## 2026-12-22 — roadmap steps 0–1 implemented (branch `dev`)

**Current focus:** implementation kickoff on new branch `dev` (cut from
`docs/feature-planning` @ `398407e`). Step 0 (module refactor) and step 1
(quick wins: units + palettes/inversion) are done; step 2 (measurement
tools) is next.

**What changed (branch `dev`, commits `5ea512d`, `f59210a`):**

- `5ea512d` step 0: created `src/thermal.py` (MODELS, L_env, T4, make_lut,
  THG_LUT_B64, FRAME/W/H/PLANE moved out of `thgmini.py`, re-exported there
  so `tests/test_offline.py` keeps passing); stubs `src/measure.py`,
  `src/scenes.py`, `src/radiometric_io.py` with planned APIs documented.
- `f59210a` step 1: `thermal.make_lut(name, invert=False)` + new palettes
  `white_hot`/`black_hot`/`arctic`; `thermal.to_unit`/`fmt_t`/`UNITS` for
  °C/°F/K (display-only; math stays °C). GUI: Units combobox + "Invert
  palette" checkbox in the Image section; palette combobox extended; markers,
  OSD block and legend ticks all format via `fmt_t`. New
  `tests/test_thermal.py` (palettes, inversion symmetry, units).

**State of the tree:** branch `dev`, working tree clean, 2 commits ahead of
`docs/feature-planning`. Not pushed. `main` untouched.

**Verification done:** `tests/test_offline.py` + `tests/test_thermal.py`
both green; GUI launch smoke (window + tick loop, no crash); offline render
smoke over 7 palettes × invert × 3 units on a synthetic plane; `_rot_pos`/
`_unrot_pos` round-trip under rotation + mirror.

**Next steps (in order):**

1. **Live GW192A smoke check** of step 1 (palette/invert/units in the live
   view) — the only guardrail item still open for steps 0–1.
2. **Step 2:** measurement tools (plan §A.1–A.7) in `src/measure.py` +
   `tests/test_measure.py`: Tool/MeasurementManager model first (pure,
   offline-testable), then canvas interaction (A.3 state machine), render
   integration, results table, presets. Critical path — alarms (step 3) and
   capture (step 6) hang off it.
3. Confirm **D2** (radiometric format) before starting step 6.

**Gotchas (new this session):**

- `black_hot` must be built from the *reversed* linspace (`t[::-1]`), not
  `1.0 - t`: `(255-i)/255` vs `1 - i/255` differ by 1 ULP and the `**1.25`
  exponentiation amplifies it into ±1 RGB steps — the invert-symmetry test
  caught this.
- `thgmini.py` re-exports the moved thermal names (`from thermal import …`);
  keep that when adding new pure helpers so `test_offline.py` (`import
  thgmini as m`) keeps working.
- Previous-session gotchas still apply (certified anchors, sensor-space
  geometry, plug-in race / udev for live checks).

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect: ALL THERMAL TESTS PASS
.venv/bin/python src/thgmini.py            # GUI smoke (camera required for live)
```

---

## 2026-12-22 — planning phase completed

**Current focus:** feature planning for closing the gap vs. major thermal apps.
Implementation not started.

**What changed (branch `docs/feature-planning`, on top of `main` @ `5566017`):**

- Added `docs/GAP_ANALYSIS.md` — thgmini vs. FLIR ONE / Seek / InfiRay /
  Topdon / Testo / Hikvision / Guide / THG Start / DIY-Thermocam; feature
  matrix + prioritized gaps.
- Added `docs/IMPLEMENTATION_PLAN.md` — detailed plan for groups A (measurement
  tools), B (alarms), C (display/imaging), D (capture/media), F (advanced
  radiometry); E and G deferred; includes module-refactor prerequisite (§1),
  key decisions D1–D6, tests and acceptance criteria per group.
- Added `docs/ROADMAP.md` — the desirable implementation path (steps 0–7,
  critical path `0 → 2 → (3, 6)`, parallel tracks 1 and 5, guardrails).
- Added `AGENTS.md`, `docs/STATUS.md`, `docs/HANDOVER.md` (this file).

**State of the tree:** branch `docs/feature-planning`; working tree clean after
the docs commit. `main` untouched. Not pushed yet.

**Next steps (in order):**

1. Confirm decision **D2** (radiometric format: embedded `APP2` segment —
   recommended — vs. sidecar files). D1 (module refactor) is recommended "yes".
2. **Step 0:** module refactor per plan §1 — move `MODELS`/`L_env`/`T4`/
   `make_lut`/constants into `src/thermal.py` (re-export from `thgmini` so
   `tests/test_offline.py` keeps passing), create stub `measure.py`,
   `scenes.py`, `radiometric_io.py`.
3. **Step 1:** °F/K units (C.7) + extra palettes & inversion (C.1).
4. Then follow `docs/ROADMAP.md`; update `docs/STATUS.md` checkboxes as steps
   complete.

**Gotchas:**

- `tests/test_offline.py` imports `thgmini as m` and asserts on `m.make_lut`,
  `m.T4`, `m.L_env` — when refactoring, re-export moved names from `thgmini`
  (or update the test) or the suite breaks.
- Calibration anchors are certified (see `docs/TEMPERATURE.md` and
  `test_t4_anchors`); any change to `T4`/`L_env` must keep them passing —
  group F's atmosphere work defaults to `tau=1` for exactly this reason.
- Measurement geometry must live in sensor coordinates and map through
  `_rot_pos`/`_unrot_pos` (rotation + mirror) — don't store screen coords.
- Live smoke test needs the physical GW192A: macOS requires the plug-in race
  (arm → replug); Linux needs `udev/60-thgmini.rules` installed + replug.

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python src/thgmini.py            # GUI smoke (camera required for live)
```