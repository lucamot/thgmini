# Gap analysis — thgmini vs. major thermal-imaging apps

**Scope.** thgmini is compared against the mainstream companion apps that do
the same job (live thermal view + per-pixel temperature from a connected
camera): the **FLIR ONE** app, **Seek Thermal** (Compact/Pro/Shot), the
**InfiRay / Infisense** apps, **Topdon** (TCView / TopInfrared / TopView),
**Testo**, **Hikvision**, **Guide Sensmart**, the vendor **THG Start** app that
thgmini clones, and — as the closest *desktop* analogue — **DIY-Thermocam
Studio**.

**Method.** Feature sets were taken from the vendors' own manuals, app-store
listings and documentation (FLIR docs, Seek compact-series manual, InfiRay /
Topdon / Raythink manuals, DIY-Thermocam Studio). Applicability is judged
against thgmini's actual hardware and platform: a single low-cost USB camera
(96×96 radiometric plane, **no visible-light camera, no laser rangefinder**),
running as a **desktop tkinter app** on macOS/Linux.

Legend: ✅ present · ⚠️ partial · ❌ missing · 🔒 hardware-dependent (cannot be
done in software alone on this camera).

---

## 1. What thgmini has today (feature inventory)

From the source (`src/thgmini.py`, `src/devices.py`):

- Live preview from the **raw 96×96 radiometric plane** (~12.5 fps), not the
  colorized UVC preview.
- **Absolute per-pixel temperature** via a T⁴ radiance-balance model, two
  calibration layers (`display` / `record`), per-session anchoring.
- **4 palettes**: vendor `thg`, ironbow, rainbow, grayscale.
- **OSD** readouts: Max / Min / Cen / Avg, plus **one** user-placed crosshair
  spot marker; all in °C.
- Global **emissivity / ambient / reflected-temperature** controls.
- **Auto-scale** + manual **Scale Lo / Hi**.
- **Rotation** (0/90/180/270°) and **horizontal / vertical mirror**.
- **"IR enhance"** (vendor-style detail-restore emulation).
- **Save JPG** of the current frame (colorized only).
- **Record MP4** of the live view (colorized only, via ffmpeg).
- Optional lateral **color/temperature legend**.
- **Configurable save directory** (persisted in `~/.thgmini.json`).
- Shows **camera identity** (model profile, VID:PID, serial).
- **macOS plug-in race** + **Linux direct-claim** connection paths.
- **Device profiles** so new camera models can be added.
- FPS counter, status LED, status log.

---

## 2. Feature comparison matrix

| Feature | FLIR ONE | Seek | InfiRay | Topdon | DIY-Thermocam | **thgmini** |
|---|---|---|---|---|---|---|
| Live thermal view | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Absolute per-pixel °C | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Multiple measurement spots | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (1 spot + fixed max/min/cen) |
| Draggable / resizable spots | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Box / rectangle ROI (Max/Min/Avg/Area) | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Circle ROI | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Line / linear profile | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Delta (difference between two points) | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Auto hot/cold-spot tracking | ✅ | ✅ (HI/LO) | ✅ | ✅ | ✅ | ⚠️ (static markers) |
| Result table (persistent readouts) | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Per-tool local parameters | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Measurement user presets | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| High/low temperature alarms (+ beep) | ✅ | ⚠️ | ✅ | ✅ | ✅ | ❌ |
| Palettes | ✅ (9+) | ✅ | ✅ | ✅ | ✅ | ⚠️ (4) |
| Palette inversion | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Span & Level / level-span locking | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (Lo/Hi only) |
| Threshold mode (colorize above/below) | — | ✅ | ✅ | ✅ | ✅ | ❌ |
| Isotherms / temperature banding | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Histogram | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Scene / measurement modes (presets) | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Temperature units °C / °F / K | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ (°C only) |
| Radiometric image save (re-analyzable) | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ (colorized JPG only) |
| In-app gallery / review | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Re-edit saved image (palette/level/measure) | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Image annotations / notes / drawing | ✅ | ⚠️ | ✅ | ✅ | ⚠️ | ❌ |
| Timestamp / watermark overlay | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Image sharing / export | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (file only) |
| Radiometric video (temp data in video) | ✅ | ⚠️ | ✅ | ✅ | ✅ | ❌ (colorized MP4) |
| Time-lapse | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| PDF / test report generation | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| CSV / Excel / JSON temperature export | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Temporal plot (temp vs. time) | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Emissivity by material table | ✅ | ⚠️ | ✅ | ✅ | ✅ | ❌ (manual value) |
| Reflected / ambient temperature | ✅ | ⚠️ | ✅ | ✅ | ✅ | ✅ |
| Relative humidity parameter | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Object distance parameter | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| External IR-window compensation | ✅ | — | ✅ | ✅ | ✅ | ❌ |
| Visible-light overlay (MSX / IR-Fusion) | ✅ | ✅ | ✅ | ✅ | 🔒 | 🔒 (no RGB cam) |
| Laser distance / pointer | ✅ | 🔒 | 🔒 | 🔒 | 🔒 | 🔒 (no laser) |
| Wireless / remote streaming | ✅ | ✅ | ✅ | ✅ | 🔒 | 🔒 (USB only) |
| Mobile (iOS/Android) | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ (desktop) |
| Windows support | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (untested) |
| Multi-language UI | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Settings persistence (beyond save dir) | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (outdir only) |
| Firmware update | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Multiple camera models | ✅ | ✅ | ✅ | ✅ | ✅ | ⚠️ (profiles, 1 calibrated) |

---

## 3. Gap analysis by category

### A. Measurement tools — *the biggest gap* (high priority, software-only)

Every competitor is built around placing **multiple, movable measurement
tools** on the image. thgmini currently offers one fixed crosshair spot plus
static Max/Min/Cen/Avg markers. Missing:

