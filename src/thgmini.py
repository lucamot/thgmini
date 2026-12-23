#!/usr/bin/env python3
"""thgmini — a mini THG Start clone for the GOYOJO/THG GW192A (VID 0x37B4 PID 0x0102).

Window with live preview rendered from the raw 96x96 radiometric plane,
emissivity / environment settings, OSD temperature labels with crosshair
markers at the read points, and an optional lateral color/temperature legend.

Data path: bulk ep 0x81 (USB, macOS needs the plug-in race vs UVCAssistant)
  -> strip 2-byte transfer headers -> validate 96x96 gray plane
  -> T^4 radiance balance (display/record calibration layer) -> palette + OSD.

Run:  python3 thgmini.py   (needs pyusb; libusb from the system package)
macOS: interface 1 is owned by UVCAssistant after enumeration, so the app
       uses the plug-in race (arm, unplug, replug, claim).
Linux: interface 1 is free (the kernel UVC driver binds interface 0 only),
       so the app claims it directly — no race, no replug.  A udev rule is
       needed for permissions: udev/60-thgmini.rules (see README).
"""
import json
import os
import sys
import time, threading
from collections import deque
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from devices import (find as dev_find, id_text, read_ids,
                     get_thermometry_mode as dev_get_mode,
                     set_thermometry_mode as dev_set_mode)
import numpy as np
from PIL import Image, ImageTk, ImageDraw, ImageFont, ImageFilter
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog

# pure radiometry/palette logic lives in thermal.py (step 0 refactor, D1);
# re-exported here so call sites and tests/test_offline.py keep working
from thermal import (FRAME, W, H, PLANE, MODELS, L_env, T4, make_lut,
                     THG_LUT_B64, UNITS, fmt_t, fmt_dt)
# measurement tools (roadmap step 2, group A) live in measure.py; the GUI
# delegates geometry to map_pos/unmap_pos so rotation can't corrupt it
from measure import MeasurementManager, map_pos, unmap_pos, TOOL_COLORS
# live frame decode lives in radiometric_io.py (mode-switch Phase 4); the names
# are re-exported here so the read loop and tests/test_offline.py keep working
from radiometric_io import (strip_headers, plane_of, decode_frame,
                            FrameScanner)

UP = 5                 # preview upscale
VIEW = W * UP          # 480
VID, PID = 0x37B4, 0x0102
IS_MAC = sys.platform == 'darwin'   # macOS: UVCAssistant plug-in race path


# ---------------------------------------------------------------- stream parsing
def open_recorder(path, fps=25, size=VIEW):
    """Spawn ffmpeg as a rawvideo sink; returns the Popen (stdin = frame pipe).

    Raises FileNotFoundError when ffmpeg is not on PATH, OSError otherwise.
    Kept module-level so tests can exercise it without a GUI or camera.
    """
    import shutil
    import subprocess
    exe = shutil.which('ffmpeg')
    if exe is None:
        raise FileNotFoundError('ffmpeg not found on PATH')
    cmd = [exe, '-y', '-loglevel', 'error', '-f', 'rawvideo',
           '-pix_fmt', 'rgb24', '-s', f'{size}x{size}', '-r', str(fps), '-i', '-',
           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
           '-pix_fmt', 'yuv420p', '-movflags', '+faststart', path]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# strip_headers / plane_of / decode_frame live in radiometric_io.py (mode-switch
# Phase 4) and are imported at the top of this file; they used to be defined here.


