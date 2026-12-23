"""Offline tests for src/measure.py (roadmap step 2, group A — A.8).

Standalone suite, same conventions as tests/test_offline.py:
    .venv/bin/python tests/test_measure.py
Covers: coordinate transforms (rotation/mirror invariance), tool geometry
and clamping, value computation for every tool kind, per-tool local
radiometric overrides, alarm edge logic, and preset round-trips.
"""
import json
import os
import sys
from dataclasses import asdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import measure as ms
from thermal import W, H, L_env, T4, MODELS


def _plane():
    """Synthetic °C plane: T[r, c] = 20 + 0.01 * (96*r + c), plus a unique
    hot pixel (200.0 at 7,42) and a unique cold pixel (5.0 at 88,13).
    The gradient's own extremes are 20.0 (0,0) and 112.15 (95,95), so both
    markers stay unique."""
    T = (20.0 + 0.01 * (np.arange(W * H, dtype=float).reshape(H, W)))
    T[7, 42] = 200.0
    T[88, 13] = 5.0
    return T


def _gray():
    """Synthetic raw-gray plane consistent with _plane() under the display
    calibration (inverse of T4), so recompute paths are physically sane."""
    slope, b = MODELS['display']
    T = _plane()
    lev = L_env(20.0, 20.0, 0.91)
    gray = ((T + 273.15) ** 4 - lev) / slope + b
    return np.clip(np.rint(gray), 0, 65535).astype(np.uint16)


PARAMS = {'eps': 0.91, 'ta': 20.0, 'refl': 20.0,
          'slope': MODELS['display'][0], 'b': MODELS['display'][1]}


# ---------------------------------------------------------------- transforms

def test_transform_roundtrip():
    """unmap_pos(map_pos(p)) == p for every rot/mirror combination (A.8)."""
    pts = [(0, 0), (0, W - 1), (H - 1, 0), (H - 1, W - 1),
           (47, 48), (10, 20), (95, 3), (3, 95)]
    for rot in (0, 90, 180, 270):
        for mir_h in (False, True):
            for mir_v in (False, True):
                for (r, c) in pts:
                    d = ms.map_pos(r, c, rot, mir_h, mir_v)
                    assert 0 <= d[0] < H and 0 <= d[1] < W, (rot, d)
                    back = ms.unmap_pos(d[0], d[1], rot, mir_h, mir_v)
                    assert back == (r, c), (r, c, rot, mir_h, mir_v, back)
    print('ok  transforms: map/unmap exact inverses over all rot/mirror combos')


def test_transform_known_maps():
    """Spot-check the 90-degree family against hand-derived mappings."""
    assert ms.map_pos(0, 0, rot=90) == (0, W - 1)
    assert ms.map_pos(0, 0, rot=180) == (H - 1, W - 1)
    assert ms.map_pos(0, 0, rot=270) == (H - 1, 0)
    assert ms.map_pos(10, 20, rot=90, mir_h=True) == (20, 10)
    assert ms.unmap_pos(0, W - 1, rot=90) == (0, 0)
    print('ok  transforms: known 90/180/270 + mirror mappings')


# ---------------------------------------------------------------- geometry

def test_tool_crud():
    m = ms.MeasurementManager()
    s = m.add('spot', row=10, col=20)
    assert s.id == 1 and s.kind == 'spot' and s.label == 'Spot 1'
    b = m.add('box', row=5, col=5)
    assert b.id == 2 and b.label == 'Box 1'      # per-kind numbering
    m.set_end(b.id, 30, 40)
    assert b.corners() == (5, 5, 30, 40)
    m.set_end(b.id, 1, 1)                        # drag past the anchor:
    assert b.corners() == (1, 1, 5, 5)           # normalised on read
    m.remove(s.id)
    assert m.get(s.id) is None and len(m.tools) == 1
    try:
        m.add('triangle')
        raise AssertionError('bad kind accepted')
    except ValueError:
        pass
    print('ok  crud: add/remove/set_end, per-kind labels, bad kind rejected')


def test_tool_move_clamps():
    m = ms.MeasurementManager()
    s = m.add('spot', row=0, col=0)
    m.move(s.id, -5, -5)
    assert s.anchor() == (0, 0)                  # clamped at the corner
    m.move(s.id, 200, 200)
    assert s.anchor() == (H - 1, W - 1)          # clamped at the far corner
    b = m.add('box', row=10, col=10)
    m.set_end(b.id, 20, 20)
    m.move(b.id, 100, 0)                        # can only slide 75 rows down
    assert b.corners() == (85, 10, 95, 20)
    m.move(b.id, -1000, 0)
    assert b.corners() == (0, 10, 10, 20)
    print('ok  geometry: move clamps inside the plane for points and boxes')


