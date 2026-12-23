# USB protocol reverse engineering — working notes

> Isolated worklog for RE of `Applications/THG Start.app/WrappedBundle/THG Start`.
> Deliberately separate from `HANDOVER.md` / `STATUS.md` (other agents use those).
> Scope: GW192A-class USB transport, session, command catalogue, streaming and
> frame formats. Facts only; evidence addresses are virtual addresses in the
> arm64 Mach-O binary (preferred base `0x100000000`).

**Last updated:** 2026-12-23

## Status

- [x] Baseline / tooling
- [/] Transport & control plane (UVC control path mapped; selectors partial)
- [/] ISUSB framing & transfer state machine (CommHead / RetHead mapped)
- [/] Login / crypto sequence (handshake, command IDs and context layout mapped; crypto primitives partial)
- [/] Command catalogue & serializers (thermal command IDs and core wire layouts mapped)
- [ ] Streaming / radiometric frame format
- [ ] End-to-end sequence and validation notes

## Evidence conventions

- **Confirmed**: traced in disassembly (addresses cited) or literal bytes.
- **Inferred**: consistent with strings/fields but one or more links unverified.
- **Unknown**: not yet traced.

Prior handover claims are treated as hypotheses and re-checked below.

## Binary / analysis baseline

- Mach-O 64-bit arm64 iOS executable, stripped, `baddr=0x100000000`.
- `__TEXT.__text`: `0x100004000`, file offset `0x4000`, size `0x2025d4c`.
- 129,014 function starts recovered from `LC_FUNCTION_STARTS`.
- 3,855 remaining symbols (mostly third-party; no `CUsb*` method symbols).
- C++ class/method names survive mainly in RTTI/typeinfo strings and log format
  strings, e.g. `CUsbDriverLibuvc::DoControlDataSyncDetached[...]` at
  `0x10223714c`, source path string at `0x102236830`.
- Direct ADRP+ADD and BL xref scans are done outside the repo in `/tmp/thg_re.py`.
  Avoid whole-binary r2 auto-analysis (too slow on this stripped binary);
  use targeted `pd` around function starts.

## Confirmed findings

### UVC control transfer leaf (`CUsbDriverLibuvc`)

`CUsbDriverLibuvc::DoControlDataSyncDetached` is identified by its unique log
format string; its function is at `0x100445e48`.

Control request structure (`x2` argument), confirmed from field accesses:

| Offset | Width | Use |
|---:|---:|---|
| `+0x00` | u32 | direction/type (`0` → set direction bit 7, `1` → clear bit 7) |
| `+0x04` | u32 | output: positive transfer length |
| `+0x08` | ptr | data buffer |
| `+0x10` | u32 | `dwDataLen` passed as libusb `wLength` |
| `+0x14` | u32 | timeout passed as libusb timeout |
| `+0x18` | u8 | `bmRequestType` (bit 7 adjusted from `+0x00`) |
| `+0x19` | u8 | `bRequest` |
| `+0x1c` | u16 | `wValue` |
| `+0x1e` | u16 | `wIndex` |

The struct is passed to `0x10047f788` with:
`(dev_handle, bmRequestType, bRequest, wValue, wIndex, data, length, timeout)`,
matching `libusb_control_transfer`. The call site at `0x100445eb8` confirms the
argument mapping.

**Important correction to prior handover:** the logged `Sub-function` byte is
**not** the low byte of `wIndex`. At `0x100445ef0`/`0x100445f00`,
`x13 = ((u8 *)data_ptr)[2]`; that same value is placed in both the
`Sub-function` and `Data[2]` vararg slots (`0x100445f1c`, `0x100445f28`).
`wIndex` comes from the struct's `+0x1e` field. So the error-message
`Sub-function` is actually `data[2]` of the vendor control transfer.

`0x10047f788` is the direct libusb control-transfer wrapper; `0x10047eef4`
maps the negative libusb status to a string for the error log. Success stores
the positive libusb transfer count at `struct+4` and returns 0; negative status
logs the packet and returns -1.

### UVC command wrapper layer (`CUsbDeviceVideoBase`)

- `0x100443824` is the method containing the
  `CUsbDeviceVideoBase::UVCControlTransfer() -failed to DoControlDataSyncDetached`
  log (`0x102235dc4`). It builds at least two requests through the control struct:
  - `bmRequestType=0xa1`, `bRequest=0x85` (UVC `GET_LEN`), `wValue=0x0400`,
    `wLength=4`.
  - `bmRequestType=0x21`, `bRequest=0x02`, `wValue=0x0300`,
    `wLength=0x0e`.
- `0x100443ab4` is identified by the `HoldCommand, CSID...` format string
  (`0x102235f46`) as the `HoldCommand` helper; `0x100443bc4` is identified by
  `SwitchCommand, GET_LEN[%d]` (`0x102235fa9`).
- `SwitchCommand` calls the control-transfer wrapper with `wValue=0x500` and
  builds the stacked request prefix bytes `0x21 0x02` (`bmRequestType=0x21`,
  `bRequest=0x02`). Exact command payload and CSID/Sub-function encoding still
  need tracing.

### CRC / checksum routines

- `0x100443e20`: CRC16 helper.
- `0x100443f1c`: CRC32 helper with reflected polynomial `0xEDB88320` (source
  path string references `.../CheckSum.cpp`).
- These helpers are the likely checksum primitives for `INTER_ENCRYPT_AND_CHKSUM`
  and stream packets; call sites still need confirmation.

### ISUSB request `CommHead` (confirmed from `0x10044c6c8`)

This function is a `CUsbProtocolISUSB::PackageSendData` instantiation (unique
log format at `0x102239323`). It writes the wire header to `x19` from a
protocol/config object at `[x20+0x18]`; all multi-byte fields are endian-swapped
by `0x10043b6a8` before storing.

| Wire offset | Width | Value / config source | Log name |
|---:|---:|---|---|
| `+0x00` | u16 | constant `0x24` | `wHeadLen` |
| `+0x02` | u8 | constant `0x10` | `byHeadVersion` |
| `+0x03` | u8 | not written here (reserved/padding) | — |
| `+0x04` | u32 | `config+0x04` | `dwLength` |
| `+0x08` | u32 | `config+0x18` | `dwDataLen` |
| `+0x0c` | u32 | `config+0x3c` | `dwUserID` |
| `+0x10` | u32 | `config+0x40` | `dwSessionID` |
| `+0x14` | u32 | `config+0x00` | `dwCommand` |
| `+0x18` | u8 | `config+0x44` | `byNumOfTransData` |
| `+0x19..0x23` | 11 B | not written by this routine | reserved |

Payload starts at **`+0x24`**. The total outgoing length written back through
`x21` is `0x28 + payload_len`: the 0x24-byte head plus a **4-byte trailer**
after the payload. If `config+0x30 == 0`, the payload length is rounded up to a
16-byte boundary (`(len + 0xf) & ~0xf`) before adding `0x28`. The trailer's
content/checksum meaning is not yet traced.

