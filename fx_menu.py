"""
Eye-candy for the Gridline control panel:
  * Splash  - intro animation (F1-style start lights, logo pop, wordmark fade, loading bar)
  * Lightning - small, dim red lightning bolts that flicker now and then in empty spots
  * page transition helpers (scan line wipe, staggered card border flash)
All bitmaps are rendered with Pillow (anti-aliased, with glow) and shown on Tk canvases.
"""
from __future__ import annotations

import math
import random
import tkinter as tk

from PIL import Image, ImageDraw, ImageFilter, ImageTk

import brand
import render
from ui_fx import lerp_color, ease_out, ease_in_out

RED = (225, 6, 0)


def _with_alpha(img: Image.Image, k: float) -> Image.Image:
    a = img.getchannel("A").point(lambda v: int(v * k))
    out = img.copy()
    out.putalpha(a)
    return out


# ============================================================================ lightning

def bolt_image(length: float, d: float, rnd: random.Random) -> Image.Image:
    """Jagged red bolt with a soft glow (RGBA)."""
    ang = rnd.uniform(math.radians(55), math.radians(125))  # mostly downward
    if rnd.random() < 0.5:
        ang = math.pi - ang
    pts = [(0.0, 0.0)]
    n = rnd.randint(6, 10)
    seg = length / n
    side = rnd.choice((-1, 1))
    for _ in range(n):
        side = -side                       # zig-zag around the main direction
        a = ang + side * rnd.uniform(0.35, 0.85)
        x, y = pts[-1]
        L = seg * rnd.uniform(0.6, 1.3)
        pts.append((x + math.cos(a) * L, y + math.sin(a) * L))
    branches = []
    for _ in range(rnd.randint(1, 2)):
        i = rnd.randint(2, n - 2)
        b = [pts[i]]
        ba = ang + rnd.choice((-1, 1)) * rnd.uniform(0.5, 1.0)
        bs = 1
        for _ in range(rnd.randint(2, 4)):
            bs = -bs
            ba += bs * rnd.uniform(0.3, 0.7)
            x, y = b[-1]
            b.append((x + math.cos(ba) * seg * 0.7, y + math.sin(ba) * seg * 0.7))
        branches.append(b)
    allp = pts + [p for b in branches for p in b]
    pad = 14 * d
    minx, miny = min(p[0] for p in allp) - pad, min(p[1] for p in allp) - pad
    maxx, maxy = max(p[0] for p in allp) + pad, max(p[1] for p in allp) + pad
    W, H = int(maxx - minx) + 1, int(maxy - miny) + 1
    ss = 2
    sh = lambda ps: [((x - minx) * ss, (y - miny) * ss) for x, y in ps]
    glow = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.line(sh(pts), fill=(*RED, 190), width=int(8 * d * ss))
    for b in branches:
        g.line(sh(b), fill=(*RED, 110), width=int(5 * d * ss))
    glow = glow.filter(ImageFilter.GaussianBlur(6 * d * ss))
    core = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    c = ImageDraw.Draw(core)
    c.line(sh(pts), fill=(255, 95, 75, 240), width=max(2, int(1.8 * d * ss)))
    for b in branches:
        c.line(sh(b), fill=(255, 80, 60, 170), width=max(1, int(1.1 * d * ss)))
    glow.alpha_composite(core)
    return glow.resize((W, H), Image.LANCZOS)


