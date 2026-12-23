#!/usr/bin/env python3
"""Hardware-free tests for the devices.py thermometry-mode helpers.

Run:  python3 tests/test_devices_mode.py
Covers: get_thermometry_mode / set_thermometry_mode against a mock device that
records ctrl_transfer calls — no camera, no USB, no pyusb required.  Golden
probe blobs are the ones captured from the live GW192A (37b4:0102).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import usb_protocol as up   # noqa: E402
import devices as D         # noqa: E402

# Golden probe blobs captured from the live GW192A; identical except [2:4].
RADIO_BLOB = bytes.fromhex(
    '01000103801a060000000000000000000000c8ef0000d00700000000000003010001')
VIDEO_BLOB = bytes.fromhex(
    '01000202801a060000000000000000000000c8ef0000d00700000000000003010001')


class MockDev:
    """Records ctrl_transfer calls; returns/raises as configured."""

    def __init__(self, blob=None, get_exc=None, set_exc=None):
        self.blob = blob                 # payload returned by GET_CUR
        self.get_exc = get_exc           # exception to raise on GET_CUR
        self.set_exc = set_exc           # exception to raise on SET_CUR
        self.calls = []                  # (bmReqType, bRequest, wValue, wIndex, data)
        self.set_payloads = []           # data payloads sent via SET_CUR

    def ctrl_transfer(self, bmRequestType, bRequest, wValue, wIndex,
                      data_or_wLength, timeout=None):
        data = (bytes(data_or_wLength)
                if isinstance(data_or_wLength, (bytes, bytearray))
                else data_or_wLength)
        self.calls.append((bmRequestType, bRequest, wValue, wIndex, data))
        if bRequest == up.BREQ_GET_CUR:
            if self.get_exc is not None:
                raise self.get_exc
            return self.blob
        if bRequest == up.BREQ_SET_CUR:
            if self.set_exc is not None:
                raise self.set_exc
            self.set_payloads.append(bytes(data_or_wLength))
            return len(data_or_wLength)
        raise AssertionError('unexpected bRequest 0x%02x' % bRequest)


def test_get_mode():
    assert D.get_thermometry_mode(MockDev(blob=RADIO_BLOB)) == 'radiometric'
    assert D.get_thermometry_mode(MockDev(blob=VIDEO_BLOB)) == 'video'
    # correct UVC addressing on the GET (unit 1, selector 0x01, len 48)
    dev = MockDev(blob=RADIO_BLOB)
    D.get_thermometry_mode(dev)
    assert dev.calls[0] == (up.BM_REQ_IN, up.BREQ_GET_CUR, up.W_VALUE,
                            up.W_INDEX, up.GET_LEN), dev.calls[0]
    print('ok  get_thermometry_mode: decodes mode + correct GET addressing')


def test_get_mode_graceful_none():
    # undecodable / too-short / unknown-indicator blobs -> None
    assert D.get_thermometry_mode(MockDev(blob=b'')) is None
    assert D.get_thermometry_mode(MockDev(blob=bytes.fromhex('0103'))) is None
    assert D.get_thermometry_mode(
        MockDev(blob=b'\x01\x00\x09\x09' + b'\x00' * 30)) is None
    # device errors (EBUSY / timeout / stall) -> None, never raise
    for exc in (OSError(16, 'Resource busy'), TimeoutError('timed out'),
                Exception('pipe stall')):
        assert D.get_thermometry_mode(MockDev(get_exc=exc)) is None
    print('ok  get_thermometry_mode: graceful None on bad blob / device error')


def test_set_mode():
    # video -> radiometric: GET first, then SET with [2:4] replaced
    dev = MockDev(blob=VIDEO_BLOB)
    assert D.set_thermometry_mode(dev, 'radiometric') is True
    assert len(dev.set_payloads) == 1
    assert dev.set_payloads[0] == RADIO_BLOB
    assert dev.calls[0][1] == up.BREQ_GET_CUR          # read-modify-write
    bmt, breq, wv, wi, _ = dev.calls[1]                # the SET
    assert (bmt, breq, wv, wi) == (up.BM_REQ_OUT, up.BREQ_SET_CUR,
                                   up.W_VALUE, up.W_INDEX), dev.calls[1]
    # radiometric -> video
    dev = MockDev(blob=RADIO_BLOB)
    assert D.set_thermometry_mode(dev, 'video') is True
    assert dev.set_payloads[0] == VIDEO_BLOB
    print('ok  set_thermometry_mode: read-modify-write + correct SET addressing')


def test_set_mode_preserves_rest_of_blob():
    dev = MockDev(blob=VIDEO_BLOB)
    D.set_thermometry_mode(dev, 'radiometric')
    written = dev.set_payloads[0]
    assert len(written) == len(VIDEO_BLOB)
    diff = [i for i in range(len(written)) if written[i] != VIDEO_BLOB[i]]
    assert diff == [up.MODE_OFF, up.MODE_OFF + 1], diff
    print('ok  set_thermometry_mode: only bytes [2:4] change')


def test_set_mode_device_errors():
    # GET fails -> False, and no SET is attempted
    dev = MockDev(blob=RADIO_BLOB, get_exc=OSError(16, 'Resource busy'))
    assert D.set_thermometry_mode(dev, 'radiometric') is False
    assert dev.set_payloads == []
    # SET fails -> False, never raises
    dev = MockDev(blob=RADIO_BLOB, set_exc=TimeoutError('timed out'))
    assert D.set_thermometry_mode(dev, 'video') is False
    print('ok  set_thermometry_mode: False on device error, never raises')


def test_set_mode_bad_name_fail_fast():
    # unknown mode name -> ValueError before any device interaction
    dev = MockDev(blob=RADIO_BLOB)
    try:
        D.set_thermometry_mode(dev, 'bogus')
    except ValueError:
        pass
    else:
        raise AssertionError('expected ValueError for bad mode name')
    assert dev.calls == [], 'bad mode must fail before touching the device'
    print('ok  set_thermometry_mode: ValueError on bad name, fail-fast')


def main():
    test_get_mode()
    test_get_mode_graceful_none()
    test_set_mode()
    test_set_mode_preserves_rest_of_blob()
    test_set_mode_device_errors()
    test_set_mode_bad_name_fail_fast()
    print('ALL DEVICES-MODE TESTS PASS')


if __name__ == '__main__':
    main()