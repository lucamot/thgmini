#!/usr/bin/env python3
"""Offline tests for the MCP layer (docs/MCP_PLAN.md M0): a fake USB bus
drives Session.connect/status/disconnect through the real Live read loop,
and the MCPServer is built over it and called through its tool registry.
No camera, no tkinter window — same fake-device pattern as test_set_mode.py.

Run:  .venv/bin/python tests/test_mcp.py
"""
import asyncio
import json
import sys
import os
import tempfile
import time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import usb.core

import numpy as np
from session import Session
from thermal import FRAME, W, H, PLANE
from mcp_server import create_server

# Golden blobs captured from the live GW192A (as test_set_mode.py).
RADIO_BLOB = bytes.fromhex(
    '01000103801a060000000000000000000000c8ef0000d00700000000000003010001')
VIDEO_BLOB = bytes.fromhex(
    '01000202801a060000000000000000000000c8ef0000d00700000000000003010001')

HDR = b'\x02\x81'          # 2-B UVC transfer header, as on the live wire


def build_frame(plane_bytes):
    """The live 1002-B wire layout: HDR + 1000-B payload blocks."""
    pay = plane_bytes + b'\x00' * (67 * 1000 + 588 - PLANE)
    fr = b''.join(HDR + pay[i * 1000:(i + 1) * 1000] for i in range(67))
    fr += HDR + pay[67 * 1000:]
    assert len(fr) == FRAME
    return fr


def gray_plane(seed=0):
    g = (np.arange(W * H, dtype='<u2') % 4000 + 3000).astype('<u2')
    if seed:
        g = ((g.astype(int) + seed * 7) % 4000 + 3000).astype('<u2')
    return g


class FakeDev:
    """A GW192A-ish device: vendor probe-blob ctrl transfers + a bulk read
    stream of radiometric frames."""

    idVendor, idProduct = 0x37B4, 0x0102
    serial_number = 'MCPTEST'

    def __init__(self, stream):
        self.blob = bytearray(RADIO_BLOB)
        self.buf = bytearray(stream)
        self.pos = 0
        self.claimed = False

    def ctrl_transfer(self, bmrequest, bRequest, wValue, wIndex,
                      data_or_length, timeout=1000):
        if bmrequest == 0xA1:                       # GET_CUR
            return bytes(self.blob[:data_or_length])
        self.blob = bytearray(data_or_length)       # SET_CUR
        return 0

    def read(self, ep_addr, length, timeout=500):
        if self.pos >= len(self.buf):     # infinite stream, like a real camera
            self.pos = 0
        chunk = bytes(self.buf[self.pos:self.pos + length])
        if not chunk:
            raise usb.core.USBTimeoutError('no more frames')
        self.pos += length
        return chunk

    def detach_kernel_driver(self, n):
        raise Exception('not kernel-bound')         # as on a free iface

    def __iter__(self):                             # no config descriptors
        return iter([])


class FakeCore:
    USBTimeoutError = usb.core.USBTimeoutError

    def __init__(self, devs):
        self.devs = devs

    def find(self, idVendor=None, idProduct=None, find_all=False):
        if find_all:
            return list(self.devs)
        for d in self.devs:
            if d.idVendor == idVendor and d.idProduct == idProduct:
                return d
        return None


class FakeUtil:
    def claim_interface(self, dev, n):
        dev.claimed = True

    def release_interface(self, dev, n):
        dev.claimed = False

    def dispose_resources(self, dev):
        pass


class FakeUSB:
    def __init__(self, devs):
        self.core = FakeCore(devs)
        self.util = FakeUtil()


def make_session(n_frames=3, plane=None, prefs_path=None):
    if plane is None:
        plane = gray_plane()
    stream = b''.join(build_frame(plane.tobytes()) for _ in range(n_frames))
    return Session(usb=FakeUSB([FakeDev(stream)]),
                   prefs_path=prefs_path or '/tmp/thgmini_mcp_test_prefs.json')


def test_camera_list():
    s = make_session()
    r = s.camera_list()
    assert r['ok'] and len(r['devices']) == 1
    d = r['devices'][0]
    assert d['vid'] == '37b4' and d['pid'] == '0102' and d['exact']
    print('ok  camera_list: fake camera enumerated')