class Lightning:
    """Every few seconds a small dim bolt flickers in an empty spot of one of the given canvases."""
    FLICKER = [0.55, 0.12, 0.9, 0.7, 0.5, 0.36, 0.24, 0.14, 0.07, 0.0]

    def __init__(self, root, canvases_fn, d=1.0, intensity=0.6, enabled=lambda: True):
        self.root, self.canvases_fn, self.d = root, canvases_fn, d
        self.intensity, self.enabled = intensity, enabled
        self.rnd = random.Random()
        self._keep = []
        self.root.after(2500, self._next)

    def _next(self):
        try:
            if self.enabled():
                self.strike()
        except Exception:
            pass
        self.root.after(int(self.rnd.uniform(1800, 4500)), self._next)

    def _free_spot(self, cv, w, h):
        """Random point on cv not covered by any child widget."""
        cw, ch = cv.winfo_width(), cv.winfo_height()
        if cw < w + 10 or ch < h + 10 or not cv.winfo_ismapped():
            return None
        rx, ry = cv.winfo_rootx(), cv.winfo_rooty()
        for _ in range(14):
            x, y = self.rnd.randint(0, cw - w), self.rnd.randint(0, ch - h)
            ok = True
            for px, py in ((x + w * 0.5, y + h * 0.5), (x + 4, y + 4), (x + w - 4, y + h - 4),
                           (x + w - 4, y + 4), (x + 4, y + h - 4)):
                under = cv.winfo_containing(int(rx + px), int(ry + py))
                if under is not cv:
                    ok = False
                    break
            if ok:
                return x, y
        return None

    def strike(self):
        cvs = [c for c in self.canvases_fn() if c is not None]
        if not cvs:
            return
        cv = self.rnd.choice(cvs)
        base = bolt_image(self.rnd.uniform(50, 130) * self.d, self.d, self.rnd)
        spot = self._free_spot(cv, *base.size)
        if not spot:
            return
        frames = [ImageTk.PhotoImage(_with_alpha(base, k * self.intensity)) for k in self.FLICKER]
        item = cv.create_image(spot[0], spot[1], image=frames[0], anchor="nw")
        cv.tag_lower(item)
        self._keep.append(frames)

        def step(i=0):
            try:
                if i >= len(frames):
                    cv.delete(item)
                    self._keep.remove(frames)
                    return
                cv.itemconfig(item, image=frames[i])
            except (tk.TclError, ValueError):
                return
            self.root.after(self.rnd.randint(40, 75), lambda: step(i + 1))
        step()


# =============================================================================== splash

def _light(size, on: bool):
    ss = 3
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if on:
        glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([S * 0.08, S * 0.08, S * 0.92, S * 0.92], fill=(255, 30, 10, 200))
        im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(S * 0.08)))
        d.ellipse([S * 0.18, S * 0.18, S * 0.82, S * 0.82], fill=(235, 20, 10, 255))
        d.ellipse([S * 0.3, S * 0.26, S * 0.55, S * 0.45], fill=(255, 140, 120, 170))
    else:
        d.ellipse([S * 0.18, S * 0.18, S * 0.82, S * 0.82], fill=(34, 34, 38, 255), outline=(60, 60, 66, 255),
                  width=int(ss * 1.5))
    return im.resize((size, size), Image.LANCZOS)


def _lights_strip(n_on: int, d: float):
    L = int(40 * d)
    gap = int(10 * d)
    W = 5 * L + 6 * gap
    H = L + 2 * gap
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, W - 1, H - 1], radius=H * 0.3, fill=(14, 14, 16, 255),
                                         outline=(40, 40, 46, 255), width=max(1, int(d)))
    on, off = _light(L, True), _light(L, False)
    for i in range(5):
        im.alpha_composite(on if i < n_on else off, (gap + i * (L + gap), gap))
    return im


