#!/usr/bin/env python3
"""thermal — pure radiometry, palettes and stream-layout constants for thgmini.

Everything here is importable and hardware-free (no tkinter, no USB) so it can
be exercised offline by tests/test_thermal.py.  The calibration model itself is
certified — see docs/TEMPERATURE.md; any change to T4/L_env must keep
`test_t4_anchors` in tests/test_offline.py passing.

Contents (moved out of thgmini.py, step 0 of docs/ROADMAP.md — behavior
preserving):
  FRAME, W, H, PLANE   bulk-frame / radiometric-plane layout constants
  MODELS               calibration layers (display / record)
  L_env, T4            T^4 radiance-balance model (°C internally)
  THG_LUT_B64, make_lut  palette LUTs
"""
import numpy as np

FRAME = 67724          # bytes per bulk frame in the capture file layout
W = H = 96             # radiometric plane size
PLANE = W * H * 2

# calibration layers (see TA_RE.md / docs/TEMPERATURE.md): display = what the
# THG Start screen shows
MODELS = {'display': (2.88085e6, 5351.69), 'record': (2.30215e6, 5465.85)}


# ---------------------------------------------------------------- radiometry
def L_env(ta, refl, eps):
    """reflected-ambient-corrected background radiance in K^4 units."""
    K = (ta + 273.15) ** 4
    Kr = (refl + 273.15) ** 4
    return K - ((1.0 - eps) / eps) * (Kr - K)


def T4(gray, slope, b, lev):
    return np.sqrt(np.sqrt(np.maximum(lev + slope * (gray - b), 0.0))) - 273.15


# ---------------------------------------------------------------- palettes
# 'thg' = the vendor app's palette, extracted pixel-exact from the colour
# legend bar of a THG Start JPEG snapshot (cold indigo -> violet -> magenta
# -> red -> orange -> yellow -> white-hot). 256x3 uint8, base64.
THG_LUT_B64 = (
    'ExAtERAuERAvEBAyDhA2DhA5DhA9DxFADxBFEA5LEQ9OEg9SEg9WEw9bFA9dFRBgFRBiFQ9kFQ9pGA9uGQ9vGw9xHQ9xHhBxHxFwIRBzJBBzJhB0KRB1KhB1Kw91Lg92Lw93Mg92NA92Nw93OQ94PBB5PhB6QBB7QhB8RA96Rg55SQ97SxB8Tg99Tw99Ug9+Uw9+VQ9/WBB+WQ9+XA9/XhCAYBCBYg+BZBCCZRCDaA+AbA+BbhCCchGEcxCEdBCEdhCFeBGGeg+GfQ+GgBCGgxGHhRGHhhCEhxCEihGFjRGHkBCHkhCIlRCJlhCJmBCKmhCKnBCLnhCMoBGNohCMpRGNphGMqhGNqxGLrRGMrhOLsRSJsRSHshWGsxeEtRqCtRp/tht+tx19tx15uR56uyF6vCJ5vSN3vSR0vSVxviZwwClvwypsxCtrxSxrxS1nxS5lxi9kxzFhyTNjyjNgzDVfzTdbzDhTzTpPzTpJzTtFzz5Cz0A+zj850UM40EM00EMw0UUq0kcm00gk00oh1Ewi1k4h1k8f1k8d2FIb2VQa2lUZ2VYY2Fga2Fka2Fsa2FsZ2F0a2V4a2WAb22Ib2WQX2WUY2mcX2mkZ22sZ220Y3G4Z3XAb23IX3HMY3HUZ3XYa3Hca3Xka33wb330a334a3n8b34Eb4IMc4IQc34Ub3oYb4Igc4Isb4IwY4Y4a4I8a4pEb4ZIb4pMa4ZUb45gb5Jsb4psb450b454c5aEc5KIa5aMb5KQc5KcZ5qkb5aoc5asb5Kwb5a0b5q8c57Ec5rIa5rQa57Yb57cc57kc57ka6Lwb6b0c6L8c58Aa6MEb6MMc6sUc6ccd6cgb6ckc6soc7M0j7M0l684p6dAr6tIw6tQz6dU469Y769ZE6tVH6tZL69hS69lY6dpf6Ntk6d1o6t5y6997699/6uCG6eCM6OCT6eKc6uOh6OKk7OKs6+Sy6+W46+a/6uXF6ubM6efR6ujX6enh6uvl6+zm6uvl6uvl6uvl6uvl6uvl'
)


