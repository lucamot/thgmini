#!/usr/bin/env python3
"""probe_device.py — descriptor dump + bulk-frame probe for a thermal camera.

Use this on a camera model you want to add to thgmini (docs/DEVICES.md):

  1) plain run:        python3 tools/probe_device.py
     prints VID:PID, interface/endpoint layout, string descriptors and whether
     the device matches a known profile or only the family signature.
  2) with a capture:   python3 tools/probe_device.py --capture-sec 5 --out p.bin
     wins the macOS plug-in race (same as thgmini), reads the vendor bulk
     endpoint and reports the transfer size, frame geometry and gray-plane
     statistics, then prints a ready-to-paste DeviceProfile(...) literal.

macOS note: the camera is owned by UVCAssistant after enumeration, so the
capture path races for interface 1 exactly like thgmini does.  Never kill
UVCAssistant or any system process — that can freeze the machine.
Linux note: interface 1 is free (the kernel UVC driver binds interface 0
only), so the capture path claims it directly — no replug needed.  If the
claim fails with 'Access denied', install udev/60-thgmini.rules (see README)
and replug.
"""
import argparse
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
from devices import PROFILES, by_ids, _has_vendor_iface, id_text  # noqa: E402

import numpy as np  # noqa: E402


def dump_descriptors(usb, dev, profile, exact):
    vid, pid = dev.idVendor, dev.idProduct
    print(f'device {vid:04x}:{pid:04x}')
    try:
        print(f'  product      : {dev.product}')
        print(f'  manufacturer : {dev.manufacturer}')
        print(f'  serial       : {dev.serial_number}')
    except Exception as e:
        print(f'  (string descriptors unreadable: {e!r})')
    for cfg in dev:
        for itf in cfg:
            print(f'  iface {itf.bInterfaceNumber}: class {itf.bInterfaceClass:#04x} '
                  f'sub {itf.bInterfaceSubClass:#04x} proto {itf.bInterfaceProtocol:#04x}')
    if profile:
        print(f'  match        : {id_text(profile, vid, pid, exact)}')
    else:
        print('  match        : NONE (no profile, no family signature)')


def capture(usb, usbutil, secs, out):
    """Race for the vendor interface, read bulk data, report geometry."""
    t_end = time.time() + 120
    dev = None
    while dev is None and time.time() < t_end:
        for d in usb.core.find(find_all=True):
            if not _has_vendor_iface(d):
                continue
            box = {}

            def attempt(d=d, box=box):
                try:
                    usbutil.claim_interface(d, 1)
                    box['ok'] = d
                except Exception as e:
                    box['err'] = e

            at = threading.Thread(target=attempt, daemon=True)
            at.start()
            at.join(8.0)          # claim can hang forever in IOKit; watchdog it
            if 'ok' in box:
                dev = box['ok']
                break
        if dev is None:
            print('claim failed/hung — replug the camera and retry')
            time.sleep(0.5)
    if dev is None:
        return
    print(f'claimed; reading {secs}s ...')
    buf = bytearray()
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            chunk = dev.read(0x81, 32768, timeout=500)
        except Exception as e:
            print(f'read stopped: {e!r}')
            break
        buf += bytes(chunk)
    data = bytes(buf[:len(buf) // 1002 * 1002])
    if out:
        open(out, 'wb').write(data)
        print(f'saved {len(data)} B to {out}')
    if len(data) < 2002:
        print('too little data to infer geometry')
        return
    pay = b''.join(data[k * 1002 + 2:k * 1002 + 1002]
                   for k in range(len(data) // 1002))
    print(f'transfer size  : 1002 B (2-B header + 1000-B payload)')
    # infer frame size: gray plane repeats every frame_size bytes; test the
    # known family size first, then scan
    for fs in (67724,) + tuple(range(10000, 200001, 1000)):
        n = len(pay) // fs
        if n < 2:
            continue
        ok = all(3000 < float(np.frombuffer(pay[i * fs:i * fs + 18432], '<u2').mean()) < 7000
                 for i in range(n))
        if ok:
            print(f'frame size     : {fs} B  ({n} frames in capture)')
            g = np.frombuffer(pay[:18432], '<u2')
            print(f'plane (96x96)  : min {g.min()} max {g.max()} mean {g.mean():.1f}')
            print('draft profile  :')
            print(f"    DeviceProfile(name='<model>', vid={dev.idVendor:#06x}, "
                  f"pid={dev.idProduct:#06x}, frame_size={fs},")
            print('                 plane_shape=(96, 96), '
                  "calib={'display': (...), 'record': (...)}, notes=...)")
            return
    print('no family-like frame size found; inspect the capture manually')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--capture-sec', type=float, default=0)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    import usb.core, usb.util
    devs = list(usb.core.find(find_all=True))
    if not devs:
        print('no USB devices visible')
        return
    for d in devs:
        prof, exact = by_ids(d.idVendor, d.idProduct)
        sig = prof is None and _has_vendor_iface(d)
        if prof or sig:
            dump_descriptors(usb, d, prof or PROFILES[0], exact or not sig)
    if a.capture_sec > 0:
        capture(usb, usb.util, a.capture_sec, a.out)


if __name__ == '__main__':
    main()