An alternate converter at `0x100459d08` independently confirms the header layout:
it copies five u32 fields from source offsets `+4,+8,+0xc,+0x10,+0x14` to the
same wire offsets and byte `+0x18`, requires destination capacity
`>= source[+0x10] + 0x24`, and copies the payload from `source+0x24` using
length `source+0x10`.

### ISUSB response `RetHead` (confirmed from `0x100459338`)

`CUsbProtocolISUSB::ProcessRetHead` (`0x100459338`) validates a **different**
0x20-byte response header:

| Wire offset | Width | Validation / use |
|---:|---:|---|
| `+0x00` | u16 | must equal `0x20` (response head length) |
| `+0x02` | u8 | must equal `0x10` (version) |
| `+0x0c` | u32 | must equal expected session ID |
| `+0x10` | i8 | status/return index; must be `0..14`; indexed into table `0x102406640` |
| `+0x20` | — | response payload begins here |

The status table at `0x102406640` maps indices `0..14` to returned codes:
`0, 0x101, 0x102, 0x103, 0x104, 0x105, 0x106, 0x107, 0x108, 0x109, 0x10b,
0x10a, 0x146, 0x148, 0x14b`. The routine logs `Ret code=0x%X`.
`0x1004592b8` endian-swaps the 16-bit field at `+0`, and the 32-bit fields at
`+4`, `+8`, `+0xc` of this response head.

**Important:** request and response head layouts are not interchangeable:
request `sessionID` is at `+0x10`, response `sessionID` is at `+0x0c`; request
head length is `0x24`, response head length is `0x20`.

### ISUSB payload bodies mapped so far

- **`INTER_ENCRYPT_AND_CHKSUM` response** (`ParseRecvData` at `0x100459540`):
  after the 0x20-byte `RetHead`, body is at `+0x20` and is 0x20 bytes. The
  parser logs/uses bytes at body offsets `+4=byAESType`, `+5=byCheckSumType`,
  `+6=byRSAType`, `+7=byActiveState`; it requires total received size `> 0x3f`.
- **`INTER_ENCRYPT_AND_CHKSUM` request helper** (`0x100459468`): requires output
  capacity `> 0x1f`, copies a 0x20-byte input body to the destination, and sets
  body `+0x00` to u16 `0x20`, `+0x02` to u8 `0x10` (body self-head).
- **`INTER_AES_KEY_REQ` request helper** (`0x100459764`): requires output
  capacity `> 0x1f`; writes u16 `0x20` at body `+0`, u8 `0x10` at `+2`, and
  copies only input byte `+4` to body `+4`. This appears to be a 0x20-byte
  body whose active request selector is at `+4`.
- **`INTER_LOGIN_RES` response** (`ParseRecvData` at `0x100459ae8`): validates
  the response head via `0x10045967c`/`0x100459338`, then copies 0x20 body
  bytes from input `+0x20` to the output structure; body `+0` is a swapped u16,
  body `+4` and `+0x10` are swapped u32 fields.

### ISUSB login/session command IDs (confirmed)

| Command | Name / use | Request payload | Expected response payload | Source |
|---:|---|---:|---:|---|
| `0x10` | encryption/checksum capability negotiation | `0x20` | `0x20` | `0x1004475a4` (used by `Login`) |
| `0x12` | AES key exchange | `0x20` | `0x40` | `0x10044789c` |
| `0x13f` | random values for challenge login | `0` | `0xb0` | `0x100447a88` (`GetRandomRes`) |
| `0x13` | device registration/session setup | `0` (see note) | `0x80` | `0x100447d20` (`GetRegisterDevRes`) |
| `0x14` | login | `0xa0` | `0x20` | `0x100447e00` (`GetLoginRes`) |
| `0x15` | logout | `0` | `0` | `0x1004480dc` (`GetLogoutRes`) |

These lengths are the transaction-descriptor request/response lengths passed to
`0x10054d2b4`; the wire request body has its own `u16 0x20`/`u8 0x10` self-head
where present. `GetRegisterDevRes` uses the no-payload send wrapper
`0x10044ca88`; when `ctx+0x2b != 0` it sets a local descriptor/context field
to `1`, whose wire effect is not resolved yet.

### `CUsbDeviceACSConnection` session context and login methods

`Login` is `CUsbDeviceACS::Login` at `0x100446e74`; its connection/protocol
context is `ctx = *(void **)(device + 0x2d8)`. The login state field
`*(int *)(device + 0x10)` must not already equal `3` (otherwise it logs
`USB_ERROR_RELOGIN`). On success it is set to `3`.

Confirmed context layout (offsets from `ctx`):

| Offset | Width | Meaning / evidence |
|---:|---:|---|
| `+0x00` | u8 | selected AES type (`1`, `2`, or `4`) |
| `+0x01` | u8 | selected AES key length (`0x10`, `0x18`, `0x20`) |
| `+0x02` | up to 0x20 B | AES key material; prefix header is set by `SetAESKey` |
| `+0x23` | u8 | raw response `byAESType` |
| `+0x24` | u8 | local supported-AES bitmask |
| `+0x26` | u8 | local supported-RSA bitmask |
| `+0x27` | u8 | selected RSA type (`1`, `2`, `4`, or `0`) |
| `+0x28` | u8 | raw response `byCheckSumType` |
| `+0x29` | u8 | local supported-checksum bitmask |
| `+0x2a` | u8 | selected checksum type (`1` or `2`) |
| `+0x2b` | u8 | challenge/password-login flag; set to `1` when AES response byte `+4` has bit 7 set |
| `+0x2c` | 0x40 B | first random block from `INTER_RANDOM_RES` body `+4` |
| `+0x6d` | 0x40 B | second random block from `INTER_RANDOM_RES` body `+0x44` |
| `+0xae` | u16 | iteration/count value from `INTER_RANDOM_RES` body `+0x84` |
| `+0xb0` | 0x40 B | generated challenge/password block from `GenerateIrreversiblePassword` |
| `+0x588` | ptr | object whose `+0x10` field is zeroed when AES-response byte `+7` (`byActiveState`) is nonzero |

- `SetAESKey` (`0x1004474c8`): rejects a NULL key or key size outside
  `{0x10, 0x18, 0x20}`; writes a little-endian u16 header at `ctx+0` using
  post-index addressing, then copies key bytes to `ctx+2`. Header values are
  `0x1001` (16 B, type `1`), `0x1802` (24 B, type `2`), `0x2004` (32 B, type
  `4`). This means the prefix is `u8 type` at `ctx+0` and `u8 key_len` at
  `ctx+1`.
- `Login` pre-installs a default 16-byte key before the first exchange:
  `ctx+0=1`, `ctx+1=0x10`, and raw key bytes copied from `0x102405f2c`
  (`79 a1 63 72 c9 87 45 bf 8f 89 a0 38 03 e9 1e 2c`).
- `DetermineAesKey` (`0x100447984`): reads parsed `INTER_AES_KEY_RES` output at
  `+4` flags, `+5` key length and `+6..` key bytes. Bit 0 requires key length
  `0x10`, bit 1 requires `0x18`, bit 2 requires `0x20`; a flag/length mismatch
  or no recognized bit logs error `0x33`. It then calls
  `SetAESKey(ctx, response+6, key_len)`.
