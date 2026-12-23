"""GUI smoke test for the measurement tools (no camera needed).

Drives src/thgmini.py's App with synthetic frames and fake canvas events:
tool creation via click/drag, rotation invariance of sensor coords, table
sync, preset round-trip, and the render path with all tool kinds present.
Canvas pixel = sensor_display_coord * UP(=5); ev.x is the column axis.
"""
import os
import sys
import numpy as np

os.environ.setdefault('DISPLAY', ':0')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import tkinter as tk
import thgmini as appmod
from thermal import W, H, MODELS, L_env

# keep the real prefs file out of the smoke test
SMOKE_PREFS = '/tmp/thgmini_smoke_prefs.json'
UP = 5


class Ev:
    """Minimal stand-in for a tk event (canvas pixel coords)."""
    def __init__(self, x, y):
        self.x, self.y = x, y


def ev_of(row, col):
    """Canvas event for a display-space (row, col) cell centre."""
    return Ev(col * UP + 2, row * UP + 2)


def main():
    if os.path.exists(SMOKE_PREFS):
        os.remove(SMOKE_PREFS)
    appmod.App.PREFS = SMOKE_PREFS

    root = tk.Tk()
    app = appmod.App(root)
    root.update()          # realise the window so canvas winfo_width() > 10

    # ---- synthetic frame (gradient + hot/cold pixels)
    slope, b = MODELS['display']
    T = 20.0 + 0.01 * (np.arange(W * H, dtype=float).reshape(H, W))
    T[7, 42] = 200.0
    T[88, 13] = 5.0
    gray = np.clip(np.rint(((T + 273.15) ** 4 - L_env(20.0, 20.0, 0.91))
                           / slope + b), 0, 65535).astype(np.uint16)

    # ---- spot at sensor (50, 50)
    app._set_tool_mode('spot')
    app.click(ev_of(50, 50))
    assert len(app.mgr.tools) == 1, app.mgr.tools
    spot = app.mgr.tools[0]
    assert (spot.row, spot.col) == (50, 50), (spot.row, spot.col)

    # ---- box: press at sensor (6, 8), drag to (30, 40)
    app._set_tool_mode('box')
    app.click(ev_of(6, 8))
    app._motion(ev_of(30, 40))
    app._release()
    box = app.mgr.tools[1]
    assert box.corners() == (6, 8, 30, 40), box.corners()

    # ---- degenerate line (click without drag) is discarded
    app._set_tool_mode('line')
    app.click(ev_of(70, 70))
    app._release()
    assert len(app.mgr.tools) == 2, 'zero-length line must be discarded'

    # ---- line from (20, 20) to (20, 80)
    app.click(ev_of(20, 20))
    app._motion(ev_of(20, 80))
    app._release()
    line = app.mgr.tools[-1]
    assert line.corners() == (20, 20, 20, 80), line.corners()

    # ---- delta: ref A = spot (50,50), ref B = box (click inside it)
    app._set_tool_mode('delta')
    app.click(ev_of(50, 50))
    app.click(ev_of(10, 10))
    delta = app.mgr.tools[-1]
    assert delta.kind == 'delta'
    assert delta.ref_a == spot.id and delta.ref_b == box.id, \
        (delta.ref_a, delta.ref_b, spot.id, box.id)

    # ---- hot tool (re-anchors to the 200 degC pixel at render)
    app._set_tool_mode('hot')
    app.click(ev_of(1, 1))
    hot = app.mgr.tools[-1]
    app._set_tool_mode('select')

    # ---- render with everything on the canvas
    app.ema = T.copy()
    app.render(gray)
    root.update()
    v = app.tool_vals
    assert v, 'no tool values after render'
    # gray is u16, so the T4 round-trip is ~0.2 degC off the synthetic exact
    assert abs(v[hot.id].t - 200.0) < 0.5, v[hot.id]
    assert abs(v[delta.id].t - (v[spot.id].t - v[box.id].t)) < 1e-6

    # ---- table sync
    app._refresh_table()
    rows = app.table.get_children('')
    assert len(rows) == len(app.mgr.tools), (rows, app.mgr.tools)
    assert app.table.set(rows[0], 'value') != ''

    # ---- rotation invariance: sensor (10, 20) displays at (20, 85) at rot=90
    app.rot.set(90)
    app._set_tool_mode('spot')
    app.click(ev_of(20, 85))
    s2 = app.mgr.tools[-1]
    assert (s2.row, s2.col) == (10, 20), (s2.row, s2.col)
    app.rot.set(0)
    app._set_tool_mode('select')

    # ---- move the spot by dragging it (+50 px = +10 cols)
    app.mgr.selected = spot.id
    x, y = app._disp(spot.row, spot.col)
    app.click(Ev(x, y))
    assert app.drag and app.drag['kind'] == 'move', app.drag
    app._motion(Ev(x + 50, y))
    app._release()
    assert (spot.row, spot.col) == (50, 60), (spot.row, spot.col)

    # ---- resize the box by dragging its br corner handle
    app.mgr.selected = box.id
    r0, c0, r1, c1 = box.corners()
    hx, hy = app._disp(r1, c1)
    app.click(Ev(hx, hy))
    assert app.drag and app.drag['kind'] == 'resize', app.drag
    app._motion(Ev(hx - 50, hy - 50))            # shrink 10x10 cells
    app._release()
    assert box.corners() == (6, 8, 20, 30), box.corners()

    # ---- preset round-trip through prefs
    app.preset_name.insert(0, 'smoke')
    app._save_preset()
    assert 'smoke' in app.prefs['tool_presets']
    n_before = len(app.mgr.tools)
    app.mgr.clear()
    assert len(app.mgr.tools) == 0
    app.preset_var.set('smoke')
    app._apply_preset()
    assert len(app.mgr.tools) == n_before, 'preset apply lost tools'
    app._delete_preset()
    assert 'smoke' not in app.prefs.get('tool_presets', {})
    assert os.path.exists(SMOKE_PREFS), 'prefs not persisted'

    # ---- alarm wiring (step 3 adds beep/visuals; state must flow to table)
    # NOTE: _apply_preset replaced app.mgr, so re-fetch the hot tool
    from measure import AlarmConfig
    hot2 = next(t for t in app.mgr.tools if t.kind == 'hot')
    hot2.alarm = AlarmConfig(enabled=True, above_c=150.0)
    app.render(gray)
    app.mgr.check_alarms(app.tool_vals)
    app._refresh_table()
    assert any(app.table.set(r, 'alarm') == 'ALARM' for r in
               app.table.get_children('')), 'alarm cell not flagged'

    print('ok  gui smoke: click/drag creation, rotation invariance, render,')
    print('    table sync, preset round-trip, alarm cell')
    print('GUI SMOKE PASS')
    root.destroy()


if __name__ == '__main__':
    main()