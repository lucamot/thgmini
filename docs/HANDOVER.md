# HANDOVER — living document, updated every session

> Instructions: [AGENTS.md](../AGENTS.md). Update this file at the end of every
> work session so the next agent/person can continue cold. Prefer short,
> factual, dated bullet entries; refresh the top sections, keep old entries.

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