def test_connect_status_disconnect():
    s = make_session()
    r = s.connect(wait_s=5.0)
    assert r['ok'], r
    assert r['frames'] >= 1 and r['dev_info']
    st = s.status()
    assert st['ok'] and st['connected'] and st['mode'] == 'radiometric'
    assert s.live is not None
    r = s.disconnect()
    assert r['ok'] and not r['connected']
    # reconnect works (state is reset cleanly)
    r = s.connect(wait_s=5.0)
    assert r['ok'] and s.disconnect()['ok']
    print('ok  session: connect -> status -> disconnect -> reconnect')


def test_connect_no_camera():
    s = Session(usb=FakeUSB([]), prefs_path='/tmp/thgmini_mcp_test_prefs.json')
    r = s.connect(wait_s=1.0)
    assert not r['ok'] and 'error' in r
    s.disconnect()                          # stops the polling thread
    assert s.status()['ok'] and not s.status()['connected']
    print('ok  session: no camera -> graceful failure')


def test_set_mode():
    s = make_session()
    assert s.connect(wait_s=5.0)['ok']
    r = s.set_mode('video')
    assert r['ok'] and r['mode'] == 'video'
    r = s.set_mode('radiometric')
    assert r['ok'] and r['mode'] == 'radiometric'
    r = s.set_mode('bogus')
    assert not r['ok']
    s.disconnect()
    print('ok  set_mode: video <-> radiometric via probe blob')


def test_mcp_server_tools():
    s = make_session()
    server = create_server(s)
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert {'camera_list', 'camera_connect', 'camera_status',
            'camera_disconnect', 'set_mode'} <= names, names
    res = asyncio.run(server.call_tool('camera_list', {}))
    text = ''.join(getattr(c, 'text', '') or '' for c in res.content)
    assert '37b4' in text, text
    res = asyncio.run(server.call_tool('camera_connect', {'wait_s': 5.0}))
    text = ''.join(getattr(c, 'text', '') or '' for c in res.content)
    assert json.loads(text)['ok'], text
    res = asyncio.run(server.call_tool('camera_disconnect', {}))
    assert res is not None
    print('ok  mcp_server: tools registered + callable over the protocol')


def uniform_session(gray=4500):
    """Session whose every frame is a uniform gray plane (exact checks)."""
    return make_session(plane=np.full((H, W), gray, dtype='<u2'))


def test_set_calibration():
    s = uniform_session()
    assert s.connect(wait_s=5.0)['ok']
    r = s.set_calibration(eps=0.95, ta=21.0, refl=15.0)
    assert r['ok'] and r['eps'] == 0.95 and r['ta'] == 21.0
    r = s.set_calibration(eps=1.5)
    assert not r['ok'] and 'range' in r['error']
    r = s.set_calibration()                     # no-op, still ok
    assert r['ok'] and r['eps'] == 0.95
    s.disconnect()
    print('ok  set_calibration: update + range validation')


def test_calib_layer_and_units():
    s = make_session()
    assert s.connect(wait_s=5.0)['ok']
    a = s.frame_stats()
    assert a['ok']
    r = s.set_calib_layer('record')
    assert r['ok'] and r['calib'] == 'record'
    b = s.frame_stats()
    assert b['ok'] and a['cen_c'] != b['cen_c'], 'record layer must shift temps'
    assert not s.set_calib_layer('bogus')['ok']
    s.set_calib_layer('display')
    assert s.set_unit('F')['ok']
    f = s.frame_stats()
    assert f['unit'] == 'F'
    # °F reading ≈ °C*9/5+32 on the same plane
    assert abs(f['avg_c'] * 9 / 5 + 32 - float(f['avg'].rstrip(' °F'))) < 0.15
    assert not s.set_unit('Q')['ok']
    s.set_unit('C')
    s.disconnect()
    print('ok  calib layer + units: record shifts temps, F/K display-only')


def test_anchor():
    s = uniform_session(gray=4500)
    assert s.connect(wait_s=5.0)['ok']
    r = s.anchor(30.0)
    assert r['ok'] and r['anchored'], r
    st = s.frame_stats()
    assert abs(st['avg_c'] - 30.0) < 0.01, st      # uniform plane: exact
    r = s.anchor(None)                             # clear
    assert r['ok'] and not r['anchored']
    st = s.frame_stats()
    assert abs(st['avg_c'] - 30.0) > 1.0, 'clearing the anchor must re-base'
    s.disconnect()
    print('ok  anchor: mean-gray re-basing to a known temperature')