# ---------------------------------------------------------------- live capture
class Live:
    """Plug-in race + VS commit + bulk read loop; pushes gray planes to deque."""
    def __init__(self, out, status, on_done=None):
        self.out = out            # deque(maxlen=4) of 96x96 u16
        self.on_done = on_done    # called when the live thread finishes
        self.status = status      # callable(str)
        self.stop = threading.Event()
        self.t0 = time.time()
        self.dev_info = ''       # camera id line, filled once the race wins
        self.profile = None
        self.exact = True

    def _log(self, m):
        self.status(m)

    def run(self):
        try:
            import usb.core, usb.util
        except ImportError:
            self._log('pyusb missing — install pyusb in the venv')
            return
        try:
            self._run(usb, usb.util)
        except Exception as e:
            self._log(f'FATAL {e!r}')
            raise

    def _run(self, usb, usbutil):
        dev = self._race(usb) if IS_MAC else self._connect_direct(usb)
        if dev is None:
            self._log('not connected — click Connect camera to retry')
            if self.on_done:
                self.on_done()
            return
        vid, pid, serial = read_ids(dev)
        self.dev_info = id_text(self.profile, vid, pid, self.exact, serial)
        self._log(f'camera: {self.dev_info}')
        try:
            self._set_mode(dev)
            self._read_loop(dev, usb)
        finally:
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
            self._log('live disconnected')
            if self.on_done:
                self.on_done()

    def _race(self, usb):
        self._log('waiting for unplug, then racing for iface 1...')
        find = lambda: dev_find(usb)
        while time.time() - self.t0 < 300:          # phase A: device gone?
            if find()[0] is None:
                break
            if self.stop.is_set():
                return None
            time.sleep(0.05)
        self._log('armed — replug the camera now')
        t0 = time.time()
        dev, fails, lock = None, 0, threading.Lock()
        won = threading.Event()
        stuck = [0]          # claim attempts blocked inside IOKit
        CLAIM_TO = 8.0       # s before an attempt is considered hung
        MAX_STUCK = 12

        seen = [False]
        seen_lock = threading.Lock()

        def racer():
            nonlocal dev, fails
            try:
                while time.time() - t0 < 600 and not self.stop.is_set() and not won.is_set():
                    d, prof, exact = find()
                    if d is None:
                        with seen_lock:
                            if seen[0]:
                                seen[0] = False
                                self._log('device gone from the bus again')
                        time.sleep(0.005)
                        continue
                    with seen_lock:
                        if not seen[0]:
                            seen[0] = True
                            self._log('device seen — claiming iface 1')
                    # claim in a watchdog sub-thread: libusb's IOKit call can
                    # block forever (UVCAssistant attach race); never let one
                    # stuck claim freeze the whole race
                    with lock:
                        if stuck[0] >= MAX_STUCK:
                            return
                        stuck[0] += 1
                    box = {}

                    def attempt(d=d, box=box):
                        try:
                            usb.util.claim_interface(d, 1)
                            box['ok'] = d
                        except Exception as e:
                            box['err'] = e

                    at = threading.Thread(target=attempt, daemon=True)
                    at.start()
                    at.join(CLAIM_TO)
                    if 'ok' in box:
                        with lock:
                            if dev is None:
                                dev = box['ok']
                                self.profile, self.exact = prof, exact
                                won.set()
                        return
                    with lock:
                        fails += 1
                    time.sleep(0.005)   # keep the GIL available for the GUI
            except Exception as e:
                self._log(f'racer crashed {e!r}')

        th = [threading.Thread(target=racer, daemon=True) for _ in range(4)]
        for t in th:
            t.start()
        last_prog = time.time()
        while dev is None and time.time() - t0 < 600:
            if self.stop.is_set():
                return None
            if all(not t.is_alive() for t in th) and dev is None:
                self._log('race aborted — every claim hung in IOKit '
                          '(marginal USB link?); replug or click Connect')
                return None
            now = time.time()
            if now - last_prog >= 5:
                last_prog = now
                self._log(f'racing: claims={fails} hung={stuck[0]} '
                          f'dev={"seen" if seen[0] else "absent"}')
            time.sleep(0.05)
        if dev is None:
            self._log(f'race lost after {fails} claims ({stuck[0]} hung in IOKit)')
            return None
        self._log('race WON — streaming')
        won.set()
        return dev

    def _connect_direct(self, usb):
        """Linux/other path: claim the vendor interface directly — no plug-in
        race, no replug.  Two Linux quirks handled here: the kernel's uvcvideo
        driver may also bind the vendor interface (detach it before claiming
        or libusb returns EBUSY), and right after plug-in the device briefly
        re-enumerates (GW192A: 37b4:0106 -> 37b4:0102), so a non-exact match
        is given a grace period before being claimed with a guessed layout."""
        self._log('connecting directly (no race needed on this platform)...')
        t0 = time.time()
        guess_at = None
        while time.time() - t0 < 120:
            if self.stop.is_set():
                return None
            d, prof, exact = dev_find(usb)
            if d is None:
                guess_at = None
                time.sleep(0.1)
                continue
            if not exact:
                if guess_at is None:
                    guess_at = time.time()
                    self._log('device seen (layout guessed) — waiting for '
                              're-enumeration to settle...')
                    continue
                if time.time() - guess_at < 5.0:
                    time.sleep(0.2)
                    continue
                # grace period over, no exact match appeared: claim the guess
            try:
                try:
                    d.detach_kernel_driver(1)
                except Exception:
                    pass  # not kernel-bound — claim proceeds normally
                usb.util.claim_interface(d, 1)
            except Exception as e:
                if (getattr(e, 'errno', None) == 13
                        or 'access denied' in str(e).lower()):
                    self._log('permission denied — install udev/60-thgmini.rules '
                              '(see README) and replug the camera')
                    return None
                if getattr(e, 'errno', None) == 16:
                    self._log('claim failed: interface busy (kernel driver '
                              'holding it?) — retrying')
                else:
                    self._log(f'claim failed {e!r} — retrying')
                time.sleep(0.3)
                continue
            self.profile, self.exact = prof, exact
            self._log('iface 1 claimed — streaming')
            return d
        self._log('not connected — click Connect camera to retry')
        return None

    def _set_mode(self, dev):
        """Ensure the camera streams radiometric data (fail-through).

        A freshly plugged GW192A already comes up radiometric, so this is
        normally a no-op read.  If the camera is stuck in 8-bit UVC video mode
        (e.g. after a bad replug), flip the probe-blob mode indicator (bytes
        [2:4], see usb_protocol) via devices.set_thermometry_mode, let it
        settle, and verify by reading the blob back.  Never raises: on failure
        we log and let _read_loop try anyway (fail-through).
        """
        if dev_get_mode(dev) == 'radiometric':
            return True                        # fresh camera: already good
        for _ in range(3):                     # video mode / transient: flip it
            try:
                switched = dev_set_mode(dev, 'radiometric')
            except Exception:
                switched = False               # device hiccup: treat as failure
            if switched:
                time.sleep(0.25)               # let the device settle
                if dev_get_mode(dev) == 'radiometric':
                    self._log('switched camera to radiometric mode')
                    return True
            time.sleep(0.25)
        self._log('radiometric mode not confirmed — reading anyway')
        return False

    def _read_loop(self, dev, usb):
        # Stride-agnostic scanning lives in radiometric_io.FrameScanner: the
        # live frame stride (19242 B) differs from FRAME (the 67724-B
        # capture-file layout constant), so a fixed window drifted and spun.
        scanner = FrameScanner()
        n = 0
        total = 0
        t0 = time.time()
        warned = False
        while not self.stop.is_set():
            try:
                chunk = dev.read(0x81, 32768, timeout=500)
            except usb.core.USBTimeoutError:
                continue
            except Exception as e:
                self._log(f'read error {e!r} — stream died (UVCAssistant '
                          f'reclaim?); click Connect to retry')
                return
            planes = scanner.feed(chunk)
            total += len(chunk)
            # Data is flowing but nothing decodes: the camera is stuck in its
            # 8-bit UVC video mode instead of the radiometric one.  A fresh
            # plug-in always comes up radiometric, so tell the user to replug.
            if (not warned and n == 0 and total > 300_000
                    and time.time() - t0 > 2.0):
                warned = True
                self._log('data is flowing but no radiometric frames decode — '
                          'the camera looks stuck in 8-bit video mode; '
                          'unplug it, wait a few seconds, and replug to get '
                          'radiometric streaming back')
            for g in planes:
                self.out.append(g)
                n += 1
                if n % 25 == 0:
                    self._log(f'streaming: {n} frames')