- `GetRandomRes` (`0x100447a88`) sends command `0x13f` with request body length
  `0`, response length `0xb0`; on success it writes the 64-byte blocks and u16
  count into `ctx+0x2c`, `ctx+0x6d`, `ctx+0xae` as listed above.
- `GenerateIrreversiblePassword` (`0x100447bcc`) receives
  `(ctx, szUserName[32], szPassword[16], out[64])`. It calls
  `0x10054d044(username, password, ctx+0x2c, scratch, 0x400)`: that helper
  requires `strlen(username) <= 0x20`, `strlen(password) <= 0x10` and
  `strlen(ctx+0x2c) == 0x40`, forms the string
  `username || ctx+0x2c(random64) || password`, and emits its **SHA-256 as 64
  lowercase hex characters** (via `0x10054ccdc`, format
  `"%08x" * 8`). The generated 64-char hex string is stored at `ctx+0xb0`.
  If `out != NULL`, it then appends `ctx+0x6d` (treated as a NUL-terminated
  string) to that buffer, converts with `0x10054ccdc` in place while
  `i < ctx+0xae` starting at `i=1` (so `ctx+0xae - 1` hashes when `ctx+0xae >=
  2`; none otherwise), and copies the first `0x40` bytes to `out`.
- **Post-login challenge key finalize** (`0x100447f1c`, called by `Login` only
  when `ctx+0x2b != 0` and login succeeded):
  1. Copy 0x40 bytes `ctx+0xb0` to `ctx+0xf1` (0x400-byte string scratch).
  2. Hex-encode 4 bytes at `ctx+0x588->+0x2c8` into `ctx+0x4f1` via
     `0x10054d184` (format `%02x` per byte, capacity 0x10).
  3. Append `ctx+0x6d` and the 8-char hex string at `ctx+0x4f1` to
     `ctx+0xf1`.
  4. SHA-256 (`0x10054ccdc`) the string in place while `i < ctx+0xae`
     starting at `i=1` (`ctx+0xae - 1` times if `ctx+0xae >= 2`).
  5. Copy the first 0x20 bytes of `ctx+0xf1` to `ctx+2` (AES key material;
     `ctx+0`/`ctx+1` type/length prefix is not updated here).
  `Login` then invokes device virtual slot `vtable+0x50(device,
  login_response_body+0x10_u32)`.

### `DetermineEncryptMethod` and first exchange (`0x10`)

`CUsbDeviceACSConnection::DetermineEncryptMethod` is `0x100447714`. Its input
is the 0x20-byte body returned by `0x1004475a4`; it decodes bytes `+4..+7`:

| Body byte | Log/field name | Output into `ctx` |
|---:|---|---|
| `+4` | `byAESType` | raw byte at `ctx+0x23`; `byte & ctx+0x24` selects AES type |
| `+5` | `byCheckSumType` | raw byte at `ctx+0x28`; `byte & ctx+0x29` selects checksum type |
| `+6` | `byRSAType` | `byte & ctx+0x26` selects at `ctx+0x27` |
| `+7` | `byActiveState` | if nonzero, writes `0` to `ctx+0x588->+0x10` |

Selection priority is highest set bit first: bit 2 → `4`, bit 1 → `2`,
bit 0 → `1`. No supported AES bit logs error `0x34` /
`USB_ERROR_DEV_NOT_SUPPOTR_AES` and fails. No supported checksum bit logs
error `0x35` / `USB_ERROR_DEV_NOT_SUPPOTR_CRC` and fails; supported checksum
mapping is bit 1 → `2`, bit 0 → `1` (bit 2 and above ignored). For RSA there
is no failure path; no matching bit stores `0`.

If `byAESType` bit 7 is set, `ctx+0x2b` is set to `1` (challenge login path);
otherwise that field is left unchanged. The method logs
`m_byAESKeyLen`, `m_byAESTypeToUse`, `m_bySDKAESSupported`,
`m_bySDKChecksumSupported` at the end.

The first exchange helper (`0x1004475a4`, called by `Login` with the response
buffer and timeout) builds a zeroed 0x20-byte request body, writes only
`body+4 = ctx+0x24` and `body+5 = ctx+0x29`, and sends command `0x10` through
wrapper `0x10044819c` (`ConvertData`/`ParseRecvData` for
`INTER_ENCRYPT_AND_CHKSUM`). It returns `1` when the wrapper succeeds.

### Login handshake order

`CUsbDeviceACS::Login(device, pUsbLoginInfo, pDevRegRes)` at `0x100446e74`:

1. Validate `pUsbLoginInfo->wSize == 0x174` and `pDevRegRes->wSize == 0x164`;
   validate device/connection and not already logged in (`device+0x10 != 3`).
2. Read/clamp timeout from `pUsbLoginInfo+0x4`: `0 → 5000`, `1..999 → 1000`,
   `1000..5000 → unchanged`, `>5000 → 5000` ms. Initialize `SetAESKey` with
   the default 16-byte key.
3. Exchange 1: `0x1004475a4` (command `0x10`). On success call
   `DetermineEncryptMethod(ctx, response)` (`0x100447714`).
4. If `ctx+0x2b != 0`: call `GetRandomRes` (command `0x13f`), then call
   `GenerateIrreversiblePassword` into the 64-byte auth block. If
   `ctx+0x2b == 0`: call the AES exchange helper `0x10044789c` (command
   `0x12`), then `DetermineAesKey(ctx, aes_response)` (`0x100447984`), and
   copy 16 bytes from `pUsbLoginInfo+0x34` into the start of the 64-byte auth
   block (remaining bytes zero).
5. Exchange 3: `GetRegisterDevRes` (`0x100447d20`, command `0x13`) into an
   0x80-byte buffer.
6. Exchange 4: build the 0xa0-byte `INTER_LOGIN_INFO` payload and call
   `GetLoginRes` (`0x100447e00`, command `0x14`).
7. On login success, if `ctx+0x2b != 0`, call `0x100447f1c` to finalize the
   AES key and invoke device virtual `vtable+0x50` with login response body
   `+0x10`.
8. Map third/fourth response fields into `pDevRegRes`, set
   `device+0x10 = 3`, return success. If `GetLoginRes` fails, it still copies
   login response body `+0xc`/`+0x8` to `pDevRegRes+0x5c/+0x60`, logs
   `USB_ERROR_LOGIN`, and returns failure.

Timeout is tracked by `0x100447690(device, &stamp, &remaining_ms)`: it reads a
monotonic tick via `0x10043ed14`, subtracts elapsed time, and returns failure
when no time remains (`USB_ERROR_TIMEOUT`). `Login` calls it after each
exchange except the final one.

### Login payload and response field mapping

`pUsbLoginInfo` (`wSize = 0x174`) input layout confirmed by `Login`:

| Offset | Width | Meaning |
|---:|---:|---|
| `+0x00` | u32 | must equal `0x174` |
| `+0x04` | u32 | timeout in ms (clamped as above) |
| `+0x14` | 32 B | username; used only when `+0x74 == 0` |
| `+0x34` | 16 B | password; used only when `+0x74 == 0` |
| `+0x74` | u8 | flag: if zero use provided username/password; if nonzero keep defaults |

