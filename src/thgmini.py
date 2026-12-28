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
# stream-health watchdog (ported from the iOS app, 2026-12-28): the GW192A
# can stop emitting valid frames after a self-recalibration (NUC); the read
# loop drives its recovery ladder instead of dying on the first hiccup.
from stream_watchdog import (StreamWatchdog, SOFT_RESTART, FULL_RESTART,
                             GIVE_UP, HEALTHY)
# modern-light theme layer (UI rehaul): ttk styling tokens + apply(root)
from theme import apply as apply_theme, BG, CARD, HEADER

UP = 5                 # preview upscale
VIEW = W * UP          # 480
VID, PID = 0x37B4, 0x0102
IS_MAC = sys.platform == 'darwin'   # macOS: UVCAssistant plug-in race path

# alarm feedback colours (step 3, group B): red = at/above high limit,
# blue = at/below low limit.  RGB tuples for the canvas, hex for tk widgets.
ALARM_ABOVE_RGB, ALARM_ABOVE = (225, 60, 50), '#c0392b'
ALARM_BELOW_RGB, ALARM_BELOW = (60, 130, 235), '#1f6fe0'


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
    """Plug-in race + VS commit + bulk read loop; pushes gray planes to deque.

    Since 2026-12-28 (iOS port) the read loop also runs the pure
    ``stream_watchdog`` state machine: a stall (no valid frame for ~6 s,
    e.g. during/after the camera's NUC self-recalibration) triggers a
    recovery ladder — soft restart (re-check the radiometric mode), then a
    full interface re-claim, then a manual-reconnect prompt.
    """
    def __init__(self, out, status, on_done=None):
        self.out = out            # deque(maxlen=4) of 96x96 u16
        self.on_done = on_done    # called when the live thread finishes
        self.status = status      # callable(str)
        self.stop = threading.Event()
        self.t0 = time.time()
        self.dev_info = ''       # camera id line, filled once the race wins
        self.profile = None
        self.exact = True
        self.dev = None          # claimed device handle (for the MCP session)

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
        self.dev = dev           # expose the claimed handle (session.set_mode)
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
        # Stream watchdog (iOS port): stall detection + recovery ladder.
        watchdog = StreamWatchdog()
        watchdog.note_session_start(time.time(), reset_ladder=True)
        n = 0
        total = 0
        t0 = time.time()
        warned = False
        last_tick = time.time()
        hint_shown = False

        def recover_full():
            """Climb one ladder rung: re-claim interface 1 from scratch
            (mirrors the iOS executor — note_read_failure counts the
            attempt).  Returns True when the session is back up."""
            nonlocal dev
            if not watchdog.note_read_failure(time.time()):
                self._log('watchdog: recovery exhausted — '
                          'click Connect camera to retry')
                return False
            self._log('watchdog: full restart — re-claiming interface 1')
            d = self._full_restart(usb, dev)
            if d is None:
                self._log('watchdog: reconnect failed — '
                          'click Connect camera to retry')
                return False
            dev = d
            scanner.reset()
            self._set_mode(dev)
            watchdog.note_session_start(time.time(), reset_ladder=False)
            return True

        while not self.stop.is_set():
            try:
                chunk = dev.read(0x81, 32768, timeout=500)
            except usb.core.USBTimeoutError:
                chunk = b''
            except Exception as e:
                # Read errors climb the same ladder as stalls (iOS
                # noteReadFailure): reconnect while the ladder allows it.
                # But once stop is set we are shutting down — don't start a
                # re-claim against a libusb context that is about to exit
                # (segfault at interpreter shutdown otherwise).
                if self.stop.is_set():
                    return
                self._log(f'read error {e!r}')
                if not recover_full():
                    return
                continue
            planes = scanner.feed(chunk) if chunk else []
            total += len(chunk)
            if planes:
                was_recovering = watchdog.phase != HEALTHY
                for g in planes:
                    watchdog.note_valid_frame(time.time())
                    self.out.append(g)
                    n += 1
                if was_recovering:
                    self._log('watchdog: stream recovered — '
                              'valid frames resumed')
                hint_shown = False
                if n % 25 == 0:
                    # Container metadata (rich streams only) carries a
                    # running frame counter — nice diagnostic when present.
                    meta = scanner.last_meta
                    ctr = (f' (counter={meta.counter})'
                           if meta is not None and meta.looks_initialised
                           else '')
                    self._log(f'streaming: {n} frames{ctr}')
            # Data is flowing but nothing decodes: the camera is stuck in its
            # 8-bit UVC video mode instead of the radiometric one.  A fresh
            # plug-in always comes up radiometric, so tell the user to replug.
            # (The watchdog soft restart re-checks the mode too, so this is
            # now often self-healing.)
            if (not warned and n == 0 and total > 300_000
                    and time.time() - t0 > 2.0):
                warned = True
                self._log('data is flowing but no radiometric frames decode — '
                          'the camera looks stuck in 8-bit video mode; '
                          'unplug it, wait a few seconds, and replug to get '
                          'radiometric streaming back')

            # ~1 Hz watchdog tick: UI hint first, then the recovery ladder.
            # Skipped once stop is set: a restart started during shutdown
            # races the libusb context teardown.
            t = time.time()
            if t - last_tick >= 1.0 and not self.stop.is_set():
                last_tick = t
                if not hint_shown and watchdog.is_past_hint(t):
                    hint_shown = True
                    self._log('camera busy — no frames for a while (warm-up '
                              'or self-recalibration?) — watching…')
                action = watchdog.evaluate(now=t)
                if action == SOFT_RESTART:
                    self._log('watchdog: soft restart — re-checking '
                              'radiometric mode')
                    self._set_mode(dev)
                    scanner.reset()
                    watchdog.note_session_start(t, reset_ladder=False)
                elif action == FULL_RESTART:
                    if not recover_full():
                        return
                elif action == GIVE_UP:
                    self._log('watchdog: recovery exhausted — '
                              'click Connect camera to retry')
                    return
        watchdog.reset()

    def _full_restart(self, usb, dev):
        """Re-claim interface 1 from scratch (watchdog FULL_RESTART /
        read-error executor): release the claim, wait for the device (it
        may re-enumerate), claim again.  Bounded (10 s) — never blocks the
        read loop for long.  Returns the new device handle, or None."""
        try:
            usb.util.release_interface(dev, 1)
            usb.util.dispose_resources(dev)
        except Exception:
            pass
        t_end = time.time() + 10.0
        while time.time() < t_end and not self.stop.is_set():
            d, prof, exact = dev_find(usb)
            if d is not None:
                try:
                    try:
                        d.detach_kernel_driver(1)
                    except Exception:
                        pass   # not kernel-bound — claim proceeds normally
                    usb.util.claim_interface(d, 1)
                    self.profile, self.exact = prof, exact
                    return d
                except Exception:
                    pass
            time.sleep(0.2)
        return None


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

        # ---- alarms (step 3, group B)
        self.alarm_rows = {}              # tool id -> row widgets
        self._alarm_row_sig = None        # (ids, gen) the rows were built for
        self._alarm_gen = 0               # bumped when the tool set is replaced
        self._banner_txt = None           # last alarm banner text (change-guard)

        # ---- theme (modern light; ttkthemes when installed)
        self.theme = apply_theme(root)

        # ---- header bar: status cluster left, actions right
        header = ttk.Frame(root, style='Header.TFrame', padding=(10, 6))
        header.grid(row=0, column=0, columnspan=3, sticky='ew')
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        hl = ttk.Frame(header)
        hl.pack(side='left')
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
        # alarm settings (B.1): global beep toggle + re-buzz gap, persisted
        self.alarm_bell = tk.BooleanVar(
            value=bool(self.prefs.get('alarm_bell', True)))
        try:
            _gap = float(self.prefs.get('alarm_retrigger', 0.0))
        except (TypeError, ValueError):
            _gap = 0.0
        self.alarm_retrigger = tk.DoubleVar(value=_gap if _gap > 0 else 0.0)
        self._alarm_gap_seen = self.alarm_retrigger.get()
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

        # -- camera status cluster (header bar, left)
        self.led = tk.Canvas(hl, width=18, height=18, highlightthickness=0,
                             bg=HEADER)
        self.led.pack(side='left', pady=2)
        self.led.create_oval(3, 3, 15, 15, fill='#808080', outline='',
                             tags='dot')
        self.status = ttk.Label(hl, text='not connected',
                                style='Header.TLabel')
        self.status.pack(side='left', padx=(10, 0))
        self.fps_lbl = ttk.Label(hl, text='', style='HeaderMuted.TLabel')
        self.fps_lbl.pack(side='left', padx=(10, 0))
        self.dev_lbl = ttk.Label(hl, text='', style='HeaderMuted.TLabel',
                                 justify='left', wraplength=380)
        self.dev_lbl.pack(side='left', padx=(10, 0))
        self.header_right = ttk.Frame(header)
        self.header_right.pack(side='right')
        self.alarm_lbl = ttk.Label(header, text='', style='Header.TLabel',
                                   justify='left')
        # packed on demand by _update_alarm_banner when an alarm trips (B.3)
        self.connect_btn = ttk.Button(self.header_right, text='Connect camera',
                                      command=self.connect)
        self.connect_btn.pack(side='left')
        self.stop_btn = ttk.Button(self.header_right, text='Stop live',
                                   command=self.stop_live)

        # ---- inspector (right): tabbed panel, one tab per control group
        self.nb = ttk.Notebook(root)
        self.nb.grid(row=1, column=1, sticky='ns', padx=(10, 8), pady=8)
        tabs = {}
        for key, title in (('image', 'Image'), ('rad', 'Radiometry'),
                           ('tools', 'Tools'), ('alarms', 'Alarms'),
                           ('capture', 'Capture')):
            f = ttk.Frame(self.nb, padding=10)
            self.nb.add(f, text=title)
            tabs[key] = f

        # -- Image tab
        ibody = tabs['image']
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

        # -- Radiometry tab
        rbody = tabs['rad']
        ttk.Label(rbody, text='Calibration').pack(anchor='w')
        ttk.Combobox(rbody, textvariable=self.calib,
                     values=('display', 'record'), state='readonly',
                     width=10).pack(anchor='w')
        ttk.Label(rbody, text='Emissivity').pack(anchor='w', pady=(4, 0))
        ttk.Scale(rbody, from_=0.01, to=1.0, variable=self.eps,
                  orient='horizontal', length=190).pack(anchor='w')
        self.eps_lbl = ttk.Label(rbody, text='', anchor='w',
                                 style='Muted.TLabel')
        self.eps_lbl.pack(anchor='w', pady=(2, 0))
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

        # -- measurement tools tab (A.1–A.7)
        self._tools_section(tabs['tools'])

        # -- alarms tab (B.1–B.3)
        self._alarms_section(tabs['alarms'])

        # -- Capture tab
        cap = tabs['capture']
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
        self.rec_lbl = ttk.Label(cap, text='', anchor='w', justify='left',
                                 wraplength=260, style='Muted.TLabel')
        self.rec_lbl.pack(fill='x', pady=(2, 0))

        # ---- stage (centre): preview canvas + legend, results table below
        stage = ttk.Frame(root)
        stage.grid(row=1, column=0, sticky='nsew', padx=(10, 0), pady=8)
        viewer = ttk.Frame(stage)
        viewer.pack(anchor='nw')
        self.canvas = tk.Canvas(viewer, width=VIEW, height=VIEW,
                                highlightthickness=0, bg=CARD)
        self.canvas.pack(side='left')
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<B1-Motion>', self._motion)
        self.canvas.bind('<ButtonRelease-1>', self._release)
        self.canvas.bind('<Double-Button-1>', self._dclick)
        self.root.bind('<Escape>', lambda e: self._set_tool_mode('select'))
        self.photo = None

        # ---- results table (A.5): one row per tool, values refreshed per frame
        tf = ttk.Frame(stage)
        tf.pack(fill='x', pady=(8, 0))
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
        # alarm row tags (B.3): red = above limit, blue = below limit
        self.table.tag_configure('alarm_above', foreground=ALARM_ABOVE)
        self.table.tag_configure('alarm_below', foreground=ALARM_BELOW)
        self.table.pack(fill='x')

        # ---- legend (right of the preview; toggled by _layout)
        self.legend = tk.Canvas(viewer, width=84, height=VIEW,
                                highlightthickness=0, bg=BG)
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

    def _layout(self):
        if self.show_legend.get():
            self.legend.pack(side='left', padx=(4, 0))
        else:
            self.legend.pack_forget()

    def _log_geom(self):
        # window rectangle on screen — local diagnostic aid only
        self.logf.write(f'[{time.strftime("%H:%M:%S")}] win geom '
                        f'{self.root.winfo_rootx()},{self.root.winfo_rooty()}'
                        f',{self.root.winfo_width()},{self.root.winfo_height()}\n')

    def _status(self, m):
        self.msg_q.append(m)
        self.logf.write(f'[{time.strftime("%H:%M:%S")}] {m}\n')
        if m.startswith(('stream committed', 'race WON', 'iface 1 claimed',
                         'watchdog: stream recovered')):
            self.state = 'live'
        elif m.startswith(('armed', 'waiting for unplug', 'racing:',
                           'device seen', 'device gone', 'connecting')):
            self.state = 'armed'
        elif any(k in m for k in ('aborted', 'not connected', 'stream died',
                                  'read error', 'racer crashed',
                                  'permission denied',
                                  'recovery exhausted', 'reconnect failed')):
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
        self.prefs['alarm_bell'] = bool(self.alarm_bell.get())
        self.prefs['alarm_retrigger'] = self._alarm_gap()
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
            self.stop_btn.pack(side='left', padx=(4, 0))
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
        # alarms (group B, step 3): the global re-buzz gap is the single
        # source of truth for every tool; now=time.monotonic() paces the
        # retrigger interval (gap 0 = pure edge-triggered, beep once per trip)
        gap = self._alarm_gap()
        for t in self.mgr.tools:
            t.alarm.retrigger_s = gap
        rising = self.mgr.check_alarms(self.tool_vals, now=time.monotonic())
        if rising and self.alarm_bell.get() and \
                any(t.alarm.beep for t in rising):
            try:
                self.root.bell()
            except tk.TclError:
                pass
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
    def _tools_section(self, body):
        """Tools tab: mode buttons + preset save/apply/delete."""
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
        # sync the armed-mode accent on the current tool mode
        self._set_tool_mode(self.tool_mode)

    # -- alarms (step 3, group B): per-tool rows + global beep/re-buzz -------
    def _alarms_section(self, body):
        """Alarms tab (B.1/B.3): global beep toggle + re-buzz gap, then one
        compact row per tool (enable, >= / <= limits in °C)."""
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(0, 2))
        ttk.Checkbutton(row, text='Beep on alarm',
                        variable=self.alarm_bell).pack(side='left')
        ttk.Label(row, text='Re-buzz').pack(side='left', padx=(8, 2))
        sp = ttk.Spinbox(row, from_=0.0, to=3600.0, increment=0.5, width=5,
                         textvariable=self.alarm_retrigger,
                         command=self._alarm_gap_changed)
        sp.pack(side='left')
        ttk.Label(row, text='s').pack(side='left', padx=(2, 0))
        sp.bind('<Return>', lambda e: self._alarm_gap_changed())
        sp.bind('<FocusOut>', lambda e: self._alarm_gap_changed())
        self.alarm_rows_body = ttk.Frame(body)
        self.alarm_rows_body.pack(fill='x', pady=(2, 0))
        ttk.Label(body, text='per tool: enable + limits in °C (blank = off)',
                  style='Muted.TLabel').pack(anchor='w')

    def _alarm_gap(self):
        """Global re-buzz gap in seconds; 0.0 = beep once per trip (edge)."""
        try:
            g = float(self.alarm_retrigger.get())
        except (tk.TclError, ValueError, TypeError):
            return 0.0
        return g if g > 0 else 0.0

    def _alarm_gap_changed(self):
        """Validate the re-buzz gap spinbox; revert garbage input, persist
        valid changes (the gap is the single source of truth for every tool)."""
        try:
            g = float(self.alarm_retrigger.get())
            if g < 0:
                raise ValueError
        except (tk.TclError, ValueError, TypeError):
            self.alarm_retrigger.set(0.0)
            self._status('alarm: invalid re-buzz gap, reset to 0')
            return
        self._save_prefs()
        if g != self._alarm_gap_seen:
            self._alarm_gap_seen = g
            self._status(f'alarm: re-buzz gap {g:g} s' if g > 0 else
                         'alarm: re-buzz gap 0 — beep once per trip')

    @staticmethod
    def _fmt_thr(v):
        return '' if v is None else f'{v:g}'

    def _sync_alarm_rows(self):
        """Rebuild the per-tool alarm rows when the tool set changes (B.3);
        otherwise just refresh the row labels (cheap, runs every tick)."""
        sig = (tuple(t.id for t in self.mgr.tools), self._alarm_gen)
        if sig == self._alarm_row_sig:
            for t in self.mgr.tools:
                r = self.alarm_rows.get(t.id)
                txt = t.label or f'#{t.id}'
                if r is not None and r['label'].cget('text') != txt:
                    r['label'].config(text=txt)
            return
        for w in self.alarm_rows_body.winfo_children():
            w.destroy()
        self.alarm_rows = {}
        self._alarm_row_sig = sig
        for t in self.mgr.tools:
            self._alarm_row(t)

    def _alarm_row(self, t):
        """One compact alarm row: [x] label  ≥ [entry]  ≤ [entry] (°C)."""
        row = ttk.Frame(self.alarm_rows_body)
        row.pack(fill='x', pady=1)
        en = tk.BooleanVar(value=t.alarm.enabled)
        ttk.Checkbutton(row, variable=en,
                        command=lambda i=t.id, v=en: self._alarm_toggled(i, v)
                        ).pack(side='left')
        lbl = ttk.Label(row, text=t.label or f'#{t.id}', width=7, anchor='w')
        lbl.pack(side='left')
        above = tk.StringVar(value=self._fmt_thr(t.alarm.above_c))
        below = tk.StringVar(value=self._fmt_thr(t.alarm.below_c))
        ttk.Label(row, text='≥').pack(side='left')
        e1 = ttk.Entry(row, textvariable=above, width=5)
        e1.pack(side='left')
        ttk.Label(row, text='≤').pack(side='left')
        e2 = ttk.Entry(row, textvariable=below, width=5)
        e2.pack(side='left')
        for which, var, entry in (('above', above, e1), ('below', below, e2)):
            entry.bind('<Return>',
                       lambda e, i=t.id, w=which, v=var: self._alarm_thr(i, w, v))
            entry.bind('<FocusOut>',
                       lambda e, i=t.id, w=which, v=var: self._alarm_thr(i, w, v))
        self.alarm_rows[t.id] = {'label': lbl, 'en': en,
                                 'above': above, 'below': below}

    def _alarm_toggled(self, tid, var):
        """Per-tool enable checkbox: clear the visual state immediately too."""
        t = self.mgr.get(tid)
        if t is None:
            return
        t.alarm.enabled = bool(var.get())
        if not t.alarm.enabled:
            t.alarm.alarm_active = False

    def _alarm_thr(self, tid, which, var):
        """Apply an edited threshold; blank = disable that side, garbage =
        revert to the last valid value."""
        t = self.mgr.get(tid)
        if t is None:
            return
        s = var.get().strip()
        cur = t.alarm.above_c if which == 'above' else t.alarm.below_c
        if not s:
            val = None
        else:
            try:
                val = float(s)
            except ValueError:
                var.set(self._fmt_thr(cur))
                self._status(f'alarm: invalid threshold {s!r}')
                return
        if which == 'above':
            t.alarm.above_c = val
        else:
            t.alarm.below_c = val

    def _alarm_side(self, t):
        """Which limit a tripped alarm crossed: 'above', 'below' or None."""
        v = self.tool_vals.get(t.id)
        tv = None if v is None else v.t
        if tv is not None and tv == tv:                  # NaN-safe
            if t.alarm.below_c is not None and tv <= t.alarm.below_c:
                return 'below'
            if t.alarm.above_c is not None and tv >= t.alarm.above_c:
                return 'above'
        return 'above' if t.alarm.above_c is not None else 'below'

    def _alarm_cell(self, t, trip):
        """Results-table alarm column: 'ALARM' while tripped, else the armed
        limit (or '' when the alarm is off)."""
        if trip:
            return 'ALARM'
        if t.alarm.enabled:
            if t.alarm.above_c is not None:
                return f'≥{t.alarm.above_c:g}'
            if t.alarm.below_c is not None:
                return f'≤{t.alarm.below_c:g}'
        return ''

    def _alarm_lim(self, t, side):
        """Threshold label for the banner, e.g. '≥30' / '≤10'."""
        if side == 'above' and t.alarm.above_c is not None:
            return f'≥{t.alarm.above_c:g}'
        if t.alarm.below_c is not None:
            return f'≤{t.alarm.below_c:g}'
        return ''

    def _update_alarm_banner(self, banner, any_above):
        """Camera-section banner listing every tripped alarm (B.3); hidden
        again when nothing is tripped.  Change-guarded so it costs nothing
        on the 25 Hz tick path."""
        if banner:
            txt = '⚠ ALARM: ' + ', '.join(banner)
            if txt != self._banner_txt:
                self._banner_txt = txt
                self.alarm_lbl.config(
                    text=txt,
                    foreground=ALARM_ABOVE if any_above else ALARM_BELOW)
            if not self.alarm_lbl.winfo_ismapped():
                self.alarm_lbl.pack(side='left', padx=(12, 0),
                                    before=self.header_right)
        elif self._banner_txt is not None or self.alarm_lbl.winfo_ismapped():
            self._banner_txt = None
            self.alarm_lbl.pack_forget()

    def _tool_btn(self, row, key, text):
        """Mode button; accent-filled style shows the armed mode (A.3)."""
        b = ttk.Button(row, text=text, width=6, style='Tool.TButton',
                       command=lambda k=key: self._set_tool_mode(k))
        b.pack(side='left', padx=(0, 3))
        self.tool_btns[key] = b

    def _set_tool_mode(self, mode):
        self.tool_mode = mode
        self.delta_pick = None
        for key, b in self.tool_btns.items():
            b.config(style='ToolOn.TButton' if key == mode else 'Tool.TButton')
            # 'selected' drives the arc image fill; harmless on clam
            b.state(('selected',) if key == mode else ('!selected',))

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
            trip = t.alarm.enabled and t.alarm.alarm_active
            if trip:                               # B.3: alarm recolours the tool
                col = (ALARM_BELOW_RGB if self._alarm_side(t) == 'below'
                       else ALARM_ABOVE_RGB)
            if t.kind in ('spot', 'hot', 'cold'):
                self._tool_marker(d, t, v, col, sel, halo=trip)
            elif t.kind == 'box':
                r0, c0, r1, c1 = t.corners()
                pts = [self._rot_pos(r, c) for r in (r0, r1) for c in (c0, c1)]
                rs = [p[0] for p in pts]
                cs = [p[1] for p in pts]
                x0, y0 = min(cs) * UP, min(rs) * UP
                x1, y1 = (max(cs) + 1) * UP - 1, (max(rs) + 1) * UP - 1
                for c, wdt in (((0, 0, 0), 4), (col, 3 if sel else 2)):
                    d.rectangle([x0, y0, x1, y1], outline=c, width=wdt)
                if trip:                           # alarm halo ring (B.3)
                    d.rectangle([x0 - 5, y0 - 5, x1 + 5, y1 + 5],
                                outline=col, width=2)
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
                    self._tool_marker(d, t, v, col, sel, halo=trip)

    def _tool_marker(self, d, t, v, col, sel=False, halo=False):
        """Point-style tool marker (spot/hot/cold/delta-without-refs)."""
        x, y = self._disp(t.row, t.col)
        if halo:                                  # alarm ring (B.3)
            d.rectangle([x - 9, y - 9, x + 9, y + 9], outline=col, width=2)
        if sel:
            d.rectangle([x - 7, y - 7, x + 7, y + 7], outline=(255, 255, 255),
                        width=2)
        for c, wdt in (((0, 0, 0), 4), (col, 2)):
            d.rectangle([x - 4, y - 4, x + 4, y + 4], outline=c, width=wdt)
        d.text((x + 8, y - 8), self._tool_label(t, v), fill=col, font=self.font,
               stroke_width=2, stroke_fill=(0, 0, 0))

    def _refresh_table(self):
        """A.5/B.3: sync the results table with the tool list, latest values
        and alarm state (row tags + alarm cell + camera banner)."""
        tools = self.mgr.tools
        kids = self.table.get_children('')
        if len(kids) != len(tools) or \
                any(int(i) != t.id for i, t in zip(kids, tools)):
            for i in kids:
                self.table.delete(i)
            for t in tools:
                self.table.insert('', 'end', iid=str(t.id),
                                  values=(t.kind, '', ''))
        self._sync_alarm_rows()
        u = self.unit.get()
        banner, any_above = [], False
        for t in tools:
            iid = str(t.id)
            self.table.item(iid, text=t.label or f'#{t.id}')
            self.table.set(iid, 'value', self._fmt_table_val(t, u))
            trip = t.alarm.enabled and t.alarm.alarm_active
            self.table.set(iid, 'alarm', self._alarm_cell(t, trip))
            tags = ()
            if trip:
                side = self._alarm_side(t)
                tags = ('alarm_below',) if side == 'below' else ('alarm_above',)
                any_above = any_above or side == 'above'
                lim = self._alarm_lim(t, side)
                banner.append(f'{t.label or f"#{t.id}"} {lim}'.strip())
            self.table.item(iid, tags=tags)
        self._update_alarm_banner(banner, any_above)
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
        self._alarm_gen += 1           # force the alarm rows to rebuild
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
        self._alarm_gen += 1           # force the alarm rows to rebuild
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