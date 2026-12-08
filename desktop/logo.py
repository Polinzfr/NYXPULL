"""The NYXPULL logo, drawn with Pillow (no image files needed at run time).

A crescent moon (Nyx, the night) with a downward "pull" arrow in its hollow,
on a dark rounded square. web/favicon.svg is the same drawing as SVG; keep
the two in step (coordinates below are on a 100 x 100 grid, like the SVG).

Used for the system tray icon, the .exe icon (packaging/build_exe.py) and
the browser extension icons (packaging/make_icons.py).
"""

from __future__ import annotations

from PIL import Image, ImageChops, ImageDraw

BG_TOP = (42, 20, 82)       # #2A1452
BG_BOTTOM = (7, 4, 13)      # #07040D
MOON_TOP = (228, 214, 255)  # #E4D6FF
MOON_BOTTOM = (122, 72, 240)  # #7A48F0
ARROW = (237, 231, 247)     # #EDE7F7
EDGE = (157, 107, 255, 70)  # #9D6BFF, faint

# 100 x 100 grid
_BOX = (4, 4, 96, 96)
_RADIUS = 24
_MOON = (18, 20, 78, 80)     # outer circle: centre (48, 50), r 30
_CUT = (36, 12, 88, 64)      # cut circle: centre (62, 38), r 26
_ARROW = [(57, 24), (67, 24), (67, 50), (77, 50), (62, 68), (47, 50), (57, 50)]


def _gradient(size: int, top: tuple, bottom: tuple, diagonal: bool = False) -> Image.Image:
    """A vertical (or top-left to bottom-right) colour gradient."""
    line = Image.new("RGB", (1, 256))
    for y in range(256):
        f = y / 255
        line.putpixel((0, y), tuple(round(a + (b - a) * f) for a, b in zip(top, bottom)))
    if not diagonal:
        return line.resize((size, size), Image.BICUBIC)
    # Rotate a larger square so the corners of the crop stay covered.
    large = round(size * 1.5)
    image = line.resize((large, large), Image.BICUBIC).rotate(45, resample=Image.BICUBIC)
    offset = (large - size) // 2
    return image.crop((offset, offset, offset + size, offset + size))


def draw_logo(size: int = 256, background: bool = True) -> Image.Image:
    """Returns the logo as an RGBA image of size x size pixels."""
    scale = 4 * size / 100  # draw 4x larger, then shrink: smooth edges
    big = round(100 * scale)

    def box(coords):
        return tuple(round(c * scale) for c in coords)

    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    if background:
        mask = Image.new("L", (big, big), 0)
        ImageDraw.Draw(mask).rounded_rectangle(box(_BOX), radius=round(_RADIUS * scale), fill=255)
        canvas.paste(_gradient(big, BG_TOP, BG_BOTTOM, diagonal=True), (0, 0), mask)
        edge = ImageDraw.Draw(canvas)
        edge.rounded_rectangle(box(_BOX), radius=round(_RADIUS * scale), outline=EDGE, width=max(1, round(1.2 * scale)))

    moon = Image.new("L", (big, big), 0)
    ImageDraw.Draw(moon).ellipse(box(_MOON), fill=255)
    cut = Image.new("L", (big, big), 0)
    ImageDraw.Draw(cut).ellipse(box(_CUT), fill=255)
    moon = ImageChops.subtract(moon, cut)
    canvas.paste(_gradient(big, MOON_TOP, MOON_BOTTOM), (0, 0), moon)

    ImageDraw.Draw(canvas).polygon([(round(x * scale), round(y * scale)) for x, y in _ARROW], fill=ARROW)

    return canvas.resize((size, size), Image.LANCZOS)


def save_ico(path, sizes=(16, 24, 32, 48, 64, 128, 256)) -> None:
    """Writes a Windows .ico with every size drawn separately (sharper than one scaled image)."""
    images = [draw_logo(s) for s in sizes]
    images[-1].save(path, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])