Default credentials copied from static data when `+0x74 != 0` (or before
conditional override): username `"admin"` at `0x102405f3c` (32-byte field),
password `"12345"` at `0x102406060` (16-byte field).

`INTER_LOGIN_INFO` request body (0xa0 bytes, zeroed first):

| Offset | Width | Value |
|---:|---:|---|
| `+0x00` | u16 | `0xa0` (self length) |
| `+0x02` | u8 | `0x10` (self version) |
| `+0x04` | 32 B | username |
| `+0x24` | 64 B | auth block: challenge output, or AES-mode password block |
| `+0x64` | u8 | `pUsbLoginInfo+0x74` flag |
| `+0x65..0x9f` | rest | zero |

`GetLoginRes` (`0x100447e00`) sends command `0x14` with request body `0xa0`,
expected response body `0x20`. On success it stores response body `+4` (u32)
into `device+0x2c8`; later request wrappers copy this value into protocol
request field `+0x0c` (`dwUserID`), and call `0x10044c63c(device)` for the
session ID at `+0x10`. (Field naming `dwUserID`/`dwSessionID` follows the
request-header log names.)

`INTER_LOGIN_RES` parser (`0x100459ae8`) copies the 0x20-byte body, converts
body `+0` to u16, body `+4` to u32, body `+0x10` to u32. `Login` then maps the
registration and login responses into `pDevRegRes` (`wSize = 0x164`):

| `pDevRegRes` offset | Source |
|---:|---|
| `+0x04..+0x23` | third response body `+4..+0x23` (32 B) |
| `+0x24..+0x53` | third response body `+0x24..+0x53` (48 B) |
| `+0x54` u32 | third response body `+0x54` |
| `+0x58` u16 | third response body `+0x58` |
| `+0x5a` u8 | third response body `+0x5a` |
| `+0x5b` u8 | third response body `+0x5b` |
| `+0x5c` u8 | fourth (login) response body `+0xc` byte |
| `+0x60` u32 | fourth (login) response body `+0x8` raw 32-bit value |

### Logout (`0x15`)

`CUsbDeviceACS::Logout` is `0x100448034`; it logs `CUsbDeviceACS::Logout()`,
requires `device+0x2d8 != NULL` and `device+0x2e0 == NULL`, calls
`GetLogoutRes` (`0x1004480dc`) with timeout 5000 ms, logs
`USB_ERROR_LOGOUT` if that fails, clears `device+0x2c8 = 0`, invokes virtual
method at `device->vtable+0x20`, and logs `logout succ!`. `GetLogoutRes` builds
a descriptor for command `0x15` (`w2=1`, request length 0, response length 0)
and calls wrapper `0x10044948c`, returning `1` when the wrapper returns `0`.

### Command catalogue: `CUsbCommandBuilder::CreateCommand`

`CUsbCommandBuilder::CreateCommand` is the giant function at `0x100463ec4`
(size `0x14264`, next function `0x100478128`). It validates the expected
request/response buffer for each command before building the transaction:

| Log field | Direction | Meaning |
|---|---|---|
| `pOutParam->lpOutBuffer` | OUT | host buffer struct expected by command (GET/read side) |
| `pInputParam->lpInBuffer` | IN | host input struct expected by command (SET/write side) |
| `pCondParam->lpCondBuffer` | COND | optional condition struct; always `USB_COMMON_COND`, size `0xc` |

The builder references the format strings at `0x10224241c` (OUT),
`0x1022424cd` (IN), and `0x1022425f9` (COND); the source-path string is
`/Users/hikadmin/jenkins/workspace/Pack_SDK_HCUSBSDK_iOS/src/access/command/CUsbCommandBuilder.cpp`
at `0x102242394`. 601 validation blocks were parsed (600 rows with explicit
direction/type/size plus one sizeless row); the full extracted list is scratch
file `/tmp/builder_blocks.txt`.

Confirmed thermal-range commands from the builder (command IDs are decimal
and hex; sizes are the **host struct** sizes, not wire payload sizes):

