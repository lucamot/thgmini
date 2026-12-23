#!/usr/bin/env python3
"""usb_protocol.py — pure helpers for the GW192A thermometry-mode control.

The GW192A (37b4:0102) exposes its UVC-video <-> radiometric switch as a plain
UVC vendor control transfer against extension unit 1.  No ISUSB framing, no
login, no AES are involved (see docs/USB_PROTOCOL_RE.md and docs/HANDOVER.md,
2026-12-23 empirical probing).

Control surface — a 34-byte "probe blob"::

    read:  dev.ctrl_transfer(0xA1, 0x81, 0x0100, 1, 48)    -> 34-byte blob
    write: dev.ctrl_transfer(0x21, 0x01, 0x0100, 1, blob)  -> ack

Bytes [2:4] of the blob are the mode indicator::

    01 03   radiometric   (raw 96x96 thermal plane; what thgmini wants)
    02 02   video         (UVC YUY2/NV12 stream)

The radiometric and video blobs are byte-identical except for [2:4], so a mode
change is a read-modify-write of those two bytes — device-agnostic, no
hardcoded blobs required.

Notes:
  * ``wIndex`` high byte is ignored by the firmware (0x0001 == 0x0101); the
    unit byte 0x0a from earlier handover notes returns "Entity not found".
  * Writing the *video* indicator re-enumerates the device; the *radiometric*
    write is clean.  thgmini only ever needs the radiometric direction.
  * ep0 control transfers are blocked (EBUSY) while uvcvideo is bound; the
    caller must detach the kernel driver first (see devices.py / HANDOVER).

This module is pure (bytes in / bytes out; no pyusb, no tkinter) so it is
offline-testable — see tests/test_usb_protocol.py.
"""

# --- UVC vendor control-transfer addressing (single source of truth) ---------
BM_REQ_OUT = 0x21   # host -> device, vendor, interface
BM_REQ_IN = 0xA1    # device -> host, vendor, interface
BREQ_SET_CUR = 0x01
BREQ_GET_CUR = 0x81
W_VALUE = 0x0100    # selector 0x01 in the high byte
W_INDEX = 1         # extension unit 1 (firmware ignores the high byte)
GET_LEN = 48        # wLength for GET_CUR; the device returns 34 bytes

# --- probe blob layout --------------------------------------------------------
BLOB_LEN = 34       # bytes returned by GET_CUR
MODE_OFF = 2        # mode indicator occupies blob[MODE_OFF:MODE_OFF + 2]

MODE_RADIOMETRIC = bytes.fromhex('0103')
MODE_VIDEO = bytes.fromhex('0202')

#: Valid thermometry mode names.
MODES = ('radiometric', 'video')

_INDICATOR_TO_MODE = {MODE_RADIOMETRIC: 'radiometric', MODE_VIDEO: 'video'}
_MODE_TO_INDICATOR = {v: k for k, v in _INDICATOR_TO_MODE.items()}


def mode_indicator(mode):
    """Return the 2-byte blob indicator for ``mode`` ('radiometric'/'video').

    Raises ``ValueError`` for an unknown mode name.
    """
    try:
        return _MODE_TO_INDICATOR[mode]
    except KeyError:
        raise ValueError('unknown thermometry mode %r (expected one of %s)'
                         % (mode, ', '.join(MODES)))


def parse_mode(blob):
    """Return the mode name encoded in ``blob`` bytes [2:4], or ``None``.

    ``None`` is returned for ``None``/too-short blobs and for unrecognised
    indicators, so callers can treat "unknown" gracefully instead of raising.
    """
    if not blob or len(blob) < MODE_OFF + 2:
        return None
    return _INDICATOR_TO_MODE.get(bytes(blob[MODE_OFF:MODE_OFF + 2]))


def set_mode(blob, mode):
    """Return a copy of ``blob`` with bytes [2:4] set to ``mode``'s indicator.

    This is the read-modify-write used to switch the camera: GET the current
    blob, ``set_mode(blob, 'radiometric')``, SET the result.  Raises
    ``ValueError`` for an unknown mode or a blob too short to hold an
    indicator.  The input blob is never mutated.
    """
    indicator = mode_indicator(mode)          # validates the mode first
    if not blob or len(blob) < MODE_OFF + 2:
        raise ValueError('probe blob too short to hold a mode indicator')
    out = bytearray(blob)
    out[MODE_OFF:MODE_OFF + 2] = indicator
    return bytes(out)
