# IR Enhancement — reverse-engineered from the THG Start (thgstart) vendor app

**Source:** `Applications/THG Start.app/` (macOS .app bundle, Flutter + native MicroSDK).
**Status:** research document — documents how the vendor app implements IR/image
enhancement, as a reference for re-implementing it in thgmini. No existing
project files were touched; this is a new file under `docs/`.

> ⚠️  This document is derived from string/symbol-level reverse engineering of the
> vendor binary (`THG Start`, arm64 Mach-O) and its bundled assets (TSR model
> `.bin` files, `tvfParamForPhone.bin`). It describes *what* the vendor app does
> and *where* the logic lives (symbol names, USB commands, parameter names). It
> does **not** contain decompiled vendor source code or proprietary algorithms.

---

## 1. High-level architecture

The vendor app applies IR enhancement in **two layers**:

| Layer | Where | What it does |
|-------|-------|--------------|
| **Device-side ISP enhancement** | Camera, over USB (MicroSDK/UVC) | Brightness, contrast, sharpening, enhancement mode — applied by the camera's ISP before the radiometric plane leaves the device |
| **Host-side Super Resolution** | App (Flutter + native MicroSDK) | AI-based thermal super-resolution (TSR) models upscale/detail the decoded 96×96 u16 plane on the host |

A third, rendering-stage step applies the **pseudo-color palette** (indigo→violet→red→orange→yellow→white-hot) after temperature computation — that is the colorization step, separate from the IR enhancement proper.

---

## 2. Device-side image enhancement (USB / ISP)

### 2.1 USB control commands

Symbol strings recovered from the binary (MicroSDK / `CUsbProtocolUVCBase`):

```
USB_IMAGE_ENHANCEMENT
USB_IMAGE_ENHANCEMENT_EX
USB_IMAGE_ENHANCEMENT_CAPABILITIES
```

Get/set flows:

```
USB_GET_IMAGE_ENHANCEMENT_CAPABILITIES   -> query what the device supports
USB_GET_IMAGE_ENHANCEMENT_V20            -> read current enhancement params
USB_SET_IMAGE_ENHANCEMENT_V20            -> write enhancement params to device
```

Log lines:
- `"USB_GetDeviceConfig USB_GET_IMAGE_ENHANCEMENT_CAPABILITIES" success/failed`
- `"USB_SetDeviceConfig USB_SET_IMAGE_ENHANCEMENT_V20" success/failed`

### 2.2 Enhancement parameters

Structure `EnhancementParams` (also exposed as Objective-C
`HMSensorEnhancementParamsModel`):

| Field | Type | Meaning |
|-------|------|---------|
| `s32Brightness` / `iBrightness` | int32 | Brightness offset |
| `s32Contrast` / `iContrast` | int32 | Contrast gain |
| `s32Sharpening` / `iSharpening` | int32 | Sharpening strength |
| `enumMode` / `mode` | enum | Enhancement mode (see below) |

Objective-C entry point (UI → SDK bridge):

```
-[HMSensorDeviceManager updateEnhancementWithBrightness:contrast:sharpening:
    noUpdateSharpening:enhancementMode:successBlk:failBlk:]
```

Related native setters:
- `+[HMUVCScenarioConfigManager setBrightness:contrast:sharpening:deviceID:]`
- `+[HMUVCScenarioConfigManager setSharpening:deviceID:]`
- `MicroSDK::ISPHandle::setEnhancementConfig(const EnhancementParams &)`

### 2.3 Enhancement mode

Recovered log fragment: `mode: Auto`. The mode enum governs whether the device
applies auto enhancement vs. a fixed manual parameter set. Symbol
`EnhancementMode is Invalid.` validates the mode before applying.

### 2.4 Persistence in JPEG

Enhancement params are embedded in saved vendor JPEGs and can be read back:

```
getEnhancementParams(EnhancementParams &, const JPEG)
Get EnhancementParams from exif failed!
Failed to obtain EnhancementParams before ISP process!
```

So a vendor snapshot carries not just the radiometric plane but also the
enhancement state used to produce it — relevant for re-analysis/re-edit of
captures (roadmap group D).

### 2.5 Sharpening (ISP)

```
static bool MicroSDK::ISPProcess::getSharpening(muint8 &, const PseudoColorMapInfo &)
```

Sharpening is an ISP-stage operation, separate from the brightness/contrast
enhancement block, and is queried per pseudo-color map.

---

## 3. Host-side super resolution (TSR)

### 3.1 Models