| Cmd (dec/hex) | Dir | Host size | Type |
|---:|---|---:|---|
| 2028 / `0x7ec` | OUT | `0x24` | `USB_IMAGE_VIDEO_ADJUST` |
| 2029 / `0x7ed` | IN | `0x24` | `USB_IMAGE_VIDEO_ADJUST` |
| 2030 / `0x7ee` | OUT | `0x104` | `USB_THERMOMETRY_BASIC_PARAM` |
| 2031 / `0x7ef` | IN | `0x104` | `USB_THERMOMETRY_BASIC_PARAM` |
| 2032 / `0x7f0` | OUT | `0x44` | `USB_THERMOMETRY_MODE` |
| 2033 / `0x7f1` | IN | `0x44` | `USB_THERMOMETRY_MODE` |
| 2034 / `0x7f2` | OUT | `0x22c` | `USB_THERMOMETRY_REGIONS` |
| 2035 / `0x7f3` | IN | `0x22c` | `USB_THERMOMETRY_REGIONS` |
| 2036 / `0x7f4` | OUT | `0x84` | `USB_THERMAL_ALG_VERSION` |
| 2038 / `0x7f6` | OUT | `0x14` | `USB_THERMAL_STREAM_PARAM` |
| 2039 / `0x7f7` | IN | `0x14` | `USB_THERMAL_STREAM_PARAM` |
| 2040 / `0x7f8` | OUT | `0x44` | `USB_TEMPERATURE_CORRECT` |
| 2041 / `0x7f9` | IN | `0x44` | `USB_TEMPERATURE_CORRECT` |
| 2042 / `0x7fa` | OUT | `0x44` | `USB_BLACK_BODY` |
| 2043 / `0x7fb` | IN | `0x44` | `USB_BLACK_BODY` |
| 2044 / `0x7fc` | OUT | `0x44` | `USB_BODYTEMP_COMPENSATION` |
| 2045 / `0x7fd` | IN | `0x44` | `USB_BODYTEMP_COMPENSATION` |
| 2046 / `0x7fe` | OUT | `0x50` | `USB_JPEGPIC_WITH_APPENDDATA` |
| 2047 / `0x7ff` | IN | `0x204` | `USB_ROI_MAX_TEMPERATURE_SEARCH` |
| 2047 / `0x7ff` | OUT | `0x208` | `USB_ROI_MAX_TEMPERATURE_SEARCH_RESULT` |
| 2048 / `0x800` | OUT | `0x24` | `USB_P2P_PARAM` |
| 2049 / `0x801` | IN | `0x24` | `USB_P2P_PARAM` |
| 2052 / `0x804` | OUT | `0x24` | `USB_DOUBLE_LIGHTS_CORRECT_POINTS_CTRL` |
| 2053 / `0x805` | IN | `0x24` | `USB_DOUBLE_LIGHTS_CORRECT_POINTS_CTRL` |
| 2054 / `0x806` | OUT | `0x88` | `USB_THERMOMETRY_CALIBRATION_FILE` |
| 2055 / `0x807` | IN | `0x88` | `USB_THERMOMETRY_CALIBRATION_FILE` |
| 2056 / `0x808` | OUT | `0x3120` | `USB_THERMOMETRY_EXPERT_REGIONS` |
| 2057 / `0x809` | IN | `0x3120` | `USB_THERMOMETRY_EXPERT_REGIONS` |
| 2058 / `0x80a` | OUT | `0xf4` | `USB_THERMOMETRY_EXPERT_CORRECTION_PARAM` |
| 2059 / `0x80b` | IN | `0xf4` | `USB_THERMOMETRY_EXPERT_CORRECTION_PARAM` |
| 2061 / `0x80d` | OUT | `0x9c` | `USB_THERMOMETRY_RISE_SETTINGS` |
| 2062 / `0x80e` | IN | `0x9c` | `USB_THERMOMETRY_RISE_SETTINGS` |
| 2063 / `0x80f` | OUT | `0x80` | `USB_ENVIROTEMPERATURE_CORRECT` |
| 2064 / `0x810` | IN | `0x80` | `USB_ENVIROTEMPERATURE_CORRECT` |
| 2076 / `0x81c` | OUT | `0x200` | `USB_THERMAL_CAPABILITIES` |
| 2077 / `0x81d` | OUT | `0x200` | `USB_THERMOMETRY_BASIC_PARAM_CAPABILITIES` |
| 2082 / `0x822` | OUT | `0x200` | `USB_THERMAL_STREAM_PARAM_CAPABILITIES` |
| 2093 / `0x82d` | OUT | `0x200` | `USB_THERMAL_THERMOMETRY_MODE_CAPABILITIES` |
| 2094 / `0x82e` | OUT | `0x200` | `USB_THERMAL_THERMOMETRY_REGIONS_CAPABILITIES` |
| 2095 / `0x82f` | OUT | `0x200` | `USB_THERMAL_TEMPERATURE_CORRECT_CAPABILITIES` |
| 2096 / `0x830` | OUT | `0x200` | `USB_THERMAL_BLACK_BODY_CAPABILITIES` |
| 2097 / `0x831` | OUT | `0x200` | `USB_THERMAL_BODYTEMP_COMPENSATION_CAPABILITIES` |
| 2098 / `0x832` | OUT | `0x200` | `USB_THERMAL_ROI_MAX_TEMPERATURE_SEARCH_CAPABILITIES` |
| 2099 / `0x833` | OUT | `0x200` | `USB_THERMAL_THERMOMETRY_CALIBRATION_FILE_CAPABILITIES` |
| 2100 / `0x834` | OUT | `0x200` | `USB_THERMAL_THERMOMETRY_EXPERT_REGIONS_CAPABILITIES` |
| 2101 / `0x835` | OUT | `0x200` | `USB_THERMAL_THERMOMETRY_EXPERT_CORRECTION_PARAM_CAPABILITIES` |
| 2105 / `0x839` | OUT | `0x418` | `USB_IMAGE_PALETTE_DATA` |
| 2106 / `0x83a` | OUT | `0x418` | `USB_THERAML_THERMOMETRY_OFFLINE_DATA` |
| 2110 / `0x83e` | OUT | `0x20` | `USB_CTRL_THERMAL_STREAM_PARAM` |
| 2111 / `0x83f` | IN | `0x20` | `USB_CTRL_THERMAL_STREAM_PARAM` |
| 2112 / `0x840` | OUT | `0x2cc` | `USB_THERAML_SECOND_CALIBRATION_PARAM` |
| 2113 / `0x841` | IN | `0x2cc` | `USB_THERAML_SECOND_CALIBRATION_PARAM` |
| 2114 / `0x842` | OUT | `0x128` | `USB_THERAML_SECOND_CALIBRATION_CAPABILITIES_PARAM` |
| 2121 / `0x849` | OUT | `0x104` | `USB_THERMOMETRY_BASIC_PARAM` (V20 alias) |
| 2122 / `0x84a` | IN | `0x104` | `USB_THERMOMETRY_BASIC_PARAM` (V20 alias) |
| 2123 / `0x84b` | OUT | `0x400` | `USB_THERAML_THERMOMETRY_SECOND_CALIBRATION` |
| 2124 / `0x84c` | IN | `0x400` | `USB_THERAML_THERMOMETRY_SECOND_CALIBRATION` |
| 2125 / `0x84d` | OUT | `0x400` | `USB_THERAML_THERMOMETRY_CALIBRATION_TEMPLATE_PARAM` |
| 2126 / `0x84e` | IN | `0x400` | `USB_THERAML_THERMOMETRY_CALIBRATION_TEMPLATE_PARAM` |
| 2127 / `0x84f` | OUT | `0x400` | `USB_THERAML_THERMOMETRY_CALIBRATION_FILE_CTRL` |
| 2128 / `0x850` | IN | `0x400` | `USB_THERAML_THERMOMETRY_CALIBRATION_FILE_CTRL` |
| 2129 / `0x851` | OUT | `0x400` | `USB_THERAML_THERMOMETRY_STREAM_ENCODE_PARAM` |
| 2130 / `0x852` | IN | `0x400` | `USB_THERAML_THERMOMETRY_STREAM_ENCODE_PARAM` |
| 2131 / `0x853` | OUT | `0x200` | `USB_THERMAL_STREAM_YUV_RESOLUTION` |
| 2132 / `0x854` | IN | `0x200` | `USB_THERMAL_STREAM_YUV_RESOLUTION` |
| 2133 / `0x855` | OUT | `0x200` | `USB_THERMAL_STREAM_YUV_RESOLUTION_CAPABILITIES` |
| 2158 / `0x86e` | OUT | `0x200` | `USB_THERMAL_HOTSPOT_TRACK_CONFIG` |
| 2159 / `0x86f` | IN | `0x200` | `USB_THERMAL_HOTSPOT_TRACK_CONFIG` |
| 2160 / `0x870` | OUT | `0x40` | `USB_THERMAL_HOTSPOT_TRACK_CONFIG_CAP` |

(Commands outside the thermal block include generic system/device, card,
certificate, video, NUC, file-transfer and test commands in the same builder;
see `/tmp/builder_blocks.txt` for all 600 rows.)

### UVC command serializers and parsers

Thermal commands use `CUsbProtocolUVCBase::ConvertData<T>` to build the
outgoing payload and `ParseRecvData<T>` to decode the response. Common ABI:

- `ConvertData<T>(ctx, dst, &cap, src)` (`x0..x3`): `cap` is a pointer to a
  `u32` capacity; on error logs
  `CUsbProtocolUVCBase::ConvertData<T>, send buffer not enough[%d], real size[%d]`
  and returns 0; on success stores the **wire payload size** into `*cap` and
  returns 1. The converter writes at `dst`; several converters leave byte 0
  untouched (the caller/wrapper owns that leading byte).
- `ParseRecvData<T>(ctx, out, data)` (`x0..x2`): payload body starts at
  `data + *(u8 *)(ctx + 0xc)`; returns 1 on success.
