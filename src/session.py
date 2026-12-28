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
from thgmini import (Live, open_recorder, VIEW, UP,
                     ALARM_ABOVE_RGB, ALARM_BELOW_RGB)
from PIL import ImageDraw, ImageFilter, ImageFont

PALETTES = ('thg', 'ironbow', 'rainbow', 'grayscale',
            'white_hot', 'black_hot', 'arctic')
ROTS = (0, 90, 180, 270)
LEGEND_W = 64          # headless legend gutter (the GUI uses a tk canvas)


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
        self._font_cache = None
        self._T = None
        self._gray = None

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
        self._T = None
        self._gray = None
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
        # display range (M1): smoothed exactly like App.render — percentile
        # autoscale with 0.9/0.1 EMA, or the manual lo/hi pair
        if gray is not None:
            if self.autoscale:
                lo, hi = np.percentile(T, [1, 99])
                if lo >= hi:
                    lo, hi = float(T.min()), float(T.max()) + 1e-3
                self.range = ([lo, hi] if self.range is None else
                              [0.9 * self.range[0] + 0.1 * lo,
                               0.9 * self.range[1] + 0.1 * hi])
            else:
                self.range = [float(self.lo), float(self.hi)]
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

    # ------------------------------------------------------------ M1: radiometry
    def set_calibration(self, eps=None, ta=None, refl=None):
        """Emissivity / ambient / reflected-apparent temperature (0.01–1.0,
        -50–150 °C, 0–100 %).  Only the given fields change."""
        upd = {'eps': eps, 'ta': ta, 'refl': refl}
        bounds = {'eps': (0.01, 1.0), 'ta': (-50.0, 150.0),
                  'refl': (0.0, 100.0)}
        for k, v in upd.items():
            if v is None:
                continue
            lo, hi = bounds[k]
            if not (lo <= float(v) <= hi):
                return {'ok': False,
                        'error': f'{k}={v} out of range [{lo}, {hi}]'}
        if eps is not None:
            self.eps = float(eps)
        if ta is not None:
            self.ta = float(ta)
        if refl is not None:
            self.refl = float(refl)
        return {'ok': True, 'eps': self.eps, 'ta': self.ta, 'refl': self.refl}

    def set_calib_layer(self, layer):
        """'display' (THG Start screen temps) or 'record' (capture-file fit)."""
        if layer not in MODELS:
            return {'ok': False, 'error': f'layer {layer!r} — use display/record'}
        self.calib = layer
        self.ema = None          # the scale re-bases — don't blend across it
        return {'ok': True, 'calib': layer,
                'slope': MODELS[layer][0], 'b': MODELS[layer][1]}

    def anchor(self, t_c=None):
        """Per-session re-basing (live_thermo --anchor-c): solve baseGray so
        the current frame's MEAN gray maps to t_c (an object filling the frame
        at a known temperature).  t_c=None clears the override.  The EMA is
        reset — anchoring re-bases the whole scale."""
        if t_c is None:
            self.anchor_b = None
            self.ema = None
            return {'ok': True, 'anchored': False,
                    'base_gray': MODELS[self.calib][1]}
        bad = self._need_plane()
        if bad:
            return bad
        slope, _ = MODELS[self.calib]
        lev = L_env(self.ta, self.refl, self.eps)
        g_ref = float(self.last_gray.mean())
        b = g_ref - ((float(t_c) + 273.15) ** 4 - lev) / slope
        self.anchor_b = b
        self.ema = None
        self._refresh()
        return {'ok': True, 'anchored': True, 't_ref_c': float(t_c),
                'mean_gray': round(g_ref, 1), 'base_gray': round(b, 2),
                'mean_c_after': round(float(self._T.mean()), 2)}

    def set_unit(self, unit):
        """Display unit: C / F / K (math stays °C — conversion is display-only)."""
        if unit not in UNITS:
            return {'ok': False, 'error': f'unit {unit!r} — use C/F/K'}
        self.unit = unit
        return {'ok': True, 'unit': unit}

    def set_display(self, palette=None, invert=None, autoscale=None,
                    lo=None, hi=None, enhance=None, rot=None,
                    mir_h=None, mir_v=None, legend=None):
        """Display settings — any subset.  rot ∈ {0,90,180,270}; manual scale
        requires autoscale=False and lo < hi."""
        if palette is not None and palette not in PALETTES:
            return {'ok': False, 'error': f'palette {palette!r} — use one of '
                                          + '/'.join(PALETTES)}
        if rot is not None and int(rot) not in ROTS:
            return {'ok': False, 'error': f'rot {rot} — use 0/90/180/270'}
        # validate-then-commit: build the effective settings first so a
        # rejected call changes nothing
        eff = {'palette': self.palette, 'invert': self.invert,
               'autoscale': self.autoscale, 'lo': self.lo, 'hi': self.hi,
               'enhance': self.enhance, 'rot': self.rot,
               'mir_h': self.mir_h, 'mir_v': self.mir_v,
               'legend': self.show_legend}
        if palette is not None:
            eff['palette'] = palette
        if invert is not None:
            eff['invert'] = bool(invert)
        if autoscale is not None:
            eff['autoscale'] = bool(autoscale)
        if lo is not None:
            eff['lo'] = float(lo)
        if hi is not None:
            eff['hi'] = float(hi)
        if enhance is not None:
            eff['enhance'] = bool(enhance)
        if rot is not None:
            eff['rot'] = int(rot)
        if mir_h is not None:
            eff['mir_h'] = bool(mir_h)
        if mir_v is not None:
            eff['mir_v'] = bool(mir_v)
        if legend is not None:
            eff['legend'] = bool(legend)
        if not eff['autoscale'] and eff['lo'] >= eff['hi']:
            return {'ok': False, 'error': f'manual scale needs lo < hi '
                                          f'(got {eff["lo"]} / {eff["hi"]})'}
        for k, v in (('palette', eff['palette']), ('invert', eff['invert']),
                     ('autoscale', eff['autoscale']), ('lo', eff['lo']),
                     ('hi', eff['hi']), ('enhance', eff['enhance']),
                     ('rot', eff['rot']), ('mir_h', eff['mir_h']),
                     ('mir_v', eff['mir_v']),
                     ('show_legend', eff['legend'])):
            setattr(self, k, v)
        if not eff['autoscale']:
            self.range = [eff['lo'], eff['hi']]    # apply at once
        else:
            self.range = None                      # re-smooth from next frame
        return {'ok': True, 'palette': self.palette, 'invert': self.invert,
                'autoscale': self.autoscale, 'lo': self.lo, 'hi': self.hi,
                'enhance': self.enhance, 'rot': self.rot,
                'mir_h': self.mir_h, 'mir_v': self.mir_v,
                'legend': self.show_legend}

    # ------------------------------------------------------------ M1: imaging
    def _font(self, size=15):
        if self._font_cache is None:
            for path in ('/System/Library/Fonts/Supplemental/Arial.ttf',
                         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
                try:
                    self._font_cache = ImageFont.truetype(path, size)
                    break
                except Exception:
                    pass
            else:
                try:
                    self._font_cache = ImageFont.load_default(size=size)
                except Exception:
                    self._font_cache = ImageFont.load_default()
        return self._font_cache

    def _rot_pos(self, r, c):
        return map_pos(r, c, self.rot, self.mir_h, self.mir_v)

    def _unrot_pos(self, r, c):
        return unmap_pos(r, c, self.rot, self.mir_h, self.mir_v)

    def _disp(self, r, c):
        dr, dc = self._rot_pos(r, c)
        return dc * UP + UP // 2, dr * UP + UP // 2

    def _marker(self, d, pos, label, color):
        x, y = pos[1] * UP, pos[0] * UP
        for c, wdt in (((0, 0, 0), 5), (color, 3)):
            d.line([x - 11, y, x + 11, y], fill=c, width=wdt)
            d.line([x, y - 11, x, y + 11], fill=c, width=wdt)
        d.rectangle([x - 5, y - 5, x + 5, y + 5], outline=color, width=2)
        d.text((x + 13, y - 8), label, fill=color, font=self._font(),
               stroke_width=2, stroke_fill=(0, 0, 0))

    def _tool_label(self, t, v):
        u = self.unit
        if v is None or v.t != v.t:
            val = '—'
        elif t.kind == 'delta':
            val = fmt_dt(v.t, u)
        elif t.kind in ('box', 'line'):
            val = (f'{fmt_t(v.t, u)}  [{fmt_t(v.t_min, u)}–{fmt_t(v.t_max, u)}]')
        else:
            val = fmt_t(v.t, u)
        return f'{t.label} {val}' if t.label else val

    def _alarm_side(self, t):
        v = self.tool_vals.get(t.id)
        tv = None if v is None else v.t
        if tv is not None and tv == tv:
            if t.alarm.below_c is not None and tv <= t.alarm.below_c:
                return 'below'
            if t.alarm.above_c is not None and tv >= t.alarm.above_c:
                return 'above'
        return 'above' if t.alarm.above_c is not None else 'below'

    def _draw_tools(self, d):
        """Headless mirror of App._draw_tools (alarm recolour + halos; no
        selection handles — an agent snapshot has no selection)."""
        for t in self.mgr.tools:
            v = self.tool_vals.get(t.id)
            col = TOOL_COLORS[t.kind]
            trip = t.alarm.enabled and t.alarm.alarm_active
            if trip:
                col = (ALARM_BELOW_RGB if self._alarm_side(t) == 'below'
                       else ALARM_ABOVE_RGB)
            if t.kind in ('spot', 'hot', 'cold'):
                self._tool_marker(d, t, v, col, halo=trip)
            elif t.kind == 'box':
                r0, c0, r1, c1 = t.corners()
                pts = [self._rot_pos(r, c) for r in (r0, r1) for c in (c0, c1)]
                rs = [p[0] for p in pts]
                cs = [p[1] for p in pts]
                x0, y0 = min(cs) * UP, min(rs) * UP
                x1, y1 = (max(cs) + 1) * UP - 1, (max(rs) + 1) * UP - 1
                for c, wdt in (((0, 0, 0), 4), (col, 2)):
                    d.rectangle([x0, y0, x1, y1], outline=c, width=wdt)
                if trip:
                    d.rectangle([x0 - 5, y0 - 5, x1 + 5, y1 + 5],
                                outline=col, width=2)
                d.text((x0 + 3, max(0, y0 + 2)), self._tool_label(t, v),
                       fill=col, font=self._font(), stroke_width=2,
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
                       self._tool_label(t, v), fill=col, font=self._font(),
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
                           font=self._font(), stroke_width=2,
                           stroke_fill=(0, 0, 0))
                else:
                    self._tool_marker(d, t, v, col, halo=trip)

    def _tool_marker(self, d, t, v, col, halo=False):
        x, y = self._disp(t.row, t.col)
        if halo:
            d.rectangle([x - 9, y - 9, x + 9, y + 9], outline=col, width=2)
        for c, wdt in (((0, 0, 0), 4), (col, 2)):
            d.rectangle([x - 4, y - 4, x + 4, y + 4], outline=c, width=wdt)
        d.text((x + 8, y - 8), self._tool_label(t, v), fill=col,
               font=self._font(), stroke_width=2, stroke_fill=(0, 0, 0))

    def _draw_legend(self, img, lo, hi):
        """Composite the palette legend onto the right gutter (the GUI draws
        it on a separate tk canvas; a snapshot is one self-contained image)."""
        lut = make_lut(self.palette, self.invert)
        ys = np.linspace(255, 0, VIEW - 8).astype(int)      # hot at top
        strip = np.repeat(lut[ys][:, None, :], 24, axis=1)
        out = Image.new('RGB', (img.width + LEGEND_W, img.height),
                        (255, 255, 255))
        out.paste(img, (0, 0))
        d = ImageDraw.Draw(out)
        out.paste(Image.fromarray(strip), (VIEW + 6, 4))
        step = 5 if (hi - lo) <= 25 else 10
        tv = np.ceil(lo / step) * step
        while tv <= hi:
            y = 4 + (hi - tv) / max(hi - lo, 1e-6) * (VIEW - 8)
            d.line([VIEW + 30, y, VIEW + 38, y], fill=(0, 0, 0))
            d.text((VIEW + 40, y - 6), fmt_t(tv, self.unit, 0),
                   fill=(0, 0, 0), font=self._font(12))
            tv += step
        return out

    def render_image(self, overlay=True):
        """The headless App.render: palette LUT + rotation/mirror + IR-enhance
        + markers/OSD/tools/legend.  Returns a PIL image (optionally with the
        legend gutter).  overlay=False gives the bare thermal image."""
        bad = self._need_plane()
        if bad:
            return None
        T = self._T
        lo, hi = self.range if self.range else (float(T.min()),
                                               float(T.max()) + 1e-3)
        idx = np.clip((T - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)
        img = Image.fromarray(make_lut(self.palette, self.invert)[idx])
        a = self.rot
        if a == 90:
            img = img.transpose(Image.ROTATE_270)     # PIL rotates CCW
        elif a == 180:
            img = img.transpose(Image.ROTATE_180)
        elif a == 270:
            img = img.transpose(Image.ROTATE_90)
        if self.mir_h:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if self.mir_v:
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        if self.enhance:
            img = img.filter(ImageFilter.GaussianBlur(0.4))
            img = img.resize((W * 4, W * 4), Image.LANCZOS)
            img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=150,
                                                     threshold=0))
            img = img.resize((VIEW, VIEW), Image.BICUBIC)
        else:
            img = img.resize((VIEW, VIEW), Image.NEAREST)
        if not overlay:
            return self._draw_legend(img, lo, hi) if self.show_legend else img
        d = ImageDraw.Draw(img)
        i_max = np.unravel_index(np.argmax(T), T.shape)
        i_min = np.unravel_index(np.argmin(T), T.shape)
        cen = (W // 2, W // 2)
        u = self.unit
        # hot/cold tools replace the static Max/Min markers when present (A.2)
        if not any(t.kind in ('hot', 'cold') for t in self.mgr.tools):
            self._marker(d, self._rot_pos(*i_max), fmt_t(T[i_max], u),
                         (255, 255, 0))
            self._marker(d, self._rot_pos(*i_min), fmt_t(T[i_min], u),
                         (0, 255, 255))
        self._marker(d, self._rot_pos(*cen), fmt_t(T[cen], u),
                     (255, 255, 255))
        if self.spot:
            self._marker(d, self._rot_pos(*self.spot), fmt_t(T[self.spot], u),
                         (255, 0, 255))
        self._draw_tools(d)
        lines = [f'Max {fmt_t(T[i_max], u)}', f'Min {fmt_t(T[i_min], u)}',
                 f'Cen {fmt_t(T[cen], u)}', f'Avg {fmt_t(T.mean(), u)}']
        for k, ln in enumerate(lines):
            d.text((14, 12 + 18 * k), ln, fill=(255, 255, 255),
                   font=self._font(), stroke_width=2, stroke_fill=(0, 0, 0))
        if self.show_legend:
            img = self._draw_legend(img, lo, hi)
        return img

    def snapshot_png(self, overlay=True):
        """Rendered preview as PNG bytes (MCP tools wrap this in Image)."""
        img = self.render_image(overlay=overlay)
        if img is None:
            return None
        import io
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return buf.getvalue()

    # ------------------------------------------------------------ M1: sampling
    def frame_stats(self):
        """OSD-equivalent stats on the smoothed plane: Max/Min/Cen/Avg in °C
        and in the display unit, plus the active display range."""
        bad = self._need_plane()
        if bad:
            return bad
        T = self._T
        u = self.unit
        i_max = np.unravel_index(np.argmax(T), T.shape)
        i_min = np.unravel_index(np.argmin(T), T.shape)
        cen = (W // 2, W // 2)
        return {'ok': True, 'unit': u,
                'max_c': round(float(T[i_max]), 2),
                'min_c': round(float(T[i_min]), 2),
                'cen_c': round(float(T[cen]), 2),
                'avg_c': round(float(T.mean()), 2),
                'max': fmt_t(T[i_max], u), 'min': fmt_t(T[i_min], u),
                'cen': fmt_t(T[cen], u), 'avg': fmt_t(T.mean(), u),
                'max_at': list(i_max), 'min_at': list(i_min),
                'range': [round(self.range[0], 2), round(self.range[1], 2)]
                if self.range else None}

    def sample_point(self, row, col):
        """One displayed pixel (coords as seen in snapshot(), 0–95) → the
        smoothed-plane temperature there + the raw gray."""
        bad = self._need_plane()
        if bad:
            return bad
        if not (0 <= row < H and 0 <= col < W):
            return {'ok': False, 'error': f'({row},{col}) outside the '
                                          f'{H}x{W} frame'}
        sr, sc = self._unrot_pos(row, col)
        t = float(self._T[sr, sc])
        return {'ok': True, 'row': row, 'col': col,
                'sensor_row': sr, 'sensor_col': sc,
                'unit': self.unit, 'value': fmt_t(t, self.unit),
                'value_c': round(t, 2), 'gray': int(self._gray[sr, sc])}

    def sample_region(self, row, col, row2, col2):
        """Rectangle between two displayed points → min/avg/max/area of the
        smoothed plane inside it."""
        bad = self._need_plane()
        if bad:
            return bad
        for (r, c) in ((row, col), (row2, col2)):
            if not (0 <= r < H and 0 <= c < W):
                return {'ok': False, 'error': f'({r},{c}) outside the frame'}
        s1 = self._unrot_pos(row, col)
        s2 = self._unrot_pos(row2, col2)
        r0, r1 = sorted((s1[0], s2[0]))
        c0, c1 = sorted((s1[1], s2[1]))
        reg = self._T[r0:r1 + 1, c0:c1 + 1]
        u = self.unit
        return {'ok': True, 'unit': u,
                'sensor_box': [r0, c0, r1, c1],
                'min_c': round(float(reg.min()), 2),
                'avg_c': round(float(reg.mean()), 2),
                'max_c': round(float(reg.max()), 2),
                'min': fmt_t(reg.min(), u), 'avg': fmt_t(reg.mean(), u),
                'max': fmt_t(reg.max(), u),
                'area_px': int(reg.size)}