# ---------------------------------------------------------------- GUI
class App:
    def __init__(self, root):
        self.root = root
        root.title('thgmini — GW192A')
        self.frames = deque(maxlen=4)
        self.ema = None
        self.range = None            # [lo, hi] smoothed display range
        self.spot = None
        self.rot = tk.IntVar(value=0)      # preview rotation, clockwise deg
        self.cur_img = None                # last rendered PIL image (for Save)
        self.rec_proc = None               # ffmpeg video recorder pipe
        self.rec_path = None
        self.rec_n = 0
        self.rec_t0 = None
        self.live = None
        self.last_gray = None
        self.msg_q = deque(maxlen=8)
        self.logf = open('/tmp/thgmini_status.log', 'a', buffering=1)
        self.last_status = 'not connected'
        self.last_shown = 'not connected'
        self.fps_t, self.fps_n = time.time(), 0
        self.hb_t = time.time()

        # ---- measurement tools (step 2, group A)
        self.mgr = MeasurementManager()   # tool list + values model
        self.tool_vals = {}               # {tool_id: ToolValue}, per render
        self.tool_mode = 'select'         # 'select' or an armed tool kind
        self.delta_pick = None            # delta ref picking: first ref id
        self.drag = None                  # canvas drag: move/resize/draw
        self.tool_btns = {}               # kind -> button widget
        self._table_sync = False          # suppress table->canvas feedback

        # ---- controls (left), grouped
        ctl = ttk.Frame(root, padding=8)
        ctl.grid(row=0, column=0, sticky='ns')
        self.calib = tk.StringVar(value='display')
        self.pal = tk.StringVar(value='thg')
        self.inv = tk.BooleanVar(value=False)     # invert palette (C.1)
        self.unit = tk.StringVar(value='C')       # display unit C|F|K (C.7)
        self.eps = tk.DoubleVar(value=0.91)
        self.ta = tk.DoubleVar(value=22.0528)
        self.refl = tk.DoubleVar(value=20.48)
        self.autoscale = tk.BooleanVar(value=True)
        self.enh = tk.BooleanVar(value=True)
        self.mir_h = tk.BooleanVar(value=False)
        self.mir_v = tk.BooleanVar(value=False)
        self.show_legend = tk.BooleanVar(value=True)
        self.outdir = tk.StringVar(value=self._load_prefs())   # save location
        self.lo = tk.DoubleVar(value=10.0)
        self.hi = tk.DoubleVar(value=35.0)
        self.state = 'off'          # off | armed | live | err
        self.shown_state = None

        # window icon (assets/icons, generated by tools/make_icons.py)
        try:
            icon_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                '..', 'assets', 'icons', 'icon_256.png')
            self._icon = ImageTk.PhotoImage(
                Image.open(icon_path).resize((128, 128), Image.LANCZOS))
            root.iconphoto(True, self._icon)
        except (OSError, tk.TclError):
            pass    # icon is optional; the app runs without it

        # -- camera + status indicator
        cam = ttk.LabelFrame(ctl, text='Camera', padding=6)
        cam.pack(fill='x')
        srow = ttk.Frame(cam)
        srow.pack(anchor='w')
        self.led = tk.Canvas(srow, width=18, height=18, highlightthickness=0)
        self.led.pack(side='left')
        self.led.create_oval(3, 3, 15, 15, fill='#808080', outline='',
                             tags='dot')
        self.status = tk.Label(srow, text='not connected', width=26,
                               anchor='w', justify='left')
        self.status.pack(side='left', padx=(6, 0))
        self.fps_lbl = tk.Label(cam, text='', anchor='w')
        self.fps_lbl.pack(anchor='w')
        self.dev_lbl = tk.Label(cam, text='', anchor='w', justify='left',
                                wraplength=230, fg='#555555')
        self.dev_lbl.pack(anchor='w')
        self.connect_btn = ttk.Button(cam, text='Connect camera',
                                      command=self.connect)
        self.connect_btn.pack(fill='x', pady=(6, 0))
        self.stop_btn = ttk.Button(cam, text='Stop live',
                                   command=self.stop_live)

        # -- image (collapsible)
        ibody, _ = self._section(ctl, 'Image', collapsed=True)
        ttk.Label(ibody, text='Palette').pack(anchor='w')
        ttk.Combobox(ibody, textvariable=self.pal, values=('thg', 'ironbow', 'rainbow',
                      'grayscale', 'white_hot', 'black_hot', 'arctic'),
                      state='readonly', width=12).pack(anchor='w')
        ttk.Checkbutton(ibody, text='Invert palette',
                        variable=self.inv).pack(anchor='w', pady=(2, 0))
        ttk.Checkbutton(ibody, text='IR enhance (app-style SR)',
                        variable=self.enh).pack(anchor='w', pady=(4, 0))
        ttk.Checkbutton(ibody, text='Mirror horizontal',
                        variable=self.mir_h).pack(anchor='w')
        ttk.Checkbutton(ibody, text='Mirror vertical',
                        variable=self.mir_v).pack(anchor='w')
        ttk.Label(ibody, text='Rotate').pack(anchor='w', pady=(4, 0))
        self.rot_cb = ttk.Combobox(ibody, values=('0°', '90°', '180°', '270°'),
                                   state='readonly', width=6)
        self.rot_cb.set('0°')
        self.rot_cb.pack(anchor='w')
        self.rot_cb.bind('<<ComboboxSelected>>', self._rot_sel)
        ttk.Label(ibody, text='Units').pack(anchor='w', pady=(4, 0))
        ttk.Combobox(ibody, textvariable=self.unit, values=UNITS,
                     state='readonly', width=4).pack(anchor='w')
        ttk.Checkbutton(ibody, text='Auto scale',
                        variable=self.autoscale).pack(anchor='w', pady=(4, 0))
        ttk.Checkbutton(ibody, text='Legend bar', variable=self.show_legend,
                        command=self._layout).pack(anchor='w')

        # -- radiometry (collapsible)
        rbody, _ = self._section(ctl, 'Radiometry', collapsed=True)
        ttk.Label(rbody, text='Calibration').pack(anchor='w')
        ttk.Combobox(rbody, textvariable=self.calib,
                     values=('display', 'record'), state='readonly',
                     width=10).pack(anchor='w')
        ttk.Label(rbody, text='Emissivity').pack(anchor='w', pady=(4, 0))
        ttk.Scale(rbody, from_=0.01, to=1.0, variable=self.eps,
                  orient='horizontal', length=190).pack(anchor='w')
        self.eps_lbl = tk.Label(rbody, text='', width=6, anchor='w')
        self.eps_lbl.pack(anchor='w')
        ttk.Label(rbody, text='Ambient °C').pack(anchor='w', pady=(4, 0))
        ttk.Spinbox(rbody, from_=-20, to=60, increment=0.1,
                    textvariable=self.ta, width=8).pack(anchor='w')
        ttk.Label(rbody, text='Reflected °C').pack(anchor='w', pady=(4, 0))
        ttk.Spinbox(rbody, from_=-20, to=60, increment=0.1,
                    textvariable=self.refl, width=8).pack(anchor='w')
        ttk.Label(rbody, text='Scale Lo °C').pack(anchor='w', pady=(4, 0))
        ttk.Spinbox(rbody, from_=-50, to=100, increment=1, textvariable=self.lo,
                    width=8).pack(anchor='w')
        ttk.Label(rbody, text='Scale Hi °C').pack(anchor='w', pady=(4, 0))
        ttk.Spinbox(rbody, from_=-50, to=200, increment=1, textvariable=self.hi,
                    width=8).pack(anchor='w')

        # -- measurement tools (open by default; A.1–A.7)
        self._tools_section(ctl)

        # -- capture
        cap = ttk.LabelFrame(ctl, text='Capture', padding=6)
        cap.pack(fill='x', pady=(8, 0))
        ttk.Label(cap, text='Save files to').pack(anchor='w')
        row = ttk.Frame(cap)
        row.pack(fill='x', pady=(2, 4))
        ttk.Entry(row, textvariable=self.outdir).pack(side='left', fill='x',
                                                      expand=True)
        ttk.Button(row, text='Browse…', command=self._browse_out).pack(
            side='left', padx=(4, 0))
        ttk.Button(cap, text='Save JPG of current frame',
                   command=self.save_jpg).pack(fill='x')
        self.rec_btn = ttk.Button(cap, text='Record video (MP4)',
                                  command=self.toggle_rec, state='disabled')
        self.rec_btn.pack(fill='x', pady=(4, 0))
        self.rec_lbl = tk.Label(cap, text='', anchor='w', justify='left',
                                wraplength=230, fg='#666666')
        self.rec_lbl.pack(fill='x', pady=(2, 0))

        # ---- preview (center)
        self.canvas = tk.Canvas(root, width=VIEW, height=VIEW, highlightthickness=0)
        self.canvas.grid(row=0, column=1, padx=4, pady=4)
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<B1-Motion>', self._motion)
        self.canvas.bind('<ButtonRelease-1>', self._release)
        self.canvas.bind('<Double-Button-1>', self._dclick)
        self.root.bind('<Escape>', lambda e: self._set_tool_mode('select'))
        self.photo = None

        # ---- results table (A.5): one row per tool, values refreshed per frame
        tf = ttk.Frame(root)
        tf.grid(row=1, column=1, sticky='ew', padx=4, pady=(0, 4))
        self.table = ttk.Treeview(tf, columns=('kind', 'value', 'alarm'),
                                  height=4, selectmode='browse')
        self.table.heading('#0', text='Tool')
        self.table.heading('kind', text='Kind')
        self.table.heading('value', text='Value')
        self.table.heading('alarm', text='Alarm')
        self.table.column('#0', width=70, anchor='w', stretch=False)
        self.table.column('kind', width=52, anchor='w', stretch=False)
        self.table.column('value', width=250, anchor='w')
        self.table.column('alarm', width=52, anchor='w', stretch=False)
        self.table.bind('<<TreeviewSelect>>', self._table_select)

        # ---- legend (right)
        self.legend = tk.Canvas(root, width=84, height=VIEW, highlightthickness=0)
        self._layout()
        self.font = self._load_font(15)
        root.after(800, self._log_geom)
        self.tick()

    # -- helpers
    def _load_font(self, size):
        for path in ('/System/Library/Fonts/Supplemental/Arial.ttf',
                     '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
        try:
            return ImageFont.load_default(size=size)
        except Exception:
            return ImageFont.load_default()

    def _section(self, parent, title, collapsed=True):
        """collapsible settings section: header button + body frame"""
        lf = ttk.LabelFrame(parent, padding=4)
        lf.pack(fill='x', pady=(8, 0))
        btn = ttk.Button(lf, text=f'{"▸" if collapsed else "▾"} {title}',
                         width=16)
        btn.pack(anchor='w')
        body = ttk.Frame(lf, padding=(4, 4, 4, 2))
        if not collapsed:
            body.pack(fill='x')
        btn.config(command=lambda t=title, b=btn, d=body:
                   self._toggle_section(b, d, t))
        return body, btn

    def _toggle_section(self, btn, body, title):
        if body.winfo_ismapped():
            body.pack_forget()
            btn.config(text=f'▸ {title}')
        else:
            body.pack(fill='x')
            btn.config(text=f'▾ {title}')

    def _layout(self):
        if self.show_legend.get():
            self.legend.grid(row=0, column=2, padx=(0, 6), pady=4)
        else:
            self.legend.grid_forget()

    def _log_geom(self):
        # window rectangle on screen — local diagnostic aid only
        self.logf.write(f'[{time.strftime("%H:%M:%S")}] win geom '
                        f'{self.root.winfo_rootx()},{self.root.winfo_rooty()}'
                        f',{self.root.winfo_width()},{self.root.winfo_height()}\n')

    def _status(self, m):
        self.msg_q.append(m)
        self.logf.write(f'[{time.strftime("%H:%M:%S")}] {m}\n')
        if m.startswith(('stream committed', 'race WON', 'iface 1 claimed')):
            self.state = 'live'
        elif m.startswith(('armed', 'waiting for unplug', 'racing:',
                           'device seen', 'device gone', 'connecting')):
            self.state = 'armed'
        elif any(k in m for k in ('aborted', 'not connected', 'stream died',
                                  'read error', 'racer crashed',
                                  'permission denied')):
            self.state = 'err'
        elif m.startswith(('live stopped', 'live disconnected')):
            self.state = 'off'

    # -- save location (persisted in ~/.thgmini.json)
    PREFS = os.path.expanduser('~/.thgmini.json')

    def _load_prefs(self):
        """Read ~/.thgmini.json into self.prefs; returns the save directory.
        Keeps unknown keys (tool_presets, …) intact across saves."""
        self.prefs = {}
        try:
            with open(self.PREFS) as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.prefs = d
        except Exception:
            self.prefs = {}
        return self.prefs.get('outdir') or os.path.expanduser('~/Downloads')

    def _save_prefs(self):
        self.prefs['outdir'] = self.outdir.get()
        try:
            with open(self.PREFS, 'w') as f:
                json.dump(self.prefs, f)
        except OSError:
            pass

    def _browse_out(self):
        d = filedialog.askdirectory(
            initialdir=os.path.expanduser(self.outdir.get() or '.'))
        if d:
            self.outdir.set(d)
            self._save_prefs()
            self._status(f'save directory: {d}')

    def _outdir(self):
        d = os.path.expanduser(self.outdir.get() or '~/Downloads')
        os.makedirs(d, exist_ok=True)
        return d

    # -- video recording (ffmpeg rawvideo pipe; MP4 to the save directory)
    def toggle_rec(self):
        if self.rec_proc is not None:
            self._rec_stop()
            return
        self.rec_path = os.path.join(
            self._outdir(), 'thgmini_' + time.strftime('%Y%m%d_%H%M%S') + '.mp4')
        try:
            self.rec_proc = open_recorder(self.rec_path)
        except (OSError, FileNotFoundError) as e:
            self.rec_proc = None
            self._status(f'record unavailable: {e}')
            return
        self.rec_n = 0
        self.rec_t0 = time.time()
        self.rec_btn.config(text='Stop recording (save MP4)')
        self._status(f'recording video to {self.rec_path}')

    def _rec_stop(self):
        p, path, n = self.rec_proc, self.rec_path, self.rec_n
        self.rec_proc = None
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()
        self.rec_btn.config(text='Record video (MP4)')
        self.rec_lbl.config(text=f'saved {n} frames to {os.path.basename(path)}')
        self._status(f'recording saved: {n} frames to {path}')

    def _rec_frame(self):
        if self.rec_proc is None or self.cur_img is None:
            return
        try:
            self.rec_proc.stdin.write(self.cur_img.tobytes())
            self.rec_n += 1
        except OSError:
            self.rec_proc = None
            self.rec_btn.config(text='Record video (MP4)')
            self._status('recorder died mid-stream — clip may be truncated')

    def _apply_state(self):
        """main-thread: sync LED + buttons with self.state"""
        self.shown_state = self.state
        col = {'off': '#808080', 'armed': '#f0b000', 'live': '#27c93f',
               'err': '#e74c3c'}[self.state]
        self.led.itemconfig('dot', fill=col)
        if self.state == 'live':
            self.connect_btn.config(state='disabled', text='Connected')
            self.stop_btn.pack(fill='x', pady=(4, 0))
        elif self.state == 'armed':
            self.connect_btn.config(state='disabled',
                                    text='Racing — replug now' if IS_MAC
                                    else 'Connecting…')
            self.stop_btn.pack_forget()
        elif self.state == 'err':
            self.connect_btn.config(state='normal', text='Retry connect')
            self.stop_btn.pack_forget()
        else:
            self.connect_btn.config(state='normal', text='Connect camera')
            self.stop_btn.pack_forget()
        self.rec_btn.config(state='normal' if (self.rec_proc is not None or
                                               self.state == 'live')
                            else 'disabled')
        if self.rec_proc is None:
            self.rec_lbl.config(text=('click Record to start; click the button '
                                      'again to stop and save' if
                                      self.state == 'live' else ''))

    def connect(self):
        if self.live is None:
            try:   # show what's on the bus before arming the race
                import usb.core
                d, prof, exact = dev_find(usb.core)
                if d is not None:
                    vid, pid, _ = read_ids(d)
                    self.dev_lbl.config(
                        text=f'present: {id_text(prof, vid, pid, exact)}')
            except Exception:
                pass
            self.live = Live(self.frames, self._status, self._live_done)
            self.live.stop.clear()
            threading.Thread(target=self.live.run, daemon=True).start()

    def _live_done(self):
        self.live = None      # re-arm the Connect button after a failed live

    def stop_live(self):
        if self.rec_proc is not None:
            self._rec_stop()
        if self.live:
            self.live.stop.set()
            self.live = None
            self.last_gray = None
            self._status('live stopped')

    def _rot_sel(self, ev=None):
        self.rot.set(int(self.rot_cb.get().rstrip('°')))

    def save_jpg(self):
        if self.cur_img is None:
            self._status('no frame to save yet')
            return
        path = os.path.join(self._outdir(),
                            'thgmini_' + time.strftime('%Y%m%d_%H%M%S') + '.jpg')
        self.cur_img.save(path, quality=92)
        self._status(f'saved {path}')

    def click(self, ev):
        """<Button-1> on the preview: place/select/drag tools (A.3), or move
        the crosshair spot when clicking empty canvas in Select mode."""
        if self.canvas.winfo_width() < 10:
            return
        sr, sc = self._canvas_sensor(ev)
        mode = self.tool_mode
        if mode == 'delta':
            self._delta_click(ev, sr, sc)
            return
        if mode in ('spot', 'box', 'line', 'hot', 'cold'):
            t = self.mgr.add(mode, row=sr, col=sc)
            self.mgr.selected = t.id
            if mode in ('box', 'line'):      # draw-drag; release finalises
                self.mgr.set_end(t.id, sr, sc)
                self.drag = {'kind': 'draw', 'tid': t.id}
            return
        # select mode: resize handle > tool hit > empty canvas (crosshair)
        sel = self.mgr.selected
        if sel is not None:
            t = self.mgr.get(sel)
            if t is not None and t.kind == 'box':
                h = self._handle_at(ev, t)
                if h is not None:
                    r0, c0, r1, c1 = t.corners()
                    fixed = {'tl': (r1, c1), 'tr': (r1, c0),
                             'bl': (r0, c1), 'br': (r0, c0)}[h]
                    self.drag = {'kind': 'resize', 'tid': sel, 'fixed': fixed}
                    return
        hit = self._hit_test(ev)
        if hit is not None:
            self.mgr.selected = hit
            t = self.mgr.get(hit)
            if t is not None and t.kind in ('spot', 'box', 'line'):
                self.drag = {'kind': 'move', 'tid': hit, 'last': (sr, sc)}
            return
        self.mgr.selected = None
        if self.ema is not None:
            self.spot = self._unrot_pos(int(sr), int(sc))

    def _canvas_sensor(self, ev):
        """Canvas event -> sensor (row, col), clamped to the radiometric plane."""
        px = min(W - 1, max(0, int(ev.x / UP)))     # display col
        py = min(W - 1, max(0, int(ev.y / UP)))     # display row
        return self._unrot_pos(py, px)

    def _motion(self, ev):
        """Drag while a button is held: move / resize / draw-drag."""
        if self.drag is None:
            return
        sr, sc = self._canvas_sensor(ev)
        d = self.drag
        if d['kind'] == 'move':
            lr, lc = d['last']
            self.mgr.move(d['tid'], sr - lr, sc - lc)
            d['last'] = (sr, sc)
        elif d['kind'] == 'resize':
            fr, fc = d['fixed']
            self.mgr.set_rect(d['tid'], fr, fc, sr, sc)
        elif d['kind'] == 'draw':
            self.mgr.set_end(d['tid'], sr, sc)

    def _release(self, ev=None):
        """Button release: finalise a draw-drag (degenerate box/line rules)."""
        d, self.drag = self.drag, None
        if d is None or d['kind'] != 'draw':
            return
        t = self.mgr.get(d['tid'])
        if t is None:
            return
        if t.kind == 'box' and t.row == t.row2 and t.col == t.col2:
            # plain click -> sensible default 8x8 box
            self.mgr.set_rect(t.id, t.row, t.col,
                              min(t.row + 7, H - 1), min(t.col + 7, W - 1))
        elif t.kind == 'line' and t.row == t.row2 and t.col == t.col2:
            self.mgr.remove(t.id)               # zero-length line -> discard

    def _rot_pos(self, r, c):
        """sensor (row, col) -> displayed (row, col) for rotation+mirror"""
        return map_pos(r, c, self.rot.get(), self.mir_h.get(), self.mir_v.get())

    def _unrot_pos(self, r, c):
        """displayed (row, col) -> sensor (row, col)"""
        return unmap_pos(r, c, self.rot.get(), self.mir_h.get(), self.mir_v.get())

    # -- render loop
    def tick(self):
        gray = self._next_frame()
        if gray is not None:
            self.render(gray)
            if self.rec_proc is not None:
                self._rec_frame()      # one 480x480 RGB frame per tick
                el = int(time.time() - self.rec_t0)
                self.rec_lbl.config(
                    text=f'REC {el // 60:02d}:{el % 60:02d} · {self.rec_n} '
                         f'frames — click Stop to finish')
        # alarm edge state advances per frame (beep/visuals arrive in step 3)
        self.mgr.check_alarms(self.tool_vals)
        self._refresh_table()          # tool rows track the latest values
        while self.msg_q:
            self.last_status = self.msg_q.popleft()
        if self.state != self.shown_state:
            self._apply_state()
        if (self.live is not None and self.live.dev_info and
                self.dev_lbl['text'] != self.live.dev_info):
            self.dev_lbl.config(text=self.live.dev_info)
        if self.last_status != self.last_shown:
            self.last_shown = self.last_status
            self.status.config(text=self.last_status)
        self.fps_n += 1
        now = time.time()
        if now - self.hb_t > 2.0:      # main-thread heartbeat for hang diagnosis
            self.logf.write(f'[{time.strftime("%H:%M:%S")}] hb main alive '
                            f'live={len(self.frames)}q\n')
            self.hb_t = now
        if now - self.fps_t > 1.0:
            # fps is only meaningful while streaming; idle ticks aren't camera fps
            self.fps_lbl.config(text=f'{self.fps_n} fps' if self.live else '')
            self.fps_n, self.fps_t = 0, now
        self.root.after(40 if self.live else 80, self.tick)

    def _next_frame(self):
        if self.frames:
            while len(self.frames) > 1:      # drop stale, keep newest
                self.frames.popleft()
            self.last_gray = self.frames.popleft()
            return self.last_gray
        if self.live is not None:
            return self.last_gray           # hold last live frame
        return None

    def render(self, gray):
        slope, b = MODELS[self.calib.get()]
        eps = self.eps.get()
        T = T4(gray.astype(float), slope, b, L_env(self.ta.get(), self.refl.get(), eps))
        self.eps_lbl.config(text=f'{eps:.2f}')
        self.ema = T if self.ema is None else 0.6 * self.ema + 0.4 * T
        T = self.ema

        # display range
        if self.autoscale.get():
            lo, hi = np.percentile(T, [1, 99])
            if lo >= hi:
                lo, hi = T.min(), T.max() + 1e-3
            self.range = [lo, hi] if self.range is None else \
                [0.9 * self.range[0] + 0.1 * lo, 0.9 * self.range[1] + 0.1 * hi]
        else:
            self.range = [self.lo.get(), self.hi.get()]
        lo, hi = self.range

        # stats + marker positions
        i_max = np.unravel_index(np.argmax(T), T.shape)
        i_min = np.unravel_index(np.argmin(T), T.shape)
        cen = (W // 2, W // 2)

        idx = np.clip((T - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)
        lut = make_lut(self.pal.get(), self.inv.get())
        rgb = lut[idx]
        img = Image.fromarray(rgb)
        a = self.rot.get()
        if a == 90:
            img = img.transpose(Image.ROTATE_270)     # PIL rotates CCW
        elif a == 180:
            img = img.transpose(Image.ROTATE_180)
        elif a == 270:
            img = img.transpose(Image.ROTATE_90)
        if self.mir_h.get():
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if self.mir_v.get():
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        if self.enh.get():
            # app-style "IR enhance": light DNR-like denoise at sensor scale,
            # smooth upscale (Lanczos) + vendor-style detail enhancement
            # restore (threshold 0 so low-contrast facial features survive,
            # tuned against a THG Start JPEG of the same scene)
            img = img.filter(ImageFilter.GaussianBlur(0.4))
            img = img.resize((W * 4, W * 4), Image.LANCZOS)
            img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=150,
                                                     threshold=0))
            img = img.resize((VIEW, VIEW), Image.BICUBIC)
        else:
            img = img.resize((VIEW, VIEW), Image.NEAREST)
        d = ImageDraw.Draw(img)

        # markers: crosshair + value label (display-only unit conversion, C.7)
        u = self.unit.get()
        # hot/cold tools replace the static Max/Min markers when present (A.2)
        if not any(t.kind in ('hot', 'cold') for t in self.mgr.tools):
            self._marker(d, self._rot_pos(*i_max), fmt_t(T[i_max], u), (255, 255, 0))
            self._marker(d, self._rot_pos(*i_min), fmt_t(T[i_min], u), (0, 255, 255))
        self._marker(d, self._rot_pos(*cen), fmt_t(T[cen], u), (255, 255, 255))
        if self.spot:
            self._marker(d, self._rot_pos(*self.spot), fmt_t(T[self.spot], u),
                         (255, 0, 255))

        # measurement tools (A.4): values computed on this same T plane, so
        # they always match the OSD; hot/cold re-anchor inside values()
        self.tool_vals = self.mgr.values(
            T, gray, {'eps': eps, 'ta': self.ta.get(), 'refl': self.refl.get(),
                      'slope': slope, 'b': b})
        self._draw_tools(d)

        # OSD block top-left
        lines = [f'Max {fmt_t(T[i_max], u)}', f'Min {fmt_t(T[i_min], u)}',
                 f'Cen {fmt_t(T[cen], u)}', f'Avg {fmt_t(T.mean(), u)}']
        for k, ln in enumerate(lines):
            d.text((14, 12 + 18 * k), ln, fill=(255, 255, 255), font=self.font,
                   stroke_width=2, stroke_fill=(0, 0, 0))

        self.cur_img = img
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.delete('all')
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)

        if self.show_legend.get():
            self._draw_legend(lo, hi)

    def _marker(self, d, pos, label, color):
        x, y = pos[1] * UP, pos[0] * UP
        for c, wdt in (((0, 0, 0), 5), (color, 3)):
            d.line([x - 11, y, x + 11, y], fill=c, width=wdt)
            d.line([x, y - 11, x, y + 11], fill=c, width=wdt)
        d.rectangle([x - 5, y - 5, x + 5, y + 5], outline=color, width=2)
        d.text((x + 13, y - 8), label, fill=color, font=self.font,
               stroke_width=2, stroke_fill=(0, 0, 0))

    # -- measurement tools (A.1–A.7): UI over the pure measure.py model
    def _tools_section(self, ctl):
        """Left-panel Tools section: mode buttons + preset save/apply/delete."""
        body, _ = self._section(ctl, 'Tools', collapsed=False)
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(0, 2))
        for key, text in (('select', 'Select'), ('spot', 'Spot'),
                          ('box', 'Box'), ('line', 'Line')):
            self._tool_btn(row, key, text)
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(0, 4))
        for key, text in (('hot', 'Hot'), ('cold', 'Cold'), ('delta', 'Δ')):
            self._tool_btn(row, key, text)
        ttk.Label(body, text='Preset', anchor='w').pack(anchor='w')
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(2, 0))
        self.preset_name = ttk.Entry(row, width=12)
        self.preset_name.pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Save', width=6,
                   command=self._save_preset).pack(side='left', padx=(4, 0))
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(2, 0))
        self.preset_var = tk.StringVar(value='')
        self.preset_cb = ttk.Combobox(
            row, textvariable=self.preset_var, state='readonly', width=12,
            values=sorted((self.prefs.get('tool_presets') or {}).keys()))
        self.preset_cb.pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Apply', width=6,
                   command=self._apply_preset).pack(side='left', padx=(4, 0))
        ttk.Button(row, text='Del', width=4,
                   command=self._delete_preset).pack(side='left', padx=(2, 0))
        ttk.Button(body, text='Clear all tools',
                   command=self._clear_tools).pack(anchor='w', pady=(4, 0))

    def _tool_btn(self, row, key, text):
        """Mode button; relief shows the armed mode (A.3)."""
        b = tk.Button(row, text=text, width=6, relief=tk.RAISED, bd=1,
                      command=lambda k=key: self._set_tool_mode(k))
        b.pack(side='left', padx=(0, 2))
        self.tool_btns[key] = b

    def _set_tool_mode(self, mode):
        self.tool_mode = mode
        self.delta_pick = None
        for key, b in self.tool_btns.items():
            b.config(relief=tk.SUNKEN if key == mode else tk.RAISED)

    def _disp(self, r, c):
        """Sensor (row, col) -> canvas pixel centre (x, y)."""
        dr, dc = self._rot_pos(r, c)
        return dc * UP + UP // 2, dr * UP + UP // 2

    def _hit_test(self, ev):
        """Topmost tool under the canvas event (pixel coords), or None.
        Later tools win, matching draw order."""
        R = 10
        for t in reversed(self.mgr.tools):
            if t.kind == 'box':
                r0, c0, r1, c1 = t.corners()
                pts = [self._rot_pos(r, c) for r in (r0, r1) for c in (c0, c1)]
                rs = [p[0] for p in pts]
                cs = [p[1] for p in pts]
                x0, y0 = min(cs) * UP, min(rs) * UP
                x1, y1 = (max(cs) + 1) * UP, (max(rs) + 1) * UP
                if x0 - R <= ev.x <= x1 + R and y0 - R <= ev.y <= y1 + R:
                    return t.id
            elif t.kind == 'line':
                for hit in (self._disp(t.row, t.col),
                            self._disp(t.row2, t.col2)):
                    if abs(hit[0] - ev.x) <= R and abs(hit[1] - ev.y) <= R:
                        return t.id
            else:
                x, y = self._disp(t.row, t.col)
                if abs(x - ev.x) <= R and abs(y - ev.y) <= R:
                    return t.id
        return None

    def _handle_at(self, ev, t):
        """Which sensor corner handle of a selected box is under the event?"""
        r0, c0, r1, c1 = t.corners()
        for name, (rr, cc) in (('tl', (r0, c0)), ('tr', (r0, c1)),
                               ('bl', (r1, c0)), ('br', (r1, c1))):
            x, y = self._disp(rr, cc)
            if abs(x - ev.x) <= 8 and abs(y - ev.y) <= 8:
                return name
        return None

    def _tool_label(self, t, v):
        """On-canvas label for a tool: name + current value in display units."""
        u = self.unit.get()
        if v is None or v.t != v.t:               # missing or NaN
            val = '—'
        elif t.kind == 'delta':
            val = fmt_dt(v.t, u)
        elif t.kind in ('box', 'line'):
            val = (f'{fmt_t(v.t, u)}  [{fmt_t(v.t_min, u)}–{fmt_t(v.t_max, u)}]')
        else:
            val = fmt_t(v.t, u)
        return f'{t.label} {val}' if t.label else val

    def _draw_tools(self, d):
        """Overlay every tool (A.4). Geometry is sensor-space; each anchor is
        mapped through _rot_pos so rotation/mirror stay consistent."""
        for t in self.mgr.tools:
            v = self.tool_vals.get(t.id)
            col = TOOL_COLORS[t.kind]
            sel = (self.mgr.selected == t.id)
            if t.kind in ('spot', 'hot', 'cold'):
                self._tool_marker(d, t, v, col, sel)
            elif t.kind == 'box':
                r0, c0, r1, c1 = t.corners()
                pts = [self._rot_pos(r, c) for r in (r0, r1) for c in (c0, c1)]
                rs = [p[0] for p in pts]
                cs = [p[1] for p in pts]
                x0, y0 = min(cs) * UP, min(rs) * UP
                x1, y1 = (max(cs) + 1) * UP - 1, (max(rs) + 1) * UP - 1
                for c, wdt in (((0, 0, 0), 4), (col, 3 if sel else 2)):
                    d.rectangle([x0, y0, x1, y1], outline=c, width=wdt)
                if sel:                           # resize handles at corners
                    for (rr, cc) in ((r0, c0), (r0, c1), (r1, c0), (r1, c1)):
                        x, y = self._disp(rr, cc)
                        d.rectangle([x - 4, y - 4, x + 4, y + 4],
                                    outline=(255, 255, 255), width=2,
                                    fill=col)
                d.text((x0 + 3, max(0, y0 + 2)), self._tool_label(t, v),
                       fill=col, font=self.font, stroke_width=2,
                       stroke_fill=(0, 0, 0))
            elif t.kind == 'line':
                ax, ay = self._disp(t.row, t.col)
                bx, by = self._disp(t.row2, t.col2)
                for c, wdt in (((0, 0, 0), 4), (col, 2)):
                    d.line([ax, ay, bx, by], fill=c, width=wdt)
                for (x, y) in ((ax, ay), (bx, by)):
                    d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=col,
                              outline=(0, 0, 0))
                d.text(((ax + bx) // 2 + 8, (ay + by) // 2 - 8),
                       self._tool_label(t, v), fill=col, font=self.font,
                       stroke_width=2, stroke_fill=(0, 0, 0))
            elif t.kind == 'delta':
                a, b = self.mgr.get(t.ref_a), self.mgr.get(t.ref_b)
                if a is not None and b is not None:
                    ax, ay = self._disp(a.row, a.col)
                    bx, by = self._disp(b.row, b.col)
                    for c, wdt in (((0, 0, 0), 4), (col, 2)):
                        d.line([ax, ay, bx, by], fill=c, width=wdt)
                    mx, my = (ax + bx) // 2, (ay + by) // 2
                    d.text((mx + 8, my - 8), self._tool_label(t, v), fill=col,
                           font=self.font, stroke_width=2, stroke_fill=(0, 0, 0))
                else:
                    self._tool_marker(d, t, v, col, sel)

    def _tool_marker(self, d, t, v, col, sel=False):
        """Point-style tool marker (spot/hot/cold/delta-without-refs)."""
        x, y = self._disp(t.row, t.col)
        if sel:
            d.rectangle([x - 7, y - 7, x + 7, y + 7], outline=(255, 255, 255),
                        width=2)
        for c, wdt in (((0, 0, 0), 4), (col, 2)):
            d.rectangle([x - 4, y - 4, x + 4, y + 4], outline=c, width=wdt)
        d.text((x + 8, y - 8), self._tool_label(t, v), fill=col, font=self.font,
               stroke_width=2, stroke_fill=(0, 0, 0))

    def _refresh_table(self):
        """A.5: sync the results table with the tool list + latest values."""
        tools = self.mgr.tools
        kids = self.table.get_children('')
        if len(kids) != len(tools) or \
                any(int(i) != t.id for i, t in zip(kids, tools)):
            for i in kids:
                self.table.delete(i)
            for t in tools:
                self.table.insert('', 'end', iid=str(t.id),
                                  values=(t.kind, '', ''))
        u = self.unit.get()
        for t in tools:
            iid = str(t.id)
            self.table.item(iid, text=t.label or f'#{t.id}')
            self.table.set(iid, 'value', self._fmt_table_val(t, u))
            alarm = (t.alarm.enabled and t.alarm.alarm_active)
            self.table.set(iid, 'alarm', 'ALARM' if alarm else '')
        # keep the table selection in sync with the canvas selection
        want = {str(self.mgr.selected)} if self.mgr.selected is not None else set()
        cur = set(self.table.selection())
        if cur != want:
            self._table_sync = True
            if cur:
                self.table.selection_remove(*cur)
            if want:
                self.table.selection_set(*want)

    def _fmt_table_val(self, t, u):
        v = self.tool_vals.get(t.id)
        if v is None or v.t != v.t:
            return '—'
        if t.kind == 'delta':
            return fmt_dt(v.t, u)
        if t.kind in ('box', 'line'):
            s = f'{fmt_t(v.t, u)}  [{fmt_t(v.t_min, u)} – {fmt_t(v.t_max, u)}]'
            return s + (f'  ({v.area} px)' if t.kind == 'box' else '')
        return fmt_t(v.t, u)

    def _table_select(self, ev=None):
        """Row selection drives the canvas selection (and vice versa)."""
        if self._table_sync:
            self._table_sync = False
            return
        sel = self.table.selection()
        self.mgr.selected = int(sel[0]) if sel else None

    def _delta_click(self, ev, sr, sc):
        """Two-step delta creation: click reference tool A, then tool B."""
        hit = self._hit_test(ev)
        if hit is None:
            return
        if self.delta_pick is None:
            self.delta_pick = hit
            t = self.mgr.get(hit)
            self._status(f'delta: first ref {t.label if t else hit} — '
                         f'now click the second tool')
            return
        if hit == self.delta_pick:
            return                          # ignore double-picking one tool
        t = self.mgr.add('delta', row=sr, col=sc)
        self.mgr.set_refs(t.id, self.delta_pick, hit)
        self.mgr.selected = t.id
        self.delta_pick = None
        self._set_tool_mode('select')

    def _dclick(self, ev):
        """Double-click a tool: rename / local params / remove (A.6)."""
        hit = self._hit_test(ev)
        if hit is None:
            return
        self.mgr.selected = hit
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label='Rename…', command=lambda: self._rename_tool(hit))
        menu.add_command(label='Local params…',
                         command=lambda: self._local_params(hit))
        menu.add_separator()
        menu.add_command(label='Remove tool', command=lambda: self.mgr.remove(hit))
        try:
            menu.tk_popup(ev.x_root, ev.y_root)
        finally:
            menu.grab_release()

    def _rename_tool(self, tid):
        t = self.mgr.get(tid)
        if t is None:
            return
        name = simpledialog.askstring('Rename tool',
                                      f'Label for this {t.kind} tool:',
                                      initialvalue=t.label, parent=self.root)
        if name is not None and name.strip():
            t.label = name.strip()[:16]

    def _local_params(self, tid):
        """Per-tool eps/ta/refl overrides (A.6); blank entry = use global."""
        t = self.mgr.get(tid)
        if t is None:
            return
        win = tk.Toplevel(self.root)
        win.title(f'Local params — {t.label}')
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill='both', expand=True)
        entries = {}
        for i, (key, label) in enumerate((('eps', 'Emissivity'),
                                          ('ta', 'Ambient temp °C'),
                                          ('refl', 'Reflected temp °C'))):
            ttk.Label(frm, text=label).grid(row=i, column=0, sticky='w', pady=2)
            e = ttk.Entry(frm, width=9)
            cur = getattr(t, key)
            if cur is not None:
                e.insert(0, f'{cur:g}')
            e.grid(row=i, column=1, padx=(8, 0), pady=2)
            entries[key] = e
        err = ttk.Label(frm, text='', foreground='#c0392b')
        err.grid(row=3, column=0, columnspan=2, sticky='w')
        ttk.Label(frm, text='(blank = use global value)').grid(
            row=4, column=0, columnspan=2, sticky='w', pady=(2, 0))

        def apply():
            vals = {}
            for key, e in entries.items():
                txt = e.get().strip()
                if not txt:
                    vals[key] = None
                    continue
                try:
                    vals[key] = float(txt)
                except ValueError:
                    err.config(text=f'{key}: not a number')
                    return
            self.mgr.set_local(tid, **vals)
            win.destroy()

        ttk.Button(frm, text='Apply', command=apply).grid(
            row=5, column=1, sticky='e', pady=(6, 0))

    # -- presets (A.7): tool sets stored in ~/.thgmini.json under tool_presets
    def _save_preset(self):
        name = self.preset_name.get().strip()
        if not name:
            self._status('preset: enter a name first')
            return
        self.prefs.setdefault('tool_presets', {})[name] = self.mgr.to_dict()
        self._save_prefs()
        self._refresh_preset_cb()
        self.preset_var.set(name)
        self._status(f'preset saved: {name} ({len(self.mgr.tools)} tools)')

    def _apply_preset(self):
        name = self.preset_var.get()
        d = (self.prefs.get('tool_presets') or {}).get(name)
        if not d:
            return
        try:
            self.mgr = MeasurementManager.from_dict(d)
        except (ValueError, TypeError, KeyError) as e:
            self._status(f'preset {name!r} is corrupt: {e}')
            return
        self.drag = None
        self.delta_pick = None
        self.tool_vals = {}
        self._status(f'preset applied: {name} ({len(self.mgr.tools)} tools)')

    def _delete_preset(self):
        name = self.preset_var.get()
        presets = self.prefs.get('tool_presets') or {}
        if name not in presets:
            return
        del presets[name]
        self._save_prefs()
        self._refresh_preset_cb()
        self.preset_var.set('')
        self._status(f'preset deleted: {name}')

    def _refresh_preset_cb(self):
        self.preset_cb.configure(
            values=sorted((self.prefs.get('tool_presets') or {}).keys()))

    def _clear_tools(self):
        self.mgr.clear()
        self.tool_vals = {}
        self.drag = None
        self.delta_pick = None
        self._set_tool_mode('select')

    def _draw_legend(self, lo, hi):
        c = self.legend
        c.delete('all')
        h = VIEW
        lut = make_lut(self.pal.get(), self.inv.get())   # index 255 = hot
        ys = np.linspace(255, 0, h - 8).astype(int)   # hot at top
        strip = np.repeat(lut[ys][:, None, :], 24, axis=1)
        self.legend_img = ImageTk.PhotoImage(Image.fromarray(strip))
        c.create_image(6, 4, anchor='nw', image=self.legend_img)
        step = 5 if (hi - lo) <= 25 else 10
        tv = np.ceil(lo / step) * step
        while tv <= hi:
            y = 4 + (hi - tv) / (hi - lo) * (h - 8)
            c.create_line(30, y, 38, y, fill='black')
            c.create_text(40, y, text=fmt_t(tv, self.unit.get(), 0),
                          anchor='w', fill='black')
            tv += step


def main():
    root = tk.Tk()
    app = App(root)
    if '--arm' in sys.argv:     # test hook: start the plug-in race at launch
        root.after(300, app.connect)
    root.mainloop()


if __name__ == '__main__':
    main()