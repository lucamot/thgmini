#!/usr/bin/env python3
"""probe_mode.py — empirical Phase-0 probe for the GW192A mode switch.

NOTE (2026-12-23): the ISUSB sweep below was a dead end — the real mode
control is a plain UVC probe-blob SET_CUR on wIndex=1 (mode in blob bytes
[2:4]: 01 03 = radiometric, 02 02 = video). See docs/HANDOVER.md
(2026-12-23 empirical probing) + docs/USB_PROTOCOL_RE.md. Kept as a record
of the Phase-0 exploration.

Sweeps candidate ISUSB framings + UVC extension-unit control parameters for
USB_THERMOMETRY_MODE (ISUSB cmd 2032 get / 2033 set) and verifies each
attempt by observing the bulk stream (rate + gray-plane classification).

Strategy (cheapest signal first):
  1. wait for the camera (37b4:0102/0106), dump identity
  2. claim iface 1 (tolerate the ~44 s post-boot EBUSY window); if the claim
     never succeeds we still run the control probes (they need no claim)
  3. baseline stream sample: bytes/s + video-vs-radiometric classification
  4. FRAMING DISCOVERY: send ISUSB *GET* (cmd 2032, empty payload) with
     candidate CommHead layouts via SET_CUR on the VC_EXT_UNIT, then read a
     response with GET_CUR.  A non-empty sane response identifies the framing.
  5. SET SWEEP: for every framing that produced any response (or all, in
     --blind mode), send cmd 2033 with candidate payloads (empty, u32 LE,
     XML variants) and re-check the stream after each.
  6. print a summary table; raw responses are saved under mode_probe_out/.

Pure stdlib + pyusb + numpy.  No GUI, no root.  Control transfers only —
no unplug/replug tricks; the script prints what to do if a replug is needed.

    .venv/bin/python tools/probe_mode.py                # full sweep
    .venv/bin/python tools/probe_mode.py --framing-only # discovery only
    .venv/bin/python tools/probe_mode.py --wait 300    # longer device wait
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
from devices import find as dev_find, read_ids, id_text  # noqa: E402

import numpy as np  # noqa: E402

VID = 0x37B4
PIDS = (0x0102, 0x0106)
VC_UNIT = 0x0A            # bUnitID of the vendor extension unit (iface 0)
VC_IFACE = 0              # interface the extension unit lives on
BULK_EP = 0x81
CMD_GET_MODE = 2032       # USB_THERMOMETRY_MODE get
CMD_SET_MODE = 2033       # USB_THERMOMETRY_MODE set
CMD_GET_STREAM = 2129     # THERMOMETRY_STREAM_ENCODE_PARAM get
CMD_SET_STREAM = 2130

RADIO_BPS = 846_000       # expected radiometric rate (bytes/s)
VIDEO_BPS = 346_000       # observed video rate

# ---------------------------------------------------------------- framing


def pack_head_packed(cmd, data_len, head_len, version=1, user=0, session=0,
                     ntrans=1):
    """CommHead, packed (no padding): u16,u8,u32,u32,u32,u32,u32,u8 = 24 B."""
    return struct.pack('<HBIIIIII', head_len, version, head_len + data_len,
                       cmd, data_len, user, session, ntrans)


def pack_head_padded(cmd, data_len, head_len, version=1, user=0, session=0,
                     ntrans=1):
    """CommHead, naturally aligned (u32 fields 4-byte aligned): 28 B."""
    return (struct.pack('<HB', head_len, version) + b'\x00'
            + struct.pack('<IIIII', head_len + data_len, cmd, data_len,
                          user, session)
            + struct.pack('<B', ntrans) + b'\x00\x00\x00')


HEAD_VARIANTS = {
    'packed24': (pack_head_packed, 24),
    'padded28': (pack_head_padded, 28),
}


def build_frame(packing, cmd, payload=b'', version=1):
    packer, head_len = HEAD_VARIANTS[packing]
    head = packer(cmd, len(payload), head_len, version=version)
    return head + payload


# ---------------------------------------------------------------- stream probe
# (local copies of thgmini's strip_headers/plane_of — thgmini imports tkinter)

FRAME_CHUNK = 1002        # vendor transfer framing: 2-B header + 1000 B
FRAME_TOTAL = 67724
PLANE = 96 * 96 * 2


def strip_headers(fr):
    return b''.join(fr[k * FRAME_CHUNK + 2:k * FRAME_CHUNK + FRAME_CHUNK]
                    for k in range(FRAME_TOTAL // FRAME_CHUNK + 1)
                    if k * FRAME_CHUNK + 2 <= len(fr))


def classify(pay):
    """('radiometric'|'video-ish'|'unknown', detail str)."""
    if len(pay) < PLANE:
        return 'unknown', f'too short ({len(pay)} B)'
    g = np.frombuffer(pay[:PLANE], '<u2')
    if 3000 < g.mean() < 7000 and g.min() > 1000 and g.max() < 7500:
        return 'radiometric', (f'gray plane mean={g.mean():.0f} '
                               f'min={g.min()} max={g.max()}')
    return 'video-ish', (f'full-range u16 mean={g.mean():.0f} '
                         f'min={g.min()} max={g.max()}')


def log(msg):
    print(f'[{time.time() % 10000:9.3f}] {msg}', flush=True)


class Camera:
    def __init__(self):
        self.dev = None

    def find(self, usb):
        d, prof, exact = dev_find(usb)
        if d is not None and d.idProduct in PIDS:
            self.dev = d
            self.profile, self.exact = prof, exact
            return True
        return False

    def gone(self):
        try:
            return self.dev is None or not self.dev.is_attached
        except Exception:
            return True

    def claim_bulk(self, usb, util, secs=60.0):
        """Claim iface 1; tolerate EBUSY (post-boot window ~44 s)."""
        t_end = time.time() + secs
        last = ''
        while time.time() < t_end:
            if self.gone():
                return False
            try:
                try:
                    self.dev.detach_kernel_driver(1)
                except Exception:
                    pass
                util.claim_interface(self.dev, 1)
                log('iface 1 claimed')
                return True
            except Exception as e:
                last = repr(e)
                time.sleep(0.5)
        log(f'iface 1 claim failed after {secs:.0f}s: {last}')
        return False

    def sample_stream(self, usb, secs=2.0):
        """Read bulk for `secs`; return (bytes_per_sec, kind, detail, head)."""
        if self.gone() or self.dev is None:
            return None
        total = 0
        t0 = time.time()
        first = None
        buf = bytearray()
        try:
            while time.time() - t0 < secs:
                chunk = self.dev.read(BULK_EP, 4096, timeout=500)
                if first is None and len(chunk):
                    first = bytes(chunk[:32])
                buf += chunk
                total += len(chunk)
        except Exception as e:
            log(f'  stream read error: {e!r}')
        dt = max(time.time() - t0, 1e-6)
        bps = total / dt
        kind, detail = classify(strip_headers(bytes(buf[:FRAME_TOTAL])))
        return bps, kind, detail, first


# ---------------------------------------------------------------- control probe

def ctrl_set(dev, selector, windex, data, timeout=500):
    """UVC SET_CUR carrying an ISUSB frame; returns (ok, err)."""
    try:
        n = dev.ctrl_transfer(0x21, 0x01, selector << 8, windex,
                              bytes(data), timeout)
        return True, f'set ok ({n} B accepted)'
    except Exception as e:
        return False, f'set {e!r}'


def ctrl_get(dev, selector, windex, length=512, timeout=1000):
    """UVC GET_CUR on the extension unit; returns (ok, bytes, err)."""
    try:
        data = dev.ctrl_transfer(0xA1, 0x81, selector << 8, windex,
                                 length, timeout)
        return True, bytes(data), ''
    except Exception as e:
        return False, b'', repr(e)


def save_resp(outdir, name, data):
    os.makedirs(outdir, exist_ok=True)
    p = os.path.join(outdir, name)
    with open(p, 'wb') as f:
        f.write(data)
    return p


# ---------------------------------------------------------------- sweep


def framing_discovery(cam, outdir, selector, windexes, versions):
    """Send ISUSB GET (cmd 2032) with candidate framings; report responses."""
    results = []
    log('--- framing discovery: ISUSB GET cmd 2032, empty payload ---')
    for packing in HEAD_VARIANTS:
        for version in versions:
            for windex in windexes:
                frame = build_frame(packing, CMD_GET_MODE, b'', version)
                s_ok, s_msg = ctrl_set(cam.dev, selector, windex, frame)
                g_ok, resp, g_err = ctrl_get(cam.dev, selector, windex)
                tag = f'{packing} v{version} widx={windex:#06x}'
                nonzero = any(resp)
                status = ('RESP' if g_ok and nonzero else
                          'resp-empty' if g_ok else f'get-fail')
                log(f'  {tag}: {s_msg}; get -> {status} '
                    f'{resp[:24].hex() or ""} {g_err}')
                if g_ok and nonzero:
                    save_resp(outdir, f'framing_{tag.replace(" ", "_")}.bin',
                              resp)
                results.append({'packing': packing, 'version': version,
                                'windex': windex, 'set': s_ok,
                                'got': g_ok and nonzero, 'resp': resp})
    return results


XML_PAYLOADS = [
    ('empty', b''),
    ('u32le-1', struct.pack('<I', 1)),
    ('u32le-0', struct.pack('<I', 0)),
    ('xml-Mode', b'<Mode>1</Mode>'),
    ('xml-ThermMode', b'<ThermometryMode>1</ThermometryMode>'),
    ('xml-wrapped', b'<USB_THERMOMETRY_MODE><Mode>1</Mode>'
                    b'</USB_THERMOMETRY_MODE>'),
]


def set_sweep(cam, outdir, framings, selector):
    """Try SET cmd 2033 with candidate payloads; verify by stream."""
    results = []
    log('--- set sweep: ISUSB SET cmd 2033, verify by stream ---')
    for f in framings:
        tag = f'{f["packing"]} v{f["version"]} widx={f["windex"]:#06x}'
        for pname, payload in XML_PAYLOADS:
            if cam.gone():
                log('  device gone (re-enumeration?) — aborting sweep')
                return results
            frame = build_frame(f['packing'], CMD_SET_MODE, payload,
                                f['version'])
            s_ok, s_msg = ctrl_set(cam.dev, selector, f['windex'], frame)
            g_ok, resp, g_err = ctrl_get(cam.dev, selector, f['windex'])
            time.sleep(0.3)
            sample = cam.sample_stream_secs(1.5)
            kind = sample[1] if sample else '?'
            bps = sample[0] if sample else 0
            log(f'  {tag} payload={pname}: {s_msg}; '
                f'get={"ok" if g_ok else "fail"}; stream {bps/1000:.0f} KB/s '
                f'{kind}')
            if resp:
                save_resp(outdir, f'set_{tag.replace(" ", "_")}_{pname}.bin',
                          resp)
            results.append({'tag': tag, 'payload': pname, 'set': s_ok,
                            'kind': kind, 'bps': bps})
            if kind == 'radiometric':
                log('  *** RADIOMETRIC MODE REACHED ***')
                return results
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument('--wait', type=float, default=120,
                    help='seconds to wait for the camera (default 120)')
    ap.add_argument('--baseline', type=float, default=3.0)
    ap.add_argument('--claim-wait', type=float, default=60.0)
    ap.add_argument('--selector', type=lambda x: int(x, 0), default=0x01)
    ap.add_argument('--framing-only', action='store_true')
    ap.add_argument('--blind', action='store_true',
                    help='sweep SET even if framing discovery got no response')
    ap.add_argument('--outdir', default='mode_probe_out')
    args = ap.parse_args()

    import usb
    import usb.core
    import usb.util

    cam = Camera()
    t0 = time.time()
    log(f'waiting up to {args.wait:.0f}s for {VID:04x}:{PIDS[0]:04x}/'
        f'{PIDS[1]:04x} ...')
    while time.time() - t0 < args.wait:
        if cam.find(usb):
            break
        time.sleep(0.2)
    if cam.dev is None:
        log('camera not found — give up')
        return 1
    vid, pid, serial = read_ids(cam.dev)
    log(f'camera: {vid:04x}:{pid:04x} serial={serial} '
        f'match={id_text(cam.profile, vid, pid, cam.exact, serial)}')

    claimed = cam.claim_bulk(usb.core, usb.util, args.claim_wait)
    if claimed:
        bps, kind, detail, first = cam.sample_stream(args.baseline)
        log(f'baseline: {bps/1000:.0f} KB/s {kind} ({detail}) '
            f'first={first.hex() if first else "?"}')

    windexes = [(VC_IFACE << 8) | VC_UNIT, (1 << 8) | VC_UNIT]
    versions = [1, 0]
    results = framing_discovery(cam, args.outdir, args.selector,
                                windexes, versions)

    if not args.framing_only:
        responsive = [r for r in results if r['set'] or r['got']]
        if responsive or args.blind:
            if not responsive:
                log('no framing produced a response; sweeping all anyway '
                    '(--blind)')
                responsive = results[:len(HEAD_VARIANTS)]
            set_sweep(cam, args.outdir, responsive, args.selector)
        else:
            log('no framing variant got any response — try --blind, '
                'other selectors, or fall back to radare2 (Phase 0 plan)')

    log('--- summary ---')
    for r in results:
        log(f'  {r}')
    log(f'raw responses saved under {args.outdir}/')
    if not claimed:
        log('NOTE: iface 1 was never claimed, so stream verification was '
            'unavailable — re-run after the post-boot EBUSY window closes')
    return 0


# sample_stream bound to camera instance (kept out of Camera for clarity)
def _sample_stream_secs(self, secs):
    return self.sample_stream(None, secs)


Camera.sample_stream_secs = _sample_stream_secs

if __name__ == '__main__':
    sys.exit(main())