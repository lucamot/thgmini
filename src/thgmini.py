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
from devices import find as dev_find, id_text, read_ids
import numpy as np
from PIL import Image, ImageTk, ImageDraw, ImageFont, ImageFilter
import tkinter as tk
from tkinter import ttk, filedialog

FRAME = 67724          # bytes per bulk frame in the capture file layout
W = H = 96             # radiometric plane size
PLANE = W * H * 2
UP = 5                 # preview upscale
VIEW = W * UP          # 480
VID, PID = 0x37B4, 0x0102
IS_MAC = sys.platform == 'darwin'   # macOS: UVCAssistant plug-in race path

# calibration layers (see TA_RE.md): display = what the THG Start screen shows
MODELS = {'display': (2.88085e6, 5351.69), 'record': (2.30215e6, 5465.85)}


# ---------------------------------------------------------------- radiometry
def L_env(ta, refl, eps):
    """reflected-ambient-corrected background radiance in K^4 units."""
    K = (ta + 273.15) ** 4
    Kr = (refl + 273.15) ** 4
    return K - ((1.0 - eps) / eps) * (Kr - K)


def T4(gray, slope, b, lev):
    return np.sqrt(np.sqrt(np.maximum(lev + slope * (gray - b), 0.0))) - 273.15


# ---------------------------------------------------------------- palettes
# 'thg' = the vendor app's palette, extracted pixel-exact from the colour
# legend bar of a THG Start JPEG snapshot (cold indigo -> violet -> magenta
# -> red -> orange -> yellow -> white-hot). 256x3 uint8, base64.
THG_LUT_B64 = (
    'ExAtERAuERAvEBAyDhA2DhA5DhA9DxFADxBFEA5LEQ9OEg9SEg9WEw9bFA9dFRBgFRBiFQ9kFQ9pGA9uGQ9vGw9xHQ9xHhBxHxFwIRBzJBBzJhB0KRB1KhB1Kw91Lg92Lw93Mg92NA92Nw93OQ94PBB5PhB6QBB7QhB8RA96Rg55SQ97SxB8Tg99Tw99Ug9+Uw9+VQ9/WBB+WQ9+XA9/XhCAYBCBYg+BZBCCZRCDaA+AbA+BbhCCchGEcxCEdBCEdhCFeBGGeg+GfQ+GgBCGgxGHhRGHhhCEhxCEihGFjRGHkBCHkhCIlRCJlhCJmBCKmhCKnBCLnhCMoBGNohCMpRGNphGMqhGNqxGLrRGMrhOLsRSJsRSHshWGsxeEtRqCtRp/tht+tx19tx15uR56uyF6vCJ5vSN3vSR0vSVxviZwwClvwypsxCtrxSxrxS1nxS5lxi9kxzFhyTNjyjNgzDVfzTdbzDhTzTpPzTpJzTtFzz5Cz0A+zj850UM40EM00EMw0UUq0kcm00gk00oh1Ewi1k4h1k8f1k8d2FIb2VQa2lUZ2VYY2Fga2Fka2Fsa2FsZ2F0a2V4a2WAb22Ib2WQX2WUY2mcX2mkZ22sZ220Y3G4Z3XAb23IX3HMY3HUZ3XYa3Hca3Xka33wb330a334a3n8b34Eb4IMc4IQc34Ub3oYb4Igc4Isb4IwY4Y4a4I8a4pEb4ZIb4pMa4ZUb45gb5Jsb4psb450b454c5aEc5KIa5aMb5KQc5KcZ5qkb5aoc5asb5Kwb5a0b5q8c57Ec5rIa5rQa57Yb57cc57kc57ka6Lwb6b0c6L8c58Aa6MEb6MMc6sUc6ccd6cgb6ckc6soc7M0j7M0l684p6dAr6tIw6tQz6dU469Y769ZE6tVH6tZL69hS69lY6dpf6Ntk6d1o6t5y6997699/6uCG6eCM6OCT6eKc6uOh6OKk7OKs6+Sy6+W46+a/6uXF6ubM6efR6ujX6enh6uvl6+zm6uvl6uvl6uvl6uvl6uvl'
)


def make_lut(name):
    t = np.linspace(0.0, 1.0, 256)
    if name == 'thg':
        import base64
        return np.frombuffer(base64.b64decode(THG_LUT_B64),
                             np.uint8).reshape(256, 3).copy()
    if name == 'grayscale':
        rgb = np.stack([t, t, t], -1)
    elif name == 'rainbow':
        import colorsys
        rgb = np.array([colorsys.hsv_to_rgb((1.0 - v) * 240 / 360.0, 1.0, 1.0)
                        for v in t])
    else:  # ironbow (vendor-like)
        r = np.clip(1.5 - abs(4 * t - 3), 0, 1)
        g = np.clip(1.5 - abs(4 * t - 2), 0, 1)
        b = np.clip(1.5 - abs(4 * t - 1), 0, 1)
        rgb = np.stack([r, g, b], -1)
    return (rgb * 255).astype(np.uint8)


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