def test_set_display():
    s = make_session()
    assert s.connect(wait_s=5.0)['ok']
    assert s.set_display(palette='ironbow')['ok']
    assert not s.set_display(palette='nope')['ok']
    assert not s.set_display(rot=45)['ok']
    assert s.set_display(rot=90, mir_h=True)['ok']
    assert s.set_display(autoscale=False, lo=15.0, hi=30.0)['ok']
    assert not s.set_display(lo=30.0)['ok']        # lo >= hi rejected
    st = s.frame_stats()
    assert st['ok'] and st['range'] == [15.0, 30.0]
    s.set_display(autoscale=True)
    s.disconnect()
    print('ok  set_display: palettes/rot/mirror/manual scale validated')


def test_snapshot():
    from PIL import Image as PILImage
    import io
    s = make_session()
    assert s.connect(wait_s=5.0)['ok']
    png = s.snapshot_png()
    assert png[:4] == b'\x89PNG'
    img = PILImage.open(io.BytesIO(png))
    assert img.size == (480 + 64, 480), img.size   # legend gutter included
    bare = s.snapshot_png(overlay=False)
    img2 = PILImage.open(io.BytesIO(bare))
    assert img2.size == (480 + 64, 480)
    assert s.set_display(legend=False)['ok']
    img3 = PILImage.open(io.BytesIO(s.snapshot_png(overlay=False)))
    assert img3.size == (480, 480), img3.size
    # MCP layer: snapshot tool returns an image content block
    from mcp_server import create_server
    server = create_server(s)
    res = asyncio.run(server.call_tool('snapshot', {}))
    kinds = {getattr(c, 'type', None) for c in res.content}
    assert 'image' in kinds, kinds
    s.disconnect()
    print('ok  snapshot: PNG render + legend gutter + MCP image content')


def test_sampling():
    s = uniform_session(gray=4500)
    assert s.connect(wait_s=5.0)['ok']
    p = s.sample_point(48, 48)
    assert p['ok'] and p['sensor_row'] == 48 and p['sensor_col'] == 48
    st = s.frame_stats()
    assert p['value_c'] == st['cen_c']
    assert p['gray'] == 4500
    assert not s.sample_point(200, 3)['ok']
    r = s.sample_region(10, 10, 50, 60)
    assert r['ok'] and r['area_px'] == 41 * 51
    assert r['min_c'] == r['max_c'] == r['avg_c']   # uniform plane
    # rotation: displayed (48,48) at rot=90 maps to a sensor corner-rotated pos
    s.set_display(rot=90)
    p2 = s.sample_point(0, 0)
    assert p2['ok'] and (p2['sensor_row'], p2['sensor_col']) == (95, 0), p2
    s.disconnect()
    print('ok  sampling: point/region stats + rotation-aware geometry')


def test_tools_and_table():
    s = uniform_session()
    assert s.connect(wait_s=5.0)['ok']
    r = s.add_tool('spot', 30, 30)
    assert r['ok'] and r['id'] == 1
    assert not s.add_tool('blob')['ok']
    b = s.add_tool('box', 10, 10)
    assert s.set_tool_rect(b['id'], 10, 10, 50, 60)['ok']
    tbl = s.read_table()
    assert tbl['ok'] and len(tbl['rows']) == 2
    spot_row = tbl['rows'][0]
    box_row = tbl['rows'][1]
    p = s.sample_point(30, 30)
    assert spot_row['value_c'] == p['value_c'], 'table must match the plane'
    assert box_row['area'] == 41 * 51
    assert box_row['min_c'] == box_row['max_c']     # uniform plane
    # rotation-aware move: at rot=90 a displayed (5, 0) move is sensor (0, +5)
    s.set_display(rot=90)
    mv = s.move_tool(1, 5, 0)
    assert mv['ok'] and (mv['sensor_row'], mv['sensor_col']) == (30, 35), mv
    # delta refs + removal clearing them
    d = s.add_tool('delta', 40, 40)
    assert s.set_tool_refs(d['id'], 1, 2)['ok']
    assert not s.set_tool_refs(1, 1, 2)['ok']       # spot takes no refs
    dv = s.read_table()['rows'][2]
    assert dv['value_c'] == 0.0                     # uniform plane: A - B = 0
    s.remove_tool(2)
    dv = s.read_table()['rows'][1]                  # delta is now row 1
    assert dv['value_c'] is None                    # ref cleared -> no value
    # per-tool override shifts the reading
    base = s.read_table()['rows'][0]['value_c']
    assert s.set_tool_params(1, eps=0.5)['ok']
    ov = s.read_table()['rows'][0]['value_c']
    assert ov != base
    assert not s.set_tool_params(1, eps=5.0)['ok']
    # select + snapshot with overlays still renders
    assert s.select_tool(1)['ok']
    assert s.snapshot_png()[:4] == b'\x89PNG'
    s.disconnect()
    print('ok  tools: add/move/rect/refs/overrides + table matches plane')