def _wordmark(d: float):
    fb = render._load("num_bold", int(46 * d))
    fl = render._load("light", int(46 * d))
    w1, w2 = int(fb.getlength("GRID")), int(fl.getlength("LINE"))
    H = int(60 * d)
    im = Image.new("RGBA", (w1 + w2 + 8, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.text((0, H / 2), "GRID", font=fb, fill=(245, 245, 248), anchor="lm")
    dr.text((w1, H / 2), "LINE", font=fl, fill=(235, 50, 40), anchor="lm")
    return im


class Splash:
    """Intro shown over the window: sweep -> 5 start lights -> lights out -> logo + wordmark -> slide away."""
    BG = "#060607"

    def __init__(self, root, anim, d=1.0, version="", on_done=None):
        self.root, self.anim, self.d, self.on_done = root, anim, d, on_done
        self.cv = tk.Canvas(root, bg=self.BG, highlightthickness=0, bd=0)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self.cv)  # Canvas.lift() is tag_raise() - raise the widget itself
        self.cv.bind("<Button-1>", lambda _e: self.finish())
        self.done = False
        self.jobs = []
        root.update_idletasks()
        self.W = max(root.winfo_width(), int(900 * d))
        self.H = max(root.winfo_height(), int(600 * d))
        cx, cy = self.W / 2, self.H / 2
        self.cx, self.cy = cx, cy
        # assets
        self.lights = [ImageTk.PhotoImage(_lights_strip(i, d)) for i in range(6)]
        mk = brand.mark(int(84 * d))
        self.marks = [ImageTk.PhotoImage(mk.resize((int(mk.size[0] * s), int(mk.size[1] * s)), Image.LANCZOS))
                      for s in (0.5, 0.8, 1.12, 1.0)]
        wm = _wordmark(d)
        self.words = [ImageTk.PhotoImage(_with_alpha(wm, k)) for k in (0.15, 0.35, 0.6, 0.85, 1.0)]
        # items
        self.sweep = self.cv.create_rectangle(0, cy, 0, cy + max(2, int(2 * d)), fill="#e10600", width=0)
        self.light_item = self.cv.create_image(cx, cy - 40 * d, image=self.lights[0], state="hidden")
        self.mark_item = self.cv.create_image(cx, cy - 46 * d, image=self.marks[0], state="hidden")
        self.word_item = self.cv.create_image(cx, cy + 38 * d, image=self.words[0], state="hidden")
        self.tag_item = self.cv.create_text(cx, cy + 78 * d, text=brand.APP_TAGLINE.upper(), fill=self.BG,
                                            font=("Segoe UI Semibold", 9))
        bw = 220 * d
        self.bar_bg = self.cv.create_rectangle(cx - bw / 2, cy + 108 * d, cx + bw / 2, cy + 111 * d,
                                               fill="#1a1a1e", width=0, state="hidden")
        self.bar = self.cv.create_rectangle(cx - bw / 2, cy + 108 * d, cx - bw / 2, cy + 111 * d,
                                            fill="#e10600", width=0, state="hidden")
        self.bw = bw
        self.ver = self.cv.create_text(self.W - 16 * d, self.H - 14 * d, text=f"v{version}", anchor="se",
                                       fill="#3a3a40", font=("Segoe UI", 8))
        self._timeline()

    def _at(self, ms, fn):
        self.jobs.append(self.root.after(ms, lambda: (not self.done) and fn()))

    def _timeline(self):
        d, cv = self.d, self.cv
        # 1) red line sweeps across the screen
        self.anim.run("sp-sweep", 380, lambda t: cv.coords(self.sweep, 0, self.cy - 40 * d, self.W * t,
                                                           self.cy - 40 * d + max(2, 2 * d)), ease=ease_in_out)
        self._at(380, lambda: self.anim.run("sp-sweep2", 220, lambda t: cv.itemconfig(
            self.sweep, fill=lerp_color("#e10600", self.BG, t))))
        # 2) five start lights, one by one
        self._at(420, lambda: cv.itemconfig(self.light_item, state="normal"))
        for i in range(1, 6):
            self._at(420 + i * 190, lambda i=i: cv.itemconfig(self.light_item, image=self.lights[i]))
        # 3) lights out -> logo pops
        t_out = 420 + 5 * 190 + 260
        self._at(t_out, lambda: cv.itemconfig(self.light_item, state="hidden"))
        self._at(t_out, lambda: self._flash())
        for k in range(4):
            self._at(t_out + 20 + k * 55, lambda k=k: cv.itemconfig(self.mark_item, image=self.marks[k],
                                                                    state="normal"))
        # 4) wordmark fades in, tagline + loading bar
        for k in range(5):
            self._at(t_out + 160 + k * 60, lambda k=k: cv.itemconfig(self.word_item, image=self.words[k],
                                                                     state="normal"))
        self._at(t_out + 380, lambda: self.anim.run("sp-tag", 300, lambda t: cv.itemconfig(
            self.tag_item, fill=lerp_color(self.BG, "#8a8a92", t))))
        self._at(t_out + 380, lambda: (cv.itemconfig(self.bar_bg, state="normal"),
                                       cv.itemconfig(self.bar, state="normal")))
        x0 = self.cx - self.bw / 2
        self._at(t_out + 400, lambda: self.anim.run("sp-bar", 650, lambda t: cv.coords(
            self.bar, x0, self.cy + 108 * d, x0 + self.bw * t, self.cy + 111 * d), ease=ease_in_out))
        # 5) slide away
        self._at(t_out + 1150, self.finish)

    def _flash(self):
        self.anim.run("sp-flash", 260, lambda t: self.cv.config(bg=lerp_color("#2a0603", self.BG, t)))

    def finish(self):
        if self.done:
            return
        self.done = True
        for j in self.jobs:
            try:
                self.root.after_cancel(j)
            except tk.TclError:
                pass
        H = self.H

        def step(t):
            self.cv.place(x=0, y=int(-H * t), relwidth=1, relheight=1)

        def end():
            self.cv.destroy()
            if self.on_done:
                self.on_done()
        self.anim.run("sp-out", 420, step, ease=ease_in_out, done=end)


# ====================================================================== page transitions

def scan_wipe(parent, anim, d=1.0, left_to_right=True):
    """Thin red scan line with a short trail sweeping across `parent`."""
    parent.update_idletasks()
    W, H = parent.winfo_width(), parent.winfo_height()
    if W < 10:
        return
    cols = ["#e10600", "#7a0a06", "#3a0905", "#1c0806"]
    bars = []
    for i, c in enumerate(cols):
        f = tk.Frame(parent, bg=c, width=max(1, int((2 if i == 0 else 3) * d)), height=H)
        bars.append(f)
    sign = 1 if left_to_right else -1

    def step(t):
        x = (W + 40 * d) * t - 20 * d if left_to_right else W - (W + 40 * d) * t + 20 * d
        for i, f in enumerate(bars):
            f.place(x=int(x - sign * i * 3 * d), y=0, height=H)
            f.lift()

    def end():
        for f in bars:
            f.destroy()
    anim.run(("wipe", id(parent)), 340, step, ease=ease_in_out, done=end)


def stagger_flash(root, anim, cards, color_from="#e10600", color_to="#2a2a30", delay=55, ms=520):
    """Border of each card flashes red one after another."""
    for i, c in enumerate(cards):
        def go(c=c):
            try:
                if c.winfo_exists():
                    anim.fade(("cardflash", id(c)), [(c, "highlightbackground")], color_from, color_to, ms)
            except tk.TclError:
                pass
        root.after(80 + i * delay, go)


# ================================================================================ banner

def banner_bg(W: int, H: int, d: float) -> Image.Image:
    """Dark racing banner: red glow from the left, diagonal speed lines, faded logo mark."""
    base = Image.new("RGBA", (W, H), (13, 13, 15, 255))
    glow = Image.new("RGBA", (W, H), (120, 10, 4, 0))
    mask = Image.linear_gradient("L").rotate(90, expand=True).resize((W, H))  # left bright -> right dark
    mask = mask.point(lambda v: int(v * 0.42))
    glow.putalpha(mask)
    base.alpha_composite(glow)
    lines = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(lines)
    step = int(16 * d)
    for i, x in enumerate(range(int(W * 0.45), W + H, step)):
        a = 26 if i % 5 == 0 else 12
        w = max(1, int((3 if i % 5 == 0 else 1) * d))
        g.line([(x, 0), (x - H * 0.6, H)], fill=(225, 30, 20, a), width=w)
    fade = Image.linear_gradient("L").rotate(90, expand=True).resize((W, H)).point(lambda v: 255 - v)
    lines.putalpha(ImageChopsMultiply(lines.getchannel("A"), fade))
    base.alpha_composite(lines)
    m = brand.mark(int(H * 1.25))
    m = _with_alpha(m, 0.07)
    base.alpha_composite(m, (int(W - H * 1.05), int(-H * 0.12)))
    ImageDraw.Draw(base).rectangle([0, H - max(2, int(2 * d)), W, H], fill=(225, 6, 0, 255))
    return base.convert("RGB")


def ImageChopsMultiply(a, b):
    from PIL import ImageChops
    return ImageChops.multiply(a, b)


def _flash_glow(r: int) -> Image.Image:
    im = Image.new("RGBA", (r * 2, r * 2), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse([r * 0.5, r * 0.5, r * 1.5, r * 1.5], fill=(255, 40, 20, 110))
    return im.filter(ImageFilter.GaussianBlur(r * 0.3))


class Banner:
    """Canvas banner on the Main page with frequent lightning strikes behind the text."""

    def __init__(self, cv: tk.Canvas, root, d=1.0, enabled=lambda: True):
        self.cv, self.root, self.d, self.enabled = cv, root, d, enabled
        self.rnd = random.Random()
        self.bg_item = None
        self._bg_photo = None
        self._keep = []
        self.size = (0, 0)
        cv.bind("<Configure>", lambda _e: self._render_bg())
        self.root.after(1200, self._next)

    def _render_bg(self):
        W, H = self.cv.winfo_width(), self.cv.winfo_height()
        if W < 50 or H < 30 or (W, H) == self.size:
            return
        self.size = (W, H)
        self._bg_photo = ImageTk.PhotoImage(banner_bg(W, H, self.d))
        if self.bg_item is None:
            self.bg_item = self.cv.create_image(0, 0, image=self._bg_photo, anchor="nw", tags=("bgimg",))
            self.cv.tag_lower(self.bg_item)
        else:
            self.cv.itemconfig(self.bg_item, image=self._bg_photo)

    def _next(self):
        try:
            if self.enabled() and self.cv.winfo_ismapped():
                self.strike()
        except Exception:
            pass
        self.root.after(int(self.rnd.uniform(1400, 3800)), self._next)

    def strike(self):
        W, H = self.size
        if W < 100:
            return
        d = self.d
        bolt = bolt_image(self.rnd.uniform(H * 0.55, H * 1.0), d, self.rnd)
        bx = self.rnd.randint(int(W * 0.40), max(int(W * 0.40) + 1, W - bolt.size[0] - 10))
        by = self.rnd.randint(-int(10 * d), max(-int(10 * d) + 1, H - bolt.size[1]))
        glow = _flash_glow(int(max(bolt.size) * 0.7))
        seq = [0.75, 0.2, 1.0, 0.85, 0.65, 0.48, 0.34, 0.22, 0.12, 0.05, 0.0]
        bf = [ImageTk.PhotoImage(_with_alpha(bolt, k * 0.95)) for k in seq]
        gf = [ImageTk.PhotoImage(_with_alpha(glow, k * 0.8)) for k in seq]
        cx, cy = bx + bolt.size[0] / 2, by + bolt.size[1] / 2
        gi = self.cv.create_image(cx, cy, image=gf[0])
        bi = self.cv.create_image(bx, by, image=bf[0], anchor="nw")
        for it in (bi, gi):            # above the background, below the text
            self.cv.tag_raise(it, "bgimg")
        keep = (bf, gf)
        self._keep.append(keep)

        def step(i=0):
            try:
                if i >= len(seq):
                    self.cv.delete(bi)
                    self.cv.delete(gi)
                    self._keep.remove(keep)
                    return
                self.cv.itemconfig(bi, image=bf[i])
                self.cv.itemconfig(gi, image=gf[i])
            except (tk.TclError, ValueError):
                return
            self.root.after(self.rnd.randint(40, 70), lambda: step(i + 1))
        step()


# ======================================================================== page transition

_edge_cache = {}


def _edge_glow(h: int, d: float, mirror=False) -> Image.Image:
    key = (h, d, mirror)
    if key in _edge_cache:
        return _edge_cache[key]
    _edge_cache[key] = img = _edge_glow_make(h, d, mirror)
    return img


def _edge_glow_make(h: int, d: float, mirror=False) -> Image.Image:
    ew = int(56 * d)
    im = Image.new("RGBA", (ew, h), (0, 0, 0, 0))
    px = im.load()
    for x in range(ew):
        a = int(210 * (1 - x / ew) ** 2.2)
        for y in range(0, h, 1):
            px[x, y] = (230, 20, 10, a)
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 0, max(1, int(2 * d)), h], fill=(255, 120, 100, 255))
    return im.transpose(Image.FLIP_LEFT_RIGHT) if mirror else im


