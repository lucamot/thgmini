"""Save a PNG screenshot of the app UI with synthetic frames (no camera).

Builds the real App, injects a synthetic radiometric frame, places a few
measurement tools (one tripping its alarm) so the rehauls layout is visible,
then grabs the window.  Usage:  python3 tools/ui_screenshot.py [out.png]
"""
import os
import sys

os.environ.setdefault('DISPLAY', ':0')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

import subprocess

import numpy as np
import tkinter as tk
import thgmini as appmod
from thermal import W, H, MODELS, L_env
from measure import AlarmConfig


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    out = args[0] if args else '/tmp/thgmini_ui.png'
    clean = '--clean' in sys.argv  # no measurement tools (README hero shot)
    appmod.App.PREFS = '/tmp/thgmini_ui_prefs.json'
    root = tk.Tk()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(1120, sw), min(780, sh)
    root.geometry(f'{w}x{h}')
    app = appmod.App(root)
    root.update()

    slope, b = MODELS['display']
    T = 20.0 + 0.01 * (np.arange(W * H, dtype=float).reshape(H, W))
    T[7, 42] = 60.0
    T[88, 13] = 8.0
    gray = np.clip(np.rint(((T + 273.15) ** 4 - L_env(20.0, 20.0, 0.91))
                           / slope + b), 0, 65535).astype(np.uint16)

    if not clean:
        box = app.mgr.add('box', row=10, col=10)
        app.mgr.set_end(box.id, 40, 45)
        box.alarm = AlarmConfig(enabled=True, above_c=30.0)
        app.mgr.add('spot', row=60, col=60)
        line = app.mgr.add('line', row=20, col=5)
        app.mgr.set_end(line.id, 20, 90)

    app.ema = T.copy()
    app.render(gray)
    if not clean:
        app.mgr.check_alarms(app.tool_vals)
        app._refresh_table()
    root.update()

    # PIL ImageGrab is unreliable on this X server; ffmpeg x11grab is not
    # GNOME/mutter redirects windows, so root-region grabs come back black;
    # grab the window itself by id instead
    def grab(path):
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error',
                        '-window_id', str(root.winfo_id()),
                        '-f', 'x11grab', '-i', ':0.0',
                        '-frames:v', '1', '-update', '1', path],
                       check=True)

    grab(out)
    if clean:
        print(f'screenshot: {out}')
        root.destroy()
        return
    for idx, key in enumerate(('rad', 'tools', 'alarms', 'capture'), start=1):
        app.nb.select(idx)
        root.update()
        grab(out.replace('.png', f'_{key}.png'))
    print(f'screenshot: {out}')
    root.destroy()


if __name__ == '__main__':
    main()