def test_alarms():
    s = uniform_session()
    assert s.connect(wait_s=5.0)['ok']
    avg = s.frame_stats()['avg_c']
    tid = s.add_tool('spot', 48, 48)['id']
    s.set_alarm(tid, enabled=True, above_c=avg + 10)
    s.frame_stats()
    assert s.alarm_events()['events'] == []         # not tripped yet
    assert s.set_alarm(tid, above_c=avg - 10)['ok']
    s.frame_stats()                                 # advances alarm state
    evs = s.alarm_events()['events']
    assert [e['event'] for e in evs] == ['fire'], evs
    assert evs[0]['tool'] == tid and evs[0]['above'] is True
    assert s.alarm_events()['events'] == []         # drained
    s.set_alarm(tid, above_c=avg + 10)
    s.frame_stats()
    evs = s.alarm_events()['events']
    assert [e['event'] for e in evs] == ['clear'], evs
    # globals persist + validate
    g = s.set_alarm_globals(retrigger=5.0)
    assert g['ok'] and g['retrigger_s'] == 5.0
    assert not s.set_alarm_globals(retrigger=-1)['ok']
    assert s.set_alarm(tid, retrigger_s=-1)['ok'] is False
    s.disconnect()
    print('ok  alarms: fire/clear events, drain, globals validation')


def test_presets():
    s = uniform_session()
    assert s.connect(wait_s=5.0)['ok']
    s.add_tool('spot', 20, 20)
    s.add_tool('box', 40, 40)
    assert s.save_preset('panel')['tools'] == 2
    assert not s.save_preset('')['ok']
    assert s.list_presets()['presets'] == ['panel']
    assert s.clear_tools()['ok']
    assert s.read_table()['rows'] == []
    assert s.apply_preset('panel')['tools'] == 2
    assert s.delete_preset('panel')['ok']
    assert s.list_presets()['presets'] == []
    assert not s.apply_preset('nope')['ok']
    s.disconnect()
    print('ok  presets: save/apply/delete round-trip via prefs')


def test_capture_and_review():
    """M3: save_jpg / save_radiometric_jpg / record / gallery / read_save."""
    import radiometric_io
    tmp = tempfile.mkdtemp(prefix='thgmini_cap_')
    pp = os.path.join(tmp, 'prefs.json')
    with open(pp, 'w') as f:
        json.dump({'outdir': tmp}, f)
    s = make_session(prefs_path=pp)
    assert s.connect(wait_s=5.0)['ok']

    r = s.save_jpg()
    assert r['ok'] and os.path.exists(r['path'])
    jpg_path = r['path']
    r = s.save_radiometric_jpg()
    assert r['ok'] and os.path.exists(r['path'])
    rad_path = r['path']
    assert r['meta']['calib'] == 'display' and r['meta']['annotations'] == []
    # lossless: the stored plane is the live raw gray plane, byte for byte
    plane, meta = radiometric_io.decode(rad_path)
    assert np.array_equal(plane, s.last_gray)
    assert meta['slope'] == r['meta']['slope']
    # T_from reproduces the live calibration
    T = radiometric_io.T_from(plane, meta)
    assert abs(float(T.max()) - float(s._T.max())) < 1e-6

    # recording: ffmpeg pipe, one frame per live frame
    r = s.record_start()
    assert r['ok'] and r['path'].endswith('.mp4')
    assert not s.record_start()['ok']              # double start rejected
    time.sleep(0.7)
    s.frame_stats()                                # pump the plane cache
    r = s.record_stop()
    assert r['ok'] and r['frames'] >= 1 and os.path.exists(r['path'])
    assert not s.record_stop()['ok']               # double stop rejected

    ls = s.list_saves()
    names = [e['name'] for e in ls['saves']]
    assert os.path.basename(jpg_path) in names
    assert os.path.basename(rad_path) in names
    rad_entries = [e for e in ls['saves'] if e['radiometric']]
    assert len(rad_entries) == 1                   # probe flags only the rad one

    # tools over the stored plane (re-analysis without the camera)
    s.add_tool('spot', 20, 20)
    rs = s.read_save(os.path.basename(rad_path))
    assert rs['radiometric'] and rs['stats']['max_c'] >= rs['stats']['min_c']
    assert len(rs['tools']) == 1 and rs['tools'][0]['value_c'] is not None
    rs2 = s.read_save(os.path.basename(jpg_path))
    assert rs2['radiometric'] is False and rs2['size'] > 0
    assert not s.read_save('nope.jpg')['ok']
    s.disconnect()
    print('ok  capture: jpg/rad save, record, gallery, read_save re-analysis')


