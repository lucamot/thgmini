#!/usr/bin/env python3
"""Watch the GW192A BOOT: wait for an unplug, then capture from t=0.

The camera re-enumerates (0106 "Thermal Imager" -> 0102 "Camera").  This
listener (1) waits until the camera is UNPLUGGED, (2) waits for it to come
back, and (3) claims interface 1 the instant it enumerates and records a
timestamped timeline of the bulk stream.  That shows whether the camera comes
up RADIOMETRIC (02 81-framed gray plane, mean 3000-7000) at boot and/or
switches to VIDEO (continuous ~346 KB/s, non-gray payload) afterwards.

It tolerates the 0106 -> 0102 re-enumeration mid-capture and restarts the
timeline when the device address changes.

Run it, then UNPLUG the camera, wait ~3 s, REPLUG:

    .venv/bin/python tools/boot_listener.py            # 240 s window
    .venv/bin/python tools/boot_listener.py 600        # longer

Pure stdlib + pyusb + numpy.  No GUI, no root.
"""
import sys
import time

sys.path.insert(0, "src")

import usb
import usb.util
import numpy as np

import thgmini as m  # noqa: E402

VID = 0x37B4
POLL = 0.02           # enumeration poll interval (s)
ANALYZE_EVERY = 0.25  # gray-plane probe interval (s)
CAPTURE_SECS = 25.0   # keep capturing this long after a successful claim
FIRST_BYTES = 192     # dump the very first payload bytes we receive


def now():
    return time.time()


def log(msg):
    print("[%9.3f] %s" % (now() % 10000, msg), flush=True)


def find_dev():
    try:
        for d in usb.core.find(find_all=True, idVendor=VID):
            return d
    except usb.core.USBError:
        pass
    return None


def classify(pay):
    if len(pay) < m.PLANE:
        return "short(%d)" % len(pay)
    g = m.plane_of(bytes(pay[:m.PLANE]))
    if g is not None:
        return "RADIOMETRIC plane mean=%.0f min=%d max=%d" % (
            g.mean(), g.min(), g.max())
    u = np.frombuffer(bytes(pay[:m.PLANE]), "<u2")
    return "video-ish u16 mean=%.0f min=%d max=%d" % (u.mean(), u.min(), u.max())


def wait_until_gone(window):
    t_end = now() + window
    log("phase 1: waiting for the camera to be UNPLUGGED ...")
    while now() < t_end:
        if find_dev() is None:
            log("camera is GONE (unplugged).")
            return True
        time.sleep(POLL)
    log("camera was never unplugged within the window.")
    return False


def capture_boot():
    """Claim iface 1 as soon as the device enumerates; tolerate re-enumeration."""
    t_end = now() + 300          # overall budget for the capture phase
    dev = None
    dev_addr = None
    t_boot = None
    first_dumped = False
    bucket_t = None
    bucket_n = 0
    next_analyze = 0
    buf = bytearray()
    total = 0
    capture_end = None

    while now() < t_end:
        d = find_dev()
        if d is None:
            if dev is not None:
                log("device went away (re-enumerating 0106->0102?)")
                try:
                    usb.util.dispose_resources(dev)
                except usb.core.USBError:
                    pass
                dev = None
                dev_addr = None
            time.sleep(POLL)
            continue

        addr = d.address
        if dev is None or addr != dev_addr:
            # (re-)enumerated: claim and start a fresh timeline
            log("enumerated 37b4:%04x addr=%s port=%s — claiming iface 1" % (
                d.idProduct, addr, d.port_number))
            try:
                usb.util.claim_interface(d, 1)
                dev = d
                dev_addr = addr
                t_boot = now()
                first_dumped = False
                buf = bytearray()
                total = 0
                bucket_t = now()
                bucket_n = 0
                next_analyze = now() + ANALYZE_EVERY
                capture_end = t_boot + CAPTURE_SECS
                log("claimed at t=0; capturing %.0f s" % CAPTURE_SECS)
            except usb.core.USBError as e:
                log("claim iface1 failed (%s); will retry" % e)
                dev = None
                time.sleep(0.05)
                continue

        if capture_end is not None and now() > capture_end:
            log("capture window elapsed; %d bytes total" % total)
            if len(buf) >= m.FRAME:
                log("FINAL frame: %s" % classify(bytes(buf[-m.FRAME:])))
            try:
                usb.util.release_interface(dev, 1)
                usb.util.dispose_resources(dev)
            except usb.core.USBError:
                pass
            return

        try:
            chunk = dev.read(0x81, 32768, timeout=200)
        except usb.core.USBTimeoutError:
            chunk = b""
        except usb.core.USBError as e:
            log("read error (%s); device may have re-enumerated" % e)
            try:
                usb.util.dispose_resources(dev)
            except usb.core.USBError:
                pass
            dev = None
            dev_addr = None
            continue

        if chunk:
            if not first_dumped:
                log("FIRST %d bytes: %s" % (
                    min(FIRST_BYTES, len(chunk)),
                    bytes(chunk[:FIRST_BYTES]).hex(" ")))
                first_dumped = True
            buf += chunk
            bucket_n += len(chunk)
            total += len(chunk)

        t = now()
        if bucket_t is not None and t - bucket_t >= 0.5:
            log("  +%.2f s  %7d B / 0.5 s  (%9.0f B/s)" % (
                t - t_boot, bucket_n, bucket_n / (t - bucket_t)))
            bucket_t = t
            bucket_n = 0
        if t >= next_analyze:
            next_analyze = t + ANALYZE_EVERY
            if len(buf) >= m.FRAME:
                log("  +%.2f s  %s" % (t - t_boot, classify(bytes(buf[-m.FRAME:]))))


def main():
    window = float(sys.argv[1]) if len(sys.argv) > 1 else 240.0
    log("boot listener up.")
    log(">>> UNPLUG the camera now, wait ~3 s, then REPLUG it. <<<")
    if not wait_until_gone(window):
        return
    log("phase 2: waiting for the camera to REAPPEAR and capturing its boot ...")
    capture_boot()
    log("listener exiting.")


if __name__ == "__main__":
    main()