# HANDOVER — living document, updated every session

> Instructions: [AGENTS.md](../AGENTS.md). Update this file at the end of every
> work session so the next agent/person can continue cold. Prefer short,
> factual, dated bullet entries; refresh the top sections, keep old entries.

## 2026-12-23 (Phase 4) — radiometric_io.decode_frame() live frame decoder

**What changed:** `src/radiometric_io.py` + `src/thgmini.py` +
`tests/test_radiometric_io.py` (new), commit `7ec7f9f`.

- Added pure `decode_frame(chunk)` to `radiometric_io.py` — decodes one raw
  ep-0x81 bulk chunk into a 96×96 u16 gray plane, or `None` if it is not a
  valid radiometric frame (**never raises**).  `strip_headers` / `plane_of`
  moved here (byte-identical) and exposed, so the read loop can resync and the
  gray band remains the fallback discriminator.
- **The plan's `ifr_raw_pack_header` bit-packing hypothesis is disproved by
  live capture:** the real GW192A radiometric stream is a plain `<u2` plane once
  the 2-B `02 81` header every 1002 B is stripped (plane = first 18432 B of the
  stripped payload).  Verified on a real captured frame (gray mean ≈5370,
  range 5292–5878; T4 mean 22.69 °C, min 20.5 / max 35.9).  The module
  docstring records the deviation from `MODE_SWITCH_PLAN.md`.  *(Nuance: the
  bit-packed `ifr_raw_pack_header` from RE is the vendor app's ISUSB raw-upload
  format — a different path; thgmini's UVC bulk capture is the plain plane.)*
- `thgmini.py` now imports/re-exports `strip_headers` / `plane_of` /
  `decode_frame` from `radiometric_io` (local defs removed); the read loop
  calls `decode_frame(bytes(buf[shift:shift+FRAME]))` — behaviour identical.
  `tests/test_offline.py` untouched and still green (re-exports preserved).
- `tests/test_radiometric_io.py`: synthetic frames built on the live wire
  layout (header `02 81`, 67×1002-B blocks + 590-B partial tail) → decode →
  exact plane round-trip; consistency with the `strip_headers`→`plane_of`
  pipeline; wire-layout / partial-tail length; video-mode (out-of-band) →
  `None`; empty/truncated → `None`; all-zero → `None`; no raise on garbage.
  All green (+ full six-suite regression).

**Live-validated:** the decode path is verified against a real captured frame
(above).  The full live end-to-end (mode switch → stream → decode → render) is
Phase 5.

**Next:** Phase 5 — live end-to-end validation on the GW192A (thgmini, or
`tools/boot_listener.py 300`; patience >60 s for the post-boot EBUSY).

## 2026-12-23 (Phase 3) — Live._set_mode wired into the connection flow

**What changed:** `src/thgmini.py` + `tests/test_set_mode.py`, commit `e60e251`.

- Replaced the buggy `Live._negotiate()` (wrote bytes [0:2] — already `01 00`
  in *both* modes — plus a spurious `0x0200` "commit", so it never flipped the
  real indicator) with `Live._set_mode(dev)`, built on
  `devices.get/set_thermometry_mode`:
  - **Fast path:** read the probe blob; if already `radiometric` (normal on a
    fresh plug-in) return True with **no write**.
  - **Switch path:** if stuck in video mode, flip the indicator via
    `set_thermometry_mode`, settle 0.25 s, verify by reading the blob back;
    retry up to 3×.
  - **Fail-through:** never raises (device calls wrapped defensively); on
    failure logs `radiometric mode not confirmed — reading anyway` and lets
    `_read_loop` proceed.
- Wired into `_run()` — the single convergence point for both the macOS `_race`
  and Linux `_connect_direct` paths — so one call site covers both.  Dropped
  the `usb` arg (the switch is ep0-only).
- `tests/test_set_mode.py`: stateful `ModeMockDev` (GET returns the current
  blob, SET applies the write) — no camera needed.  Covers the no-op fast path,
  video→radiometric switch + verify, indicator-only bytes [2:4] changing, and
  three fail-through cases (write rejected / undecodable blob / unexpected
  exception).  All green (+ full regression).

**Live-validated:** `_set_mode` → True on the real GW192A (fast path, already
radiometric); mode stays radiometric; clean dispose.  The switch path is covered
by the mock tests + Phase 2's live `set_thermometry_mode`.

**Next:** Phase 4 — `radiometric_io.decode_frame()` (strip the 1002-B headers →
96×96 `<u2` plane → T4), reusing the module-level `strip_headers`/`plane_of`
already in `thgmini.py`.

## 2026-12-23 (Phase 2) — devices.py thermometry-mode helpers + mock tests

**What changed:** `src/devices.py` + `tests/test_devices_mode.py`, commit
`64cbae1`.  Two pure fail-through helpers built on `usb_protocol`:

- `get_thermometry_mode(dev, timeout=1000)` — GET_CUR the probe blob →
  `parse_mode`; returns `'radiometric'`/`'video'` or `None` on any device
  error (EBUSY/timeout/stall) or undecodable blob.  Never raises.
- `set_thermometry_mode(dev, mode, timeout=1000)` — read-modify-write of the
  mode indicator (GET → `set_mode` → SET_CUR); `True` on ack, `False` on any
  device error.  An unknown mode name raises `ValueError` up front (fail-fast,
  before any device I/O).

`tests/test_devices_mode.py` uses a `MockDev` that records `ctrl_transfer`
calls — no camera/pyusb needed.  Covers decode, addressing (unit 1, selector
0x01, len 48), read-modify-write (only bytes [2:4] change), graceful None/False
on device errors, fail-fast ValueError.  All green (plus full regression).

**Live-validated:** `get_thermometry_mode` → `radiometric` on the real GW192A;
`set_thermometry_mode(dev,'radiometric')` → True, device stays radiometric,
reads work on the same handle.  Gotcha: a read *immediately* after a write can
transiently return `None` (device settling) — Phase 3 should settle/retry on
the same handle after switching.

**Next:** Phase 3 — `Live._set_mode()` in `src/thgmini.py`.  Replace the buggy
`_negotiate()` (writes bytes [0:2] — already `01 00` in both modes — plus a
spurious `0x0200` "commit", so it never actually flips the mode) with
`devices.set_thermometry_mode`, wired into both connection paths, fail-through,
verify-by-observation.

## 2026-12-23 (Phase 1) — usb_protocol.py module + offline tests

**What changed:** `src/usb_protocol.py` (new pure module) +
`tests/test_usb_protocol.py` (new offline suite), commit `a90c9de`. Implements
the probe-blob mode control found empirically:

- `mode_indicator(mode)` — `'radiometric'`→`01 03`, `'video'`→`02 02`;
  `ValueError` on unknown names.
- `parse_mode(blob)` — mode name from blob bytes [2:4], graceful `None` for
  empty/short/unknown blobs (also accepts `bytearray`).
- `set_mode(blob, mode)` — read-modify-write copy with bytes [2:4] replaced
  (input never mutated); `ValueError` on bad mode / short blob.
- UVC addressing constants (`BM_REQ_IN/OUT`, `BREQ_GET_CUR/SET_CUR`,
  `W_VALUE`, `W_INDEX`, `GET_LEN`, `BLOB_LEN`, `MODE_OFF`) as the single source
  of truth for `devices.py`.

Pure bytes in/out — no pyusb/tkinter. The test suite uses the golden radio/video
blobs captured from the live camera (asserts 34 B, differ only at [2,3]).
`test_usb_protocol.py` + `test_offline.py` + `test_thermal.py` all green.

**Next:** Phase 2 — `src/devices.py` `get_thermometry_mode(dev)` /
`set_thermometry_mode(dev, mode)` built on the usb_protocol constants + the
detach_kernel_driver recipe; then Phase 3 `Live._set_mode()` in `thgmini.py`.

## 2026-12-23 (empirical probing) — mode-switch mechanism found on the live camera; simpler than the ISUSB assumption

**Current focus:** Phase 0 empirical probing of the live GW192A (camera present:
`37b4:0102`, serial `EA4522267`, port `1-4`). Goal: find the real UVC
video ↔ radiometric control surface and reconcile it with the RE'd ISUSB protocol.

**Headline: the mode switch works via a plain UVC control transfer — NO ISUSB
framing, NO login, NO AES.** The THG Start app's ISUSB protocol (login/AES/
CommHead, fully mapped in [USB_PROTOCOL_RE.md](USB_PROTOCOL_RE.md)) is *not* the
device's mode control surface. The real surface is a 34-byte "probe blob" on a
UVC extension unit:

- **Addressing:** `wIndex=1` (or `0x0101`; high byte ignored), selector in the
  `wValue` high byte. **Not** the handover's `wIndex=(1<<8)|0x0a` (unit 0x0a) —
  that returns `Entity not found` on this firmware.
- **Read mode:** `GET_CUR(0xA1, 0x81, wValue=0x0100, wIndex=1, wLength=48)` →
  34-byte blob. **Bytes [2:4] = mode indicator:** `01 03` = RADIOMETRIC,
  `02 02` = VIDEO. Rest is device state (contains `c8 ef`, `d0 07`, tail
  `03 01 00 01`).
- **Set mode:** read-modify-write — GET_CUR → set bytes [2:4] to the target
  indicator → `SET_CUR(0x21, 0x01, wValue=0x0100, wIndex=1, data=<34-B blob>)`.
  The radio and video blobs differ **only** in bytes [2:4], so this is
  device-agnostic.
- **Radiometric direction (thgmini's need):** clean switch, no re-enumeration;
  bulk stream flips VIDEO→RADIO and decodes through `T4`/`L_env` to real room
  temps — verified **22.4 °C [19.9, 32.3]** (eps=0.91, ta=22, refl=20,
  `display` model).
- **Video direction:** triggers device re-enumeration (PID stays `0102`; string
  descriptors briefly unreadable); clean video needs uvcvideo to re-bind and
  negotiate — with uvcvideo detached the camera lands in a degraded "state C"
  (gray band + corrupted pixels). Not needed for thgmini.

**Other confirmed findings:**
- **No bulk-OUT endpoint** (only `0x83` interrupt-IN maxpkt 16 + `0x81` bulk-IN
  maxpkt 512) → all control is over ep0.
- **uvcvideo blocks ep0** (`EBUSY`) while it holds either interface. Root-free
  workaround: `d.set_configuration()` → `d.detach_kernel_driver(0)` →
  `d.detach_kernel_driver(1)` → `usb.util.claim_interface(d, 1)`. After
  `d.reset()` uvcvideo re-binds both interfaces and the camera comes up in clean
  video.
- **Boot state:** first cold plug-in came up RADIOMETRIC (uvcvideo had bound only
  iface 0); `d.reset()` → uvcvideo binds both → video. Blob bytes [2:4] report
  the mode reliably.
- **Radiometric decode chain confirmed on live data:** strip the `02 81` header
  every 1002 B → 96×96 `<u2` plane (first 18432 B of the 67724 B frame) →
  `T4(gray, slope, b, L_env(ta, refl, eps))`.

**Corrections to earlier assumptions (this session):**
- Handover control addressing (`wIndex=(1<<8)|0x0a`, unit 0x0a on iface 0) is
  **wrong** on this firmware → `Entity not found`. Real surface is `wIndex=1`.
- Handover's "ISUSB 2033 mode switch" is **not needed** — mode is a simple
  probe-blob control. (ISUSB/login/AES stay mapped in USB_PROTOCOL_RE.md for
  other commands; out of scope here.)
- The earlier "SET_CUR accepts any payload, no stream change" sweep used lengths
  0/1/3/27/31/41 — never the 34-byte blob — which is why it never switched mode.

**Tree state:** branch `feat/mode-switch` (cut from `dev` @ `4409068`). No
product code yet — findings + `tools/probe_mode.py` + doc updates. Camera is
currently in clean radiometric (~22 °C). `tests/test_offline.py` +
`tests/test_thermal.py` unchanged/green.

**Next steps (in order):**

1. **Phase 1:** `src/usb_protocol.py` — pure module: probe-blob mode indicator
   parse/build (bytes [2:4]) + `tests/test_usb_protocol.py` (offline).
2. **Phase 2:** `src/devices.py` — `get_thermometry_mode(dev)` /
   `set_thermometry_mode(dev, mode)` using `wIndex=1` addressing + the
   detach_kernel_driver recipe.
3. **Phase 3:** `Live._set_mode()` in `thgmini.py` wired into both connection
   paths, verify-by-observation (blob bytes [2:4] / stream class), retry,
   **fail-through** (no regression of current behavior).
4. **Phase 4:** `radiometric_io.decode_frame()` — encapsulate strip-header →
   plane → T4 (keep `plane_of` as fallback discriminator).
5. **Phase 5:** live validation with thgmini (mode switch + radiometric render).

**Gotchas (new this session):**
- Mode switch = probe-blob SET_CUR on `wIndex=1` (not unit 0x0a, not ISUSB).
- ep0 control is `EBUSY` while uvcvideo is bound → `detach_kernel_driver()`
  first (root-free; `sudo`/sysfs unusable — no password/TTY).
- Writing the video blob re-enumerates the device; the radio blob is clean.
- After `d.reset()` uvcvideo re-binds → camera comes up video; thgmini must
  detach uvcvideo + set radiometric.
- `devices.find()` has no `timeout` kwarg; pyusb `Device` has no `is_attached`.
- Camera has no battery: unplug = power cycle; `d.reset()` is the fast
  replug-equivalent for a clean state.

**How to verify:**
```
.venv/bin/python tests/test_offline.py     # expect ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect ALL THERMAL TESTS PASS
# live mode probe (camera connected, uvcvideo detached):
.venv/bin/python tools/probe_mode.py --baseline
```

## 2026-12-23 — mode-switch implementation plan written

**Current focus:** turn the recovered UVC/ISUSB protocol into shipped code.
No code written yet — planning only this session.

**What changed:** new **`docs/MODE_SWITCH_PLAN.md`** — the phased
implementation plan for the GW192A mode switch + radiometric frame parser
(Phase 0: radare2 to close the remaining unknowns — CommHead layout,
UVC selector value, XML payload schema, login-mandatory?; Phase 1:
`src/usb_protocol.py` pure module + `tests/test_usb_protocol.py`; Phase 2:
`src/devices.py` `get/set_thermometry_mode` + `set_stream_encode_param`;
Phase 3: `Live._set_mode` in `thgmini.py` wired into **both** connection
paths with fail-through so nothing regresses; Phase 4: `ifr_raw_pack_header`
parser in `radiometric_io.py`; Phase 5: live validation with
`tools/boot_listener.py`). STATUS.md blocker section now links to the plan.

**Tree state:** branch `dev` (2 docs commits ahead of origin); plan + doc
updates uncommitted at time of writing. `tools/boot_listener.py` still
untracked. Camera physically absent — Phase 0–4 are all doable offline.

**Next steps (in order):**

1. Cut `feat/mode-switch` from `dev`; commit this plan.
2. **Phase 0:** radare2 pass on the anchors listed in the plan table
   (`0x10224b64f` ConvertData, `0x102407310` Excute, `0x10223714c`
   DoControlDataSyncDetached call site, `0x102239336` PackageSendData);
   record recovered constants in `docs/CAMERA_PROTOCOL.md` or an appendix to
   the plan.
3. Phase 1: `src/usb_protocol.py` + tests (pure, no camera).
4. Phases 2–4 offline; Phase 5 when the camera is back.

**Gotchas:** all previous-session gotchas still apply (boot EBUSY ~44 s,
camera dies on unplug, `02 81` framing in both modes, selector 0x01 is an
*assumption* until Phase 0 confirms it, login/AES requirement unknown).

**How to verify:** `.venv/bin/python tests/test_offline.py` +
`tests/test_thermal.py` green (unchanged this session); new
`tests/test_usb_protocol.py` once Phase 1 lands.

---

## 2026-12-22 (radare2 disassembly session) — UVC/ISUSB wire protocol recovered; ready to implement mode switch

**Current focus:** implement the GW192A mode switch (UVC video → radiometric) and the bit-packed radiometric frame parser in thgmini.

**Radare2 disassembly findings (this session):**

*UVC control surface (VC_EXT_UNIT):*
- Extension Unit descriptor at iface 0: `bUnitID=0x0a` (10), GUID `41769ea2-04de-e347-8b2b-f4341aff003b`, `bNumControls=1`, `bControlSize=3`, `bmControls=0x000000`.
- This is the **vendor-specific control unit** — mode switches go here via `SET_CUR`/`GET_CUR` on the extension unit.

*`CUsbDriverLibuvc::DoControlDataSyncDetached` log format (at 0x10223714c):*
```
"CUsbDriverLibuvc::DoControlDataSyncDetached[%s] byRequestType[0x%02x], byRequest[0x%02x], wValue[0x%04x], Sub-function[0x%02x], wIndex[0x%04x], dwDataLen[%d], iLen[%d], Data[0x%02x...]"
```
→ The UVC control transfer uses: `byRequestType`, `byRequest` (SET_CUR=0x01/GET_CUR=0x81), `wValue=(ControlSelector<<8)`, `Sub-function` (low byte of wIndex), `wIndex=(Interface<<8)|UnitID`.

*ISUSB `CommHead` (from `CUsbProtocolISUSB::PackageSendData` at 0x102239336):*
```
CommHead{ wHeadLen, byHeadVersion, dwLength, dwCommand, dwDataLen, dwUserID, dwSessionID, byNumOfTransData }
```
- `dwCommand` = the `tagUSB_*` command ID (2033 for THERMOMETRY_MODE set).
- Login handshake: `INTER_AES_KEY_REQ` → `INTER_LOGIN_INFO` → `INTER_ENCRYPT_AND_CHKSUM`.

*Mode-switch command IDs (from typeinfo/vtable at 0x102407200+):*
- **2032/2033**: `USB_THERMOMETRY_MODE` (get/set) — video ↔ radiometric
- **2129/2130**: `THERMOMETRY_STREAM_ENCODE_PARAM` — `stream_with_raw`, `image_mode`, `temp_range_idx`, `raw_upload_interval`
- 2030/2031: `THERMOMETRY_BASIC_PARAM`
- 2034/2035: `THERMOMETRY_REGIONS`
- 2011: `SYSTEM_DEVICE_INFO`

*`ConvertData<USB_THERMOMETRY_MODE>` serializer (at 0x10224b64f):*
- Serializes the mode payload to XML (TinyXML) → sent via ISUSB `CommHead` + UVC control transfer on VC_EXT_UNIT.

*Radiometric frame format (confirmed):*
- `Raw Data Info Header` (`IMAGE_RAW_DATA_MAGIC_HEAD`) → `ifr_raw_pack_header{w,h,headerSize,totalLen,rawTotLen,tmDataLen,gainVal,occupyBits,validBits,...}` → **bit-packed** raw (`occupyBits`/`validBits`) + **separate temperature segment** (`tmDataLen`) + `gainVal` → possibly compressed (`unCompress`/`BareBlock`).

**Implementation plan (next steps, in order):**

1. **Create `src/usb_protocol.py`** — pure Python module (no tkinter/USB):
   - `ISUSBCommHead` dataclass + `pack()`/`unpack()` (little-endian).
   - `build_thermometry_mode_set(mode: int)` → returns (ISUSB payload bytes, UVC control params).
   - `build_stream_encode_param(stream_with_raw=1, image_mode=..., temp_range_idx=..., raw_upload_interval=...)`.
   - `parse_ifr_raw_pack_header(buf: bytes)` → `IfrRawPackHeader` with bit-packing decode + temperature segment extraction.

2. **Extend `src/devices.py`** — add `set_thermometry_mode(dev, mode)` and `set_stream_encode_param(dev, params)` using pyusb `ctrl_transfer` on the VC_EXT_UNIT (interface 0, unit 10):
   - `bmRequestType=0x21` (Class|Interface|Out), `bRequest=0x01` (SET_CUR), `wValue=(selector<<8)`, `wIndex=(1<<8)|0x0a`, `data=ISUSB_payload`.
   - Selector for THERMOMETRY_MODE: likely 0x01 (first control in extension unit).

3. **Modify `src/thgmini.py` `Live._connect_direct` / `_negotiate`**:
   - After claiming iface 1, call `set_thermometry_mode(dev, RADIOMETRIC_MODE=1)` + `set_stream_encode_param(...)`.
   - Verify stream changes from ~346 KB/s (video) to ~846 KB/s (radiometric) and `plane_of()` passes.

4. **Update `src/radiometric_io.py`** with `ifr_raw_pack_header` parser; replace `strip_headers`/`plane_of` logic.

5. **Test on live camera** (re-plug, re-arm `tools/boot_listener.py` with >60 s patience).

**Tree state:** branch `dev`, no product code changes yet. Strings artifacts at `/tmp/main.strings` etc. `tools/boot_listener.py` untracked. Camera physically absent.

**Gotchas:**
- The camera boots in UVC video mode; mode switch **must** be sent before streaming.
- `uvcvideo` binds iface 0 — but we only need iface 1 for bulk IN; control transfers on iface 0 (VC_EXT_UNIT) should work even with `uvcvideo` bound.
- `DoControlDataSyncDetached` "Sub-function" = low byte of `wIndex` — for VC_EXT_UNIT this is the Unit ID (0x0a).
- Radiometric frames are **not** a plain u16 plane — bit-packing + temp segment must be decoded.
- Camera dies on USB unplug (no battery).

## 2026-12-22 (RE + disassembly decision) — RE complete at strings level; pivoting to radare2 disassembly for exact wire bytes

**Current focus:** finish the protocol implementation by recovering the **exact UVC control-transfer bytes** and ISUSB login/handshake sequence needed to switch the GW192A into radiometric mode and parse its bit-packed frames.

**Decision:** The strings/symbol-level RE of `THG Start.app` is complete and fully mapped (see prior session entry). The remaining unknowns are **code immediates** (UVC `byRequestType`/`byRequest`/`wValue`/`wIndex` for `DoControlDataSyncDetached`, ISUSB `CommHead` byte layout, `dwCommand` for cmd 2033, AES handshake). **REA/Ghidra timed out** on the 98 MB binary. **Pivoting to radare2** (available, fast, full timing control) to disassemble the mode-switch code paths.

**What's known (from strings/symbols, prior session):**
- App = HIKMICRO Viewer (`PM_HIKMICROViewer_AppCmp_iOS`), SDK = `HCUSBSDK`.
- Transport = UVC (libuvc, statically linked) + ISUSB (`CommHead{...}` + login/AES).
- Mode switch: `USB_THERMOMETRY_MODE` (cmd **2032 get / 2033 set**) + `THERMOMETRY_STREAM_ENCODE_PARAM` (**2129/2130**).
- Radiometric frames: `Raw Data Info Header` + `ifr_raw_pack_header` (bit-packed, `occupyBits`/`validBits`, separate `tmDataLen` temperature segment, `gainVal`, possibly compressed).
- Device detection: `USB_THERMAL_UVC_V20_TYPE` / `USB_ACS_ISUSB_TYPE` (VID 0x37B4, PID 0x0102/0x0106).

**What we still need (disassembly targets):**
1. `ConvertData<USB_THERMOMETRY_MODE>` at **`0x10224b65f`** (log string: "ConvertData<USB_THERMOMETRY_MODE>, send buffer n...") → trace to `CUsbDriverLibusb::DoControlDataSyncDetached` to extract the literal `byRequestType`/`byRequest`/`wValue`/`Sub-function`/`wIndex`/`dwDataLen`.
2. Mangled `CUsbCommandConfig<2033, tagUSB_THERMOMETRY_MODE>::Excute` at **`0x102407310`** (or `0x1067a1869`/`0x1067a1896`) → ISUSB `dwCommand` for 2033.
3. Command-name table at **`0x102242761`** ("BASIC_PARAM USB_THERMOMETRY_MODE...") → enumerate all cmd IDs near it.
4. `CUsbProtocolISUSB::PackageSendData` / `CheckHeadValid` / `ConvertData<INTER_*>` → `CommHead` struct layout, login (`INTER_AES_KEY_REQ`), AES handshake.

**radare2 anchors confirmed working:**
- Binary loads (exit 0), string search fast; "encrypted data" errors are benign (opaque sections skipped).
- r2pipe available in `.venv` for scripted analysis.

**Tree state:** branch `dev`, no product code changes. Strings artifacts at `/tmp/main.strings` etc. `tools/boot_listener.py` untracked. Camera physically absent.

**Next actions (in order):**
1. Disassemble the four anchors above with radare2/r2pipe; extract control bytes, CommHead layout, login sequence.
2. Write a Python prototype `set_thermometry_mode()` (pyusb + ISUSB `CommHead` builder + login stub) in `src/devices.py` or a new `src/usb_protocol.py`.
3. Implement `ifr_raw_pack_header` parser in `src/radiometric_io.py` (bit-packing + `tmDataLen` temp segment).
4. Test on camera once re-plugged (re-arm `tools/boot_listener.py` with >60 s patience).

**Gotchas:** `DoControlDataSyncDetached` logs `byRequestType[0x%02x], byRequest[0x%02x], wValue[0x%04x], Sub-function[0x%02x], wIndex[0x%04x]` — these exact format strings are in the binary and will reveal the values at the call sites. The ISUSB `dwCommand` is the `tagUSB_*` cmd ID (2033), but the `CommHead` framing (version/length/check) must be right. Camera dies on USB unplug (no battery).

## 2026-12-22 (RE session) — reverse-engineered THG Start.app: camera protocol mapped

**Current focus:** RE of the official vendor app (`Applications/THG Start.app`,
decrypted iOS IPA) to learn how it drives the camera — motivated by the 0-frames
live bug. **Analysis only; no product code changed.**

**Headline: the app is a rebranded HIKMICRO Viewer; the camera protocol is fully
mapped (strings/symbol level).**

- **THG Start** (`com.guardExpert.otherStart`) = **HIKMICRO Viewer** (build path
  `PM_HIKMICROViewer_AppCmp_iOS`, symbol `ods_HIKMICROViewer_Abstract_THG_Start`,
  Flutter channel `hikChannel`, Bonjour `_hik_micro._tcp`). Camera SDK =
  **`HCUSBSDK`** (Hikvision USB SDK; namespaces `HCUSBSDK::AccessCommand`,
  `CUsbProtocol*`, `CUsbDriverLibuvc`).
- **Transport:** UVC (libuvc) + a custom **ISUSB protocol** on top. ISUSB frame =
  `CommHead{wHeadLen, byHeadVersion, dwLength, dwCommand, dwDataLen, dwUserID,
  dwSessionID, byNumOfTransData}` + payload; login (`tagUSB_USER_LOGIN_INFO`) +
  AES key exchange (`INTER_AES_KEY_REQ`, `INTER_ENCRYPT_AND_CHKSUM`).
- **Commands:** `CUsbCommandConfig<cmdId, tagUSB_*>` (~558 IDs recovered).
  **Mode-switch commands identified:** **`USB_THERMOMETRY_MODE` (2032 get /
  2033 set)** = video↔radiometric; **`INTER_THERAML_THERMOMETRY_STREAM_ENCODE_PARAM`
  (2129/2130)** = radiometric stream config (`stream_with_raw`, `image_mode`,
  `temp_range_idx`, `raw_upload_interval`); `USB_SET_VIDEO_PARAM` /
  `CUsbDriverLibuvc::InitGetStream/SetAllVideoParam` (format/res/fps).
- **Radiometric frame = NOT a plain u16 plane:** a `Raw Data Info Header`
  (`IMAGE_RAW_DATA_MAGIC_HEAD`, `Decompose_Raw_Data_Info_Header`) +
  **`ifr_raw_pack_header{w,h,headerSize,totalLen,rawTotLen,tmDataLen,gainVal,
  occupyBits,validBits,viType,zoom…}`** — **bit-packed** raw (`occupyBits`/
  `validBits`) + a **separate temperature-data segment** (`tmDataLen`) +
  `gainVal`, possibly compressed (`unCompress`). Super-resolved 96×96→192×256
  via TSR/NPU (`AISuperResHelper`).

**Root cause of the 0-frames bug (confirmed):** thgmini never sends the mode
commands, so the camera stays in **UVC video** (YUY2/NV12) → `plane_of()` →
`None` → 0 frames. And even in radiometric mode the "plain 96×96 u16 plane at a
fixed offset" assumption is **wrong** — the real format is bit-packed raw + a
temperature-data segment. **Fixing live capture = implement ISUSB + login +
mode-switch + a Raw-Data-Info-Header parser (substantial work).**

**Tree state:** branch `dev`, **no code changes** (pure RE). Strings artifacts
(regenerable): `/tmp/main.strings` (308k lines, main 98 MB binary),
`/tmp/app.strings` (Dart), `/tmp/chi.strings`. `tools/boot_listener.py` still
untracked. Camera is **physically absent** (re-plug needed for live tests).

**Next steps (need user direction):** (1) **disassemble** (REA/Ghidra/otool) the
mode commands' `Excute()` + `CUsbDriverLibuvc::DoControlDataSyncDetached` to
recover the **exact UVC control bytes** (byRequestType/byRequest/wValue/wIndex),
CommHead byte layout, login sequence, and `THERMOMETRY_MODE`/`temp_ctrl_cfg`
values; (2) **implement** the ISUSB mode-switch + frame parser in thgmini; (3)
optionally write a full `docs/CAMERA_PROTOCOL.md` reference.

**Gotchas:** the exact control-transfer bytes are code immediates, **not** in
strings — only disassembly recovers them; the command IDs (2032/2033, 2129/2130)
are `dwCommand` values, **not** UVC request codes. Some protocol details are
**[inferred]** (login requirement, transport endpoint). The app also bundles
HCNetSDK + SADP/ISAPI activation XML — those are the **network/IP-camera** path,
not USB. `C_HI_Framework` is a UI module manager, **not** the camera SDK (red
herring, ruled out).

## 2026-12-22 (late) — live-camera debugging: GW192A is in UVC **video** mode, not radiometric

**Current focus:** the camera connects and `iface 1` *can* be claimed in the
settled state, but `Live` decodes **zero frames** (`live=0q`). Diagnosed why
the `0x81` bulk stream carries no decodable radiometric plane. **Root cause
identified: the camera is streaming UVC *video* (8-bit YUY2/NV12-class), not
the radiometric 96×96 u16 plane.** Also discovered that after a full
power-cycle `iface 1` is **EBUSY for ~44 s** and the camera then
**disconnected**. No product code changed — this was pure diagnosis.

**What changed (branch `dev`, UNCOMMITTED):**

- Added `tools/boot_listener.py` — diagnostic tool (stdlib + pyusb + numpy, no
  GUI, no root). Waits for an unplug, then for re-enumeration, claims iface 1
  at t=0 and logs a timestamped timeline of the bulk stream (bytes/sec +
  radiometric-vs-video classification). Tolerates the 0106→0102 re-enumeration.
  **Not product code**; safe to delete or keep as a bring-out aid.

**Findings (this session):**

*The device is dual-mode — this is the smoking gun:*

- The full config descriptor (wTotalLength=396, read via iface 0) contains
  **two `VS_EXT_UNIT` descriptors on iface 1 that embed ASCII pixel-format
  names**: `1b 24 04 01 05 59 55 59 32 …` = **"YUY2"** and
  `1b 24 04 02 01 4e 56 31 32 …` = **"NV12"** — both 8-bit UVC video formats
  (exactly what iOS/AVFoundation and generic UVC hosts use for preview).
  Plus 5× `subtype-0x05` format descriptors (indices 1,2,3,4,8,9) and a
  `06 24 0d` compression ext. So the camera is **dual-mode**: UVC video *or*
  radiometric (thgmini). It is currently in **video** mode.
- iface 0 = VideoControl (class 0x0e sub 0x01, 5 endpoints, isochronous
  `0x83` maxpkt 1288, `VC_EXT_UNIT` GUID `41769ea2-04de-e347-8b2b-f4341aff003b`);
  iface 1 = VideoStreaming/vendor (class 0x0e sub 0x02, bulk IN `0x81` maxpkt
  512). `bcdUVC = 0x0502` (UVC 1.10).

*The current stream is video, not radiometric:*

- Steady **~346,350 B/s** on `0x81`; per-second counts differ by exactly
  **1002** → the stream is framed as 1002-B transfers with a `02 81` header at
  offsets 0, 1002, 2004, … (the *same vendor framing* as the documented
  radiometric layout — framing alone does **not** imply radiometric).
- But the stripped payload is **not** the gray plane: `plane_of()` → `None`;
  first 18432 B as u16 have mean ≈ 26000, min ≈ 0–9, max ≈ 65532–65535
  (full-range / 8-bit-like), and **no** 18432-B window in a frame lands in the
  3000–7000 gray band. That is video data in vendor framing.
- Expected radiometric rate ≈ 67,724 B × ~12.5 fps ≈ **846 KB/s**; observed
  346 KB/s → wrong mode.

*Software knobs all ruled out (done without root):*

- `Live._negotiate()` is a **NO-OP**: it reads the 48-B probe
  `01 00 02 02 80 1a 06 00 … c8 ef … 03 01 00 01`, sets `buf[0]=1, buf[1]=0`
  (already those values) and writes it back. Stream is byte-identical with and
  without it.
- Probe/commit byte sweep (commit `buf[0]`∈{0..5}, `buf[1]`∈{0,1,2} via
  `0x21/0x01` wValue 0x0100 probe + 0x0200 commit): **every case still streams
  video.** Mode is *not* selectable via VS_PROBE_COMMIT bytes.
- `set_configuration(1)` → **EBUSY** (kernel: "interface 0 claimed by uvcvideo
  while 'python' sets config #1").
- `detach_kernel_driver(1)`: no kernel driver bound to iface 1.1; `uvcvideo`
  binds only `1-4:1.0` (iface 0). `uvcvideo` refcount **0** → no V4L2 consumer
  is streaming; the video on `0x81` is the **camera firmware** streaming on its
  own. Persistent `uvcvideo 1-4:1.0: Non-zero status (-32)` (EPIPE) on the
  status-completion handler after each enumeration.

*Enumeration / power:*

- The camera re-enumerates `0106 "Thermal Imager"` → `0102 "Camera"` on some
  boots (13:44, 15:51); most boots go straight to `0102`. The PID does **not**
  determine the mode (radiometric worked on a plain `0102` at 14:43).
- The camera has **no battery / power button** — it dies when unplugged
  (user-confirmed), so replug = full power cycle.

*NEW — boot behaviour (via `tools/boot_listener.py`, this session):*

- After a **full power-cycle** (unplug → ~3 s → replug): the camera enumerates
  as `0102` (addr 40, port 4) but **iface 1 is `EBUSY` for ~44 s** — the
  listener could not claim it even once.
- At ~44 s after re-plug the camera **disconnected** ("No such device"); it was
  then completely absent (no device, no `/dev/video*`, interfaces unbound).
  **Unclear whether the user unplugged it or the firmware crashed / power-cycled
  on its own — confirm with the user.**
- Contrast: in the *settled* state (camera plugged a while) iface 1 was freely
  claimable and streamed video at 346 KB/s. So **boot ≠ settled**.
- Earlier, right after the 16:26:41 re-enumeration, a **transient** was caught
  where the camera emitted slow (~1.25 KB/s) `02 81`-framed data before
  settling back into the 346 KB/s video stream.

*Radiometric demonstrably worked before:*

- Status-log history: at **14:43** streaming worked ("streaming: 25 frames" →
  "500 frames"), so this camera/firmware *can* produce radiometric frames.
  Something changed since then (mode/state), not the code.

**State of the tree:** branch `dev`; `tools/boot_listener.py` is new and
**uncommitted** (diagnostic aid); **no product code changed** this session.
`tests/test_offline.py` + `tests/test_thermal.py` still green (untouched).
Not pushed. `main` untouched.

**Open questions:**

1. Why is iface 1 **EBUSY for ~44 s** after boot? (Firmware init holding the
   interface? uvcvideo? a stale handle from a previous process?)
2. Did the camera disconnect because the user unplugged it, or did it crash /
   power-cycle on its own?
3. Does iface 1 become claimable if we wait **> 44 s**? Does the camera ever
   boot *radiometric*, or does it always default to video?
4. What puts the camera into radiometric mode — a vendor control on the
   `VC_EXT_UNIT` (GUID `41769ea2-…`), the iOS/GOYOJO app, or a camera setting?
5. What was different at the 14:43 success (camera state / firmware / session)?

**Next steps (in order):**

1. **Re-run `tools/boot_listener.py`**, but after re-plug **wait > 60 s** to see
   whether iface 1 frees up and what the boot stream looks like once it does.
   Confirm with the user whether the ~44 s disconnect was manual or a crash.
2. **Test the uvcvideo hypothesis (needs root):** unbind `uvcvideo` from
   `1-4:1.0` (or blacklist it), replug, and see whether the camera boots
   *radiometric*. If yes, the fix is to keep uvcvideo off the device (or switch
   mode) before claiming.
3. **Dig the vendor control surface:** the `VC_EXT_UNIT` GUID `41769ea2-…` and
   the VS_EXT_UNITs "YUY2"/"NV12" are the likely mode-switch surface; compare
   against what the GOYOJO/InfiRay app sends if a USB capture is available.
4. **Check the vendor app:** does GOYOJO / THG Start expose a "radiometric /
   measure mode" that must be enabled before thgmini can see the plane?
5. Once a live radiometric stream is restored: finish the **step-1 live smoke
   check** (palette/invert/units), then proceed to **step 2** (measurement
   tools, plan §A.1–A.7).

**Gotchas (new this session):**

- **The camera is dual-mode and is currently in UVC video mode.** thgmini has
  **no mode-switch logic** — it assumes the camera is already radiometric. A
  mode guard/switch is a candidate follow-up (see next steps).
- **After boot, iface 1 is EBUSY for ~44 s** — don't conclude "camera broken"
  from one early failed claim; wait and retry.
- The `02 81` framing is the vendor *transfer* framing and appears in **both**
  modes; the **payload** is what differs (gray plane vs video). Don't infer
  radiometric from `02 81` alone.
- `plane_of()`'s gray band (3000–7000, min>1000, max<7500) is a good
  discriminator: video payload is full-range u16 (min ~0, max ~65535) and fails
  it; radiometric passes.
- **Never kill `UVCAssistant` / system processes** to free the device (freezes
  the machine). `tools/boot_listener.py` is an ordinary user process — safe to
  kill.
- `devices.find()` / claim helpers need the `usb` package (not just
  `usb.core`); `Endpoint` objects are not iterable; a direct
  `GET_DESCRIPTOR(0x24)` on iface 1 stalls (pipe error) — read the whole config
  descriptor via iface 0 instead.

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect: ALL THERMAL TESTS PASS
# boot capture (run first, then unplug/replug; wait >60 s after re-plug):
.venv/bin/python tools/boot_listener.py 300
```

---

## 2026-12-22 — roadmap steps 0–1 implemented (branch `dev`)

**Current focus:** implementation kickoff on new branch `dev` (cut from
`docs/feature-planning` @ `398407e`). Step 0 (module refactor) and step 1
(quick wins: units + palettes/inversion) are done; step 2 (measurement
tools) is next.

**What changed (branch `dev`, commits `5ea512d`, `f59210a`):**

- `5ea512d` step 0: created `src/thermal.py` (MODELS, L_env, T4, make_lut,
  THG_LUT_B64, FRAME/W/H/PLANE moved out of `thgmini.py`, re-exported there
  so `tests/test_offline.py` keeps passing); stubs `src/measure.py`,
  `src/scenes.py`, `src/radiometric_io.py` with planned APIs documented.
- `f59210a` step 1: `thermal.make_lut(name, invert=False)` + new palettes
  `white_hot`/`black_hot`/`arctic`; `thermal.to_unit`/`fmt_t`/`UNITS` for
  °C/°F/K (display-only; math stays °C). GUI: Units combobox + "Invert
  palette" checkbox in the Image section; palette combobox extended; markers,
  OSD block and legend ticks all format via `fmt_t`. New
  `tests/test_thermal.py` (palettes, inversion symmetry, units).

**State of the tree:** branch `dev`, working tree clean, 2 commits ahead of
`docs/feature-planning`. Not pushed. `main` untouched.

**Verification done:** `tests/test_offline.py` + `tests/test_thermal.py`
both green; GUI launch smoke (window + tick loop, no crash); offline render
smoke over 7 palettes × invert × 3 units on a synthetic plane; `_rot_pos`/
`_unrot_pos` round-trip under rotation + mirror.

**Next steps (in order):**

1. **Live GW192A smoke check** of step 1 (palette/invert/units in the live
   view) — the only guardrail item still open for steps 0–1.
2. **Step 2:** measurement tools (plan §A.1–A.7) in `src/measure.py` +
   `tests/test_measure.py`: Tool/MeasurementManager model first (pure,
   offline-testable), then canvas interaction (A.3 state machine), render
   integration, results table, presets. Critical path — alarms (step 3) and
   capture (step 6) hang off it.
3. Confirm **D2** (radiometric format) before starting step 6.

**Gotchas (new this session):**

- `black_hot` must be built from the *reversed* linspace (`t[::-1]`), not
  `1.0 - t`: `(255-i)/255` vs `1 - i/255` differ by 1 ULP and the `**1.25`
  exponentiation amplifies it into ±1 RGB steps — the invert-symmetry test
  caught this.
- `thgmini.py` re-exports the moved thermal names (`from thermal import …`);
  keep that when adding new pure helpers so `test_offline.py` (`import
  thgmini as m`) keeps working.
- Previous-session gotchas still apply (certified anchors, sensor-space
  geometry, plug-in race / udev for live checks).

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python tests/test_thermal.py     # expect: ALL THERMAL TESTS PASS
.venv/bin/python src/thgmini.py            # GUI smoke (camera required for live)
```

---

## 2026-12-22 — planning phase completed

**Current focus:** feature planning for closing the gap vs. major thermal apps.
Implementation not started.

**What changed (branch `docs/feature-planning`, on top of `main` @ `5566017`):**

- Added `docs/GAP_ANALYSIS.md` — thgmini vs. FLIR ONE / Seek / InfiRay /
  Topdon / Testo / Hikvision / Guide / THG Start / DIY-Thermocam; feature
  matrix + prioritized gaps.
- Added `docs/IMPLEMENTATION_PLAN.md` — detailed plan for groups A (measurement
  tools), B (alarms), C (display/imaging), D (capture/media), F (advanced
  radiometry); E and G deferred; includes module-refactor prerequisite (§1),
  key decisions D1–D6, tests and acceptance criteria per group.
- Added `docs/ROADMAP.md` — the desirable implementation path (steps 0–7,
  critical path `0 → 2 → (3, 6)`, parallel tracks 1 and 5, guardrails).
- Added `AGENTS.md`, `docs/STATUS.md`, `docs/HANDOVER.md` (this file).

**State of the tree:** branch `docs/feature-planning`; working tree clean after
the docs commit. `main` untouched. Not pushed yet.

**Next steps (in order):**

1. Confirm decision **D2** (radiometric format: embedded `APP2` segment —
   recommended — vs. sidecar files). D1 (module refactor) is recommended "yes".
2. **Step 0:** module refactor per plan §1 — move `MODELS`/`L_env`/`T4`/
   `make_lut`/constants into `src/thermal.py` (re-export from `thgmini` so
   `tests/test_offline.py` keeps passing), create stub `measure.py`,
   `scenes.py`, `radiometric_io.py`.
3. **Step 1:** °F/K units (C.7) + extra palettes & inversion (C.1).
4. Then follow `docs/ROADMAP.md`; update `docs/STATUS.md` checkboxes as steps
   complete.

**Gotchas:**

- `tests/test_offline.py` imports `thgmini as m` and asserts on `m.make_lut`,
  `m.T4`, `m.L_env` — when refactoring, re-export moved names from `thgmini`
  (or update the test) or the suite breaks.
- Calibration anchors are certified (see `docs/TEMPERATURE.md` and
  `test_t4_anchors`); any change to `T4`/`L_env` must keep them passing —
  group F's atmosphere work defaults to `tau=1` for exactly this reason.
- Measurement geometry must live in sensor coordinates and map through
  `_rot_pos`/`_unrot_pos` (rotation + mirror) — don't store screen coords.
- Live smoke test needs the physical GW192A: macOS requires the plug-in race
  (arm → replug); Linux needs `udev/60-thgmini.rules` installed + replug.

**How to verify:**

```
.venv/bin/python tests/test_offline.py     # expect: ALL OFFLINE TESTS PASS
.venv/bin/python src/thgmini.py            # GUI smoke (camera required for live)
```