def test_rotation_invariance_of_geometry():
    """Stored sensor geometry survives a full rotation/mirror cycle (A.8):
    map to display and back must return the identical sensor coordinates."""
    m = ms.MeasurementManager()
    b = m.add('box', row=10, col=20)
    m.set_end(b.id, 30, 60)
    before = b.corners()
    for rot in (90, 180, 270):
        for mh in (False, True):
            for mv in (False, True):
                # "display" the corners, then bring them back
                disp = [ms.map_pos(r, c, rot, mh, mv)
                        for (r, c) in ((10, 20), (30, 60))]
                back = tuple(sorted(ms.unmap_pos(r, c, rot, mh, mv)
                                    for r, c in disp))
                assert back == ((10, 20), (30, 60)), (rot, mh, mv, back)
    assert b.corners() == before                # model itself untouched
    print('ok  A.8: box geometry invariant under all rot/mirror round-trips')


# ---------------------------------------------------------------- values

def test_values_spot_box_line():
    m = ms.MeasurementManager()
    T = _plane()
    s = m.add('spot', row=10, col=20)
    b = m.add('box', row=0, col=0)
    m.set_end(b.id, 1, 1)                       # 2x2 block, hand-computed
    ln = m.add('line', row=0, col=0)
    m.set_end(ln.id, 0, 1)
    vals = m.values(T, _gray(), PARAMS)
    assert abs(vals[s.id].t - T[10, 20]) < 1e-9
    # box 0..1 x 0..1: 20.00, 20.01, 20.96, 20.97 -> mean 20.485
    v = vals[b.id]
    assert abs(v.t - 20.485) < 1e-9 and v.area == 4
    assert abs(v.t_min - 20.00) < 1e-9 and abs(v.t_max - 20.97) < 1e-9
    # line 0,0..0,1 -> mean of 20.00 and 20.01
    v = vals[ln.id]
    assert abs(v.t - 20.005) < 1e-9 and v.area == 2
    print('ok  values: spot/box/line on synthetic plane (hand-checked means)')


def test_values_delta():
    m = ms.MeasurementManager()
    T = _plane()
    a = m.add('spot', row=7, col=42)            # the 200.0 pixel
    b = m.add('spot', row=88, col=13)           # the 5.0 pixel
    d = m.add('delta', row=0, col=0)
    m.set_refs(d.id, a.id, b.id)
    vals = m.values(T, _gray(), PARAMS)
    assert abs(vals[d.id].t - (200.0 - 5.0)) < 1e-9
    # anchor sits at the midpoint of the refs (sensor space)
    assert (d.row, d.col) == ((7 + 88) / 2, (42 + 13) / 2)
    # removing a ref leaves the delta valueless (not a crash)
    m.remove(a.id)
    vals = m.values(T, _gray(), PARAMS)
    assert d.id not in vals
    print('ok  values: delta = A - B, midpoint anchor, missing ref -> no value')


def test_values_delta_cycle_safe():
    """A cyclic delta reference (A->B->A) must not recurse forever."""
    m = ms.MeasurementManager()
    a = m.add('delta')
    b = m.add('delta')
    m.set_refs(a.id, b.id, a.id)
    m.set_refs(b.id, a.id, b.id)
    vals = m.values(_plane(), _gray(), PARAMS)
    assert a.id not in vals and b.id not in vals
    print('ok  values: cyclic delta refs terminate without a value')


def test_values_hot_cold_track():
    m = ms.MeasurementManager()
    T = _plane()
    hot = m.add('hot', row=0, col=0)
    cold = m.add('cold', row=0, col=0)
    vals = m.values(T, _gray(), PARAMS)
    assert (hot.row, hot.col) == (7, 42)        # re-anchored to the max pixel
    assert abs(vals[hot.id].t - 200.0) < 1e-9
    assert (cold.row, cold.col) == (88, 13)
    assert abs(vals[cold.id].t - 5.0) < 1e-9
    # a new frame with the hot spot moved re-anchors the tool
    T2 = T.copy()
    T2[7, 42] = 20.0
    T2[50, 50] = 250.0
    vals = m.values(T2, _gray(), PARAMS)
    assert (hot.row, hot.col) == (50, 50)
    assert abs(vals[hot.id].t - 250.0) < 1e-9
    print('ok  values: hot/cold track and re-anchor to frame max/min pixels')