- `CUsbProtocolIOS::PackageSendData` (example `0x1004fb61c` wrapping the
  basic-param converter) prepends a `0x10`-byte `INTER_IOS_COMMAND_HEAD`:
  `out[0]=0x10`, `out[1]=ctxArg[5]`, `out[2]=ctxArg[0xa]`,
  `out[3]=ctxArg[1]`, `out[4..7]` = incrementing counter at `this+0x10`,
  `out[8..15]` = 8 bytes of flags/zeros; optional flag bits read bytes from
  `ctxArg[0x10]+4/+5`, and the payload converter is invoked at `out+0x10`
  with the remaining capacity. This wrapper is used around the basic-param
  wire conversion and logs `CUsbProtocolIOS::PackageSendData,
  INTER_IOS_COMMAND_HEAD[%d] dwLen[%d] dwCommandLength[%d]
  dwCurCommandLength[%d]` (string `0x1022360a5`).

Converters located by their unique log strings:

| Type | Function | Wire size | Notes |
|---|---|---:|---|
| `USB_THERMOMETRY_BASIC_PARAM` | `0x100553fb0` | `0x51` | byte 0 unwritten |
| `USB_THERMOMETRY_MODE` | `0x100554134` | `0x03` | byte 0 unwritten |
| `USB_THERMOMETRY_REGIONS` | `0x1005541b8` | `0xb7` | 10 slots, byte 0/1 unwritten |
| `USB_THERMAL_STREAM_PARAM` | `0x1005542d8` | `0x0e` | byte 0 unwritten |
| `USB_TEMPERATURE_CORRECT` | `0x100554364` | `0x1c` or `0x18` | depends on `(ctx+8 & ~1)==2` |
| `USB_BLACK_BODY` | `0x100554498` | `0x16` | byte 0 unwritten |
| `USB_BODYTEMP_COMPENSATION` | `0x10055452c` | `0x12` | byte 0 unwritten |
| `USB_P2P_PARAM` | `0x1005545d8` | `0x02` | byte 0 unwritten |
| `USB_DOUBLE_LIGHTS_CORRECT_POINTS_CTRL` | `0x100554654` | `0x02` | same shape as P2P |
| `USB_THERMOMETRY_CALIBRATION_FILE` | `0x1005546d0` | `0x44 + filelen` | header + file bytes |
| `USB_ROI_MAX_TEMPERATURE_SEARCH` | `0x1005547c4` | `0xea` | 10 region slots |
| `USB_IMAGE_NUC_PARAM_SEARCH_RESULT` | `0x1005548d4` | `0x04` | |
| `USB_THERMOMETRY_EXPERT_REGIONS` | `0x100554950` | `0xe61` | 21 slots + auxiliary array |
| `USB_THERMOMETRY_EXPERT_CORRECTION_PARAM` | `0x100554b00` | `0x42` | header + 4 entries |
| `USB_THERMOMETRY_RISE_SETTINGS` | `0x100554bc0` | `0x18` | byte 0 unwritten |
| `USB_ENVIROTEMPERATURE_CORRECT` | `0x100554c64` | `0x0b` | byte 0 unwritten |
| `USB_THERMAL_HOTSPOT_TRACK_CONFIG` | `0x100553ed4` | `0xdb` | byte 0 written; layout below |
| `USB_CTRL_THERMAL_STREAM_PARAM` / `INTER_CTRL_THERMAL_STREAM_PARAM` | `0x100557be0` | `0x01` | byte 0 written |
| `INTER_THERAML_SECOND_CALIBRATION_PARAM` | `0x100557c78` | `0x181` | |
| `INTER_THERMAL_STREAM_YUV_RESOLUTION` | `0x10055877c` | `0x01` | byte 0 written |

Parsers located by their unique log strings:

| Type | Function | Notes |
|---|---|---|
| `USB_THERMOMETRY_REGIONS` | `0x10054f4f4` | body+2 count; 10 entries |
| `INTER_TEMPERATURE_CORRECT` | `0x10054f638` | versioned; logs distance/correct temp |
| `USB_BLACK_BODY` | `0x10054f6ec` | logs six fields |
| `USB_BODYTEMP_COMPENSATION` | `0x10054f768` | logs eight fields |
| `USB_THERMOMETRY_CALIBRATION_FILE` | `0x10054f828` | copies header + user file buffer |
| `USB_JPEGPIC_WITH_APPENDDATA` | `0x10054f934` | validates pic/P2P lengths |
| `USB_ROI_MAX_TEMPERATURE_SEARCH_RESULT` | `0x10054facc` | header + 10 result entries + variable tail |
| `USB_THERAML_THERMOMETRY_OFFLINE_DATA` | `0x1005513fc` | |
| `LPUSB_CTRL_THERMAL_STREAM_PARAM` | `0x100551500` | body[0] → `out+4` (byEnable) |
| `USB_THERMAL_STREAM_YUV_RESOLUTION` | `0x1005519d0` | body[0] → `out+4` (byYUVResolution) |

#### Confirmed wire layouts

**`USB_THERMOMETRY_BASIC_PARAM`** (converter `0x100553fb0`, wire `0x51`):
payload byte 0 unwritten. Input→wire mapping:
`in+5→+1, in+6→+2, in+7→+3, in+8→+4, in+9→+5, in+0xa→+6, in+0xb→+7,
in+0xc(qword)→+8, in+0x14(u32)→+0x10, in+0x18(u8)→+0x14,
in+0x1c(u32)→+0x15, in+0x20(u8)→+0x19, in+0x24(u32)→+0x1a,
in+0x28(u8)→+0x1e, in+0x29(u8)→+0x1f, in+0x2c(qword)→+0x20,
in+0x34(u32)→+0x28, in+0x2a(u8)→+0x2c, in+0x2b(u8)→+0x2d,
in+0x19→+0x2e, in+0x1a→+0x2f, in+0x1b→+0x30,
in+0x21→+0x31, in+0x22→+0x32, in+0x23→+0x33,
in+0x38(qword)→+0x34, in+0x40(qword)→+0x3c,
in+4(u8)→+0x44, in+0x48(u32)→+0x45, in+0x4c→+0x49,
in+0x4d→+0x4a, in+0x4e→+0x4b, in+0x50(u32)→+0x4c,
in+0x54(u8)→+0x50`.

**`USB_THERMOMETRY_MODE`** (converter `0x100554134`, wire `0x03`):
`payload+1=in+4` (u8), `payload+2=in+5` (u8); byte 0 unwritten.

**`USB_THERMOMETRY_REGIONS`** (converter `0x1005541b8`, wire `0xb7`):
byte 0/1 unwritten, `payload+2=in+4` (region count), then 10 fixed entries
starting at `payload+3`, stride `0x12`; input entries start at `in+0xc`,
stride `0x24`:

| Entry off | Width | Field (from converter log) | Input offset (entry 0) |
|---:|---:|---|---:|
| +0 | u8 | `RegionID` | +0x0c |
| +1 | u8 | `RegionEnabled` | +0x0d |
| +2 | u32 | `RegionX` | +0x10 |
| +6 | u32 | `RegionY` | +0x14 |
| +0xa | u32 | `RegionWidth` | +0x18 |
| +0xe | u32 | `RegionHeight` | +0x1c |

Parser `0x10054f4f4` reverses this: body `+2` → `out+4` count, body entries at
`+3` stride `0x12` → `out` entries at `+0xc` stride `0x24`.

