# AGENTS.md — instructions for AI coding agents working on thgmini

thgmini is a small open live-viewer for GW192A-class USB thermal cameras
(Python/tkinter, pyusb + numpy + Pillow). This file tells you where the
planning lives, which documents are living and must be kept current, and the
non-negotiable working conventions.

## Where to find the plan — read in this order

1. **`README.md`** — what the app is, quick start, platform quirks.
2. **`docs/ROADMAP.md`** — **the desirable implementation path**: the ordered
   milestone list (steps 0–7), critical path, parallel tracks, and guardrails.
   **Start here when answering "what should I work on next?".**
3. **`docs/IMPLEMENTATION_PLAN.md`** — the detailed plan behind the roadmap:
   per-group data models, target modules, UI changes, tests, acceptance
   criteria (groups A measurement tools, B alarms, C display/imaging,
   D capture/media, F advanced radiometry; E and G deferred).
4. **`docs/GAP_ANALYSIS.md`** — why these features: comparison against FLIR
   ONE, Seek, InfiRay, Topdon, Testo, Hikvision, Guide, THG Start and
   DIY-Thermocam Studio.
5. **`docs/TEMPERATURE.md` / `docs/DEVICES.md`** — radiometric calibration
   model and device-profile system (read before touching radiometry or
   `src/devices.py`).

## Living documents — MUST be updated during development

Two documents are not snapshots; they are kept current as part of every work
session. Updating them is part of "done", not an optional extra.

### `docs/HANDOVER.md` — constantly updated during development

The handover file for whoever (or whatever) continues the work next. **Update
it at the end of every work session / before ending a task**, so a fresh agent
can pick up cold. It must always reflect:

- **Current focus** — what the session was working on.
- **What changed** — commits/files touched this session.
- **State of the tree** — branch, anything uncommitted or in-flight.
- **Next steps** — the immediate next actions, in order.
- **Gotchas** — anything surprising or load-bearing learned along the way.
- **How to verify** — the exact commands to run (tests, smoke checks).

Prefer short, factual bullet entries with dates; append/refresh rather than
rewrite history. If you worked on the code, the handover file was updated.

### `docs/STATUS.md` — project status report (done / to do / to be done)

The tracked status report of the project. **Update it whenever a milestone or
roadmap step completes, starts, or its scope changes.** Structure:

- **Done** — completed work (features, calibration, tooling, planning).
- **To do** — planned work, i.e. the roadmap steps not yet finished, in order.
- **To be done** — deferred/backlog items (groups E and G, optional stretch
  items, pending decisions).

Keep the checkboxes/tables in sync with `docs/ROADMAP.md`; bump the
"last updated" date on every change.

## Working conventions (non-negotiable)

- **Tests first-class.** Run `.venv/bin/python tests/test_offline.py` (plus
  any new `tests/test_*.py`) and keep everything green; do a live GW192A smoke
  check when touching the capture/render path. No behavior change until a
  feature lands.
- **Pure logic in modules, GUI stays thin.** New subsystems go in importable
  modules (`thermal.py`, `measure.py`, `scenes.py`, `radiometric_io.py`) so
  they are offline-testable, mirroring `tests/test_offline.py`.
- **°C internally**; unit conversion is display-only. Measurement geometry is
  stored in sensor coordinates and mapped via `_rot_pos`/`_unrot_pos`.
- **No heavy new dependencies** (numpy/Pillow/pyusb + stdlib only; optional
  skimage/scipy must be flagged, not assumed).
- **Calibration is sacred.** Anything touching `T4`/`L_env`/calibration must
  keep the certified-anchor regression tests passing (see
  `docs/TEMPERATURE.md`).
- **Commits:** descriptive messages matching repo style (`thgmini: …`,
  `docs: …`, `README: …`); one logical change per commit; work on a feature
  branch, not `main`.