def test_values_local_overrides():
    """A.6: per-tool eps/ta/refl change the reading; clearing restores the
    global (OSD-matching) value."""
    m = ms.MeasurementManager()
    T = _plane()
    gray = _gray()
    s = m.add('spot', row=10, col=20)
    base = m.values(T, gray, PARAMS)[s.id].t
    assert abs(base - T[10, 20]) < 1e-9          # no override -> matches T
    # ta != refl so the eps override actually shifts L_env (and the reading)
    m.set_local(s.id, eps=0.5, ta=20.0, refl=25.0)
    over = m.values(T, gray, PARAMS)[s.id].t
    lev = L_env(20.0, 25.0, 0.5)
    expect = float(T4(gray[10, 20], PARAMS['slope'], PARAMS['b'], lev))
    assert abs(over - expect) < 1e-6
    assert abs(over - base) > 1e-6               # override actually bites
    b = m.add('box', row=0, col=0)
    m.set_end(b.id, 3, 3)
    m.set_local(b.id, eps=0.5, ta=20.0, refl=25.0)
    v = m.values(T, gray, PARAMS)[b.id]
    sub = T4(gray[0:4, 0:4], PARAMS['slope'], PARAMS['b'], L_env(20, 25, 0.5))
    assert abs(v.t - float(sub.mean())) < 1e-6 and v.area == 16
    # clearing restores the global reading
    m.set_local(s.id)
    assert abs(m.values(T, gray, PARAMS)[s.id].t - base) < 1e-9
    print('ok  A.6: local eps/ta/refl override spot+box, clearing restores')


# ---------------------------------------------------------------- alarms

def test_alarm_config():
    a = ms.AlarmConfig(enabled=True, above_c=30.0)
    assert not a.tripped(29.9) and a.tripped(30.0)     # inclusive bound
    assert a.update(29.0) is False
    assert a.update(31.0) is True                      # rising edge
    assert a.update(32.0) is False                     # no repeat while high
    assert a.update(29.0) is False                     # cleared
    assert a.update(31.0) is True                      # re-arms
    lo = ms.AlarmConfig(enabled=True, below_c=10.0)
    assert lo.tripped(10.0) and not lo.tripped(10.1)
    both = ms.AlarmConfig(enabled=True, above_c=30.0, below_c=10.0)
    assert not both.tripped(20.0) and both.tripped(35.0) and both.tripped(5.0)
    off = ms.AlarmConfig(enabled=False, above_c=30.0)
    assert not off.tripped(99.0)
    print('ok  alarms: above/below thresholds, inclusive bounds, edge state')


def test_check_alarms_rising_edge():
    m = ms.MeasurementManager()
    t = m.add('spot', row=10, col=20)
    t.alarm = ms.AlarmConfig(enabled=True, above_c=30.0)
    T = _plane()
    T[10, 20] = 25.0
    assert m.check_alarms(m.values(T, _gray(), PARAMS)) == []
    T[10, 20] = 35.0
    rising = m.check_alarms(m.values(T, _gray(), PARAMS))
    assert rising == [t] and t.alarm.alarm_active
    assert m.check_alarms(m.values(T, _gray(), PARAMS)) == []   # stays high
    T[10, 20] = 25.0
    assert m.check_alarms(m.values(T, _gray(), PARAMS)) == []   # cleared
    print('ok  alarms: check_alarms reports one rising edge per trip')