def wipe_transition(holder: tk.Misc, shot: Image.Image, anim, d=1.0, forward=True, ms=520, bg=(17, 17, 19)):
    """Old page screenshot is wiped away by a glowing red edge (and darkens), revealing the new page."""
    w, h = shot.size
    solid = Image.new("RGB", shot.size, bg)
    photos = [ImageTk.PhotoImage(Image.blend(shot, solid, k)) for k in (0.0, 0.25, 0.5, 0.72)]
    edge = _edge_glow(h, d, mirror=not forward)
    ew = edge.size[0]
    ephoto = ImageTk.PhotoImage(edge)
    ov = tk.Canvas(holder, width=w, height=h, highlightthickness=0, bd=0, bg="#%02x%02x%02x" % bg)
    ov._keep = (photos, ephoto)
    img = ov.create_image(0, 0, anchor="nw", image=photos[0])
    eitem = ov.create_image(0, 0, anchor="nw", image=ephoto)
    ov.place(x=0, y=0, width=w, height=h)
    tk.Misc.tkraise(ov)

    def step(t):
        cut = int(w * t)
        rest = max(1, w - cut)
        if forward:
            ov.place(x=cut, y=0, width=rest, height=h)
            ov.coords(img, -cut, 0)
            ov.coords(eitem, 0, 0)
        else:
            ov.place(x=0, y=0, width=rest, height=h)
            ov.coords(img, 0, 0)
            ov.coords(eitem, rest - ew, 0)
        ov.itemconfig(img, image=photos[min(3, int(t * 4))])

    anim.run(("wipe", id(holder)), ms, step, ease=ease_in_out, done=ov.destroy)
    return ov
