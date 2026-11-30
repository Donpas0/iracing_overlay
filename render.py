"""
Wygładzone renderowanie overlayów.

* PilCanvas - ma takie samo API jak tk.Canvas (create_rectangle/text/line/oval/polygon),
  ale zapisuje operacje i rysuje je przez Pillow: kształty w 2x i zmniejszone
  (antyaliasing), tekst w 1x (ostry).
* LayeredWindow - wyświetla obraz RGBA na oknie Windows przez UpdateLayeredWindow:
  prawdziwa przezroczystość per piksel (brak "pudełka" wokół radaru, gładkie krawędzie)
  i bardzo szybkie odświeżanie.
"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

IS_WIN = sys.platform.startswith("win")
SS = 2  # supersampling dla kształtów

# --------------------------------------------------------------------------- fonty

_FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
_CANDIDATES = {
    # rodzaj: lista (plik, wariant zmiennego fontu)
    "name": [("seguisb.ttf", None), ("segoeuib.ttf", None), ("segoeui.ttf", None)],
    "num": [("bahnschrift.ttf", "SemiBold"), ("seguisb.ttf", None)],
    "num_bold": [("bahnschrift.ttf", "Bold"), ("segoeuib.ttf", None)],
    "light": [("bahnschrift.ttf", "Light"), ("segoeuil.ttf", None), ("segoeui.ttf", None)],
}
_LINUX = {
    "name": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "num": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "num_bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "light": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
}
_cache: dict = {}


def _load(kind: str, px: int):
    key = (kind, px)
    if key in _cache:
        return _cache[key]
    font = None
    if IS_WIN:
        for fname, var in _CANDIDATES.get(kind, _CANDIDATES["name"]):
            path = os.path.join(_FONT_DIR, fname)
            if not os.path.exists(path):
                continue
            try:
                font = ImageFont.truetype(path, px)
                if var:
                    try:
                        font.set_variation_by_name(var)
                    except Exception:
                        pass
                break
            except OSError:
                continue
    if font is None:
        try:
            font = ImageFont.truetype(_LINUX.get(kind, _LINUX["name"]), px)
        except OSError:
            font = ImageFont.load_default()
    _cache[key] = font
    return font


class PFont:
    """Font o rozmiarze w pikselach. Każdy overlay ma własne instancje (bezpieczne dla wątków)."""

    def __init__(self, kind: str, px: float):
        self.kind = kind
        self.px = max(6, int(round(px)))
        # osobna instancja (FreeType nie lubi współdzielenia między wątkami)
        self.font = _load(kind, self.px)

    def measure(self, text: str) -> int:
        return int(self.font.getlength(text))


# -------------------------------------------------------------------------- kolory

def rgba(c):
    if not c:
        return None
    if isinstance(c, tuple):
        return c
    c = c.lstrip("#")
    if len(c) == 6:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255
    if len(c) == 8:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), int(c[6:8], 16)
    return None


# ----------------------------------------------------------------------- PilCanvas

class PilCanvas:
    def __init__(self):
        self.ops = []

    # API zgodne z tk.Canvas -------------------------------------------------
    def delete(self, *_):
        self.ops = []

    def config(self, **_):
        pass

    def create_rectangle(self, x1, y1, x2, y2, fill=None, outline=None, width=1, dash=None, **_):
        self.ops.append(("rect", (x1, y1, x2, y2), fill, outline, width, dash, 0))

    def create_round_rect(self, x1, y1, x2, y2, r, fill=None, outline=None, width=1):
        self.ops.append(("rect", (x1, y1, x2, y2), fill, outline, width, None, r))

    def create_oval(self, x1, y1, x2, y2, fill=None, outline=None, width=1, **_):
        self.ops.append(("oval", (x1, y1, x2, y2), fill, outline, width))

    def create_line(self, *pts, fill="#ffffff", width=1, dash=None, **_):
        if len(pts) == 1:
            pts = tuple(pts[0])
        self.ops.append(("line", pts, fill, width, dash))

    def create_polygon(self, *pts, fill=None, outline=None, **_):
        self.ops.append(("poly", pts, fill, outline))

    def create_text(self, x, y, text="", font=None, fill="#ffffff", anchor="center", **_):
        self.ops.append(("text", (x, y), text, font, fill, anchor))

    # rysowanie --------------------------------------------------------------
    def render(self, width: int, height: int, radius: float = 0) -> Image.Image:
        W, H = max(1, int(width)), max(1, int(height))
        big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        k = SS
        texts = []
        for op in self.ops:
            kind = op[0]
            if kind == "text":
                texts.append(op)
                continue
            if kind == "rect":
                (x1, y1, x2, y2), fill, outline, w, dash, r = op[1:]
                box = [x1 * k, y1 * k, x2 * k - 1, y2 * k - 1]
                if box[2] < box[0] or box[3] < box[1]:
                    continue
                if dash and outline:
                    _dashed_rect(d, box, rgba(outline), max(1, int(w * k)), [v * k for v in dash])
                elif r:
                    d.rounded_rectangle(box, radius=r * k, fill=rgba(fill), outline=rgba(outline),
                                        width=max(1, int(w * k)) if outline else 0)
                else:
                    d.rectangle(box, fill=rgba(fill), outline=rgba(outline),
                                width=max(1, int(w * k)) if outline else 0)
            elif kind == "oval":
                (x1, y1, x2, y2), fill, outline, w = op[1:]
                d.ellipse([x1 * k, y1 * k, x2 * k, y2 * k], fill=rgba(fill), outline=rgba(outline),
                          width=max(1, int(w * k)) if outline else 0)
            elif kind == "line":
                pts, fill, w, dash = op[1:]
                xy = [(pts[i] * k, pts[i + 1] * k) for i in range(0, len(pts) - 1, 2)]
                if len(xy) < 2:
                    continue
                if dash:
                    _dashed_line(d, xy[0], xy[-1], rgba(fill), max(1, int(w * k)), [v * k for v in dash])
                else:
                    d.line(xy, fill=rgba(fill), width=max(1, int(round(w * k))), joint="curve")
            elif kind == "poly":
                pts, fill, outline = op[1:]
                xy = [(pts[i] * k, pts[i + 1] * k) for i in range(0, len(pts) - 1, 2)]
                d.polygon(xy, fill=rgba(fill), outline=rgba(outline))

        img = big.reduce(SS) if SS > 1 else big
        if texts:
            dt = ImageDraw.Draw(img)
            for _, (x, y), text, font, fill, anchor in texts:
                if not text or font is None:
                    continue
                anc = {"w": "lm", "e": "rm", "center": "mm", "n": "mt", "s": "mb"}.get(anchor, "mm")
                dt.text((x, y), text, font=font.font, fill=rgba(fill), anchor=anc)
        if radius:
            mask = Image.new("L", (W * SS, H * SS), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, W * SS - 1, H * SS - 1], radius=radius * SS, fill=255)
            mask = mask.reduce(SS)
            img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
        return img


def _dashed_line(d, a, b, fill, width, dash):
    import math
    (x1, y1), (x2, y2) = a, b
    length = math.hypot(x2 - x1, y2 - y1)
    if length == 0:
        return
    on, off = dash[0], dash[1] if len(dash) > 1 else dash[0]
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    p = 0.0
    while p < length:
        q = min(p + on, length)
        d.line([(x1 + ux * p, y1 + uy * p), (x1 + ux * q, y1 + uy * q)], fill=fill, width=width)
        p = q + off


def _dashed_rect(d, box, fill, width, dash):
    x1, y1, x2, y2 = box
    for a, b in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
        _dashed_line(d, a, b, fill, width, dash)


# -------------------------------------------------------------------- warstwa okna

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _g32 = ctypes.windll.gdi32

    class _BLEND(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    class _BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class _BMI(ctypes.Structure):
        _fields_ = [("bmiHeader", _BIH), ("bmiColors", wintypes.DWORD * 3)]

    _u32.GetDC.restype = ctypes.c_void_p
    _u32.GetDC.argtypes = [ctypes.c_void_p]
    _u32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _g32.CreateCompatibleDC.restype = ctypes.c_void_p
    _g32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    _g32.CreateDIBSection.restype = ctypes.c_void_p
    _g32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BMI), ctypes.c_uint,
                                      ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD]
    _g32.SelectObject.restype = ctypes.c_void_p
    _g32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _g32.DeleteObject.argtypes = [ctypes.c_void_p]
    _g32.DeleteDC.argtypes = [ctypes.c_void_p]
    _u32.UpdateLayeredWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.POINT),
                                         ctypes.POINTER(wintypes.SIZE), ctypes.c_void_p,
                                         ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                         ctypes.POINTER(_BLEND), wintypes.DWORD]
    _u32.UpdateLayeredWindow.restype = wintypes.BOOL
    _u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _u32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]


GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


def premultiplied_bgra(img: Image.Image) -> bytes:
    r, g, b, a = img.split()
    r, g, b = (ImageChops.multiply(ch, a) for ch in (r, g, b))
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


class LayeredWindow:
    """Wyświetla obraz RGBA na oknie (Windows) z alfą per piksel."""

    def __init__(self):
        self.hwnd = None
        self.size = None
        self.memdc = None
        self.hbmp = None
        self.old = None
        self.bits = None
        self.click_through = None
        self.last_image = None  # (do testów poza Windows)

    def set_style(self, click_through: bool):
        if not (IS_WIN and self.hwnd):
            return
        style = _u32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        _u32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        self.click_through = click_through

    def _alloc(self, w, h):
        self._free()
        screen = _u32.GetDC(None)
        self.memdc = _g32.CreateCompatibleDC(screen)
        bmi = _BMI()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BIH)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # od góry do dołu
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        self.hbmp = _g32.CreateDIBSection(self.memdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        self.old = _g32.SelectObject(self.memdc, self.hbmp)
        self.bits = bits
        self.size = (w, h)
        _u32.ReleaseDC(None, screen)

    def _free(self):
        if IS_WIN and self.memdc:
            _g32.SelectObject(self.memdc, self.old)
            _g32.DeleteObject(self.hbmp)
            _g32.DeleteDC(self.memdc)
        self.memdc = self.hbmp = self.old = self.bits = None
        self.size = None

    def present(self, img: Image.Image, x: int, y: int, opacity: float = 1.0) -> bool:
        self.last_image = img
        if not (IS_WIN and self.hwnd):
            return False
        w, h = img.size
        if self.size != (w, h):
            self._alloc(w, h)
        data = premultiplied_bgra(img)
        ctypes.memmove(self.bits, data, len(data))
        screen = _u32.GetDC(None)
        blend = _BLEND(0, 0, max(0, min(255, int(opacity * 255))), 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        ok = _u32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wintypes.POINT(int(x), int(y))),
                                      ctypes.byref(wintypes.SIZE(w, h)), self.memdc,
                                      ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2)
        _u32.ReleaseDC(None, screen)
        return bool(ok)
