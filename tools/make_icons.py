#!/usr/bin/env python3
"""Generate three candidate app icons for thgmini (1024x1024 masters).

All three are built from the app's own vendor `thg` palette LUT
(pixel-exact, via src/thgmini.make_lut) so the icons match the live UI.

  A "hotspot"   - dark thermal scene: cold-indigo field, one hot blob,
                  crosshair spot marker (mirrors the live view).
  B "lens"      - camera-lens aperture filled with a radial thg gradient,
                  barrel with a green live LED (hardware feel).
  C "palette"   - minimal flat: light card, vertical palette legend bar,
                  crosshair marker on the hot zone (modern flat).

Output: assets/icons/{a,b,c}_icon_1024.png  (+ icons_preview.png sheet),
        and — for the chosen design B — the official icon set:
        icon_{16..1024}.png, icon.ico (multi-size), icon.icns.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import numpy as np                      # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402
import thgmini as m                    # noqa: E402

S = 1024
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, '..', 'assets', 'icons'))
LUT = m.make_lut('thg')               # 256x3 vendor palette
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'


def squircle_mask(size=S, radius=0.224):
    im = Image.new('L', (size, size), 0)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, size - 1, size - 1],
                        radius=int(size * radius), fill=255)
    return im


def lut_img(values):
    """values: HxW float array 0..255 -> RGB image via vendor LUT."""
    idx = np.clip(values, 0, 255).astype(np.uint8)
    return Image.fromarray(LUT[idx])


def radial_heat(cx, cy, sigma, lo, hi, size=S):
    """Radial heat field: hot core (hi) falling to cold (lo) at sigma."""
    y, x = np.mgrid[0:size, 0:size]
    d2 = ((x - cx) ** 2 + (y - cy) ** 2) / (sigma * sigma)
    t = np.exp(-d2 / 2.0)
    return lo + (hi - lo) * t


def crosshair(d, cx, cy, arm=46, gap=16, width=10, color=(255, 255, 255)):
    """The app's crosshair spot marker: 4 arms with a gap at the centre."""
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d.line([(cx + dx * gap, cy + dy * gap),
                (cx + dx * arm, cy + dy * arm)],
               fill=color, width=width)


def save(im, name):
    os.makedirs(OUT, exist_ok=True)
    im.save(os.path.join(OUT, name))
    print(f'wrote {os.path.join(OUT, name)}')


# ---------------------------------------------------------------- icon A ----
def icon_a():
    """Hotspot: cold indigo field, warm blob, crosshair marker."""
    field = radial_heat(cx=S * 0.50, cy=S * 0.44, sigma=S * 0.185,
                        lo=6.0, hi=243.0)
    # a small secondary warm spot for depth (like a person in the scene)
    y, x = np.mgrid[0:S, 0:S]
    d2 = ((x - S * 0.72) ** 2 + (y - S * 0.66) ** 2) / (S * 0.075) ** 2
    field = np.maximum(field, 6.0 + (190.0 - 6.0) * np.exp(-d2 / 2.0))
    img = lut_img(field).convert('RGBA')
    img.putalpha(squircle_mask())

    d = ImageDraw.Draw(img)
    crosshair(d, S * 0.50, S * 0.44, arm=92, gap=30, width=14)
    return img


