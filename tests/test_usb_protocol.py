#!/usr/bin/env python3
"""Hardware-free tests for usb_protocol.py (GW192A mode-switch probe blob).

Run:  python3 tests/test_usb_protocol.py
Covers: mode-indicator parse/build, the read-modify-write ``set_mode``, the UVC
control-addressing constants, and golden probe blobs captured from the live
GW192A (37b4:0102, 2026-12-23).  No camera, no USB required.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import usb_protocol as up  # noqa: E402

# Golden probe blobs captured from the live GW192A.  They differ ONLY in bytes
# [2:4] (the mode indicator); the rest is device state.
RADIO_BLOB = bytes.fromhex(
    '01000103801a060000000000000000000000c8ef0000d00700000000000003010001')
VIDEO_BLOB = bytes.fromhex(
    '01000202801a060000000000000000000000c8ef0000d00700000000000003010001')


def test_golden_blob_shape():
    assert len(RADIO_BLOB) == up.BLOB_LEN, len(RADIO_BLOB)
    assert len(VIDEO_BLOB) == up.BLOB_LEN, len(VIDEO_BLOB)
    # the two blobs must differ ONLY inside the mode-indicator window
    diff = [i for i in range(len(RADIO_BLOB)) if RADIO_BLOB[i] != VIDEO_BLOB[i]]
    assert diff == [up.MODE_OFF, up.MODE_OFF + 1], diff
    print('ok  golden blobs: 34 B, differ only in bytes [2:4]')


def test_mode_indicator():
    assert up.mode_indicator('radiometric') == bytes.fromhex('0103')
    assert up.mode_indicator('video') == bytes.fromhex('0202')
    for bad in ('bogus', '', 'RADIO', None, 0, 1, ('radiometric',)):
        try:
            up.mode_indicator(bad)
        except ValueError:
            pass
        else:
            raise AssertionError('expected ValueError for %r' % (bad,))
    print('ok  mode_indicator: name -> bytes + ValueError on bad input')


def test_parse_mode():
    assert up.parse_mode(RADIO_BLOB) == 'radiometric'
    assert up.parse_mode(VIDEO_BLOB) == 'video'
    # graceful None for empty / None / too-short / unknown-indicator blobs
    assert up.parse_mode(b'') is None
    assert up.parse_mode(None) is None
    assert up.parse_mode(bytes.fromhex('0103')) is None        # 2 B < MODE_OFF+2
    assert up.parse_mode(bytes.fromhex('00000909')) is None    # unknown 09 09
    # works on a bytearray too
    assert up.parse_mode(bytearray(RADIO_BLOB)) == 'radiometric'
    print('ok  parse_mode: blob -> name + graceful None')


def test_set_mode_roundtrip():
    # video -> radiometric and back, via read-modify-write
    assert up.set_mode(VIDEO_BLOB, 'radiometric') == RADIO_BLOB
    assert up.set_mode(RADIO_BLOB, 'video') == VIDEO_BLOB
    # the input blob is never mutated
    orig = bytearray(VIDEO_BLOB)
    up.set_mode(orig, 'radiometric')
    assert orig == bytearray(VIDEO_BLOB), 'set_mode mutated its input'
    # round-trip consistency through parse_mode
    assert up.parse_mode(up.set_mode(VIDEO_BLOB, 'radiometric')) == 'radiometric'
    assert up.parse_mode(up.set_mode(RADIO_BLOB, 'video')) == 'video'
    print('ok  set_mode: read-modify-write round-trip, input untouched')


def test_set_mode_errors():
    for bad_mode in ('bogus', '', None):
        try:
            up.set_mode(RADIO_BLOB, bad_mode)
        except ValueError:
            pass
        else:
            raise AssertionError('expected ValueError for mode %r' % (bad_mode,))
    for short in (b'', bytes.fromhex('0103')):   # < MODE_OFF + 2 bytes
        try:
            up.set_mode(short, 'radiometric')
        except ValueError:
            pass
        else:
            raise AssertionError('expected ValueError for short blob %r' % (short,))
    print('ok  set_mode: ValueError on bad mode / short blob')


def test_uvc_addressing():
    # constants must match the recipe verified on the live camera
    assert up.BM_REQ_IN == 0xA1 and up.BM_REQ_OUT == 0x21
    assert up.BREQ_GET_CUR == 0x81 and up.BREQ_SET_CUR == 0x01
    assert up.W_VALUE == 0x0100 and up.W_INDEX == 1
    assert up.GET_LEN == 48 and up.BLOB_LEN == 34 and up.MODE_OFF == 2
    print('ok  UVC addressing constants match the live recipe')


def main():
    test_golden_blob_shape()
    test_mode_indicator()
    test_parse_mode()
    test_set_mode_roundtrip()
    test_set_mode_errors()
    test_uvc_addressing()
    print('ALL USB_PROTOCOL TESTS PASS')


if __name__ == '__main__':
    main()