The app bundles a family of `TSR_*.bin` files under `Wrapper/THG Start.app/`.
Naming convention:

```
TSR_V<version>_<w>_<h>_x<multiple>_<dang?>_IOS_build<date>.bin
```

Examples present in the bundle:

| File | Resolution | Upscale | Size |
|------|-----------|---------|------|
| `TSR_V2.2.1_w96_h96_x4_1dang_IOS_build20250701.bin` | 96×96 | ×4 | ~5.9 MB |
| `TSR_V2.2.1_w96_h96_x2_1dang_IOS_build20250701.bin` | 96×96 | ×2 | ~1.4 MB |
| `TSR_V2.2.1_w256_h192_x2_1dang_IOS_build20250710.bin` | 256×192 | ×2 | ~434 KB |
| `TSR_V2.2.1_w192_h256_x2_1d_IOS_build20250909.bin` | 192×256 | ×2 | ~452 KB |

Note: `w96_h96` matches thgmini's 96×96 radiometric plane — these are the
models the vendor app would use for this camera class.

### 3.2 Model file format (observed from hex dump of `TSR_V2.2.1_w96_h96_x4...`)

The `.bin` is an **encrypted AI model** (header is plaintext, weights are
encrypted):

```
version: 0.8.0
model_type: amai_model
encrypt: 1
aic_version: 0.9.3
date: 202506161552
... network topology (net.input0, net.output, seg.off, seg.size, seg.qua, ...)
```

The header describes a neural network graph (input tensor `Input0`, output
tensor `Output`, segment offsets/sizes/quantization). Weight data following the
header is encrypted (`encrypt: 1`).

### 3.3 SR management (native C++, MicroSDK)

Class `AISuperResHelperManager`:

- `loadBuiltInModelExact(const mResolution &, const SRCategory, const muint8, const muint32)` — load a specific built-in model
- `prewarmBuiltInModelsAsync(const mResolution &, const SRCategory)` — async prewarming
- `loadBuiltInModels(const mResolution &, const SRCategory)` — load all models for a resolution/category

Struct `MicroSDK::SRModelParams`; `getBuiltInModelParams()` returns
`std::vector<SRModelParams>`. Log prefix `[SR]`:

```
[SR] prepare SR init: mode=
[SR] getSRSupportCapability: criteria={resolution=...}
[SR] s_BuiltInModelGroupCount = ...
[SR] Group[... Entry: uMultiple=...]
[SR] matchAndApplySRModel: targetMultiple=... matched={multiple=...}
[SR] matchBestModelLocal: criteria={resolution=...}
[SR] SRMode=...
[SR] Manual mode: applying matched model
[SR] Unknown multiple, Worker will start selection benchmark
[SR] no SR model matches multiple=
```

### 3.4 SR modes

- **Auto mode**: benchmark worker selects the best model (`startSRAccessMonitoring`, `SRBenchmarkCB`).
- **Manual mode**: `matchAndApplySRModel` applies a pre-matched model for the requested upscale multiple (`x2`, `x4`).

`bool MicroSDK::IDeviceControllor::getFuncGetSRModel(void *, void *) const` — function pointer to query the SR model from the device.

---

## 4. Raw detail processing (ISP / host)

Beyond brightness/contrast/sharpening and SR, the vendor pipeline extracts and
re-injects fine detail from the raw u16 radiometric plane:

```
virtual TIPG_STATUS MicroSDK::CppRawProcessingStrategy::dde_v3_getrawdetail(void *, U16 *, S08 *)
virtual TIPG_STATUS MicroSDK::CppRawProcessingStrategy::dde_v3_addhfdetail(void *, U16 *, U08 *)
virtual TIPG_STATUS MicroSDK::DllRawProcessingStrategy::dde_v3_getrawdetail(void *, U16 *, S08 *)
virtual TIPG_STATUS MicroSDK::DllRawProcessingStrategy::dde_v3_addhfdetail(void *, U16 *, U08 *)
```

- `dde_v3_getrawdetail` — takes a u16 raw image, produces a signed (S08) detail layer (the "raw detail" / high-frequency residual).
- `dde_v3_addhfdetail` — takes a u16 image and a U08 detail layer, adds HF detail back in (edge/detail enhancement).

Log strings: `GetRawDetail`, `AddHfDetail`, `Enhance_AddHfDetail`.

There are two strategy implementations: `CppRawProcessingStrategy` (C++ native)
and `DllRawProcessingStrategy` (DLL-loaded, possibly platform-specific).

---