**`USB_THERMAL_STREAM_PARAM`** (converter `0x1005542d8`, wire `0x0e`):
byte 0 unwritten; `+1=in+4` (u8), `+2..+9=in+8` (qword),
`+0xa..+0xd=in+0x10` (u32).

**`USB_TEMPERATURE_CORRECT`** (converter `0x100554364`; parser
`0x10054f638`): version chosen by `(*(u32 *)(ctx+8) & 0xfffffffe)==2`.
- New/v2 wire `0x1c`: `+1,+2,+3 = in+5,+6,+7` (u8);
  `+4..+0xb = in+8` (qword); `+0xc..+0x13 = in+0x10` (qword);
  `+0x14..+0x1b = in+0x18` (qword). Parser maps body `+1..+3` → `out+5..+7`,
  `+4`/`+8`/`+0xc` u32 → `out+8/+0xc/+0x10`, `+0x10` qword → `out+0x14`,
  `+0x18` u32 → `out+0x1c`.
- Older wire `0x18`: `+1..+3` same; `+4..+0xb = in+8` (qword);
  `+0xc..+0xf = in+0x10` (u32); `+0x10..+0x11` = low u16 of `in+0x14`;
  `+0x12..+0x13` = low u16 of `in+0x18`; `+0x14..+0x17 = in+0x1c` (u32).
  Parser widens the two wire u16 values into two u32 output fields.

**`USB_BLACK_BODY`** (converter `0x100554498`, wire `0x16`; parser
`0x10054f6ec`): byte 0 unwritten; `+1` = `byEnabled` (u8), `+2` u32 =
`dwEmissivity`, `+6` u32 = `dwDistance`, `+0xa` u32 = `dwTemperature`,
`+0xe` u32 = `dwCentrePointX`, `+0x12` u32 = `dwCentrePointY` (unaligned u32
fields). Parser maps these to `out+4, +8, +0xc, +0x10, +0x14, +0x18`.

**`USB_BODYTEMP_COMPENSATION`** (converter `0x10055452c`, wire `0x12`; parser
`0x10054f768`): byte 0 unwritten; `+1=in+4` (u8), `+2=in+5` (u8),
`+3=in+8` (u32), `+7=in+0xc` (u32), `+0xb=in+0x10` (u32),
`+0xf=in+0x14` (u8), `+0x10=in+0x15` (u8), `+0x11=in+0x16` (u8).
Parser maps `+1→out+4`, `+2→out+5`, `+3 u32→out+8`, `+7 u32→out+0xc`,
`+0xb u32→out+0x10`, `+0xf→out+0x14`, `+0x10→out+0x15`, `+0x11→out+0x16`.
Its log names, in argument order: `byEnabled`, `byType`, `iCompensationValue`,
`dwSmartCorrection`, `byEnvironmentalTemperatureMode`,
`dwEnvironmentalTemperature`, `byTemperatureCurveSensitivityLevel`,
`byEnvironmentCompensationenabled`.

**`USB_P2P_PARAM`** (converter `0x1005545d8`, wire `0x02`): byte 0 unwritten,
`+1=in+4` (u8). `USB_DOUBLE_LIGHTS_CORRECT_POINTS_CTRL` (`0x100554654`) has
the same 2-byte shape.

**`USB_ROI_MAX_TEMPERATURE_SEARCH`** (converter `0x1005547c4`, wire `0xea`):
byte 0 unwritten; header: `+1` u16=`in+4`, `+3..+6`=`in+7..in+0xa` bytes,
`+7=in+0xb` byte, `+8` u16=`in+0xc`, `+0xa..+0xd`=`in+0xe..in+0x11` bytes.
Then 10 fixed entries at `payload+0xe`, stride `0x16`; input entries at
`in+0x14`, stride `0x20`:
`entry+0=in+0x14`, `+1=in+0x15`, `+2..+9=in+0x18` (qword),
`+0xa..+0x11=in+0x20` (qword), `+0x12..+0x15=in+0x28` (u32).

**`USB_ROI_MAX_TEMPERATURE_SEARCH_RESULT`** (parser `0x10054facc`): body
`+1` qword → `out+4`, `+9` qword → `out+0xc`, `+0x11` u32 → `out+0x14`,
`+0x15` u8 → `out+0x18`; count = `u32(body+0x16)` → `out+0x1c`; 10 fixed
entries at `body+0x1a`, stride `0x15`, copied to `out+0x20`, stride `0x20`
with layout `+0` u8, `+1` qword, `+9` qword, `+0x11` u32 relative to each
entry; variable data begins at `body+0xec` and optional output buffer pointer
is at `out+0x160`.

**`USB_THERMOMETRY_CALIBRATION_FILE`** (converter `0x1005546d0`, wire
`0x44 + len`): payload `+0..+0x3f` = copy of `in+4..in+0x43`; `+0x40` u32 =
`len = *(u32 *)(in+0x44)`; `+0x44..` = `len` bytes copied from
`in+0x48` (or rejected if null/zero). Parser `0x10054f828` copies the 0x40-byte
header to `out+4`, records the file length in `out+0x44`, and copies the file
bytes into the user-supplied buffer pointer at `out+0x48`.

**`USB_THERMOMETRY_EXPERT_REGIONS`** (converter `0x100554950`, wire `0xe61`):
payload byte 0 and 1 are not written; `+2=in+4` (u8). Then 21 fixed input
entries at `in`, stride `0x24c`, mapped into two output sections:
- section 1 at `payload+3`, stride `0x8b`, 21 entries: entry `+0/+1` from
  input entry `+8/+9`; `+2..+0x21` copy 32 bytes from input entry `+0xc`;
  `+0x22` qword from input `+0x2c`; `+0x2a` byte from input `+0x34`;
  `+0x2b` u32 from input `+0x38`; `+0x2f/+0x30/+0x31` bytes from input
  `+0x3c/+0x3d/+0x3e`; `+0x32` qword from input `+0x40`; `+0x3a` byte from
  input `+0x48`; `+0x3b..+0x8a` copy 0x50 bytes from input `+0x4c`.
- bytes `payload+0xb6a..+0xb6c` = input bytes `+5,+6,+7`.
- section 2 at `payload+0xb6d`, stride `0x24`, 21 entries; writes only five
  bytes per entry: `+0` from input entry `+8`, `+1/+2/+3` from input
  `+0x35/+0x36/+0x37`, `+4` from input `+0xa` (rest of each 0x24 slot is not
  written by this converter).

**`USB_THERMOMETRY_EXPERT_CORRECTION_PARAM`** (converter `0x100554b00`, wire
`0x42`): byte 0 unwritten; header `+1..+8` qword=`in+4`, `+9..+0xc`
u32=`in+0xc`, `+0xd` byte=`in+0x10`; then 4 entries at `payload+0xe`, stride
`0xd`, input entries at `in+0x14`, stride `0x28`: `+0` byte from input
`+0x14`; `+1..+8` qword from input `+0x18`; `+9..+0xc` u32 from input
`+0x20`.