def test_m4_extras():
    """M4: scenes/materials/annotation + resources + prompts."""
    import radiometric_io
    tmp = tempfile.mkdtemp(prefix='thgmini_m4_')
    pp = os.path.join(tmp, 'prefs.json')
    with open(pp, 'w') as f:
        json.dump({'outdir': tmp}, f)
    s = make_session(prefs_path=pp)
    assert s.connect(wait_s=5.0)['ok']

    # scenes
    assert s.list_scenes()['scenes'] == ['electrical', 'general', 'hvac',
                                         'mechanical', 'moisture']
    r = s.apply_scene('electrical')
    assert r['ok'] and s.palette == 'ironbow' and s.eps == 0.95
    assert not s.apply_scene('nope')['ok']
    r = s.apply_scene('mechanical')
    assert r['ok'] and not s.autoscale and s.lo == 10.0 and s.hi == 60.0

    # materials
    assert 'skin' in s.list_materials()['materials']
    r = s.set_material('skin')
    assert r['ok'] and s.eps == 0.98
    assert not s.set_material('unobtainium')['ok']

    # annotation: baked + stored in the radiometric meta
    r = s.set_annotation('hot connector L1')
    assert r['ok'] and r['annotation'] == 'hot connector L1'
    rad = s.save_radiometric_jpg()['path']
    plain = s.save_jpg()['path']
    assert os.path.exists(plain)
    _, meta = radiometric_io.decode(rad)
    assert meta['annotations'] == [{'kind': 'text',
                                    'text': 'hot connector L1'}]
    assert s.set_annotation('')['ok'] and s.annotation is None
    s.disconnect()

    # resources + prompts through the server registry
    srv = create_server(make_session())
    res = asyncio.run(srv.read_resource('thgmini://status'))
    assert json.loads(res[0].content)['ok'] is True
    res = asyncio.run(srv.read_resource('thgmini://calibration'))
    assert 'eps' in json.loads(res[0].content)
    names = [p.name for p in asyncio.run(srv.list_prompts())]
    assert {'inspect_electrical_panel', 'inspect_hvac_vent',
            'moisture_scan'} <= set(names)
    pr = asyncio.run(srv.get_prompt('inspect_electrical_panel', {}))
    assert 'camera_connect' in pr.messages[0].content.text
    rnames = [r.uri for r in asyncio.run(srv.list_resources())]
    assert {'thgmini://status', 'thgmini://tools',
            'thgmini://calibration'} <= set(rnames)
    print('ok  m4: scenes/materials/annotation + resources + prompts')


if __name__ == '__main__':
    test_camera_list()
    test_connect_status_disconnect()
    test_connect_no_camera()
    test_set_mode()
    test_mcp_server_tools()
    test_set_calibration()
    test_calib_layer_and_units()
    test_anchor()
    test_set_display()
    test_snapshot()
    test_sampling()
    test_tools_and_table()
    test_alarms()
    test_presets()
    test_capture_and_review()
    test_m4_extras()
    print('ALL MCP TESTS PASS')
