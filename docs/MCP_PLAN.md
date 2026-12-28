# MCP_PLAN — an MCP server that drives the camera like a technician

**Created 2026-12-29.** Plan for a Model-Context-Protocol server exposing
everything thgmini can do with a GW192A-class camera, so an agent can act as
a **thermal technician**: connect, aim, calibrate, measure, alarm, capture,
save, and review — using the same capabilities a human uses in
`thgmini.py` / THG Start.

**Companion to:** [ROADMAP.md](ROADMAP.md) (this is a *new track*, not a
roadmap step — it reuses the already-landed modules),
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) (feature vocabulary: groups
A/B/C/D/F), [AGENTS.md](../AGENTS.md) (conventions).

---

## Locked decisions (2026-12-29, with the user)

- **M1 — Topology: standalone headless server.** `src/mcp_server.py` owns the
  camera and the pipeline itself. The GUI and the MCP server are mutually
  exclusive per camera session (one pyusb claim). No tkinter in the server.
- **M2 — Transport: stdio only.** Local agents (Claude Desktop, pi, IDE
  MCP clients) connect over stdin/stdout. HTTP/SSE is out of scope.
- **M3 — Protocol: official Python `mcp` SDK** (FastMCP-style decorators,
  typed tool schemas, image content). New dependency, but **optional**:
  installed as an extra (`pip install 'thgmini[mcp]'` / a `requirements-mcp.txt`),
  so the core app keeps its numpy/Pillow/pyusb + stdlib purity
  (AGENTS.md "no heavy new deps" — flagged, not assumed).

---

## Why this fits the current tree

The module refactor (roadmap step 0) already produced exactly the pieces an
MCP server needs, all offline-testable:

| capability | module (already exists) |
|---|---|
| device discovery, VID:PID profiles, mode get/set | `devices.py`, `usb_protocol.py` |
| stream read loop, stall recovery, frame scan | `Live` in `thgmini.py`, `radiometric_io.FrameScanner`, `stream_watchdog.py`, `payload_meta.py` |
| radiometry: T⁴, L_env, calibration layers, anchoring, units | `thermal.py`, `certify.py` |
| measurement tools, per-tool overrides, alarms, presets | `measure.py` (`MeasurementManager`, `AlarmConfig`) |
| radiometric JPEG save/reopen | `radiometric_io.py`, `decode_radiometric_jpg.py` |
| scene/material presets | `scenes.py` (stub — fills in with roadmap steps 4–5) |

The only GUI-coupled parts are `App` (tkinter rendering/widgets) and the
macOS plug-in race logic inside `Live._race`. The plan includes one small
behavior-preserving extraction (M0) so a headless process can claim the
device with the same race/direct-claim logic as the GUI.

---

## Architecture

```
MCP client (agent)
   │  stdio (JSON-RPC)
src/mcp_server.py            ← FastMCP app; thin: every tool delegates
   │
Session (new, headless)      ← owns one camera; mirrors what App does today
   ├─ devices.py + usb_protocol.py   (find / claim / mode)
   ├─ radiometric_io.FrameScanner    (decode 96×96 gray planes)
   ├─ stream_watchdog.py             (recovery ladder)
   ├─ thermal.py                     (T4 → °C plane, LUT render → PNG bytes)
   ├─ measure.MeasurementManager     (tools, alarms, presets)
   └─ radiometric_io / Pillow        (save JPGs, MP4 via ffmpeg pipe)
```

**Design rules (AGENTS.md applied):**

- `Session` is pure Python, importable, no tkinter; `mcp_server.py` contains
  only `@mcp.tool` wrappers + arg coercion + error formatting.
- °C internally; `thermal.fmt_t` for display strings. Geometry in sensor
  coordinates via `measure.map_pos/unmap_pos`.
- All tool return values are JSON-serialisable dicts; images come back as MCP
  image content (PNG bytes via `thermal.make_lut` + Pillow), never base64 in
  text blobs.
- Every tool function is callable without the MCP runtime → `tests/test_mcp.py`
  exercises the full surface offline against synthetic frames and a mock USB
  device (same pattern as `tests/test_set_mode.py`).

### The one refactor (part of M0)

Extract the claim/race logic from `Live._race`/`Live._connect_direct` into a
reusable `connect_device(usb, log=...) -> (dev, handle, mode)` helper in a new
`src/session.py` (or keep it in `devices.py` if it stays small). Behavior-
preserving; `test_set_mode.py` + live GUI smoke must stay green. This is the
only change to existing code in the whole plan.

