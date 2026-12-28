#!/usr/bin/env python3
"""session — the headless camera session behind the MCP server (MCP_PLAN M0).

`Session` owns one GW192A and the whole thgmini pipeline *without* tkinter:
device claim, radiometric mode, the Live read loop (FrameScanner + stream
watchdog), calibration state, measurement tools, alarms, capture and review.
The GUI (thgmini.App) and a Session are mutually exclusive per camera — one
pyusb claim at a time (decision M1 in docs/MCP_PLAN.md).

Design notes:

* The read loop is **composed, not duplicated**: `Live` (thgmini.py) is
  already headless-friendly — it takes an output deque, a status callback and
  an on_done hook, and runs the plug-in race (macOS) or direct claim (Linux)
  plus the watchdog-driven read loop.  Session instantiates it, calls its
  internal `_run(usb, usbutil)` in a thread, and consumes the plane deque.
  Zero changes to existing code (the plan's M0 "claim extraction" turned out
  to be unnecessary — Live is the reusable claim path).
* `usb` is injectable for offline tests: `Session(usb=FakeUSB)` uses
  `FakeUSB.core` / `FakeUSB.util` instead of pyusb (same pattern as
  tests/test_set_mode.py, which drives Live directly with a mock device).
* Preferences share `~/.thgmini.json` with the GUI (outdir, alarm settings,
  tool_presets), so an agent session and a human session see the same saves
  and presets.
* All methods return JSON-serialisable dicts ({'ok': bool, ...}) so the MCP
  layer (src/mcp_server.py) stays a thin wrapper.  °C internally; geometry in
  sensor coordinates (measure.map_pos/unmap_pos).

Milestone coverage (docs/MCP_PLAN.md):
  M0 — camera_list / connect / status / disconnect / set_mode
  M1 — radiometry, calibration, display, snapshot, stats, sampling
  M2 — measurement tools, alarms, presets
  M3 — capture & review (JPG / radiometric JPG / MP4 / gallery)
  M4 — scenes, materials, annotations
"""
import json
import os
import sys
import time
import threading
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
from PIL import Image

from thermal import (W, H, MODELS, L_env, T4, make_lut, UNITS, fmt_t, fmt_dt)
from measure import MeasurementManager, map_pos, unmap_pos, TOOL_COLORS
import devices as dev_mod
# Live is the headless claim + read loop (see module docstring); thgmini also
# hosts open_recorder (ffmpeg pipe) used by M3's record_start/stop.  tkinter is
# import-safe headless (tests/test_set_mode.py proves it), so importing here is
# fine — but do it lazily in _usb_modules()/record paths so a broken tkinter
# install only affects the camera/recording paths, not imports of state.
from thgmini import Live, open_recorder, VIEW


class FrameBox(deque):
    """deque(maxlen=4) of gray planes that counts every frame appended —
    fps and frame totals for camera_status, without hooking Live."""

    def __init__(self):
        super().__init__(maxlen=4)
        self.total = 0

    def append(self, plane):
        self.total += 1
        super().append(plane)