**`USB_THERMOMETRY_RISE_SETTINGS`** (converter `0x100554bc0`, wire `0x18`):
byte 0 unwritten; `+1/+2/+3` = `in+4/+5/+6` bytes; `+4..+0xb` qword=`in+8`;
`+0xc..+0x13` qword=`in+0x10`; `+0x14..+0x17` u32=`in+0x18`.

**`USB_ENVIROTEMPERATURE_CORRECT`** (converter `0x100554c64`, wire `0x0b`):
byte 0 unwritten; `+1=in+4` (u8), `+2=in+5` (u8), `+3..+0xa=in+8` (qword).

**`USB_CTRL_THERMAL_STREAM_PARAM` / `INTER_CTRL_THERMAL_STREAM_PARAM`**
(converter `0x100557be0`, wire `0x01`): `payload[0]=in+4` (u8 `byEnable`).
This is the one converter that writes byte 0; response parser
`0x100551500` copies `body[0]` to `out+4` and logs `byEnable`.

**`USB_THERMAL_STREAM_YUV_RESOLUTION`** (converter `0x10055877c` for
`INTER_THERMAL_STREAM_YUV_RESOLUTION`, wire `0x01`; parser `0x1005519d0`):
`payload[0]=in+4` (u8 `byYUVResolution`); parser copies `body[0]` to `out+4`.
The converter's success log is (mis)named
`ParseRecvData<USB_THERMAL_STREAM_YUV_RESOLUTION>, dwSize[%d]
byYUVResolution[%d]` at `0x10224e31b`.

**`USB_THERMAL_HOTSPOT_TRACK_CONFIG`** (converter `0x100553ed4`, wire
`0xdb`): unlike most thermal converters this one writes byte 0. Header:
`+0/+1/+2 = in+4/+5/+6` (u8); `+3..+0xa = in+8` (qword);
`+0xb..+0x12 = in+0x10` (qword); `+0x23 = in+0x28` (u8). Then 5 slots,
output slot base `out + 0x27 + i*0x24` (i=0..4), input stride `0x24` from
`in+0x2c`:
- slot `+0` byte = input slot `+0x00` (`in+0x2c + i*0x24`)
- slot `+1` byte = input slot `+0x01` (`in+0x2d + i*0x24`)
- slot `+4..+0xb` qword = input slot `+0x04` (`in+0x30 + i*0x24`)
- slot `+0xc..+0x13` qword = input slot `+0x0c` (`in+0x38 + i*0x24`)

The converter leaves the alignment gaps `payload+0x13..+0x22`,
`payload+0x24..+0x26`, 0x10 bytes of each slot (`slot+0x14..slot+0x23`),
and the 0x10-byte tail `payload+0xcb..+0xda` unwritten.

**`INTER_THERAML_SECOND_CALIBRATION_PARAM`** (converter `0x100557c78`, wire
`0x181`): header `+0..+7 = in+4` (qword), `+8..+0xb = in+0xc` (u32),
`+0xc = in+0x10` (u8), `+0xd = in+0x11` (u8), `+0xe = in+0x12` (u8, also
entry count). Up to 10 entries at `payload+0xf`, output stride `0x25`, input
stride `0x2c` from `in+0x18`, each occupies 0x15 bytes with a 0x10-byte gap:
`+0` byte = input `+0x18`; `+1..+8` qword = input `+0x1c`;
`+9..+0x10` qword = input `+0x24`; `+0x11..+0x14` u32 = input `+0x2c`.
The converter always reports wire size `0x181` (10 slots × 0x25 + 0xf).

## Empirical live-device findings (2026-12-23)

The disassembly above maps what **THG Start.app** does (ISUSB + login/AES).
Empirical probing of the **live GW192A** (`37b4:0102`, serial `EA4522267`) shows
the device's actual **thermometry-mode control is much simpler and does not use
ISUSB at all**:

- **Control surface:** a UVC extension-unit control addressed at **`wIndex=1`**
  (high byte of `wIndex` ignored; `0x0001` ≡ `0x0101`), selector in the **`wValue`
  high byte**. The handover's `wIndex=(1<<8)|0x0a` (unit `0x0a`) returns
  `Entity not found` on this firmware. Only **unit 1** responds (units `0x02`,
  `0x0a`, … → not found / timeout).
- **Mode blob:** `GET_CUR(bmRequestType=0xA1, bRequest=0x81, wValue=0x0100,
  wIndex=1, wLength=48)` returns a **34-byte** blob. **Bytes [2:4] are the mode
  indicator**: `01 03` = radiometric, `02 02` = video. The radio/video blobs are
  byte-identical except [2:4]. Remaining bytes are device state (observed
  `c8 ef` @ +0x12, `d0 07` @ +0x16, tail `03 01 00 01`).
- **Mode set:** read-modify-write — GET_CUR, set bytes [2:4], `SET_CUR(0x21,
  0x01, 0x0100, 1, <34-B blob>)`. Radiometric write flips the bulk stream
  VIDEO→RADIO cleanly (decodes to ~22 °C via `T4`/`L_env`); video write triggers
  device re-enumeration.
- **No bulk-OUT endpoint** (only `0x83` interrupt-IN maxpkt 16, `0x81` bulk-IN
  maxpkt 512) → any ISUSB traffic, if used, would also ride ep0.
- **ep0 is blocked while `uvcvideo` is bound** (`EBUSY`); root-free access =
  `set_configuration()` → `detach_kernel_driver(0/1)` → `claim_interface(1)`.

**Implication for thgmini:** the mode switch needs only the probe-blob
read/write above — the ISUSB/login/AES machinery mapped here is **not required**
for video↔radiometric switching. ISUSB remains relevant only if other device
commands (stream encode params, regions, etc.) are ever needed.

## Open questions

- Exact CSID/Sub-function fields and command payloads wrapped by
  `HoldCommand`/`SwitchCommand`; whether UVC selectors map to THG modes.
- Exact ISUSB `CommHead` payload/trailer semantics, transfer segmentation, and
  stream framing magic (head layout itself is now mapped above).
- Where the derived AES key/session auth material (`ctx+2`, `ctx+0xb0`, challenge auth block) is consumed by subsequent encrypted/checksummed ISUSB traffic.
- Meaning of device virtual slot `vtable+0x50` argument (login response body `+0x10`) in challenge mode, and of 4 bytes at `ctx+0x588->+0x2c8` used in post-login key derivation.
- Wire behavior of the local selector set by `GetRegisterDevRes` when `ctx+0x2b != 0`.
- What populates the leading payload byte(s) left unwritten by most thermal
  converters (the `PackageSendData`/command-head wrapper is one candidate; not
  yet traced per command).
- Exact field names/semantics for `USB_THERMOMETRY_BASIC_PARAM` (mapping
  recorded, log names missing) and the two `EXPERT_REGIONS` sections.
- Whether the 16-byte gaps/tail left unwritten by the
  `USB_THERMAL_HOTSPOT_TRACK_CONFIG` and `SECOND_CALIBRATION_PARAM`
  converters are reserved fields or caller-populated.
- Parsers for basic-param/mode/stream-param commands where no
  `ParseRecvData<T>` log string was found.
- Radiometric raw frame decode and stream framing from the `0x81` bulk-IN
  endpoint (next phase after command/transport mapping).
