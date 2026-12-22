# thgmini — implementation plan (groups A, B, C, D, F)

Detailed, code-grounded plan for the feature gaps identified in
[GAP_ANALYSIS.md](GAP_ANALYSIS.md). Scope is **A (measurement tools), B
(alarms), C (display/imaging), D (capture/media), F (advanced radiometry)**.
**E (reporting/export) and G (platform/device) are deliberately deferred** —
the only G-adjacent item pulled in is the *minimum* settings persistence the
planned features need (scene presets, tool presets, units); the full
"persist everything" workback log stays in G.

Every task below references the real identifiers in `src/thgmini.py`,
`src/devices.py`, `src/decode_radiometric_jpg.py` and `tests/test_offline.py`,
so it can be executed incrementally without re-deriving context.

---

## 0. Ground rules & key decisions

**Ground rules (match the project's existing philosophy):**

1. **Pure logic lives in importable modules, not in the GUI.** The repo already
   proves this pattern: `tests/test_offline.py` imports `thgmini` and `devices`
   and exercises palettes, frame stripping, the T⁴ model and profiles with no
   camera and no display. New subsystems must be equally testable offline.
2. **No behavior change until a feature lands.** Each step keeps
   `python tests/test_offline.py` green.
3. **No heavy new dependencies.** Everything is built on `numpy`, `Pillow`,
   `pyusb` (already used) plus the Python standard library. Optional
   `skimage`/`scipy` are flagged where they would help but are not required.
4. **Internal temperature is always °C.** Unit conversion is display-only.
5. **Sensor coordinates are canonical.** Measurement geometry is stored in
   sensor (row, col) space and mapped to the screen with the existing
   `_rot_pos` / `_unrot_pos`, so rotation/mirror never corrupts tool state.

**Key decisions made in this plan (flagged so they can be overridden):**

| # | Decision | Choice here | Alternative |
|---|---|---|---|
| D1 | Refactor into modules first? | **Yes** (§1), behavior-preserving | Keep single-file `thgmini.py` |
| D2 | Radiometric image format | **Single-file JPEG with an embedded `APP2` segment** (vendor-style), pure-Python segment inserter | Sidecar `*.json` + `*.bin` |
| D3 | Annotation scope | **Basic**: text note + rectangle/arrow overlays | Full drawing editor |
| D4 | Radiometric video | **Deferred**; ship colorized MP4 + optional sidecar `.npz` of gray planes | Full radiometric video container |
| D5 | Isotherm rendering | **numpy banding/edge** approach, no new dep | `skimage.measure.find_contours` |
| D6 | Alarm sound | `root.bell()` default, optional external player | winsound/aplay/afplay only |

---

## 1. Prerequisite — modular refactor (enabler, D1)

`src/thgmini.py` is ~700 lines and already mixes radiometry, palettes, stream
parsing and GUI. Groups A–F add substantially more pure logic; extracting it
now keeps the GUI thin and everything offline-testable.

**Target layout:**

```
src/
  thgmini.py        # GUI only: App, Live, widgets, render orchestration (thin)
  thermal.py        # pure: T4, L_env, atmospheric tau, make_lut, units, stats, histogram
  measure.py        # pure: Tool, AlarmConfig, MeasurementManager, value + alarm eval
  scenes.py         # scene presets + emissivity/material table
  radiometric_io.py # radiometric JPEG encode/decode (APP2), gallery index, annotations
  devices.py        # unchanged
tests/
  test_offline.py   # existing smoke + palette/model/profile/recorder tests (kept)
  test_thermal.py   # new: units, palettes, histogram, tau, span/level
  test_measure.py   # new: tool geometry, stats, delta, alarm logic
  test_radiometric_io.py  # new: encode -> decode round-trip, gallery index
```

**Steps (behavior-preserving):**

1. Create `src/thermal.py`; **move** `MODELS`, `L_env`, `T4`, `make_lut`,
   `THG_LUT_B64`, and the `W/H/PLANE/FRAME` constants out of `thgmini.py`.
   Re-import them in `thgmini.py` (`from thermal import ...`) so call sites and
   `tests/test_offline.py` (which does `m.make_lut`, `m.T4`, `m.L_env`) keep
   working. *Note:* the test imports via `import thgmini as m`; to keep those
   assertions valid, either re-export the moved names from `thgmini` or update
   the test to `import thermal as m`. Re-export is the low-risk choice.
2. Create `src/measure.py`, `src/scenes.py`, `src/radiometric_io.py` as empty
   modules with the planned symbols stubbed; fill them in the groups below.
3. Run `tests/test_offline.py`; confirm `ALL OFFLINE TESTS PASS` unchanged.

**Acceptance:** no functional change; tests green; `thgmini.py` shrinks to GUI.
**Effort:** S. **Blocks:** everything below benefits from this.

---

## 2. Group A — Measurement tools

**Goal:** replace the single fixed crosshair + static Max/Min/Cen markers with
a proper, multi-tool measurement system like every competitor.

### A.1 Data model (`src/measure.py`)

```python
@dataclass
class AlarmConfig:                 # shared with Group B
    condition: str = 'off'         # 'off' | 'above' | 'below'
    limit_c: float = 0.0
    sound: bool = False

@dataclass
class Tool:
    id: int
    kind: str                      # 'spot'|'box'|'line'|'delta'|'hot'|'cold'
    row: float; col: float         # sensor coords (center, or box top-left, or line start)
    row2: float = 0.0; col2: float = 0.0   # line end / box size encoded here
    w: int = 1; h: int = 1         # box footprint in sensor px
    ref_a: int | None = None       # delta: tool ids
    ref_b: int | None = None
    eps: float | None = None       # local overrides (None -> use global)
    ta: float | None = None
    refl: float | None = None
    alarm: AlarmConfig | None = None
    label: str = ''
```

`MeasurementManager` holds `tools: list[Tool]`, `selected: int | None`, and a
monotonic id counter. Methods: `add(kind)`, `remove(id)`, `move(id, dr, dc)`,
`resize(id, dw, dh)`, `set_local(id, **params)`, `clear()`, and
`values(T, global_params) -> dict[id, ToolValue]`.

`ToolValue` carries the computed readout(s): for spot → `(t,)`; box →
`(max, min, avg, area)`; line → `(min, max, avg, profile[])`; delta →
`(t_a - t_b,)`; hot/cold → the tracked extremum.

### A.2 Tool types & value computation

All computations run on the **same `T` array** the renderer already builds in
`App.render` (after EMA, in °C), so tools agree with the displayed image.

- **spot** — single-pixel (or 3×3 averaged for stability) readout at `(row, col)`.
- **box** — slice `T[r:r+h, c:c+w]`; report Max/Min/Avg + pixel area. Apply the
  tool's local `eps/ta/refl` by recomputing `T` over that sub-slice if overrides
  are set (use `thermal.T4` + `thermal.L_env` on the raw gray sub-block).
- **line** — sample along `(row,col)->(row2,col2)` (Bresenham); report Min/Max/
  Avg and keep the ordered profile for a future sparkline.
- **delta** — `value(tool_a) - value(tool_b)`; both references must exist.
- **hot / cold** — auto-tracking: position is *not* user-set; each frame the
  manager moves the marker to `argmax`/`argmin` of `T` (reusing the existing
  `np.unravel_index` logic already in `render`). These replace the static
  Max/Min markers.

### A.3 Interaction (canvas events)

Extend the existing `App.click` binding into a small state machine on
`self.canvas`:

- `<Button-1>`: hit-test against tool screen positions (via `_rot_pos`). Hit →
  select + begin drag; on a resize handle → begin resize; empty → deselect.
- `<B1-Motion>`: move/resize the selected tool, converting screen deltas back to
  sensor deltas with `_unrot_pos` (accounting for rotation + mirror + `UP`).
- Double-click / context menu: open a per-tool popup (remove, set alarm, set
  local params, rename).

Store geometry in sensor space so rotation/mirror toggles never move tools.

### A.4 Rendering

In `App.render`, after the image is built and rotated/mirrored, iterate
`manager.tools` and draw each in **display** coordinates:

- spot → reuse `_marker(d, pos, label, color)`.
- box → `d.rectangle` + Max/Min/Avg label.
- line → `d.line` + endpoints.
- delta → line between the two tools + the Δ label.
- hot/cold → the tracked marker (replaces today's fixed max/min markers).

Keep the existing top-left OSD block (Max/Min/Cen/Avg) as a *global* summary;
tools add per-region detail. Selected tool gets a highlight frame + handles.

### A.5 Results table

Add a `ttk.Treeview` (or a grid of labels) in a new right/bottom panel listing
`label | kind | value(s) | alarm`. Refresh each `tick()` from
`manager.values(...)`. This is the "result table" competitors show.

### A.6 Per-tool local parameters

The per-tool popup edits `Tool.eps/ta/refl`. When set, `MeasurementManager`
recomputes that tool's value from the **raw gray** sub-block with the tool's own
parameters instead of the global `T`. Global controls stay as-is for everything
else.

### A.7 Measurement presets

`manager.to_dict()` / `MeasurementManager.from_dict()` serialize the tool list
(positions, kinds, local params, alarms). Persist under `~/.thgmini.json`
(see §7) as `tool_presets: {name: [...]}`. UI: "Save preset…", "Apply preset".

### A.8 Tests (`tests/test_measure.py`)

- Box Max/Min/Avg on a synthetic gradient T array.
- Line profile endpoints + monotonicity.
- Delta = difference of two spots.
- Hot/cold tracking lands on `argmax`/`argmin`.
- Move/resize keep sensor-space invariants under rotation + mirror.
- Preset round-trip (`to_dict` → `from_dict` → identical values).

**Acceptance:** place ≥2 spots + 1 box + 1 delta live; values match OSD; tools
survive rotate/mirror; preset round-trips; tests green.
**Effort:** L. **Dependencies:** §1.

---

## 3. Group B — Alarms

**Goal:** above/below temperature alarms per tool with visual + audible alert.

### B.1 Data model

Reuse `AlarmConfig` from §A.1 (attached to each `Tool`). Global alarm settings
(bell on/off, retrigger interval) live in `App`.

### B.2 Evaluation (`src/measure.py`)

`MeasurementManager.check_alarms(values) -> list[AlarmEvent]`: for each tool
with `alarm.condition != 'off'`, compare its value to `limit_c`; emit an event
when the condition first becomes true (edge-triggered, with a re-arm interval so
it doesn't buzz every frame).

### B.3 Visual + audible

- In `App.tick`, after computing values, call `check_alarms`. On a trigger:
  - **Visual:** flash the tool's readout red (above) / blue (below) in the
    results table and draw a colored halo around the tool on the canvas (reuse
    `_marker` with an alarm color). Add a status-LED variant or a banner.
  - **Audible (D6):** `self.root.bell()` by default; optional external player
    (`aplay`/`afplay`/`winsound`) behind a setting. Rate-limit to once per
    `retrigger_interval` seconds.
- Add an "Alarms" section (collapsible, like the existing `_section`) to enable
  the bell, set the retrigger interval, and toggle per-tool alarms.

### B.4 Tests (`tests/test_measure.py`)

- Edge-triggered firing (fires once on crossing, re-arms after interval).
- Above vs below logic.
- Delta-tool alarm uses the Δ value.

**Acceptance:** setting a spot alarm above 30 °C beeps + reddens when the spot
exceeds 30 °C and re-arms after the interval; tests green.
**Effort:** S–M. **Dependencies:** A.1 (tool model), §1.

---

## 4. Group C — Display & imaging

**Goal:** close the display-toolset gap: more palettes, Span & Level, threshold
mode, isotherms, histogram, scene presets, °F/K units.

### C.1 Palettes + inversion (`src/thermal.py`)

- Extend `make_lut` with `white_hot`, `black_hot`, `arctic` (simple analytic
  ramps like the existing `ironbow`/`rainbow` branches).
- Add an `invert: bool` parameter: return `lut[::-1]`. Wire a "Invert palette"
  checkbox in the Image section; the renderer passes it to `make_lut`.
- Update `test_palettes` to cover the new names + inversion symmetry.

### C.2 Span & Level

Add a manual **Span & Level** mode alongside the existing Auto/Lo-Hi:

- Controls: `Span °C` (width) and `Level °C` (center). Derive
  `lo = level - span/2`, `hi = level + span/2` and feed the existing
  `self.range` path.
- UI: a third scale mode selector (Auto / Lo-Hi / Span+Level) in the Radiometry
  or Image section.
- Test: span/level → correct lo/hi mapping.

### C.3 Threshold mode

- Checkbox + `Threshold °C` spinbox (+ above/below selector).
- In `render`, after LUT indexing, overwrite pixels outside the threshold with a
  highlight color (e.g. red for above, blue for below) before rotation. This is
  Seek/InfiRay "Threshold mode".
- Test: masked pixel count matches the predicate on a synthetic array.

### C.4 Isotherms (D5)

- Toggle + `Isotherm step °C`. Compute band boundaries on `T` with a numpy
  approach (quantize `T` to the step, detect neighbor differences, mark
  boundary pixels) and draw them as dark 1-px lines over the image — no
  `skimage` required. (Optionally upgrade to `skimage.measure.find_contours`
  later for smooth curves.)
- Test: boundary pixels lie on the expected temperature bands.

### C.5 Histogram

- Compute `np.histogram(T, bins=64)`; draw a small polyline/bar overlay in a
  corner (or beside the legend) with a toggle. Marks the current lo/hi window.
- Test: histogram sums to pixel count; peak bin matches `argmax` region.

### C.6 Scene presets (`src/scenes.py`)

- `SCENES: dict[name, dict]` with built-ins (e.g. `electrical`, `hvac`,
  `moisture`, `mechanical`, `general`), each setting palette + scale mode +
  eps/ta/refl + enhance/threshold flags.
- UI: dropdown + **Apply** in a new "Scene" section; user-defined scenes saved
  to `~/.thgmini.json` under `scenes`.
- Test: applying a scene sets the expected `App` vars.

### C.7 Temperature units (°C / °F / K)

- Add `self.unit` (`'C'|'F'|'K'`) + a selector in the Image section.
- Add `thermal.fmt_t(t_c, unit) -> str` and `to_unit(t_c, unit) -> float`.
- Replace **every** displayed temperature (OSD block, `_marker` labels, legend
  ticks, results table, tooltips) with `fmt_t`. Internal math stays °C.
- Test: conversion correctness + formatting for the three units.

### C.8 Tests (`tests/test_thermal.py`)

Covers C.1–C.7 pure functions (palettes/inversion, span/level, threshold mask,
isotherm boundaries, histogram, scene application, unit conversion).

**Acceptance:** switch palette/invert, set Span+Level, enable threshold +
isotherms + histogram, apply a scene, flip °F — all update live and OSD/legend/
table agree; tests green.
**Effort:** M. **Dependencies:** §1. (C.6/C.7 are independent of A.)

---

## 5. Group D — Capture & media management

**Goal:** make captures *keep and re-analyze* themselves: radiometric images,
an in-app gallery, re-editing, annotations, watermarks, and (scoped) time-lapse.

### D.1 Radiometric format (D2)

Single-file JPEG with an embedded **`APP2` segment** carrying:

- A small JSON header: `version`, `plane_shape`, `plane_dtype`, `calib_layer`,
  `slope`, `base`, `eps/ta/refl`, `palette`, `unit`, `timestamp`, camera
  `vid/pid/serial/model`, and optional `annotations`.
- The raw `96×96` u16 **gray plane** (18 432 bytes) as LE — the same quantity
  `src/decode_radiometric_jpg.py` already extracts from vendor files.

`src/radiometric_io.py`:

- `encode(plane_u16, meta) -> bytes`: build the JPEG (via PIL) then insert the
  `APP2` segment right after SOI (`0xFFD8`) with a pure-Python marker writer
  (payload < 64 KB, so one segment suffices). This mirrors how the vendor NDMP
  format is laid out and keeps the result a normal, viewable JPEG.
- `decode(path) -> (plane_u16, meta)`: reuse the segment-scanning logic from
  `decode_radiometric_jpg.py` (its `segments()` regex is the starting point),
  generalized to read our header + plane.
- `T_from(plane, meta)`: apply `thermal.T4` with the stored calibration to get °C.

*Fallback noted in D2:* a sidecar `*.json` + `*.bin` is simpler/more robust; the
embedded format is chosen so a radiometric capture is one portable file.

### D.2 Radiometric save

- Add "Save radiometric JPG" beside the existing `save_jpg`. It writes the
  **current raw gray** (`self.last_gray`) + the active calibration/meta via
  `radiometric_io.encode`, into `self._outdir()`.
- Keep the existing colorized `save_jpg` too (users often want both).

### D.3 Gallery / review

- `radiometric_io.list_gallery(dir)` scans the save directory for radiometric
  JPEGs (and plain JPGs), returning metadata + thumbnail paths.
- Add a **Gallery** view (a `ttk` list/tree + thumbnail strip). Selecting an
  image opens a **Review** pane that reuses the render pipeline on the loaded
  `T` array instead of the live `gray` — palette/level/tools/threshold all apply
  live, exactly like a live frame (this is the "re-analyze later" payoff).

### D.4 Re-edit & re-save

- In Review, changing palette/level/tools re-renders; "Export colorized JPG"
  saves the current view; "Save radiometric" can re-encode with updated meta.
- Because the plane is preserved, re-editing is lossless in temperature terms.

### D.5 Annotations (D3 — basic)

- Per-image `annotations: list` (stored in the radiometric header, or a sidecar
  `*.ann.json` for plain JPGs): `{kind: 'text'|'rect'|'arrow', coords, text, color}`.
- Rendered as an overlay in both live-save and Review. UI: add-text / draw-rect /
  draw-arrow tools on the canvas (reuse the §A.3 drag state machine). Scope is
  deliberately basic (D3), not a full editor.

### D.6 Timestamp / watermark

- Toggle + template (e.g. `{time} {model} {sn} {max}°C`). Burned into the
  colorized output at save time (and optionally into recorded MP4 frames via the
  existing `_rec_frame` pipe). Stored as a setting in `~/.thgmini.json`.

### D.7 Radiometric video (D4 — deferred/scoped)

- Keep today's colorized MP4 (`open_recorder` / `_rec_frame`).
- **Optional add-on:** while recording, also write a sidecar `.npz` of the per
  frame gray planes + one shared meta, enabling post-hoc analysis. A true
  radiometric video container is out of scope for now.

### D.8 Time-lapse

- "Time-lapse" mode: capture a frame every `N` s (reuse the read loop), save as
  a numbered radiometric JPEG sequence in the save dir; optionally assemble to
  MP4 with ffmpeg. Reuses D.2 encoding.

### D.9 Tests (`tests/test_radiometric_io.py`)

- `encode` → `decode` round-trip recovers the exact u16 plane + meta.
- `T_from` reproduces known anchors (cross-check against `test_t4_anchors`).
- `list_gallery` finds encoded files and skips unrelated files.
- Annotation overlay round-trip (store → load → same overlay).

**Acceptance:** save a radiometric JPG, reopen it in Gallery, change palette +
add a spot, export a colorized JPG; temperature values match the original;
round-trip tests pass.
**Effort:** L. **Dependencies:** §1, C (render pipeline reuse), A (tools in
Review). D.7/D.8 are optional stretch within D.

---

## 6. Group F — Advanced radiometry

**Goal:** richer measurement parameters for accuracy, kept pragmatic for this
close-range camera.

### F.1 Emissivity / material table (`src/scenes.py`)

- `MATERIALS: dict[name, eps]` for common targets (skin, rubber, painted wall,
  drywall, wood, water, concrete, glossy metal, …).
- UI: an "Emissivity source" selector — *Manual* (existing slider) or *Material*
  (dropdown that sets `self.eps`). Selecting a material also nudges `refl`
  sensibly. Persist the last choice.
- Test: selecting a material sets the expected `eps`.

### F.2 Atmospheric & IR-window compensation (`src/thermal.py`)

For a <2 m handheld camera these are small, but implement them cleanly so the
model is physically complete and ready for longer ranges:

- Add `atmospheric_tau(t_air_c, rh_pct, distance_m) -> float` (a simplified
  transmission model; a lookup/empirical fit is fine — no external lib).
- Extend the radiance balance to
  `L_meas = tau*L_obj + (1-tau)*L_atm` and invert for `L_obj` inside `T4`
  (keep the existing no-atmosphere path when `distance≈0`/`tau≈1` so current
  certified anchors still hold — **regression-test against `test_t4_anchors`**).
- **IR-window compensation:** optional `tau_w`, `T_w` parameters applying the
  same balance for a protective window/lens. Marked *advanced/optional* in the UI
  because the effect is minor at this range.
- Expose `distance`, `humidity`, and window fields in the Radiometry section
  (collapsible "Advanced" subgroup), defaulting to values that reproduce today's
  behavior.

### F.3 Tests (`tests/test_thermal.py`)

- `atmospheric_tau` monotonicity + sane bounds (0<tau≤1).
- With `tau=1`, `T4` output is **identical** to the current model (regression
  guard on the certified anchors).
- With a known distance/humidity, corrected temperature shifts in the expected
  direction/magnitude.

**Acceptance:** material dropdown drives emissivity; enabling atmosphere
correction at 0 m changes nothing (anchors still pass); at range it corrects
sensibly; regression tests green.
**Effort:** M. **Dependencies:** §1.

---

## 7. Cross-cutting concerns

**Settings persistence (minimal, needed by A/C/D/F).** Extend the existing
`App._load_prefs` / `_save_prefs` and `~/.thgmini.json` to also store: `unit`,
`palette` + `invert`, `calib` layer, `eps/ta/refl`, scale mode + span/level,
scene/tool presets, watermark template, alarm defaults. This is the *subset* of
G required by these features; the broader "persist every control" backlog stays
in G.

**Testing strategy.** Keep `tests/test_offline.py` as the hardware-free smoke
suite; add `test_thermal.py`, `test_measure.py`, `test_radiometric_io.py` in the
same style (pure functions, `print('ok …')`, no display/USB). Every group lands
with its tests green. Optionally add a `pytest` runner later, but the current
"run the file directly" convention is preserved.

**Rendering pipeline touchpoints.** Most features funnel through
`App.render(gray)`. Plan the refactor so `render` calls into pure helpers
(`thermal.*`, `measure.MeasurementManager.values`, `radiometric_io` overlays)
rather than growing inline — this is what keeps each group independently
testable.

**Risks & mitigations:**

| Risk | Mitigation |
|---|---|
| Refactor breaks existing tests | Behavior-preserving moves + re-export from `thgmini`; run tests after each move |
| F.2 changes certified temperatures | Default `tau=1` path + regression test against `test_t4_anchors` |
| JPEG APP2 insertion corrupts files | Round-trip test; keep payload < 64 KB; validate SOI/SOS ordering |
| Canvas drag math with rotation/mirror | Single `_rot_pos`/`_unrot_pos` pair; property-test invariants in `test_measure.py` |
| Scope creep in D (annotations/video) | D3 basic annotations, D4 deferred video — explicitly bounded above |

---

## 8. Suggested implementation order

```
Phase 0  §1 refactor (enabler)                         [S]
Phase 1  C.7 units, C.1 palettes+invert               [S]   (quick wins, no deps)
Phase 2  A.1–A.5 measurement tools + results table    [L]   (core value)
Phase 3  B alarms                                     [S–M]  (needs A.1)
Phase 4  C.2–C.6 span/level, threshold, isotherms,
         histogram, scene presets                     [M]
Phase 5  D.1–D.6 radiometric save + gallery + review
         + annotations + watermark                    [L]   (needs C render reuse)
Phase 6  F.1–F.2 materials + atmosphere/window       [M]   (independent)
Phase 7  D.7–D.8 radiometric-video sidecar, time-lapse [M, optional]
```

Phases 1 and 6 are independent and can run in parallel with 2–5. Phase 2 is the
largest single value step; Phases 3–5 build on it. Each phase ends with
`tests/test_offline.py` (+ new test modules) passing and a live smoke check on
the GW192A.