# ---------------------------------------------------------------- icon B ----
def icon_b():
    """Lens: camera aperture with radial thg gradient, green live LED."""
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.224),
                        fill='#17181d')

    cx = cy = S // 2
    r_lens = int(S * 0.335)

    # barrel ring with subtle rim highlight
    d.ellipse([cx - r_lens - 58, cy - r_lens - 58,
               cx + r_lens + 58, cy + r_lens + 58],
              fill='#2b2d36', outline='#43465400', width=0)
    d.ellipse([cx - r_lens - 58, cy - r_lens - 58,
               cx + r_lens + 58, cy + r_lens + 58],
              outline='#4a4d5c', width=6)

    # radial thermal lens
    lens = lut_img(radial_heat(cx, cy, sigma=r_lens * 0.62,
                               lo=4.0, hi=250.0))
    lens_mask = Image.new('L', (S, S), 0)
    ImageDraw.Draw(lens_mask).ellipse(
        [cx - r_lens, cy - r_lens, cx + r_lens, cy + r_lens], fill=255)
    img.paste(lens, (0, 0), lens_mask)

    # inner rim + specular highlight
    d.ellipse([cx - r_lens, cy - r_lens, cx + r_lens, cy + r_lens],
              outline='#101116', width=10)
    spec = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(spec)
    sd.ellipse([cx - r_lens * 0.55, cy - r_lens * 0.72,
                cx - r_lens * 0.05, cy - r_lens * 0.32],
               fill=(255, 255, 255, 120))
    spec = spec.filter(ImageFilter.GaussianBlur(28))
    img = Image.alpha_composite(img, spec)
    d = ImageDraw.Draw(img)

    # green "live" LED on the barrel (matches the app status LED)
    lx, ly, lr = cx + r_lens + 20, cy - r_lens - 20, 26
    glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([lx - lr * 2.2, ly - lr * 2.2,
                                  lx + lr * 2.2, ly + lr * 2.2],
                                 fill=(39, 201, 63, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    d.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill='#27c93f')
    return img


# ---------------------------------------------------------------- icon C ----
def icon_c():
    """Flat: light card, vertical palette bar, crosshair on the hot zone."""
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.224),
                        fill='#f6f6f8')

    # vertical palette legend bar (hot top -> cold bottom)
    bar_w, x0 = int(S * 0.26), int(S * 0.37)
    y0, y1 = int(S * 0.12), int(S * 0.78)
    grad = np.zeros((y1 - y0, bar_w, 3), np.uint8)
    for row in range(y1 - y0):
        idx = 250 - int(row / (y1 - y0 - 1) * 242)
        grad[row, :] = LUT[idx]
    bar = Image.fromarray(grad).convert('RGBA')
    bar_mask = Image.new('L', bar.size, 0)
    ImageDraw.Draw(bar_mask).rounded_rectangle(
        [0, 0, bar_w - 1, bar.size[1] - 1], radius=bar_w // 2, fill=255)
    bar.putalpha(bar_mask)
    img.alpha_composite(bar, (x0, y0))

    # tick marks on the bar's right side (like the palette asset)
    for t in range(1, 4):
        ty = y0 + int((y1 - y0) * t / 4)
        d.line([(x0 + bar_w + 14, ty), (x0 + bar_w + 44, ty)],
               fill='#c9c9cf', width=8)

    # crosshair spot marker on the hot (orange) zone
    cx, cy = x0 + bar_w // 2, y0 + int((y1 - y0) * 0.28)
    crosshair(d, cx, cy, arm=118, gap=34, width=18)

    # small bold degree label under the bar
    try:
        f = ImageFont.truetype(FONT, 110)
        d.text((S // 2, int(S * 0.885)), '°C', font=f, fill='#55555a',
               anchor='mm')
    except OSError:
        pass
    return img


ICNS_TYPES = [('ic07', 128), ('ic08', 256), ('ic09', 512), ('ic10', 1024),
              ('ic11', 32), ('ic12', 64), ('ic13', 256), ('ic14', 512),
              ('ic15', 1024)]


def export_official(b):
    """Write the chosen design B as the official icon set."""
    os.makedirs(OUT, exist_ok=True)
    # PNG size ladder
    for size in (16, 32, 64, 128, 256, 512, 1024):
        p = os.path.join(OUT, f'icon_{size}.png')
        b.resize((size, size), Image.LANCZOS).save(p)
        print(f'wrote {p}')
    # multi-size .ico (Windows / Linux launchers)
    ico = os.path.join(OUT, 'icon.ico')
    b.resize((256, 256), Image.LANCZOS).save(
        ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                    (64, 64), (128, 128), (256, 256)])
    print(f'wrote {ico}')
    # .icns container (PNG payloads; accepted on macOS)
    chunks = b''
    for tag, size in ICNS_TYPES:
        buf = os.path.join(OUT, f'icon_{size}.png')
        payload = open(buf, 'rb').read()
        chunks += tag.encode() + struct.pack('>I', len(payload) + 8) + payload
    icns = os.path.join(OUT, 'icon.icns')
    with open(icns, 'wb') as f:
        f.write(b'icns' + struct.pack('>I', len(chunks) + 8) + chunks)
    print(f'wrote {icns}')


def main():
    icons = [('A — hotspot', icon_a(), 'a_icon_1024.png'),
             ('B — lens', icon_b(), 'b_icon_1024.png'),
             ('C — palette', icon_c(), 'c_icon_1024.png')]
    for _, im, name in icons:
        save(im, name)
    export_official(icons[1][1])

    # preview contact sheet on a neutral backdrop
    thumb = 320
    sheet = Image.new('RGB', (thumb * 3 + 160, thumb + 140), '#9aa0a6')
    sd = ImageDraw.Draw(sheet)
    for i, (label, im, _) in enumerate(icons):
        t = im.resize((thumb, thumb), Image.LANCZOS)
        x = 40 + i * (thumb + 40)
        sheet.paste(t, (x, 40), t)
        sd.text((x + thumb // 2, thumb + 80), label,
                fill='#202124', anchor='mm',
                font=ImageFont.truetype(FONT, 34))
    os.makedirs(OUT, exist_ok=True)
    sheet.save(os.path.join(OUT, 'icons_preview.png'))
    print(f'wrote {os.path.join(OUT, "icons_preview.png")}')


if __name__ == '__main__':
    main()