# MODE_SWITCH_PLAN — GW192A video → radiometric mode switch + frame parser

> **⚠️ UPDATE 2026-12-23 (empirical probing):** Phase 0 was done **empirically
> on the live camera** instead of via radare2, and the plan's core assumption is
> **superseded**. The mode switch is a **plain UVC probe-blob control**
> (`wIndex=1`, mode in blob bytes [2:4]: `01 03`=radiometric / `02 02`=video;
> read `GET_CUR(0xA1,0x81,0x0100,1,48)`, set read-modify-write
> `SET_CUR(0x21,0x01,0x0100,1,blob)`) — **not** ISUSB `CommHead`/2033, and
> **no login/AES**. The handover's `wIndex=(1<<8)|0x0a` addressing returns
> `Entity not found`. Phases 1–5 below still apply but should be re-read against
> the simpler mechanism; see **HANDOVER.md 2026-12-23 (empirical probing)** and
> **USB_PROTOCOL_RE.md §Empirical live-device findings**. The ISUSB/login/
> radare2 content is retained for reference (other commands) but is **out of
> scope** for the mode switch.

**Created 2026-12-23.** Implementation plan for clearing the project's active
blocker: the GW192A enumerates in **UVC video** mode, thgmini never sends the
vendor mode command, so `Live` decodes 0 frames. All protocol findings come
from the RE + radare2 sessions recorded in
[HANDOVER.md](HANDOVER.md) (2026-12-22 entries) and
[STATUS.md](STATUS.md) §Done. This plan turns those findings into shipped
code.

**Scope:** ISUSB framing + `USB_THERMOMETRY_MODE` (2032 get / 2033 set) +
`THERMOMETRY_STREAM_ENCODE_PARAM` (2129/2130) + a correct
`ifr_raw_pack_header` frame parser. **Out of scope:** login/AES unless Phase 0
proves it mandatory (fallback path below), full video-mode support, new device
profiles.

**Branch:** `feat/mode-switch` cut from `dev` (per AGENTS.md: one logical
change per commit, feature branch). Docs-only prep commits may land on `dev`
first.

---

## What we know (from the handover — do not re-derive)

- **Camera is dual-mode**: UVC video (YUY2/NV12, ~346 KB/s) or radiometric
  (~846 KB/s expected). Boots in video mode; mode is *not* selectable via
  VS_PROBE/COMMIT bytes (swept and ruled out).
- **Control surface:** vendor extension unit on **iface 0**, `bUnitID=0x0a`,
  GUID `41769ea2-04de-e347-8b2b-f4341aff003b`, `bNumControls=1`,
  `bControlSize=3`. Transfers use the UVC `SET_CUR`/`GET_CUR` shape:
  `bmRequestType=0x21` (out) / `0xA1` (in), `bRequest=0x01/0x81`,
  `wValue=(selector<<8)`, `wIndex=(iface<<8)|unit_id` (low byte = unit 0x0a).
- **Payload = ISUSB frame**: `CommHead{wHeadLen, byHeadVersion, dwLength,
  dwCommand, dwDataLen, dwUserID, dwSessionID, byNumOfTransData}` + payload;
  `dwCommand` = 2033 for THERMOMETRY_MODE set. Payload is XML-serialized
  (TinyXML) per `ConvertData<USB_THERMOMETRY_MODE>` at `0x10224b64f`.
- **Frame format in radiometric mode:** `Raw Data Info Header`
  (`IMAGE_RAW_DATA_MAGIC_HEAD`) → `ifr_raw_pack_header{w,h,headerSize,
  totalLen,rawTotLen,tmDataLen,gainVal,occupyBits,validBits,…}` → bit-packed
  raw + separate temperature segment; possibly compressed. The current
  "plain 96×96 u16 at a fixed offset" assumption (`plane_of`) is wrong.
- Vendor transfer framing `02 81` + 1002-B chunks exists in **both** modes;
  framing alone does not identify radiometric data.

## What is still uncertain (Phase 0 targets)

1. Exact `CommHead` byte layout/packing (field sizes, endianness, any checksum
   field beyond the listed ones).
