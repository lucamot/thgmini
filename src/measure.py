"""Measurement tools, value computation and alarm config (roadmap step 2,
group A of docs/IMPLEMENTATION_PLAN.md; AlarmConfig is reused by step 3).

Pure, offline-testable model — no tkinter, no camera:

    map_pos / unmap_pos  sensor <-> display position transforms (exact
                         inverses; the GUI delegates to these so rotation
                         and mirror can never corrupt stored geometry)
    AlarmConfig          above/below threshold alarm with edge state (B)
    Tool                 one measurement tool; geometry in SENSOR coordinates
    ToolValue            per-frame computed value (plus min/max/avg for
                         area tools)
    MeasurementManager   add/remove/move/resize, local parameter overrides
                         (eps/ta/refl, A.6), presets (to_dict/from_dict,
                         A.7), and values(T, gray, params) -> {id: ToolValue}

Design rules (AGENTS.md):
  - °C internally; unit conversion is display-only (thermal.fmt_t).
  - Tool geometry is stored in sensor coordinates and mapped to the screen
    only via map_pos/unmap_pos (A.8: rotation/mirror must not corrupt it).
  - values() reads the EMA-smoothed °C plane T — the same array the OSD
    markers use — so tool values always match what is displayed;
    radiometric parameters (eps/ta/refl/slope/b) come from the caller,
    never from globals.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

from thermal import W, H, L_env, T4

# --------------------------------------------------------------------------
# coordinate transforms (pure copies of the GUI's _rot_pos/_unrot_pos)
# --------------------------------------------------------------------------


def map_pos(r, c, rot=0, mir_h=False, mir_v=False):
    """Sensor (row, col) -> displayed (row, col): rotate, then mirror."""
    if rot == 90:
        r, c = c, W - 1 - r
    elif rot == 180:
        r, c = W - 1 - r, W - 1 - c
    elif rot == 270:
        r, c = W - 1 - c, r
    if mir_h:
        c = W - 1 - c
    if mir_v:
        r = H - 1 - r
    return r, c


def unmap_pos(r, c, rot=0, mir_h=False, mir_v=False):
    """Displayed (row, col) -> sensor (row, col): unmirror, then unrotate.

    Exact inverse of map_pos for every rot/mirror combination.
    """
    if mir_h:
        c = W - 1 - c
    if mir_v:
        r = H - 1 - r
    if rot == 90:
        return W - 1 - c, r
    if rot == 180:
        return W - 1 - r, W - 1 - c
    if rot == 270:
        return c, W - 1 - r
    return r, c


# --------------------------------------------------------------------------
# alarm config (group B; defined here so the alarm UI reuses the model)
# --------------------------------------------------------------------------


@dataclass
class AlarmConfig:
    """Per-tool above/below threshold alarm.

    The GUI calls AlarmConfig.update() per frame and beeps only when it
    returns True, so a value hovering at the threshold does not machine-gun
    the buzzer.  With retrigger_s > 0 an alarm that stays tripped re-fires
    every retrigger_s seconds ("keep alarming until it clears"), and a
    re-crossing inside that window is muted; the caller supplies the
    timestamp via update()/check_alarms(now=...).  retrigger_s = 0 (default)
    keeps the pure edge-triggered behaviour of step 2.
    """
    enabled: bool = False
    above_c: Optional[float] = None      # alarm when value >= above_c
    below_c: Optional[float] = None      # alarm when value <= below_c
    alarm_active: bool = False           # current (edge) state
    beep: bool = True                    # beep on rising edge
    retrigger_s: float = 0.0             # >0: re-fire every this many s while tripped

    def __post_init__(self):
        # runtime state, deliberately NOT a dataclass field: excluded from
        # asdict()/equality, so it is never serialised into presets.
        self.last_fire: Optional[float] = None

    def tripped(self, value_c: float) -> bool:
        """Threshold test only — no state mutation."""
        if not self.enabled:
            return False
        if self.above_c is not None and value_c >= self.above_c:
            return True
        if self.below_c is not None and value_c <= self.below_c:
            return True
        return False

    def update(self, value_c: float, now: Optional[float] = None) -> bool:
        """Recompute state for one frame; returns True when the alarm fires.

        Fires on the rising edge (value crosses into the band).  With
        retrigger_s > 0 and a timestamp supplied: a re-crossing within
        retrigger_s of the last fire is muted (rate-limit), and an alarm
        that stays tripped re-fires every retrigger_s seconds.  Clearing the
        condition re-arms the edge but not the rate-limit clock.  Without a
        timestamp (offline use) the behaviour is pure edge-triggered.
        """
        active = self.tripped(value_c)
        fire = False
        if active:
            if not self.alarm_active:
                # rising edge — muted only inside the rate-limit window
                fire = (self.retrigger_s <= 0 or now is None or
                        self.last_fire is None or
                        now - self.last_fire >= self.retrigger_s)
            elif (self.retrigger_s > 0 and now is not None and
                  (self.last_fire is None or
                   now - self.last_fire >= self.retrigger_s)):
                fire = True                 # periodic re-buzz while tripped
        if fire:
            self.last_fire = now
        self.alarm_active = active
        return fire


# --------------------------------------------------------------------------
# tools
# --------------------------------------------------------------------------

#: tool kinds, display names and stable on-canvas colours (RGB)
KINDS = ('spot', 'box', 'line', 'delta', 'hot', 'cold')

KIND_LABELS = {
    'spot': 'Spot', 'box': 'Box', 'line': 'Line', 'delta': 'Delta',
    'hot': 'Hot', 'cold': 'Cold',
}

TOOL_COLORS = {
    'spot': (0, 230, 120),
    'box': (255, 160, 40),
    'line': (90, 170, 255),
    'delta': (255, 110, 220),
    'hot': (255, 70, 70),
    'cold': (90, 140, 255),
}


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


@dataclass
class Tool:
    """One measurement tool. Geometry lives in SENSOR pixel coordinates.

    spot:     point (row, col)
    box:      corner pair (row, col)..(row2, col2); corners() normalises
    line:     end-point pair (row, col)..(row2, col2)
    delta:    anchor (row, col) — values() keeps it at the midpoint of the
              two referenced tools; refs live in ref_a / ref_b
    hot/cold: anchor (row, col); values() re-anchors to the frame's max/min
              pixel every frame, so they track moving hot spots

    eps/ta/refl are per-tool radiometric overrides (A.6); None = global.
    """
    id: int
    kind: str
    row: float = 0.0
    col: float = 0.0
    row2: float = 0.0
    col2: float = 0.0
    label: str = ''
    ref_a: Optional[int] = None          # delta: first referenced tool id
    ref_b: Optional[int] = None          # delta: second referenced tool id
    eps: Optional[float] = None
    ta: Optional[float] = None
    refl: Optional[float] = None
    alarm: AlarmConfig = field(default_factory=AlarmConfig)

    def has_local(self) -> bool:
        """True when any per-tool radiometric override is set (A.6)."""
        return self.eps is not None or self.ta is not None or self.refl is not None

    # -- geometry helpers -------------------------------------------------
    def corners(self) -> Tuple[int, int, int, int]:
        """Normalised (row0, col0, row1, col1) for box/line, clamped to the
        radiometric plane."""
        r0, r1 = sorted((int(self.row), int(self.row2)))
        c0, c1 = sorted((int(self.col), int(self.col2)))
        return (_clamp(r0, 0, H - 1), _clamp(c0, 0, W - 1),
                _clamp(r1, 0, H - 1), _clamp(c1, 0, W - 1))

    def anchor(self) -> Tuple[int, int]:
        """Primary sensor anchor point (row, col), clamped."""
        return _clamp(int(self.row), 0, H - 1), _clamp(int(self.col), 0, W - 1)

    def set_rect(self, r0, c0, r1, c1) -> None:
        """Set the two corners (box/line); order is normalised on read."""
        self.row, self.col = float(r0), float(c0)
        self.row2, self.col2 = float(r1), float(c1)

    def move(self, dr, dc) -> None:
        """Translate by (dr, dc) sensor pixels, clamped so the tool stays
        inside the radiometric plane."""
        if self.kind in ('box', 'line'):
            r0, c0, r1, c1 = self.corners()
            dr = _clamp(dr, -r0, H - 1 - r1)
            dc = _clamp(dc, -c0, W - 1 - c1)
        else:
            r, c = self.anchor()
            dr = _clamp(dr, -r, H - 1 - r)
            dc = _clamp(dc, -c, W - 1 - c)
        self.row += dr
        self.col += dc
        self.row2 += dr
        self.col2 += dc


@dataclass
class ToolValue:
    """Computed result for one tool on one frame.

    t             primary reading in °C (box/line: area mean; delta: A - B;
                  hot/cold: tracked max/min pixel temperature)
    t_min/t_max   area extremes (box/line only; None otherwise)
    area          pixel count for area tools (None otherwise)
    """
    t: float
    t_min: Optional[float] = None
    t_max: Optional[float] = None
    area: Optional[int] = None


class MeasurementManager:
    """Owns the tool list, selection, presets and per-frame value computation.

    The GUI holds exactly one manager; tests construct one directly. All
    methods are pure Python so they run offline.
    """

    def __init__(self):
        self.tools: List[Tool] = []
        self.selected: Optional[int] = None
        self._next_id = 1
        self._auto_label: Dict[str, int] = {}

    # -- list management --------------------------------------------------
    def add(self, kind: str, row=0.0, col=0.0, label: str = None) -> Tool:
        """Create a tool of `kind` at sensor (row, col); returns it."""
        if kind not in KINDS:
            raise ValueError(f'unknown tool kind: {kind!r}')
        self._auto_label[kind] = self._auto_label.get(kind, 0) + 1
        if label is None:
            label = f'{KIND_LABELS[kind]} {self._auto_label[kind]}'
        t = Tool(id=self._next_id, kind=kind, row=float(row), col=float(col),
                 row2=float(row), col2=float(col), label=label)
        self._next_id += 1
        self.tools.append(t)
        return t

    def get(self, tool_id) -> Optional[Tool]:
        for t in self.tools:
            if t.id == tool_id:
                return t
        return None

    def remove(self, tool_id) -> None:
        """Delete a tool; references to it (delta refs) are cleared."""
        self.tools = [t for t in self.tools if t.id != tool_id]
        for t in self.tools:
            if t.ref_a == tool_id:
                t.ref_a = None
            if t.ref_b == tool_id:
                t.ref_b = None
        if self.selected == tool_id:
            self.selected = None

    def clear(self) -> None:
        self.tools = []
        self.selected = None

    def move(self, tool_id, dr, dc) -> None:
        t = self.get(tool_id)
        if t is not None:
            t.move(dr, dc)

    def set_end(self, tool_id, row, col) -> None:
        """Second endpoint / drag handle of a box or line."""
        t = self.get(tool_id)
        if t is not None and t.kind in ('box', 'line'):
            t.row2 = float(_clamp(row, 0, H - 1))
            t.col2 = float(_clamp(col, 0, W - 1))

    def set_rect(self, tool_id, r0, c0, r1, c1) -> None:
        t = self.get(tool_id)
        if t is not None and t.kind in ('box', 'line'):
            t.set_rect(r0, c0, r1, c1)

    def set_refs(self, tool_id, ref_a, ref_b) -> None:
        """Point a delta tool at two other tools (by id)."""
        t = self.get(tool_id)
        if t is not None and t.kind == 'delta':
            t.ref_a, t.ref_b = ref_a, ref_b

    def set_local(self, tool_id, eps=None, ta=None, refl=None) -> None:
        """Per-tool radiometric overrides (A.6). Every call sets all three;
        None clears back to the global value."""
        t = self.get(tool_id)
        if t is None:
            return
        t.eps, t.ta, t.refl = eps, ta, refl

    # -- presets (A.7) ----------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        """Serialisable snapshot of the whole tool set (presets)."""
        return {'tools': [asdict(t) for t in self.tools],
                'selected': self.selected, 'next_id': self._next_id,
                'auto_label': dict(self._auto_label)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'MeasurementManager':
        """Rebuild a manager from to_dict(); raises ValueError on bad data."""
        m = cls()
        try:
            for td in d['tools']:
                if not isinstance(td, dict):
                    raise ValueError('tool entry is not an object')
                alarm = td.get('alarm') or {}
                t = Tool(
                    id=int(td['id']), kind=td['kind'],
                    row=float(td.get('row', 0.0)),
                    col=float(td.get('col', 0.0)),
                    row2=float(td.get('row2', td.get('row', 0.0))),
                    col2=float(td.get('col2', td.get('col', 0.0))),
                    label=str(td.get('label', '')),
                    ref_a=td.get('ref_a'), ref_b=td.get('ref_b'),
                    eps=td.get('eps'), ta=td.get('ta'), refl=td.get('refl'),
                    alarm=AlarmConfig(
                        enabled=bool(alarm.get('enabled', False)),
                        above_c=alarm.get('above_c'),
                        below_c=alarm.get('below_c'),
                        alarm_active=bool(alarm.get('alarm_active', False)),
                        beep=bool(alarm.get('beep', True)),
                        retrigger_s=float(alarm.get('retrigger_s', 0.0)
                                          or 0.0),
                    ),
                )
                if t.kind not in KINDS:
                    raise ValueError(f'unknown tool kind: {t.kind!r}')
                m.tools.append(t)
            m.selected = d.get('selected')
            m._next_id = int(d.get('next_id', 1))
            al = d.get('auto_label')
            if isinstance(al, dict):
                m._auto_label = {str(k): int(v) for k, v in al.items()}
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f'bad measurement preset: {e}') from e
        return m

    # -- value computation -------------------------------------------------
    def values(self, T, gray, params: Dict[str, float]) -> Dict[int, ToolValue]:
        """Compute every tool's value from the current frames.

        T      2-D float array: EMA-smoothed °C plane — the same array the
               OSD/markers read, so values always match the display.
        gray   2-D uint16 raw-gray array: used to recompute hot/cold pixel
               temperatures when that tool has local radiometric overrides.
        params global {'eps', 'ta', 'refl', 'slope', 'b'} for the active
               calibration layer; per-tool overrides replace them (A.6).

        Returns {tool_id: ToolValue}. Hot/cold tools re-anchor to the
        current frame's max/min pixel, so they track moving hot spots.
        """
        out: Dict[int, ToolValue] = {}
        for t in self.tools:
            v = self._value_one(t, T, gray, params, ())
            if v is not None:
                out[t.id] = v
        return out

    def _resolve(self, params, t) -> Tuple[float, float, float]:
        """Effective (eps, ta, refl) for a tool: local override or global."""
        return (params['eps'] if t.eps is None else t.eps,
                params['ta'] if t.ta is None else t.ta,
                params['refl'] if t.refl is None else t.refl)

    def _value_one(self, t, T, gray, params, seen) -> Optional[ToolValue]:
        if t.id in seen:                       # cyclic delta refs -> no value
            return None
        slope, b = params['slope'], params['b']
        eps, ta, refl = self._resolve(params, t)

        if t.kind == 'spot':
            r, c = t.anchor()
            if not t.has_local():
                return ToolValue(t=float(T[r, c]))
            # local override: recompute this pixel from raw gray
            lev = L_env(ta, refl, eps)
            return ToolValue(t=float(T4(gray[r, c], slope, b, lev)))

        if t.kind in ('box', 'line'):
            r0, c0, r1, c1 = t.corners()
            if t.has_local():
                # local override: recompute the region from raw gray
                sub = T4(gray[r0:r1 + 1, c0:c1 + 1], slope, b,
                         L_env(ta, refl, eps))
            else:
                sub = T[r0:r1 + 1, c0:c1 + 1]
            if sub.size == 0:
                return None
            return ToolValue(t=float(sub.mean()),
                             t_min=float(sub.min()), t_max=float(sub.max()),
                             area=int(sub.size))

        if t.kind == 'delta':
            a, bb = self.get(t.ref_a), self.get(t.ref_b)
            if a is None or bb is None:
                return None
            # anchor at the midpoint of the two references (sensor space)
            t.row = (a.row + bb.row) / 2.0
            t.col = (a.col + bb.col) / 2.0
            seen = seen + (t.id,)
            va = self._value_one(a, T, gray, params, seen)
            vb = self._value_one(bb, T, gray, params, seen)
            if va is None or vb is None:
                return None
            return ToolValue(t=va.t - vb.t)

        if t.kind in ('hot', 'cold'):
            # track the frame max/min pixel (A.2) and re-anchor there
            idx = int(T.argmax()) if t.kind == 'hot' else int(T.argmin())
            tr, tc = divmod(idx, T.shape[1])
            t.row, t.col = float(tr), float(tc)
            if not t.has_local():
                return ToolValue(t=float(T[tr, tc]))
            # local override: recompute this pixel with the tool's params
            lev = L_env(ta, refl, eps)
            return ToolValue(t=float(T4(gray[tr, tc], slope, b, lev)))

        return None

    # -- alarms (group B) ---------------------------------------------------
    def check_alarms(self, vals: Dict[int, ToolValue],
                     now: Optional[float] = None) -> List[Tool]:
        """Advance every tool's alarm state; returns the tools that fire this
        frame (rising edge or periodic re-buzz), so the GUI can beep once.
        Pass now=time.monotonic() for retrigger_s pacing; omit it for pure
        edge behaviour (offline tests)."""
        rising = []
        for t in self.tools:
            v = vals.get(t.id)
            if v is None:
                continue
            if t.alarm.update(v.t, now=now):
                rising.append(t)
        return rising