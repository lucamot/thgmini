"""GUI smoke test for the measurement tools + alarms (no camera needed).

Drives src/thgmini.py's App with synthetic frames and fake canvas events:
tool creation via click/drag, rotation invariance of sensor coords, table
sync, preset round-trip, the render path with all tool kinds present, and
the step-3 alarm UI (per-tool rows, beep, row tags, banner, re-buzz
cooldown, prefs persistence).
Canvas pixel = sensor_display_coord * UP(=5); ev.x is the column axis.
"""
import json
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

    # ---- alarm wiring: state must flow to the table alarm cell
    # NOTE: _apply_preset replaced app.mgr, so re-fetch the hot tool
    from measure import AlarmConfig
    hot2 = next(t for t in app.mgr.tools if t.kind == 'hot')
    hot2.alarm = AlarmConfig(enabled=True, above_c=150.0)
    app.render(gray)
    app.mgr.check_alarms(app.tool_vals)
    app._refresh_table()
    assert any(app.table.set(r, 'alarm') == 'ALARM' for r in
               app.table.get_children('')), 'alarm cell not flagged'

    # ---- step 3 (group B): alarm UI — rows, beep, tags, banner, cooldown
    # deterministic pumping: no auto-reschedule, no real bell
    app.root.after = lambda ms, fn=None: None
    beeps = []
    app.root.bell = lambda: beeps.append(1)

    # use the app's own radiometric parameters so gray_of() round-trips
    lev = L_env(app.ta.get(), app.refl.get(), app.eps.get())

    def gray_of(plane):
        return np.clip(np.rint(((plane + 273.15) ** 4 - lev) / slope + b),
                       0, 65535).astype(np.uint16)

    def pump(plane):
        """One deterministic render+tick cycle (EMA smoothing bypassed)."""
        app.ema = None
        app.render(gray_of(plane))
        app.tick()
        root.update()

    # fresh tool set: one spot with an above-alarm, driven cold/hot
    app._clear_tools()
    app._refresh_table()
    assert not app.mgr.tools and not app.alarm_rows
    sp = app.mgr.add('spot', row=50, col=50)
    sp.alarm = AlarmConfig(enabled=True, above_c=50.0)
    app.alarm_retrigger.set(999.0)          # long cooldown for the test
    cold = T.copy(); cold[50, 50] = 25.0
    hot = T.copy(); hot[50, 50] = 80.0

    pump(cold)
    assert sp.id in app.alarm_rows, 'alarm rows not built for new tool'
    assert not beeps and not sp.alarm.alarm_active
    assert app.table.set(str(sp.id), 'alarm') == '≥50', 'armed limit not shown'
    pump(hot)
    assert len(beeps) == 1, beeps                    # rising edge beeps once
    assert sp.alarm.alarm_active
    assert 'alarm_above' in app.table.item(str(sp.id), 'tags')
    assert app.table.set(str(sp.id), 'alarm') == 'ALARM'
    assert 'ALARM' in app.alarm_lbl.cget('text')
    assert app.alarm_lbl.winfo_ismapped()
    pump(hot)
    assert len(beeps) == 1                          # sustained: no re-buzz yet
    pump(cold)
    assert not sp.alarm.alarm_active
    assert 'alarm_above' not in app.table.item(str(sp.id), 'tags')
    assert not app.alarm_lbl.winfo_ismapped()       # banner hidden again
    pump(hot)
    assert len(beeps) == 1                         # re-cross in cooldown: muted
    assert sp.alarm.alarm_active                   # ...but still flagged

    # per-tool row widgets drive the model
    row = app.alarm_rows[sp.id]
    row['above'].set('60')
    app._alarm_thr(sp.id, 'above', row['above'])
    assert sp.alarm.above_c == 60.0
    row['above'].set('abc')
    app._alarm_thr(sp.id, 'above', row['above'])
    assert sp.alarm.above_c == 60.0                # invalid input reverted
    row['en'].set(False)
    app._alarm_toggled(sp.id, row['en'])
    assert not sp.alarm.enabled and not sp.alarm.alarm_active

    # global beep toggle + gap sync; gap 0 = pure edge (no cooldown games)
    app.alarm_bell.set(False)
    app.alarm_retrigger.set(0.0)
    row['en'].set(True)
    app._alarm_toggled(sp.id, row['en'])
    assert sp.alarm.enabled
    pump(cold)
    pump(hot)
    assert sp.alarm.alarm_active and len(beeps) == 1   # fired, bell off: silent
    app.alarm_bell.set(True)
    pump(cold)
    pump(hot)
    assert len(beeps) == 2                        # bell back on -> beeps again
    app.alarm_retrigger.set(7.0)
    app.tick()
    assert all(t.alarm.retrigger_s == 7.0 for t in app.mgr.tools)

    # below-limit side: the cold frame trips ≤30, row/banner go blue
    row['above'].set('')
    app._alarm_thr(sp.id, 'above', row['above'])
    row['below'].set('30')
    app._alarm_thr(sp.id, 'below', row['below'])
    assert sp.alarm.above_c is None and sp.alarm.below_c == 30.0
    pump(cold)
    assert sp.alarm.alarm_active
    assert 'alarm_below' in app.table.item(str(sp.id), 'tags')
    assert str(app.alarm_lbl.cget('foreground')) == appmod.ALARM_BELOW
    pump(hot)
    assert not sp.alarm.alarm_active

    # alarm settings persist with the rest of the prefs
    app._save_prefs()
    with open(SMOKE_PREFS) as f:
        saved = json.load(f)
    assert saved.get('alarm_bell') is True
    assert saved.get('alarm_retrigger') == 7.0

    print('ok  gui smoke: click/drag creation, rotation invariance, render,')
    print('    table sync, preset round-trip, alarm rows/beep/tags/banner,')
    print('    re-buzz cooldown, prefs persistence')
    print('GUI SMOKE PASS')
    root.destroy()


if __name__ == '__main__':
    main()