class Session:
    """One camera + the full thgmini capability surface, headless."""

    def __init__(self, usb=None, prefs_path=None):
        self.usb = usb                    # injectable (tests): .core/.util
        self.prefs_path = prefs_path or os.path.expanduser('~/.thgmini.json')
        self.prefs = {}
        self._load_prefs()

        # -- camera / stream (M0)
        self.frames = FrameBox()          # Live pushes planes here
        self.live = None
        self.thread = None
        self.dev = None                   # device handle for ctrl transfers
        self.dev_info = ''
        self.profile = None
        self.exact = True
        self.log = deque(maxlen=12)       # recent status lines (the "status line")
        self._fps_t, self._fps_n = time.time(), 0

        # -- radiometry / display state (M1; defaults mirror App.__init__)
        self.calib = 'display'
        self.palette = 'thg'
        self.invert = False
        self.unit = 'C'
        self.eps = 0.91
        self.ta = 22.0528
        self.refl = 20.48
        self.autoscale = True
        self.enhance = True
        self.mir_h = False
        self.mir_v = False
        self.show_legend = True
        self.rot = 0
        self.lo, self.hi = 10.0, 35.0
        self.anchor_b = None              # per-session anchoring override (M1)
        self.ema = None
        self.range = None                 # smoothed [lo, hi] display range
        self.last_gray = None
        self.spot = None                  # crosshair (row, col) in sensor space

        # -- tools / alarms (M2)
        self.mgr = MeasurementManager()
        self.tool_vals = {}
        self.alarm_bell = bool(self.prefs.get('alarm_bell', True))
        try:
            _gap = float(self.prefs.get('alarm_retrigger', 0.0))
        except (TypeError, ValueError):
            _gap = 0.0
        self.alarm_retrigger = _gap if _gap > 0 else 0.0
        self._alarm_events = deque(maxlen=64)
        self._alarm_prev = {}             # tool id -> last alarm_active state

        # -- capture (M3)
        self.rec_proc = None
        self.rec_path = None
        self.rec_n = 0
        self.rec_t0 = None
        self.annotation = None            # M4: baked into saved frames

    # ------------------------------------------------------------ prefs
    def _load_prefs(self):
        try:
            with open(self.prefs_path) as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.prefs = d
        except Exception:
            self.prefs = {}

    def _save_prefs(self):
        self.prefs['outdir'] = self.outdir_raw()
        self.prefs['alarm_bell'] = bool(self.alarm_bell)
        self.prefs['alarm_retrigger'] = self.alarm_retrigger
        try:
            with open(self.prefs_path, 'w') as f:
                json.dump(self.prefs, f)
        except OSError:
            pass

    def outdir_raw(self):
        return self.prefs.get('outdir') or os.path.expanduser('~/Downloads')

    def outdir(self):
        d = os.path.expanduser(self.outdir_raw())
        os.makedirs(d, exist_ok=True)
        return d

    def set_outdir(self, path):
        self.prefs['outdir'] = str(path)
        self._save_prefs()
        return {'ok': True, 'outdir': self.outdir()}

    # ------------------------------------------------------------ usb seam
    def _usb_modules(self):
        """(usb-module-like, usb.util-like) — Live._run/_connect_direct and
        devices.find expect the *module* (they do usb.core.find).  Injected in
        tests: FakeUSB exposes .core/.util attributes like the real module."""
        if self.usb is not None:
            return self.usb, self.usb.util
        import usb
        import usb.util
        return usb, usb.util

    # ------------------------------------------------------------ M0: session
    def camera_list(self):
        """Devices on the bus with a THG-family signature."""
        usbmod, _ = self._usb_modules()
        out = []
        try:
            devs = list(usbmod.core.find(find_all=True))
        except Exception as e:
            return {'ok': False, 'error': f'USB enumeration failed: {e!r}'}
        for d in devs:
            vid, pid = d.idVendor, d.idProduct
            prof, exact = dev_mod.by_ids(vid, pid)
            if prof is None and not dev_mod._has_vendor_iface(d):
                continue                       # not this camera family
            _, _, serial = dev_mod.read_ids(d)
            out.append({'vid': f'{vid:04x}', 'pid': f'{pid:04x}',
                        'name': prof.name if prof else 'unknown camera',
                        'exact': exact, 'serial': serial})
        return {'ok': True, 'devices': out}

    def connect(self, wait_s=30.0):
        """Claim the camera, switch to radiometric mode, start streaming.

        Mirrors App.connect(): a Live thread does the macOS plug-in race or
        the Linux direct claim, then _set_mode + the watchdog read loop.
        Blocks up to wait_s for the first frame; on failure returns ok=False
        with the status lines so the agent can retry (replug on macOS).
        """
        if self.live is not None:
            return {'ok': False, 'error': 'already connected',
                    'dev_info': self.dev_info}
        usbcore, usbutil = self._usb_modules()
        self.frames = FrameBox()
        self.live = Live(self.frames, self._note_status, on_done=self._on_done)
        self.live.stop.clear()
        self.thread = threading.Thread(
            target=self.live._run, args=(usbcore, usbutil), daemon=True)
        self.thread.start()
        t_end = time.time() + wait_s
        while time.time() < t_end:
            if self.frames.total > 0:
                self._grab_dev()
                return {'ok': True, **self._status_core(),
                        'log': list(self.log)}
            if self.live is None:          # Live gave up (on_done fired)
                return {'ok': False,
                        'error': ('no camera claimed — on macOS arm + replug '
                                  'the camera and retry') ,
                        'log': list(self.log)}
            time.sleep(0.05)
        return {'ok': False,
                'error': (f'no frame within {wait_s:.0f}s — camera busy or '
                          'not claimed (macOS: replug during the race)'),
                'log': list(self.log)}

    def _grab_dev(self):
        """Take the claimed device handle off Live for control transfers
        (mode reads, set_mode) — Live._run exposes it after the claim."""
        if self.live is not None and self.live.dev is not None:
            self.dev = self.live.dev
            self.profile, self.exact = self.live.profile, self.live.exact

    def _note_status(self, msg):
        self.log.append(msg)
        if self.live is not None and self.live.dev_info:
            self.dev_info = self.live.dev_info

    def _on_done(self):
        self.live = None

    def _status_core(self):
        now = time.time()
        dt = now - self._fps_t
        fps = None
        if dt > 0.3:
            fps = round((self.frames.total - self._fps_n) / dt, 1)
            self._fps_t, self._fps_n = now, self.frames.total
        else:
            self._fps_n = self.frames.total
        return {'connected': self.live is not None,
                'dev_info': self.dev_info,
                'mode': dev_mod.get_thermometry_mode(self.dev)
                if self.dev is not None else None,
                'frames': self.frames.total,
                'fps': fps,
                'recording': self.rec_proc is not None,
                'rec_path': self.rec_path}

    def status(self):
        return {'ok': True, **self._status_core(), 'log': list(self.log)}

    def disconnect(self):
        if self.live is not None:
            if self.rec_proc is not None:
                self._rec_stop()
            self.live.stop.set()
            if self.thread is not None:
                self.thread.join(timeout=3.0)
        self.live = None
        self.thread = None
        self.dev = None
        self.dev_info = ''
        self.frames = FrameBox()
        self._fps_t, self._fps_n = time.time(), 0
        self.last_gray = None
        self.ema = None
        self.range = None
        self._note_status('live stopped')
        return {'ok': True, **self._status_core()}

    def set_mode(self, mode):
        """radiometric | video — the UVC probe-blob switch (devices.py)."""
        if self.dev is None:
            return {'ok': False, 'error': 'not connected'}
        try:
            ok = dev_mod.set_thermometry_mode(self.dev, mode)
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        return {'ok': bool(ok), 'mode': dev_mod.get_thermometry_mode(self.dev)}

    # ------------------------------------------------------------ frame plane
    def _refresh(self):
        """Consume any new plane and recompute the smoothed °C plane + tool
        values — the headless equivalent of App.tick()/render()'s data path.
        Returns True when a usable plane is available (cached otherwise).

        EMA blending and display-range smoothing happen once per NEW frame
        (like the GUI's per-tick render), never on repeated tool calls.
        """
        gray = None
        while self.frames:                # drop stale, keep newest
            gray = self.frames.popleft()
        if gray is not None:
            self.last_gray = gray
        if self.last_gray is None:
            return False
        slope, b = MODELS[self.calib]
        if self.anchor_b is not None:
            b = self.anchor_b
        T = T4(self.last_gray.astype(float), slope, b,
               L_env(self.ta, self.refl, self.eps))
        if gray is not None:
            self.ema = T if self.ema is None else 0.6 * self.ema + 0.4 * T
        T = self.ema if self.ema is not None else T
        self._T = T
        self._gray = self.last_gray
        self._slope, self._b = slope, b
        # tool values on the same plane the markers read (matches the GUI)
        self.tool_vals = self.mgr.values(
            T, self.last_gray,
            {'eps': self.eps, 'ta': self.ta, 'refl': self.refl,
             'slope': slope, 'b': b})
        # alarms (group B): global re-buzz gap is the single source of truth;
        # rising-edge fires + clear transitions become pollable events (M2)
        for t in self.mgr.tools:
            t.alarm.retrigger_s = self.alarm_retrigger
        rising = self.mgr.check_alarms(self.tool_vals, now=time.monotonic())
        for t in rising:
            v = self.tool_vals.get(t.id)
            self._alarm_events.append({
                'event': 'fire', 'tool': t.id, 'label': t.label,
                'kind': t.kind, 'value_c': v.t if v else None,
                'above': t.alarm.above_c is not None and
                         (v is not None and v.t >= t.alarm.above_c),
                'at': round(time.time(), 3)})
        for t in self.mgr.tools:
            prev = self._alarm_prev.get(t.id)
            if prev is True and not t.alarm.alarm_active:
                self._alarm_events.append(
                    {'event': 'clear', 'tool': t.id, 'label': t.label,
                     'kind': t.kind, 'at': round(time.time(), 3)})
            self._alarm_prev[t.id] = t.alarm.alarm_active
        return True

    def _need_plane(self):
        """_refresh() or an ok=False dict — the common guard for readers."""
        if not self._refresh():
            return {'ok': False, 'error': 'no frame yet — connect first'}
        return None

    # ------------------------------------------------------------ M1 placeholders
    # (filled in by the matching milestone; see docs/MCP_PLAN.md)