def test_alarm_retrigger():
    """B.2: retrigger_s > 0 rate-limits re-fires and re-buzzes a sustained
    trip; retrigger_s = 0 keeps the step-2 edge-only behaviour."""
    a = ms.AlarmConfig(enabled=True, above_c=30.0, retrigger_s=2.0)
    assert a.update(35.0, now=0.0) is True           # rising edge fires
    assert a.update(35.0, now=1.0) is False          # sustained: inside gap
    assert a.update(35.0, now=2.0) is True           # gap elapsed: re-buzz
    assert a.update(35.0, now=2.5) is False
    assert a.update(25.0, now=3.0) is False          # clears, no fire
    assert a.update(35.0, now=3.5) is False          # re-cross in gap: muted
    assert a.update(35.0, now=4.0) is True           # ...until the gap elapses
    assert a.last_fire == 4.0
    # retrigger_s = 0 (default): edge-only, no periodic re-buzz ever
    b = ms.AlarmConfig(enabled=True, above_c=30.0)
    assert b.update(35.0, now=0.0) is True
    assert b.update(35.0, now=99.0) is False         # stays high: silent
    assert b.update(25.0, now=99.5) is False         # cleared
    assert b.update(35.0, now=99.6) is True          # re-arms instantly
    # no timestamp -> pure edge even with a retrigger configured
    c = ms.AlarmConfig(enabled=True, below_c=10.0, retrigger_s=100.0)
    assert c.update(5.0) is True
    assert c.update(5.0) is False                    # stays low: silent
    assert c.update(15.0) is False                   # cleared
    assert c.update(5.0) is True                     # re-arms, never muted
    print('ok  alarms B.2: retrigger interval rate-limits, sustained trip re-buzzes')


def test_delta_alarm():
    """B.4: a delta tool's alarm fires on the Δ value, not on either ref."""
    m = ms.MeasurementManager()
    a = m.add('spot', row=10, col=10)
    b = m.add('spot', row=20, col=20)
    d = m.add('delta')
    m.set_refs(d.id, a.id, b.id)
    d.alarm = ms.AlarmConfig(enabled=True, above_c=12.0)
    T = _plane()
    T[10, 10] = 40.0
    T[20, 20] = 30.0                       # Δ = 10 < 12 -> quiet
    assert m.check_alarms(m.values(T, _gray(), PARAMS)) == []
    T[10, 10] = 45.0                      # Δ = 15 >= 12 -> fires
    rising = m.check_alarms(m.values(T, _gray(), PARAMS))
    assert rising == [d] and d.alarm.alarm_active
    assert not a.alarm.alarm_active and not b.alarm.alarm_active
    print('ok  alarms B.4: delta alarm triggers on the Δ value only')


# ---------------------------------------------------------------- presets

def test_preset_roundtrip():
    """A.7: to_dict -> JSON -> from_dict reproduces the tool set exactly."""
    m = ms.MeasurementManager()
    s = m.add('spot', row=10, col=20)
    m.set_local(s.id, eps=0.6, ta=None, refl=21.0)
    b = m.add('box', row=5, col=5)
    m.set_end(b.id, 25, 35)
    b.alarm = ms.AlarmConfig(enabled=True, above_c=30.0, beep=False,
                             retrigger_s=2.5)
    d = m.add('delta')
    m.set_refs(d.id, s.id, b.id)
    m.selected = b.id
    snap = [asdict(t) for t in m.tools]
    blob = json.loads(json.dumps(m.to_dict()))       # must be JSON-safe
    m2 = ms.MeasurementManager.from_dict(blob)
    assert [asdict(t) for t in m2.tools] == snap
    assert m2.selected == b.id and m2._next_id == m._next_id
    assert m2._auto_label == m._auto_label
    # the rebuilt manager computes identical values
    T, gray = _plane(), _gray()
    v1 = m.values(T, gray, PARAMS)
    v2 = m2.values(T, gray, PARAMS)
    assert set(v1) == set(v2)
    for k in v1:
        assert abs(v1[k].t - v2[k].t) < 1e-9
    print('ok  A.7: preset JSON round-trip (tools, refs, locals, alarms, ids)')


def test_preset_bad_data():
    for bad in ({}, {'tools': 'x'}, {'tools': [{'id': 1, 'kind': 'banana'}]},
                {'tools': [{'kind': 'spot'}]}):
        try:
            ms.MeasurementManager.from_dict(bad)
            raise AssertionError(f'bad preset accepted: {bad}')
        except (ValueError, TypeError):
            pass
    print('ok  presets: corrupt/invalid data raises ValueError')


def main():
    test_transform_roundtrip()
    test_transform_known_maps()
    test_tool_crud()
    test_tool_move_clamps()
    test_rotation_invariance_of_geometry()
    test_values_spot_box_line()
    test_values_delta()
    test_values_delta_cycle_safe()
    test_values_hot_cold_track()
    test_values_local_overrides()
    test_alarm_config()
    test_check_alarms_rising_edge()
    test_alarm_retrigger()
    test_delta_alarm()
    test_preset_roundtrip()
    test_preset_bad_data()
    print('ALL MEASURE TESTS PASS')


if __name__ == '__main__':
    main()