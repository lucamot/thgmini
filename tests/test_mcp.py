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


def make_session(n_frames=3, plane=None):
    if plane is None:
        plane = gray_plane()
    stream = b''.join(build_frame(plane.tobytes()) for _ in range(n_frames))
    return Session(usb=FakeUSB([FakeDev(stream)]),
                   prefs_path='/tmp/thgmini_mcp_test_prefs.json')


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
    print('ALL MCP TESTS PASS')
