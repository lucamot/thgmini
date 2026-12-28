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


def make_session(n_frames=3):
    stream = b''.join(build_frame(gray_plane(s).tobytes())
                      for s in range(n_frames))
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


if __name__ == '__main__':
    test_camera_list()
    test_connect_status_disconnect()
    test_connect_no_camera()
    test_set_mode()
    test_mcp_server_tools()
    print('ALL MCP TESTS PASS')
