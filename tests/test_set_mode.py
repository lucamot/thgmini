#!/usr/bin/env python3
"""Offline tests for Live._set_mode (src/thgmini.py) — the radiometric mode
switch wired into both connection paths.  A stateful mock device records the
control transfers and flips its mode blob on SET (simulating the camera
accepting a mode change), so no camera / pyusb hardware is needed.  tkinter is
import-safe headless, so thgmini.Live can be driven directly.

Run:  python3 tests/test_set_mode.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import usb_protocol as up
import thgmini

# Golden blobs captured from the live GW192A; differ only in bytes [2:4].
RADIO_BLOB = bytes.fromhex(
    '01000103801a060000000000000000000000c8ef0000d00700000000000003010001')
VIDEO_BLOB = bytes.fromhex(
    '01000202801a060000000000000000000000c8ef0000d00700000000000003010001')
assert len(RADIO_BLOB) == len(VIDEO_BLOB) == up.BLOB_LEN
assert up.parse_mode(RADIO_BLOB) == 'radiometric'
assert up.parse_mode(VIDEO_BLOB) == 'video'


class ModeMockDev:
    """Stateful mock: GET_CUR returns the current mode blob; SET_CUR applies
    the written blob (so a later GET reflects the new mode)."""

    def __init__(self, mode):
        self.blob = RADIO_BLOB if mode == 'radiometric' else VIDEO_BLOB
        self.sets = []          # list of (bmRequestType, bRequest, wValue, wIndex, payload, timeout)
        self.gets = 0

    def ctrl_transfer(self, bmRequestType, bRequest, wValue, wIndex,
                      data_or_len, timeout=1000):
        if bRequest == up.BREQ_GET_CUR:                 # 0x81 GET
            self.gets += 1
            return bytes(self.blob)
        if bRequest == up.BREQ_SET_CUR:                 # 0x01 SET
            self.sets.append((bmRequestType, bRequest, wValue, wIndex,
                              bytes(data_or_len), timeout))
            self.blob = bytes(data_or_len)[:up.BLOB_LEN]   # apply the write
            return len(data_or_len)
        raise AssertionError(f'unexpected bRequest {bRequest:#04x}')


def make_live(log):
    # Live(out, status, on_done=None); _set_mode only needs status (logging).
    return thgmini.Live(out=[], status=log.append, on_done=None)


def test_noop_if_already_radiometric():
    dev = ModeMockDev('radiometric')
    log = []
    live = make_live(log)
    ok = live._set_mode(dev)
    assert ok is True, f'expected True, got {ok!r}'
    assert dev.sets == [], f'no writes expected, got {dev.sets}'
    assert up.parse_mode(dev.blob) == 'radiometric'
    assert not any('switched' in m for m in log), f'unexpected log {log}'
    print('ok  _set_mode: no-op read when already radiometric')


def test_switches_from_video():
    dev = ModeMockDev('video')
    log = []
    live = make_live(log)
    ok = live._set_mode(dev)
    assert ok is True, f'expected True, got {ok!r}'
    assert len(dev.sets) >= 1, 'expected at least one SET'
    bmrt, breq, wv, wi, payload, to = dev.sets[0]
    assert (bmrt, breq, wv, wi) == (up.BM_REQ_OUT, up.BREQ_SET_CUR,
                                    up.W_VALUE, up.W_INDEX), \
        f'unexpected addressing {(bmrt, breq, wv, wi)}'
    assert up.parse_mode(payload) == 'radiometric', 'written blob not radiometric'
    assert up.parse_mode(dev.blob) == 'radiometric', 'device blob not updated'
    assert any('radiometric' in m for m in log), f'expected switch log, got {log}'
    print('ok  _set_mode: switches video -> radiometric + verifies')


def test_only_indicator_bytes_change():
    dev = ModeMockDev('video')
    live = make_live([])
    live._set_mode(dev)
    payload = dev.sets[0][4]
    # read-modify-write of the video blob, indicator bytes [2:4] only
    assert payload == up.set_mode(VIDEO_BLOB, 'radiometric')
    diff = [i for i in range(len(payload)) if payload[i] != VIDEO_BLOB[i]]
    assert diff == [up.MODE_OFF, up.MODE_OFF + 1], f'unexpected diff {diff}'
    print('ok  _set_mode: only mode-indicator bytes [2:4] change')


def test_fail_through_when_device_rejects_write():
    class RejectingDev(ModeMockDev):
        def ctrl_transfer(self, *a, **k):
            if a[1] == up.BREQ_SET_CUR:
                raise OSError('EBUSY')          # device refuses the write
            return super().ctrl_transfer(*a, **k)

    dev = RejectingDev('video')
    log = []
    live = make_live(log)
    ok = live._set_mode(dev)                    # must NOT raise
    assert ok is False, f'expected False (fail-through), got {ok!r}'
    assert any('reading anyway' in m for m in log), f'expected fail-through log, got {log}'
    print('ok  _set_mode: fail-through when device rejects the write')


def test_does_not_raise_on_undecodable_blob():
    class GarbageDev(ModeMockDev):
        def ctrl_transfer(self, bmRequestType, bRequest, wValue, wIndex,
                          data_or_len, timeout=1000):
            if bRequest == up.BREQ_GET_CUR:
                return b'\xff' * up.BLOB_LEN    # undecodable -> parse_mode None
            raise OSError('nope')

    dev = GarbageDev('video')
    live = make_live([])
    ok = live._set_mode(dev)                    # must NOT raise
    assert ok is False, f'expected False, got {ok!r}'
    print('ok  _set_mode: no raise on undecodable probe blob')


def test_no_raise_on_unexpected_exception():
    class ExplodingDev(ModeMockDev):
        def ctrl_transfer(self, *a, **k):
            raise RuntimeError('unexpected')    # neither USBError nor ValueError

    dev = ExplodingDev('video')
    live = make_live([])
    ok = live._set_mode(dev)                    # must NOT raise
    assert ok is False, f'expected False, got {ok!r}'
    print('ok  _set_mode: no raise on unexpected device exception')


def main():
    for fn in (test_noop_if_already_radiometric,
               test_switches_from_video,
               test_only_indicator_bytes_change,
               test_fail_through_when_device_rejects_write,
               test_does_not_raise_on_undecodable_blob,
               test_no_raise_on_unexpected_exception):
        fn()
    print('ALL SET-MODE TESTS PASS')


if __name__ == '__main__':
    main()