2. Literal constant values: `byHeadVersion`, `dwUserID`, `dwSessionID`,
   `byNumOfTransData`, and the **UVC selector** (assumed `0x01`, "first
   control in the extension unit").
3. Whether the **login/AES handshake** (`INTER_AES_KEY_REQ` →
   `INTER_LOGIN_INFO` → `INTER_ENCRYPT_AND_CHKSUM`) is mandatory before a
   mode-set is accepted, or whether plain commands work.
4. The exact XML payload schema of `USB_THERMOMETRY_MODE` (element/attribute
   names, mode value encoding — which integer means radiometric).

---

## Phase 0 — Close the unknowns (radare2, offline, no camera)

Anchors confirmed working in the 98 MB main binary:

| Target | Address / how |
|---|---|
| `ConvertData<USB_THERMOMETRY_MODE>` serializer | `0x10224b64f` — trace to find the XML template strings and the UVC call |
| `CUsbCommandConfig<2033, tagUSB_THERMOMETRY_MODE>::Excute` | `0x102407310` (alt `0x1067a1869`) — ISUSB `dwCommand` + payload build |
| `CUsbDriverLibuvc::DoControlDataSyncDetached` | `0x10223714c` log format — find the **call site** for cmd 2033 to read the literal `byRequestType/wValue/wIndex` |
| `CUsbProtocolISUSB::PackageSendData` | `0x102239336` — CommHead field offsets + version constant |
| Command-name table | `0x102242761` — confirm 2032/2033, 2129/2130 neighbors |

Deliverable: a short `docs/CAMERA_PROTOCOL.md` (or an appendix section here)
recording the recovered constants: CommHead layout, selector value, payload
XML, login-required yes/no, and the mode integer values.

**Exit criterion:** every item 1–4 above has a concrete value or an explicit
"unknown, empirical fallback" note.

**Fallback if disassembly stalls:** empirical probing with the camera —
send candidate CommHead/selector variants via a scratch script and watch the
stream rate with `tools/boot_listener.py`. Cheap variants first (no login),
login stub second.

## Phase 1 — `src/usb_protocol.py` (pure module, offline-testable)

New importable module per AGENTS.md conventions (no tkinter, no pyusb
dependency at import time — bytes in/out only):

- `ISUSBCommHead` dataclass + `pack()` / `unpack()` (little-endian; exact
  layout from Phase 0).
- `build_thermometry_mode_set(mode: int) -> bytes` — full ISUSB frame for
  cmd 2033 with the recovered XML payload.
- `build_thermometry_mode_get() -> bytes` — cmd 2032.
- `build_stream_encode_param(stream_with_raw=1, image_mode=…,
  temp_range_idx=…, raw_upload_interval=…)` — cmd 2130 (2129 = get).
- `uvc_ctrl_params(selector: int, iface: int, unit: int) -> (req_type,
  req, w_value, w_index)` helper so devices.py and tests share one source of
  truth.
- `parse_ifr_raw_pack_header(buf: bytes) -> IfrRawPackHeader` — parses the
  raw-data-info header + pack header.
- `unpack_raw_plane(buf, header) -> np.ndarray(u16, (H, W))` — bit-unpack
  (`occupyBits`/`validBits`) + merge the `tmDataLen` temperature segment;
  handle the compressed case (`unCompress`/`BareBlock`) or raise a clear
  "not implemented" for it.

**Tests — new `tests/test_usb_protocol.py`:**

- CommHead pack/unpack round-trip; known-good golden bytes if Phase 0 yields
  a captured example.
- Mode-set frame structure (dwCommand == 2033, lengths consistent).
- Bit-unpacker against synthetic frames built with known raw values
  (e.g. ramp 0..65535 at 14/16 occupy bits) and a synthetic temp segment.
- Header parse on a hand-built `ifr_raw_pack_header` blob.

**Exit:** `tests/test_usb_protocol.py` green; no GUI/USB import needed.

## Phase 2 — `src/devices.py`: USB transport helpers

- Constants: `MODE_VIDEO`, `MODE_RADIOMETRIC` (values from Phase 0),
  `VC_UNIT_ID = 0x0A`, `VC_IFACE = 0`.
- `get_thermometry_mode(dev) -> int | None` — GET_CUR on the extension unit;
  returns parsed mode or `None` on stall/timeout (never raises into callers).
- `set_thermometry_mode(dev, mode) -> bool` — builds the frame via
  `usb_protocol`, sends with `dev.ctrl_transfer(0x21, 0x01, selector<<8,
  (VC_IFACE<<8)|VC_UNIT_ID, payload)`. Note: iface 0 is bound by `uvcvideo`,
  but **control transfers on endpoint 0 need no interface claim** — confirm
  this works with pyusb while iface 1 is claimed by us.
- `set_stream_encode_param(dev, params) -> bool` — same shape, cmd 2130.
- Optional `login(dev)` stub — only if Phase 0 says login is mandatory.

**Exit:** helpers importable and unit-testable with a mock `dev` object
(recording ctrl_transfer calls); no live camera needed.

## Phase 3 — `src/thgmini.py` `Live` integration

- New `_set_mode(dev, usb)` helper, called from **both** connection paths
  (`_connect_direct` on Linux and after the plug-in race wins on macOS) —
  factor out so it is not duplicated:
  1. `get_thermometry_mode()`; if already radiometric, log and skip.
  2. `set_thermometry_mode(MODE_RADIOMETRIC)`; poll GET_CUR up to ~3 s.
  3. Optional `set_stream_encode_param(...)` for raw stream + sane
     `temp_range_idx`/`raw_upload_interval` (defaults chosen to match the
     observed ~12.5 fps radiometric rate).
  4. **Verify by observation, not just ack:** after switching, watch the bulk
     stream for ~2 s; success = rate jumps toward ~846 KB/s and/or
     `plane_of`/new parser accepts a frame. Log `mode switched to radiometric`
     or `mode switch failed (…); reading anyway`.
- **Never regress:** on any failure (timeout, stall, EBUSY) fall through to
  the current read-anyway behavior. The mode switch is additive.
- Handle the known boot quirk: iface 1 can be **EBUSY ~44 s** after a
  power-cycle — the existing retry loop in `_connect_direct` covers this;
  make sure the mode attempt happens only after a successful claim, and that
  a mode-switch failure does not tear down the connection.
- Watch for **re-enumeration after mode change** (0106↔0102 observed): if the
  device disappears after SET_CUR, re-run the connect flow once and retry the
  switch.
- Status-log strings routed through the existing `_log`/status path so the
  GUI shows what happened.

**Exit:** offline test still green; GUI launches; live check deferred to
Phase 5.

## Phase 4 — Frame parser integration (`radiometric_io.py` + `thgmini.py`)

- Move the live frame decode (`strip_headers` + `plane_of` in `thgmini.py`)
  behind a new `radiometric_io.decode_frame(chunk) -> plane_u16 | None` that
  uses `usb_protocol.parse_ifr_raw_pack_header` + `unpack_raw_plane`.
- Keep `plane_of` as a **fallback discriminator** during the transition: try
  the new parser first, fall back to the gray-band heuristic (which also
  protects against video-mode payloads).
- Keep `strip_headers`' 1002-B resync logic; the new parser sits on top of
  the stripped payload.
- **Tests:** extend `tests/test_usb_protocol.py` (or a new
  `tests/test_radiometric_io.py`) with end-to-end synthetic frames:
  build → encode → decode → compare plane; plus malformed/truncated input
  returning `None` instead of raising.

**Exit:** synthetic radiometric frames decode to the exact input plane;
existing `test_offline.py` + `test_thermal.py` untouched and green.

## Phase 5 — Live validation (needs the physical GW192A) — ✅ DONE 2026-12-23

> **Status (2026-12-23, `d00e999`):** exit criteria met and exceeded. Live
> end-to-end passes: mode check/switch (`_set_mode`, fast path) → claim →
> radiometric stream → `decode_frame` → render. The fixed-`FRAME` read loop
> was found defective (live stride is state-dependent, 19242/38484 B ≠ 67724)
> and replaced by the stride-agnostic `radiometric_io.FrameScanner`; GUI smoke
> sustains **~12.5 fps** (250 frames / ~18 s), temp mean 22.80 °C, sanity OK;
> all six offline suites green. Details: HANDOVER 2026-12-23 (Phase 5 fix).

1. Re-plug camera; run `tools/boot_listener.py 300` first as a baseline
   (patience >60 s for the post-boot EBUSY window).
2. Run the app; confirm status log shows `mode switched to radiometric`,
   stream rate ~846 KB/s, frames rendering.
3. Complete the **step-1 live smoke check** that was blocked by this
   (palette/invert/units) — that unblocks roadmap step 2.
4. Re-arm/adjust `tools/boot_listener.py` if new quirks appear; record
   findings in HANDOVER.

**Exit criteria:** ≥30 s of stable radiometric streaming with correct
temperatures sanity-checked against the certified anchors workflow; no
regressions in the offline suite.

---

## Risks & mitigations

| Risk | Mitigation |
|---|---|
| Login/AES handshake mandatory | Phase 0 decides; fallback = implement minimal login stub in Phase 2 |
| XML payload schema wrong | Golden-byte test from a disassembly-captured example; empirical probe as fallback |
| Selector value ≠ 0x01 | Verified in Phase 0 call-site; devices.py keeps it a constant |
| Camera re-enumerates or crashes on mode set | One retry of the whole connect flow; never auto-retry more (camera has no battery — it dies on unplug, so avoid unplug-dependent tricks) |
| Post-boot EBUSY ~44 s misread as failure | Existing retry loop; log clearly; don't tear down |
| Compressed radiometric frames (`unCompress`) | Raise clear error + keep legacy path; decompression is a follow-up task |
| Regression on the working macOS race path | Mode switch is additive with fail-through; both paths share one helper, tested by inspection + live run |

## Guardrails (from AGENTS.md / ROADMAP.md)

- Tests first-class: every phase lands with its tests green; run
  `tests/test_offline.py` + `tests/test_thermal.py` + the new suites before
  calling a phase done.
- Pure logic in modules (`usb_protocol.py`, `radiometric_io.py`); GUI stays
  thin.
- No new dependencies (stdlib + numpy + pyusb only).
- Calibration untouched (`T4`/`L_env`/anchors) — this work is transport-layer
  only.
- Commits: `thgmini: …` / `docs: …` style, one logical change per commit,
  on `feat/mode-switch`.
- Update `docs/STATUS.md` + `docs/HANDOVER.md` at the end of every session.