---

## Tool surface — "what a technician does"

Grouped by what the agent would ask for in the field. Names are the proposed
MCP tool names.

### 1. Session & identity (the "plug it in" phase)

| tool | purpose |
|---|---|
| `camera_list` | enumerate USB, report found THG-family devices (profile, VID:PID, serial) |
| `camera_connect` | claim the device (race on macOS / direct on Linux), set radiometric mode, start the read loop; returns identity + fps |
| `camera_status` | connection state, stream health (watchdog phase, fps, frame counter), mode, calibration state |
| `camera_disconnect` | stop stream, release device |
| `set_mode` | radiometric ↔ video switch (`devices.set_thermometry_mode`) — mostly internal, exposed for parity |

### 2. Radiometry & calibration (the "make the numbers right" phase)

| tool | purpose |
|---|---|
| `set_calibration` | eps / ta (ambient) / refl — global, like the GUI's Environment panel |
| `set_calib_layer` | `display` vs `record` calibration layer (TEMPERATURE.md) |
| `anchor` | per-session anchoring: known-T reference → solves baseGray (`--anchor-c` equivalent) |
| `set_unit` | °C/°F/K — display-only conversion (math stays °C) |
| `set_material` | emissivity from the materials table (activates when `scenes.MATERIALS` lands, step 5) |

### 3. Seeing (the "look at the scene" phase)

| tool | purpose |
|---|---|
| `snapshot` | render current frame → **MCP image** (PNG): palette, scale, tools overlays, legend — this is the agent's "eyes" |
| `frame_stats` | OSD equivalent: Max/Min/Cen/Avg °C + plane histogram summary |
| `sample_point` | temperature at sensor (row, col) — the crosshair spot, in any unit |
| `sample_region` | mean/min/max over a region (box) without creating a tool |
| `set_display` | palette + inversion, auto/manual span & level, IR enhance, rotation (0/90/180/270), h/v mirror — all live-affecting `snapshot` |

### 4. Measurement tools (group A — the core technician work)

| tool | purpose |
|---|---|
| `add_tool` | spot / box / line / delta / hot / cold at sensor coords (or auto-placed) |
| `move_tool`, `set_tool_end`, `remove_tool`, `clear_tools` | geometry management (`MeasurementManager` API) |
| `list_tools` / `read_table` | the results table: every tool's current value, units, alarm state — JSON |
| `set_tool_params` | per-tool eps/ta/refl overrides (A.6) |
| `save_preset`, `apply_preset`, `delete_preset`, `list_presets` | JSON preset round-trips (A.7) |
| `apply_scene` | scene preset (palette + scale + eps/ta/refl + flags) — activates with `scenes.py` (steps 4–5) |

### 5. Alarms (group B)

| tool | purpose |
|---|---|
| `set_alarm` | per-tool enable + above/below limits + `retrigger_s` |
| `set_alarm_globals` | beep on/off, re-buzz gap |
| `alarm_events` | poll for fired/re-armed/cleared events since last call (edge-triggered state from `AlarmConfig`) — lets the agent react without a GUI banner |

### 6. Capture & review (group D)

| tool | purpose |
|---|---|
| `save_jpg` | current frame → JPG in the configured save dir; returns full path (the status-line contract) |
| `save_radiometric_jpg` | JPEG with embedded APP2 radiometric segment (decision D2) → reopenable |
| `record_start` / `record_stop` | MP4 via ffmpeg pipe (same as GUI); needs ffmpeg on PATH, reported in status |
| `list_saves`, `read_save` | gallery listing + reopen a radiometric JPEG (`decode_radiometric_jpg`) and re-analyse: stats, tools over the stored plane |
| `annotate` (optional, M4) | basic text/label overlay baked into saved JPGs (D.5 scope) |

### 7. Resources & prompts (MCP-native extras, M4)

- **Resources:** `thgmini://status`, `thgmini://tools` (live results table),
  `thgmini://calibration` — cheaply re-readable state for the agent.
- **Prompts:** 2–3 canned technician workflows ("inspect an electrical
  panel": connect → anchor → box tools on terminals → alarm limits →
  snapshot → save report numbers).

### Error & status model

