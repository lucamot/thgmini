import usb.core, usb.util, time, sys, threading

VID, PID = 0x37B4, 0x0102
args = [a for a in sys.argv[1:] if not a.startswith('--')]
FLAGS = [a for a in sys.argv[1:] if a.startswith('--')]
DUMP_SEC = int(args[0]) if args else 10
OUT = args[1] if len(args) > 1 else '/tmp/bulk_raw.bin'
IMMEDIATE = '--immediate' in FLAGS
LOG = open('/tmp/race.log', 'w', buffering=1)
def log(*a):
    LOG.write(f'[{time.strftime("%H:%M:%S")}] ' + ' '.join(str(x) for x in a) + '\n')

def find():
    return usb.core.find(idVendor=VID, idProduct=PID)

IS_MAC = sys.platform == 'darwin'
t0 = time.time()
dev = None

if IS_MAC:
    # Phase A: wait for device to disappear (user unplugs)
    if not IMMEDIATE:
        log('phase A: waiting for device to disappear...')
        while time.time() - t0 < 300:
            if find() is None:
                log('device gone, arming race')
                break
            time.sleep(0.05)
        else:
            log('TIMEOUT waiting for unplug; exit')
            sys.exit(1)

    # Phase B: tight-poll with NT racer threads; the instant it enumerates,
    # claim iface 1.  NOTE: pyusb Device from find() is already open; no
    # .open() call.
    fails = 0
    lock = threading.Lock()

    def racer():
        global dev, fails
        while time.time() - t0 < 600:
            with lock:
                if dev is not None:
                    return
            d = find()
            if d is not None:
                try:
                    usb.util.claim_interface(d, 1)
                    with lock:
                        if dev is None:
                            dev = d
                            log(f'*** WON RACE: claimed iface 1 at +{time.time()-t0:.3f}s ***')
                    return
                except Exception as e:
                    with lock:
                        fails += 1
                        f = fails
                    if f <= 3 or f % 1000 == 0:
                        log(f'claim fail #{f} at +{time.time()-t0:.3f}s: {e!r}')
            time.sleep(0.0002)

    NT = 4
    for _ in range(NT):
        threading.Thread(target=racer, daemon=True).start()
    while dev is None and time.time() - t0 < 600:
        time.sleep(0.05)
    if dev is None:
        log(f'LOST RACE after {fails} failed claims; exit')
        sys.exit(2)
else:
    # Linux/other: no race — wait for the device to settle (GW192A briefly
    # re-enumerates 0106 -> 0102 right after plug-in) and claim directly.
    # The kernel's uvcvideo may bind the vendor interface too, so detach it
    # first or libusb_claim_interface returns EBUSY.
    log('direct mode: waiting for device, then claiming iface 1...')
    while dev is None and time.time() - t0 < 120:
        d = find()
        if d is not None:
            try:
                try:
                    d.detach_kernel_driver(1)
                except Exception:
                    pass  # not kernel-bound — fine
                usb.util.claim_interface(d, 1)
                dev = d
                log(f'claimed iface 1 directly at +{time.time()-t0:.3f}s')
                break
            except Exception as e:
                log(f'claim failed: {e!r}')
                if getattr(e, 'errno', None) == 13:
                    log('permission denied — install udev/60-thgmini.rules '
                        '(see README) and replug; exit')
                    sys.exit(3)
                time.sleep(0.3)
        time.sleep(0.1)
    if dev is None:
        log('device not found / claim failed; exit')
        sys.exit(2)

# Parse VS header from raw config descriptor for bcdUVC + max payload size
try:
    raw = dev.ctrl_transfer(0x80, 0x06, 0x0200 | 0, 0, 512)
    bcdUVC = 0x0100; maxpay = 0
    i = 9
    while i < len(raw):
        bl = raw[i]
        if bl == 0: break
        typ = raw[i+1]
        if typ == 0x04 and raw[i+2] == 1:  # interface 1
            j = i + 9
            if raw[j+1] == 0x24 and raw[j+2] == 0x01:  # VS header
                bcdUVC = raw[j+3] | (raw[j+4] << 8)
                maxpay = raw[j+7] | (raw[j+8] << 8) | (raw[j+9] << 16) | (raw[j+10] << 24)
                log(f'VS header: bcdUVC={bcdUVC:#06x} dwMaxPayloadTransferSize={maxpay}')
                break
        i += bl
except Exception as e:
    log(f'config descriptor parse failed: {e!r}; assuming bcdUVC 0x100')
    bcdUVC = 0x0100
ln = 26 if bcdUVC < 0x0110 else (34 if bcdUVC < 0x0150 else 48)

# Read current probe ctrl (keeps the device's last-negotiated format/frame)
try:
    cur = dev.ctrl_transfer(0xA1, 0x81, 0x0100, 1, ln)  # GET_CUR probe
    log('GET_CUR probe:', bytes(cur[:26]).hex())
    buf = bytearray(cur[:ln])
    buf[0] = 1; buf[1] = 0  # bmHint = 1 (don't negotiate interval)
    r1 = dev.ctrl_transfer(0x21, 0x01, 0x0100, 1, bytes(buf))
    log('SET_CUR probe ok', r1)
    cur2 = dev.ctrl_transfer(0xA1, 0x81, 0x0100, 1, ln)
    log('GET_CUR probe after set:', bytes(cur2[:26]).hex())
    r2 = dev.ctrl_transfer(0x21, 0x01, 0x0200, 1, bytes(buf))
    log('SET_CUR commit ok', r2)
except Exception as e:
    log(f'stream negotiation failed: {e!r}; trying bulk read anyway')

# Dump bulk transfers
out = open(OUT, 'wb')
total = 0
t_end = time.time() + DUMP_SEC
n = 0
while time.time() < t_end:
    try:
        data = dev.read(0x81, 32768, timeout=1000)
        out.write(bytes(data))
        total += len(data); n += 1
        if n <= 8:
            log(f'transfer {n}: {len(data)} bytes head={bytes(data[:16]).hex()}')
    except usb.core.USBTimeoutError:
        log('read timeout (no data yet?)')
    except Exception as e:
        log(f'read error: {e!r}')
        break
out.close()
log(f'DONE: {n} transfers, {total} bytes -> {OUT}')
try:
    usb.util.dispose_resources(dev)
except Exception:
    pass