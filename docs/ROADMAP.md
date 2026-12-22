# thgmini — implementation roadmap (the desirable path)

**Persisted 2026-12-22.** Condensed execution path for everything described in
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); scope is groups A (measurement
tools), B (alarms), C (display/imaging), D (capture/media), F (advanced
radiometry). **E (reporting/export) and G (platform/device) are deferred.**
For detailed subtasks of any step, follow the section references (A.1, C.7,
D.1, …) into the implementation plan.

Ordered by **dependencies first, value second**, with the two architectural
gates resolved up front so nothing has to be redone later.

## Lock in two decisions first

- **D1 — refactor into modules** (`thermal.py`, `measure.py`, `scenes.py`,
  `radiometric_io.py`) before adding features. Behavior-preserving, small, and
  it's what keeps every new subsystem offline-testable like the existing suite.
- **D2 — radiometric format**: single-file JPEG with an embedded `APP2` segment
  (vendor-style). Decide now because Group D's gallery/review is built on it.

## The path

| # | Step | Effort | Why here / exit |
|---|---|---|---|
| 0 | **Module refactor** (plan §1) | S | Enabler; no user value. Exit: `test_offline.py` green, `thgmini.py` is GUI-only. |
| 1 | **Quick wins** — °F/K units (C.7) + palettes & inversion (C.1) | S | Independent, low-risk, immediate polish. Exit: unit/palette tests green. |
| 2 | **Measurement tools** (A.1–A.5) — spots/box/line/delta, drag, results table | L | **The core value step**; unlocks alarms + review. Exit: ≥2 tools live, values match OSD, preset round-trips. |
| 3 | **Alarms** (B) — above/below per tool + beep | S–M | Small, sits directly on step 2. Exit: edge-triggered alarm fires/re-arms, test green. |
| 4 | **Display toolset** (C.2–C.6) — Span & Level, threshold, isotherms, histogram, scene presets | M | Enriches the same render pipeline; independent of step 2. Exit: each toggles live, tests green. |
| 5 | **Advanced radiometry** (F) — emissivity materials + atmosphere/IR-window | M | **Independent parallel track**; regression-guarded so certified anchors still pass. Exit: `tau=1` reproduces anchors. |
| 6 | **Capture & review** (D.1–D.6) — radiometric save, gallery, re-edit, annotations, watermark | L | **The payoff** ("keep & re-analyze"); needs render reuse (4) + tools (2). Exit: save→reopen→re-edit round-trip matches. |
| 7 | **Optional stretch** (D.7–D.8) — radiometric-video sidecar, time-lapse | M | Only after 6; a true radiometric video container stays out of scope. |

## Critical path vs. parallel

- **Critical path:** `0 → 2 → (3, 6)`. Measurement tools are the bottleneck;
  alarms and the capture/review payoff both hang off it.
- **Parallel tracks:** step 1 (polish) and step 5 (radiometry) don't depend on
  the tool/capture chain — they can be done any time, or by a second person,
  without blocking.

## Guardrails (apply to every step)

- Keep `tests/test_offline.py` (+ new `test_thermal` / `test_measure` /
  `test_radiometric_io`) **green** and do a live GW192A smoke check before
  calling a step done.
- **°C internally**, unit conversion display-only; **sensor-space geometry** via
  `_rot_pos`/`_unrot_pos`; **no heavy new deps**; no behavior change until a
  feature lands.
- After each step: update [STATUS.md](STATUS.md) and [HANDOVER.md](HANDOVER.md)
  (see [AGENTS.md](../AGENTS.md)).

## Net

The refactor + quick wins are cheap and de-risk everything; measurement tools
deliver the most user value; capture/review is the biggest lift but the highest
payoff and depends on the earlier steps.