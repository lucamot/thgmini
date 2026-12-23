"""Live check: real camera frames through the measurement-tool pipeline.

Connects the GW192A, adds a spot/box/delta/hot tool via the same click path
the GUI uses, runs a few ticks, then verifies every tool value against the
T-plane recomputed from the same gray frame with the same parameters (i.e.
the values the OSD markers show). No assertions on absolute temperature.
"""
import os
import sys
import time
import numpy as np

os.environ.setdefault('DISPLAY', ':0')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import tkinter as tk
import thgmini as appmod
from thermal import MODELS, L_env, T4

SMOKE_PREFS = '/tmp/thgmini_live_prefs.json'


class Ev:
    def __init__(self, x, y):
        self.x, self.y = x, y


def main():
    if os.path.exists(SMOKE_PREFS):
        os.remove(SMOKE_PREFS)
    appmod.App.PREFS = SMOKE_PREFS

    root = tk.Tk()
    app = appmod.App(root)
    root.update()
    app.connect()                      # same path as the Connect button

    # wait for streaming (up to 40 s; Linux claims iface 1 directly)
    t0 = time.time()
    while app.state != 'live' and time.time() - t0 < 40:
        root.update()
        time.sleep(0.05)
    assert app.state == 'live', f'state={app.state} (connect failed?)'
    print(f'ok  live: camera connected, state=live after {time.time()-t0:.1f}s')

    # let a few frames accumulate
    for _ in range(20):
        root.update()
        time.sleep(0.05)
    assert app.last_gray is not None, 'no frame received'

    # place tools through the real click path (rot=0, no mirrors);
    # Ev(x, y): x = display col * UP, y = display row * UP
    app._set_tool_mode('spot')
    app.click(Ev(40 * 5 + 2, 30 * 5 + 2))          # sensor (30, 40)
    app._set_tool_mode('box')
    app.click(Ev(60 * 5 + 2, 20 * 5 + 2))          # press sensor (20, 60)
    app._motion(Ev(80 * 5 + 2, 60 * 5 + 2))        # drag to sensor (60, 80)
    app._release()
    app._set_tool_mode('delta')
    app.click(Ev(40 * 5 + 2, 30 * 5 + 2))          # ref A = spot (30, 40)
    app.click(Ev(70 * 5 + 2, 40 * 5 + 2))          # ref B = inside box (40, 70)
    app._set_tool_mode('hot')
    app.click(Ev(5, 5))
    app._set_tool_mode('select')
    tools = list(app.mgr.tools)
    assert len(tools) == 4, tools
    spot, box, delta, hot = tools
    print(f'ok  live: 4 tools placed (spot/box/delta/hot)')

    # run ticks until tool_vals is populated from a live frame
    for _ in range(30):
        root.update()
        time.sleep(0.05)
        if app.tool_vals:
            break
    assert app.tool_vals, 'tool_vals never populated'

    # the tool plane must be the very plane the OSD markers read: app.ema
    # (EMA-smoothed °C). Values are compared against it exactly.
    T = app.ema
    v = app.tool_vals
    assert abs(v[spot.id].t - T[30, 40]) < 1e-9, (v[spot.id], T[30, 40])
    sub = T[20:61, 60:81]                          # box rows 20..60, cols 60..80
    assert abs(v[box.id].t - float(sub.mean())) < 1e-9
    assert v[box.id].area == 41 * 21
    assert abs(v[delta.id].t - (v[spot.id].t - v[box.id].t)) < 1e-9
    r, c = np.unravel_index(int(T.argmax()), T.shape)
    assert (hot.row, hot.col) == (int(r), int(c)), (hot.row, hot.col, r, c)
    assert abs(v[hot.id].t - float(T[r, c])) < 1e-9
    print(f'ok  live: all tool values match the OSD T-plane exactly')
    print(f'    spot={v[spot.id].t:.2f} box={v[box.id].t:.2f} '
          f'delta={v[delta.id].t:+.2f} hot={v[hot.id].t:.2f} '
          f'(hot@{hot.row},{hot.col})')

    # table + canvas survive a rotation flip with tools on screen
    app.rot.set(90)
    for _ in range(5):
        root.update()
        time.sleep(0.05)
    app.rot.set(0)
    print('ok  live: render with tools under 90-degree rotation, no crash')

    print('LIVE TOOL CHECK PASS')
    root.destroy()


if __name__ == '__main__':
    main()