1. **Multiple simultaneous spot meters**, each user-placed and draggable.
2. **Box / rectangle ROI** with Max / Min / Avg / Area readout.
3. **Circle ROI** and **line / linear profile** (temperature along a line).
4. **Delta measurement** — temperature difference between two points/tools
   (a core electrical/HVAC workflow).
5. **Auto hot/cold-spot tracking** — moving markers that follow the hottest /
   coldest pixel instead of being static.
6. **Result table** — a persistent panel listing each tool's value.
7. **Per-tool local parameters** (e.g. a different emissivity per spot).
8. **Measurement user presets** (save a group of tools for a repeated job).

> This is the category users touch on *every* capture. It is entirely
> software-side and the highest-leverage work available.

### B. Alarms (high priority, software-only)

9. **Above / below temperature alarms** per spot/box/delta, with a **visual
   indicator** (red/blue) and an **audible beep** when triggered. thgmini has
   no alerting at all.

### C. Display & imaging (medium-high priority, software-only)

10. **More palettes** — FLIR ships 9+; thgmini has 4. Add white-hot / black-hot
    / arctic and a **palette inversion** toggle.
11. **Span & Level** control (lock a temperature range with an offset) rather
    than only Lo/Hi endpoints.
12. **Threshold mode** — colorize everything above / below a set temperature
    (Seek/InfiRay/Topdon all have it).
13. **Isotherms / temperature banding** to highlight bands of interest.
14. **Histogram** of the temperature distribution.
15. **Scene / measurement modes** — one-tap presets (electrical, HVAC,
    moisture, mechanical, etc.) that set palette + scale + emissivity together.
16. **Temperature units** — support **°F and K**, not just °C.

### D. Capture & media management (high priority, software-only)

17. **Radiometric image save.** thgmini saves a *colorized* JPG only; competitors
    embed the raw temperature data so an image can be **re-analyzed later**
    (change palette/level/measurements after the fact). thgmini already ships
    `src/decode_radiometric_jpg.py` and understands the NDMP/MicroSensorSDK
    radiometric layout — **saving** a radiometric JPEG is a natural, high-value
    addition that reuses existing code.
18. **In-app gallery / review** — browse captured images inside the app.
19. **Re-edit a saved image** (re-apply palette / level / measurements).
20. **Annotations / notes / drawing** on captured frames.
21. **Timestamp / watermark** overlay on saved images and video.
22. **Radiometric video** — embed temperature data in the MP4 (currently the
    recording is colorized-only, so no post-hoc analysis is possible).
23. **Time-lapse** capture.

### E. Reporting & data export (medium priority, software-only)

24. **CSV / JSON / Excel export** of measured temperatures (per spot/ROI).
25. **PDF / test report** generation from captured images + measurements.
26. **Temporal plot** — temperature vs. time at a spot/region, loggable and
    exportable. (thgmini already streams frames, so a rolling plot is feasible.)

### F. Advanced radiometry & measurement parameters (medium priority)

27. **Emissivity-by-material table** (presets like "rubber", "wall", "metal")
    instead of only a manual slider.
28. **Relative humidity**, **object distance**, and **atmospheric / IR-window
    compensation** parameters (mainly matter at range; lower priority for this
    close-range camera).

### G. Platform & device (mixed)

29. **Windows support** — currently untested; porting/validation would widen
    the audience. (Low effort if libusb-WinUSB path works.)
30. **More camera models** — the profile system exists but only GW192A is
    calibrated; onboarding sibling models (GW340, etc.) via `probe_device.py`
    is already documented.
31. **Settings persistence** beyond the save directory (remember palette,
    calibration layer, emissivity, rotation, etc. in `~/.thgmini.json`).
32. **Multi-language UI.**
33. **Mobile app** — the largest structural gap; competitors are all
    iOS/Android. Out of scope for a desktop tkinter app, but worth noting.
34. 🔒 **Visible-light overlay (MSX/IR-Fusion), laser distance/pointer,
    wireless streaming** — hardware-dependent; not achievable on this camera.

---

## 4. Prioritized recommendations

Given thgmini is a focused desktop tool for a single low-cost camera, the
highest-value, **software-only** work, in order:

| # | Recommendation | Why | Effort |
|---|---|---|---|
| 1 | **Multiple draggable measurement tools** (spots + box ROI, Max/Min/Avg) | Core workflow every competitor has; thgmini has 1 fixed spot | Medium |
| 2 | **Radiometric JPEG save + in-app review/re-analysis** | Reuses existing `decode_radiometric_jpg.py`; unlocks post-hoc analysis | Medium |
| 3 | **Hot/cold auto-tracking + delta measurement** | Common electrical/HVAC use cases | Low-Med |
| 4 | **°F / K units + palette inversion + 2–3 more palettes** | Cheap, high perceived polish | Low |
| 5 | **High/low alarms with beep** | Safety/monitoring value; easy on top of #1 | Low |
| 6 | **CSV/JSON temperature export** | Data reuse; trivial from existing frame buffers | Low |
| 7 | **Span & Level + threshold mode + histogram** | Matches Seek/InfiRay display toolset | Low-Med |
| 8 | **Scene presets + settings persistence** | One-tap setup; remembers user prefs | Low |
| 9 | **Temporal plot (temp vs. time)** | Differentiator; data already streaming | Medium |
| 10 | **Windows validation + more device profiles** | Widest reach for the existing codebase | Low-Med |

Items 1–2 close the two gaps users notice first (measurement depth and the
ability to keep/analyse what you captured). Items 3–8 are mostly small,
software-only additions that would bring thgmini's *daily-use* feature parity
close to the major apps, while leaving hardware-dependent features (MSX, laser,
wireless, mobile) explicitly out of scope.