Every tool returns `{ok: bool, ...}` with a human-readable `error` string
(no camera connected / device busy / ffmpeg missing / stride resync in
progress). MCP errors reserved for programmer errors; runtime states are
data. This mirrors the GUI's status line and keeps agents recoverable.

---

## Milestones

Ordered by dependency; each milestone is one feature branch + green suites.

### M0 — Skeleton & claim extraction (S)
- `src/mcp_server.py` with `mcp` SDK behind an optional extra; stdio server
  boots with zero tools and answers `initialize`.
- Extract the claim/race helper from `Live` (the one refactor); GUI smoke
  unchanged.
- Tools: `camera_list`, `camera_connect`, `camera_status`, `camera_disconnect`.
- `tests/test_mcp.py` (mock device): connect/status/disconnect happy paths +
  "no camera" error path.
- **Exit:** agent can list, connect, read identity/fps, disconnect. Live
  GW192A smoke passes.

### M1 — Radiometry & eyes (M)
- Headless `Session` read loop (FrameScanner + watchdog), T⁴ decode,
  calibration controls, `snapshot` rendering (palette/LUT → PNG image
  content), `frame_stats`, `sample_point`, `sample_region`, `set_display`.
- **Exit:** agent receives a rendered PNG of the live scene and correct °C
  numbers; certified anchors still pass (`test_offline.py`, `test_thermal.py`).

### M2 — Tools & alarms (M)
- Full `MeasurementManager` wiring: add/move/read/delta/refs, per-tool
  overrides, presets; alarm set/poll; results table as JSON.
- `snapshot` includes tool overlays (reuse the GUI's drawing code paths by
  extracting a small pure overlay helper if not already pure).
- **Exit:** `tests/test_measure.py`-level coverage through the MCP surface;
  live check: tool values match the OSD plane (like `tools/live_tool_check.py`).

### M3 — Capture & review (M–L)
- `save_jpg`, `save_radiometric_jpg` (D2: embedded APP2), MP4 record
  start/stop, gallery list, reopen-and-re-analyse.
- Depends on: roadmap step 6 decisions (D2/D3) — can ship with JPG-only
  first and add APP2 when step 6 lands.
- **Exit:** save → reopen → re-measure round-trip matches the GUI's.

### M4 — Polish & extras (S)
- Resources (`status`/`tools`/`calibration`), technician prompts,
  `apply_scene`/`set_material` once `scenes.py` fills in (roadmap steps
  4–5), README section + agent-usage docs, `tools/mcp_smoke.py` scripted
  end-to-end live session.
- **Exit:** full "technician runbook" prompt executed end-to-end on the
  live camera with no human intervention.

---

## Testing & verification

- **Offline:** `tests/test_mcp.py` drives every tool function directly
  (no MCP runtime, no camera) against synthetic frames + a mock USB device;
  keep all existing suites green (`test_offline`, `test_thermal`,
  `test_measure`, `test_usb_protocol`, `test_set_mode`,
  `test_radiometric_io`, `test_stream_watchdog`, `test_payload_meta`).
- **Live:** `tools/mcp_smoke.py` — scripted session on the real GW192A:
  connect → anchor → snapshot → 4 tools → alarm fire → save JPG →
  disconnect. Run per AGENTS.md whenever the capture/render path is touched.
- **Client check:** register the server with one real MCP client (Claude
  Desktop or `pi`) and verify tool schemas/images render.

## Guardrails

- No behavior change to the GUI until a milestone lands; the M0 extraction
  is behavior-preserving only.
- Calibration is sacred: MCP adds *callers* of `T4`/`L_env`, never new math.
- `mcp` stays an optional extra — `python src/thgmini.py` and the test suite
  must work without it installed.
- One logical change per commit, `feat/mcp-*` branches, repo commit style.
- Update `docs/STATUS.md` + `docs/HANDOVER.md` per milestone (AGENTS.md).

## Out of scope

- HTTP/SSE transport, remote/headless camera hosts.
- Video-mode (UVC YUY2) rendering — radiometric plane only (matches GUI).
- Groups E (reports/export) and G (platform/device) — deferred as before;
  the JSON results table is the seed E would grow from.
- Multiple simultaneous cameras (one claim, one session).

## Net

M0 is tiny and de-risks everything (claim extraction + one dependency).
M1–M2 give the agent eyes and hands — the technician core. M3 is the payoff
(keep & re-analyze) and piggybacks on roadmap step 6. Everything reuses
modules that already exist and are already tested.