## 5. Pseudo-color mapping (palette application)

After temperature/enhancement, the grayscale plane is colorized:

```
MicroSDK::PseudoColorMap, PseudoColorMapInfo
transformatPseudoColorMap
getPseudoColorMapInfoByName
PseudoColorMap::add / PseudoColorMap::merge
HMOfflinePseudoColorMapInfo, HMSensorPseudoColorMapInfo
CE_PSEUDOCOLOR_PROCESS transformatPseudoColorMap done.
```

The vendor palette (cold indigo → violet → magenta → red → orange → yellow →
white-hot) was extracted pixel-exact from the vendor app's legend bar and is
reproduced in thgmini as `thermal.THG_LUT_B64` / `make_lut('thg')`.

---

## 6. Enhancement parameter flow (end to end)

1. **UI** sets brightness / contrast / sharpening / enhancement mode
   (`HMSensorDeviceManager.updateEnhancementWithBrightness:contrast:sharpening:...`).
2. **MicroSDK** packs them into `EnhancementParams` and sends
   `USB_SET_IMAGE_ENHANCEMENT_V20` over the UVC control pipe to the camera ISP.
3. **Camera ISP** applies brightness/contrast/sharpening to the radiometric
   stream before it lands on bulk EP 0x81 as u16 gray.
4. **App host** decodes the 96×96 u16 plane, optionally runs **TSR super
   resolution** (AI model matched to resolution × upscale multiple) and/or
   **raw-detail HF injection** (`getrawdetail`/`addhfdetail`), then computes
   temperature via the T⁴ radiance-balance model and applies the pseudo-color
   palette.
5. **Saved JPEG** stores the enhancement params in EXIF (`getEnhancementParams
   from exif`) so a reopened capture remembers the enhancement state.

---

## 7. Relevance to thgmini

thgmini already has an "IR enhance (app-style SR)" toggle
(`src/thgmini.py`, `App.render`, gated by `self.enh`), implemented as:

```python
img = img.filter(ImageFilter.GaussianBlur(0.4))
img = img.resize((W * 4, W * 4), Image.LANCZOS)
img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=0))
img = img.resize((VIEW, VIEW), Image.BICUBIC)
```

This is a **host-side PIL-based approximation** (denoise → Lanczos upscale →
UnsharpMask → bicubic downscale). The vendor-app research above shows the real
implementation is:

1. **Device-side** brightness/contrast/sharpening over USB
   (`USB_SET_IMAGE_ENHANCEMENT_V20`, `EnhancementParams`) — thgmini does not
   currently send these to the camera.
2. **Host-side AI super resolution** via encrypted TSR models
   (`AISuperResHelperManager`, `TSR_*.bin`) — thgmini's UnsharpMask is a
   stand-in, not an SR model.
3. **Raw detail extraction/re-injection** (`dde_v3_getrawdetail` /
   `dde_v3_addhfdetail`) — not present in thgmini.

If thgmini is to reproduce vendor-style IR enhancement faithfully, the
reference points are the USB enhancement parameters (brightness/contrast/
sharpening/mode) and the TSR super-resolution models for 96×96 input, not the
current PIL UnsharpMask chain.

---

## 8. Files referenced (vendor bundle)

- `Applications/THG Start.app/Wrapper/THG Start.app/THG Start` — main
  arm64 Mach-O binary (contains all enhancement symbols above)
- `Applications/THG Start.app/Wrapper/THG Start.app/Frameworks/App.framework/App` — Flutter app framework
- `Applications/THG Start.app/Wrapper/THG Start.app/TSR_V*.bin` — encrypted
  thermal super-resolution AI models (96×96, 192×256, 256×192; ×2, ×4)
- `Applications/THG Start.app/Wrapper/THG Start.app/tvfParamForPhone.bin` — ZIP
  container wrapping `tvfParamForPhone.dat` (device parameters, 1122 bytes)

---

## 9. Suggested next steps (thgmini)

None mandated by this doc. If a future step decides to improve IR enhancement,
the verified reference surface is:

1. Query/send `EnhancementParams` (brightness, contrast, sharpening, mode) to
   the GW192A over USB (`USB_SET_IMAGE_ENHANCEMENT_V20` / `USB_GET_IMAGE_ENHANCEMENT_V20`).
2. Evaluate whether the bundled `TSR_*.bin` 96×96 models can be ported or
   re-implemented as a host-side SR stage.
3. Consider `getrawdetail`/`addhfdetail`-style HF detail injection on the u16
   plane *before* temperature computation and palette application.
