"""Device profiles for vendor-thermal USB cameras of the GOYOJO/THG family.

A profile describes everything thgmini (or tools/probe_device.py) needs to
talk to a camera model: USB ids, the vendor bulk interface/endpoint, the bulk
frame geometry and where the radiometric gray plane lives inside it, plus the
calibration layers measured for that model.

Adding a model you don't own?  See docs/DEVICES.md — run
tools/probe_device.py on the hardware, fill in the fields, send a PR.
"""
from dataclasses import dataclass, field

from usb_protocol import (BM_REQ_IN, BM_REQ_OUT, BREQ_GET_CUR, BREQ_SET_CUR,
                          W_VALUE, W_INDEX, GET_LEN, mode_indicator,
                          parse_mode, set_mode)


@dataclass(frozen=True)
class DeviceProfile:
    name: str
    vid: int
    pid: int
    iface: int = 1                 # vendor interface to claim
    bulk_ep: int = 0x81            # bulk-IN endpoint of that interface
    frame_size: int = 67724        # bytes per radiometric frame (payload layout)
    plane_off: int = 0             # offset of the gray plane in the frame payload
    plane_shape: tuple = (96, 96)  # (rows, cols) of the radiometric plane
    plane_dtype: str = '<u2'       # little-endian u16 gray counts
    uvc_rows: tuple = (144, 240)   # rows of the UVC 322x192 frame holding the
                                   # colorized main image (AVFoundation path)
    calib: dict = field(default_factory=dict)   # {'display': (slope, baseGray),
                                                #  'record': (slope, baseGray)}
    notes: str = ''


GW192A = DeviceProfile(
    name='GW192A', vid=0x37B4, pid=0x0102,
    calib={'display': (2.88085e6, 5351.69),
           'record': (2.30215e6, 5465.85)},
    notes=('96x96 u16 plane at payload offset 0; bulk transfers of 1002 B '
           '(2-B header 02 81 + 1000 B); UVC main image rows 144-239 of the '
           '322x192 2vuy frame; per-unit serial carried in string '
           'descriptor 3.'),
)

PROFILES = [GW192A]


def by_ids(vid, pid):
    """(profile, exact) for a USB id pair; exact=False when unknown."""
    for p in PROFILES:
        if (p.vid, p.pid) == (vid, pid):
            return p, True
    return None, False


def _has_vendor_iface(dev):
    """True if any configuration exposes a video-control-class interface with
    subclass 0x02 (the vendor/bulk interface signature of this camera family)."""
    try:
        for cfg in dev:
            for itf in cfg:
                if (itf.bInterfaceClass == 0x0e and
                        itf.bInterfaceSubClass == 0x02):
                    return True
    except Exception:
        pass
    return False


def find(usb):
    """Locate a supported camera on the bus.

    Returns (device, profile, exact).  Unknown devices that still expose the
    vendor-interface signature get the first profile's layout as a *guess*
    (exact=False) so the app can try them and say so.
    """
    for p in PROFILES:
        d = usb.core.find(idVendor=p.vid, idProduct=p.pid)
        if d is not None:
            return d, p, True
    for d in usb.core.find(find_all=True):
        if _has_vendor_iface(d):
            return d, PROFILES[0], False
    return None, None, False


def id_text(profile, vid, pid, exact=True, serial=None):
    """Human-readable camera identifier for the UI."""
    s = f'{profile.name if profile else "unknown camera"} · {vid:04x}:{pid:04x}'
    if not exact:
        s += ' — layout guessed'
    if serial:
        s += f' · sn {serial}'
    return s


def read_ids(dev):
    """(vid, pid, serial) best-effort; serial may raise if not permitted."""
    vid, pid = dev.idVendor, dev.idProduct
    try:
        serial = dev.serial_number
    except Exception:
        serial = None
    return vid, pid, serial


# --- thermometry-mode control (GW192A-class, 37b4:0102) --------------------
# The camera streams either a raw radiometric plane (what thgmini wants) or
# 8-bit UVC video.  The mode lives in a UVC vendor probe blob on extension
# unit 1 (selector 0x01): bytes [2:4] are the mode indicator (01 03 =
# radiometric, 02 02 = video).  Switching is a plain read-modify-write of
# those two bytes via SET_CUR — no ISUSB framing, no login.  See
# docs/USB_PROTOCOL_RE.md and docs/MODE_SWITCH_PLAN.md.
#
# These helpers assume the device is already accessible (uvcvideo detached,
# vendor interface claimed) — see Live._connect_direct in thgmini.py.  They
# never raise on device errors: get returns None, set returns False, so the
# caller can fail through and keep streaming whatever mode the camera is in.

def get_thermometry_mode(dev, timeout=1000):
    """'radiometric' / 'video', or None if the blob can't be read or decoded.

    Reads the vendor probe blob (GET_CUR, extension unit 1, selector 0x01) and
    decodes the mode indicator at bytes [2:4].  Device stalls / EBUSY /
    timeouts all come back as None — this never raises.
    """
    try:
        blob = dev.ctrl_transfer(BM_REQ_IN, BREQ_GET_CUR, W_VALUE, W_INDEX,
                                 GET_LEN, timeout=timeout)
        return parse_mode(bytes(blob))
    except Exception:
        return None


def set_thermometry_mode(dev, mode, timeout=1000):
    """Switch the camera to `mode` ('radiometric' or 'video'); True on ack.

    Read-modify-write: GET the current probe blob, replace the mode indicator
    (bytes [2:4]), SET_CUR it back.  Returns False on any device error
    (EBUSY, timeout, re-enumeration) — never raises for those.  An unknown
    `mode` name is a programming error and raises ValueError up front.

    Note: on some firmware the 'video' write re-enumerates the device; the
    'radiometric' write is clean.  Re-find/re-claim afterwards if needed.
    """
    mode_indicator(mode)          # fail fast (ValueError) on an unknown name
    try:
        blob = dev.ctrl_transfer(BM_REQ_IN, BREQ_GET_CUR, W_VALUE, W_INDEX,
                                 GET_LEN, timeout=timeout)
        new_blob = set_mode(bytes(blob), mode)
        dev.ctrl_transfer(BM_REQ_OUT, BREQ_SET_CUR, W_VALUE, W_INDEX,
                          new_blob, timeout=timeout)
        return True
    except Exception:
        return False