# HANDOVER — living document, updated every session

> Instructions: [AGENTS.md](../AGENTS.md). Update this file at the end of every
> work session so the next agent/person can continue cold. Prefer short,
> factual, dated bullet entries; refresh the top sections, keep old entries.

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