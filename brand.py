"""Gridline branding: app name, logo mark and icon (drawn with Pillow, anti-aliased)."""
from __future__ import annotations

from PIL import Image, ImageDraw

APP_NAME = "Gridline"
APP_TAGLINE = "Race overlays for iRacing"
RED = (225, 6, 0)


def mark(size: int, bg=RED) -> Image.Image:
    """Logo mark: rounded red tile with a staggered starting grid (two columns of grid slots)."""
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.24, fill=bg)
    w, h = S * 0.22, S * 0.085
    for i in range(3):            # left column
        y = S * (0.24 + i * 0.22)
        d.rounded_rectangle([S * 0.22, y, S * 0.22 + w, y + h], radius=h / 2, fill=(255, 255, 255))
    for i in range(3):            # right column, offset like a real grid
        y = S * (0.35 + i * 0.22)
        d.rounded_rectangle([S * 0.56, y, S * 0.56 + w, y + h], radius=h / 2, fill=(255, 255, 255, 235))
    return im.resize((size, size), Image.LANCZOS)


def logo(height: int, font_bold, font_light, fg=(240, 240, 240)) -> Image.Image:
    """Mark + 'GRIDLINE' wordmark ('GRID' bold, 'LINE' light)."""
    m = mark(height)
    gap = int(height * 0.35)
    w1 = int(font_bold.getlength("GRID"))
    w2 = int(font_light.getlength("LINE"))
    W = height + gap + w1 + w2 + 4
    im = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    im.alpha_composite(m, (0, 0))
    d = ImageDraw.Draw(im)
    x = height + gap
    d.text((x, height / 2), "GRID", font=font_bold, fill=fg, anchor="lm")
    d.text((x + w1, height / 2), "LINE", font=font_light, fill=(225, 60, 50), anchor="lm")
    return im


def save_ico(path: str):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = mark(256)
    big.save(path, format="ICO", sizes=[(s, s) for s in sizes])


if __name__ == "__main__":
    save_ico("icon.ico")