def make_lut(name, invert=False):
    """256x3 uint8 palette LUT.  Index 255 = hottest by convention.

    `invert` returns the reversed ramp (lut[::-1]) so a cold-bright palette
    can be flipped to hot-bright and vice versa (plan C.1).
    """
    t = np.linspace(0.0, 1.0, 256)
    if name == 'thg':
        import base64
        lut = np.frombuffer(base64.b64decode(THG_LUT_B64),
                            np.uint8).reshape(256, 3).copy()
    else:
        if name == 'grayscale':
            rgb = np.stack([t, t, t], -1)
        elif name == 'rainbow':
            import colorsys
            rgb = np.array([colorsys.hsv_to_rgb((1.0 - v) * 240 / 360.0, 1.0, 1.0)
                            for v in t])
        elif name == 'white_hot':
            # black -> warm white (hot = white)
            rgb = np.stack([t, t ** 1.25, t ** 1.6], -1)
        elif name == 'black_hot':
            # warm white -> black (hot = black); exact inverse of white_hot
            # (reversed ramp, not 1-t, so the floats match bit-for-bit)
            w = t[::-1]
            rgb = np.stack([w, w ** 1.25, w ** 1.6], -1)
        elif name == 'arctic':
            # deep blue -> cyan -> white (cold = blue)
            rgb = np.stack([np.clip(1.2 * t - 0.2, 0, 1) ** 1.5 * 0.95,
                            t ** 0.8 * 0.97 + 0.03,
                            np.clip(0.25 + 0.75 * t, 0, 1)], -1)
        else:  # ironbow (vendor-like)
            r = np.clip(1.5 - abs(4 * t - 3), 0, 1)
            g = np.clip(1.5 - abs(4 * t - 2), 0, 1)
            b = np.clip(1.5 - abs(4 * t - 1), 0, 1)
            rgb = np.stack([r, g, b], -1)
        lut = (rgb * 255).astype(np.uint8)
    return lut[::-1].copy() if invert else lut


# ---------------------------------------------------------------- units
# Internal temperature is always °C; conversion is display-only (C.7).
UNITS = ('C', 'F', 'K')


def to_unit(t_c, unit):
    """°C value -> the same temperature expressed in `unit` (float)."""
    if unit == 'F':
        return t_c * 9.0 / 5.0 + 32.0
    if unit == 'K':
        return t_c + 273.15
    return float(t_c)


def fmt_t(t_c, unit='C', dec=1):
    """Format a °C temperature for display, e.g. fmt_t(22.5, 'F') -> '72.5°F'."""
    suffix = {'C': '°C', 'F': '°F', 'K': ' K'}[unit]
    return f'{to_unit(t_c, unit):.{dec}f}{suffix}'


def fmt_dt(dt_c, unit='C', dec=1):
    """Format a temperature *difference* (delta tool) for display.

    Differences scale by the unit's factor only (no offset): 1 °C = 1 K,
    1 °C = 1.8 °F.  Signed, e.g. fmt_dt(-2.5) -> '-2.5°C'."""
    factor = {'C': 1.0, 'F': 9.0 / 5.0, 'K': 1.0}[unit]
    suffix = {'C': '°C', 'F': '°F', 'K': ' K'}[unit]
    return f'{dt_c * factor:+.{dec}f}{suffix}'