def strip_headers(fr):
    return b''.join(fr[k * 1002 + 2:k * 1002 + 1002]
                    for k in range(FRAME // 1002 + 1) if k * 1002 + 2 <= len(fr))


def plane_of(pay):
    if len(pay) < PLANE:
        return None
    g = np.frombuffer(pay[:PLANE], '<u2')
    if 3000 < g.mean() < 7000 and g.min() > 1000 and g.max() < 7500:
        return g.reshape(H, W)
    return None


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
            self._negotiate(dev, usb)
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

    def _negotiate(self, dev, usb):
        try:
            raw = dev.ctrl_transfer(0x80, 0x06, 0x0200, 0, 512)
            bcdUVC, i = 0x0100, 9
            while i < len(raw):
                bl = raw[i]
                if bl == 0:
                    break
                if raw[i + 1] == 0x04 and raw[i + 2] == 1:
                    j = i + 9
                    if raw[j + 1] == 0x24 and raw[j + 2] == 0x01:
                        bcdUVC = raw[j + 3] | (raw[j + 4] << 8)
                i += bl
            ln = 26 if bcdUVC < 0x0110 else (34 if bcdUVC < 0x0150 else 48)
            cur = dev.ctrl_transfer(0xA1, 0x81, 0x0100, 1, ln)
            buf = bytearray(cur[:ln])
            buf[0] = 1; buf[1] = 0
            dev.ctrl_transfer(0x21, 0x01, 0x0100, 1, bytes(buf))   # probe
            dev.ctrl_transfer(0x21, 0x01, 0x0200, 1, bytes(buf))   # commit
            self._log('stream committed')
        except Exception as e:
            self._log(f'negotiate failed ({e!r}); reading anyway')

    def _read_loop(self, dev, usb):
        buf = bytearray()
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
            buf += bytes(chunk)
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
            while len(buf) >= FRAME + 64:
                hit = -1
                for shift in range(0, 64, 2):          # resync on grid drift
                    g = plane_of(strip_headers(bytes(buf[shift:shift + FRAME])))
                    if g is not None:
                        hit = shift
                        break
                if hit >= 0:
                    self.out.append(g)
                    del buf[:hit + FRAME]
                    n += 1
                    if n % 25 == 0:
                        self._log(f'streaming: {n} frames')
                else:
                    del buf[:2]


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

        # ---- controls (left), grouped
        ctl = ttk.Frame(root, padding=8)
        ctl.grid(row=0, column=0, sticky='ns')
        self.calib = tk.StringVar(value='display')
        self.pal = tk.StringVar(value='thg')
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
                      'grayscale'), state='readonly', width=10).pack(anchor='w')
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
        self.photo = None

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
        try:
            with open(self.PREFS) as f:
                d = json.load(f)
            return d.get('outdir') or os.path.expanduser('~/Downloads')
        except Exception:
            return os.path.expanduser('~/Downloads')

    def _save_prefs(self):
        try:
            with open(self.PREFS, 'w') as f:
                json.dump({'outdir': self.outdir.get()}, f)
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
        if self.canvas.winfo_width() < 10:
            return
        px = min(W - 1, max(0, int(ev.x / UP)))
        py = min(W - 1, max(0, int(ev.y / UP)))
        if self.ema is not None:
            self.spot = self._unrot_pos(py, px)

    def _rot_pos(self, r, c):
        """sensor (row, col) -> displayed (row, col) for rotation+mirror"""
        a = self.rot.get()
        if a == 90:
            r, c = c, W - 1 - r
        elif a == 180:
            r, c = W - 1 - r, W - 1 - c
        elif a == 270:
            r, c = W - 1 - c, r
        if self.mir_h.get():
            c = W - 1 - c
        if self.mir_v.get():
            r = W - 1 - r
        return (r, c)

    def _unrot_pos(self, r, c):
        """displayed (row, col) -> sensor (row, col)"""
        if self.mir_h.get():
            c = W - 1 - c
        if self.mir_v.get():
            r = W - 1 - r
        a = self.rot.get()
        if a == 90:
            return (W - 1 - c, r)
        if a == 180:
            return (W - 1 - r, W - 1 - c)
        if a == 270:
            return (c, W - 1 - r)
        return (r, c)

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
        rgb = make_lut(self.pal.get())[idx]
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

        # markers: crosshair + value label
        self._marker(d, self._rot_pos(*i_max), f'{T[i_max]:.1f}°C', (255, 255, 0))
        self._marker(d, self._rot_pos(*i_min), f'{T[i_min]:.1f}°C', (0, 255, 255))
        self._marker(d, self._rot_pos(*cen), f'{T[cen]:.1f}°C', (255, 255, 255))
        if self.spot:
            self._marker(d, self._rot_pos(*self.spot), f'{T[self.spot]:.1f}°C',
                         (255, 0, 255))

        # OSD block top-left
        lines = [f'Max {T[i_max]:5.1f}°C', f'Min {T[i_min]:5.1f}°C',
                 f'Cen {T[cen]:5.1f}°C', f'Avg {T.mean():5.1f}°C']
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

    def _draw_legend(self, lo, hi):
        c = self.legend
        c.delete('all')
        h = VIEW
        lut = make_lut(self.pal.get())                # index 255 = hot
        ys = np.linspace(255, 0, h - 8).astype(int)   # hot at top
        strip = np.repeat(lut[ys][:, None, :], 24, axis=1)
        self.legend_img = ImageTk.PhotoImage(Image.fromarray(strip))
        c.create_image(6, 4, anchor='nw', image=self.legend_img)
        step = 5 if (hi - lo) <= 25 else 10
        tv = np.ceil(lo / step) * step
        while tv <= hi:
            y = 4 + (hi - tv) / (hi - lo) * (h - 8)
            c.create_line(30, y, 38, y, fill='black')
            c.create_text(40, y, text=f'{tv:.0f}°C', anchor='w', fill='black')
            tv += step


def main():
    root = tk.Tk()
    app = App(root)
    if '--arm' in sys.argv:     # test hook: start the plug-in race at launch
        root.after(300, app.connect)
    root.mainloop()


if __name__ == '__main__':
    main()