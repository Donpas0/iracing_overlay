"""
Telemetry tab: lap list, charts vs distance (delta, speed, throttle, brake, steering, gear),
track map coloured by time gained/lost and a corner-by-corner table.
Lap A = reference (cyan), lap B = compared lap (orange).
"""
from __future__ import annotations

import datetime
import math
import os
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

import teledata
from render import PFont

C_A, C_B = (51, 206, 255), (255, 170, 40)
BG, PANEL, GRIDC, TXT, DIM = (17, 17, 19), (24, 24, 28), (44, 44, 52), (235, 235, 240), (140, 140, 150)
GREEN, RED, PURPLE = (61, 220, 132), (255, 80, 80), (199, 125, 255)
SS = 2


class _Pal:
    """Panel colours (same as main.py)."""
    P_BG, P_CARD, P_LINE, P_FG, P_DIM, P_RED = "#111113", "#19191c", "#2a2a30", "#f0f0f0", "#8a8a92", "#e10600"


def fmt_lap(t):
    if not t or t <= 0:
        return "-:--.---"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}"


class TelemetryPage:
    def __init__(self, page, app):
        self.app = app
        self.d = app.d
        self.folder = app.tel_dir
        self.sessions = []
        self.session = None
        self.a = self.b = None
        self.layout = None
        self._photo = self._map_photo = None
        self._last_render = None
        P = _Pal
        P.F = staticmethod(app.F)

        top = tk.Frame(page, bg=P.P_BG)
        top.pack(fill="x", pady=(0, 8))
        tk.Label(top, text="TELEMETRY", font=P.F(9, True), fg=P.P_DIM, bg=P.P_BG).pack(side="left")
        self.sess_var = tk.StringVar(value="")
        self.sess_menu = tk.OptionMenu(top, self.sess_var, "")
        self.sess_menu.config(bg=P.P_LINE, fg=P.P_FG, activebackground="#3a3a42", activeforeground=P.P_FG,
                              highlightthickness=0, relief="flat", font=P.F(9, True), bd=0)
        self.sess_menu["menu"].config(bg=P.P_CARD, fg=P.P_FG, activebackground=P.P_RED)
        self.sess_menu.pack(side="left", padx=10)
        refresh = tk.Label(top, text="↻ Refresh", font=P.F(9, True), fg=P.P_FG, bg=P.P_LINE, padx=10, pady=3,
                           cursor="hand2")
        refresh.pack(side="left")
        refresh.bind("<Button-1>", lambda _e: self.refresh())
        self.rec_lbl = tk.Label(top, text="", font=P.F(8, True), fg=P.P_DIM, bg=P.P_BG)
        self.rec_lbl.pack(side="right")

        body = tk.Frame(page, bg=P.P_BG)
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=P.P_BG, width=int(250 * self.d))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        legend = tk.Frame(left, bg=P.P_CARD, highlightbackground=P.P_LINE, highlightthickness=1)
        legend.pack(fill="x")
        self.lbl_a = tk.Label(legend, font=P.F(9, True), fg="#33ceff", bg=P.P_CARD, anchor="w")
        self.lbl_a.pack(fill="x", padx=10, pady=(8, 0))
        self.lbl_b = tk.Label(legend, font=P.F(9, True), fg="#ffaa28", bg=P.P_CARD, anchor="w")
        self.lbl_b.pack(fill="x", padx=10, pady=(0, 2))
        tk.Label(legend, text="Click a lap to compare (B).  Double-click = reference (A).", font=P.F(7),
                 fg=P.P_DIM, bg=P.P_CARD, anchor="w", wraplength=int(230 * self.d), justify="left").pack(
            fill="x", padx=10, pady=(0, 8))

        self.laps = tk.Listbox(left, bg=P.P_CARD, fg=P.P_FG, selectbackground="#3a2a12",
                               selectforeground="#ffaa28", highlightthickness=0, bd=0, activestyle="none",
                               font=("Bahnschrift", 11), height=8)
        self.laps.pack(fill="both", expand=True, pady=(8, 8))
        self.laps.bind("<<ListboxSelect>>", self._on_select)
        self.laps.bind("<Double-Button-1>", self._on_double)

        ms = int(230 * self.d)
        self.map_cv = tk.Canvas(left, width=ms, height=ms, bg=P.P_BG, highlightthickness=0)
        self.map_cv.pack(pady=(0, 4))
        self.map_size = ms

        right = tk.Frame(body, bg=P.P_BG)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.cv = tk.Canvas(right, bg=P.P_BG, highlightthickness=0)
        sb = tk.Scrollbar(right, orient="vertical", command=self.cv.yview, width=int(10 * self.d))
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.cv.bind("<Configure>", lambda _e: self.redraw())
        self.cv.bind("<Motion>", self._hover)
        self.cv.bind("<Leave>", lambda _e: self._clear_cursor())
        self.cursor_items = []

        self.f = {k: PFont(*v) for k, v in {"t": ("name", 12 * self.d), "s": ("num", 11 * self.d),
                                             "xs": ("num", 9.5 * self.d), "b": ("num_bold", 13 * self.d)}.items()}

    # ------------------------------------------------------------------ data
    def refresh(self):
        self.sessions = teledata.list_sessions(self.folder)
        items = [(p, m) for p, m in self.sessions]
        if not items:
            items = [("__demo__", {"track": "Demo Raceway", "started": 0, "laps": 6, "best": 0, "car": ""})]
        menu = self.sess_menu["menu"]
        menu.delete(0, "end")
        self._labels = {}
        for p, m in items:
            when = datetime.datetime.fromtimestamp(m["started"]).strftime("%d %b %H:%M") if m["started"] else "demo"
            label = f"{when} · {m['track']} · {m['laps']} laps"
            self._labels[label] = p
            menu.add_command(label=label, command=lambda l=label: self.load(l))
        first = next(iter(self._labels))
        if self.sess_var.get() not in self._labels:
            self.load(first)
        self.update_status()

    def update_status(self):
        rec = getattr(self.app, "recorder", None)
        if not rec:
            return
        st = rec.status
        txt = {"recording": f"● REC  ·  {rec.saved_laps} laps saved this session", "waiting": "○ waiting for car on track",
               "off": "recording off (Settings)", "idle": "○ not connected"}.get(st, st)
        self.rec_lbl.config(text=txt, fg="#ff5050" if st == "recording" else "#8a8a92")

    def load(self, label):
        self.sess_var.set(label)
        p = self._labels[label]
        try:
            self.session = teledata.demo_session() if p == "__demo__" else teledata.load_session(p)
        except Exception:
            self.session = None
            return
        laps = self.session["laps"]
        valid = [l for l in laps if l.get("valid")] or laps
        best = min(valid, key=lambda l: l["time"])
        self.a = best
        others = [l for l in laps if l is not best]
        self.b = (min([l for l in others if l.get("valid")] or others, key=lambda l: l["time"])
                  if others else best)
        self._fill_laps()
        self.redraw()

    def _fill_laps(self):
        self.laps.delete(0, "end")
        laps = self.session["laps"]
        best = min((l["time"] for l in laps if l.get("valid")), default=None)
        for i, l in enumerate(laps):
            mark = "A " if l is self.a else ("B " if l is self.b else "  ")
            flag = "" if l.get("valid") else "  ✗ invalid"
            self.laps.insert("end", f" {mark} Lap {l['n']:>2}   {fmt_lap(l['time'])}{flag}")
            col = "#c77dff" if best is not None and l["time"] == best and l.get("valid") else (
                "#f0f0f0" if l.get("valid") else "#77777f")
            self.laps.itemconfig(i, fg=col)
        self.lbl_a.config(text=f"A  Lap {self.a['n']}   {fmt_lap(self.a['time'])}  (reference)")
        self.lbl_b.config(text=f"B  Lap {self.b['n']}   {fmt_lap(self.b['time'])}   "
                               f"{self.b['time'] - self.a['time']:+.3f}")

    def _on_select(self, _e):
        sel = self.laps.curselection()
        if sel and self.session:
            self.b = self.session["laps"][sel[0]]
            self._fill_laps()
            self.redraw()

    def _on_double(self, _e):
        sel = self.laps.curselection()
        if sel and self.session:
            self.a = self.session["laps"][sel[0]]
            self._fill_laps()
            self.redraw()

    # ------------------------------------------------------------- rendering
    def redraw(self):
        if not self.session or not self.a:
            return
        W = max(400, self.cv.winfo_width() - 4)
        key = (W, id(self.a), id(self.b))
        if key == self._last_render:
            return
        self._last_render = key
        img, self.layout = render_charts(self.a, self.b, W, self.d, self.f)
        self._photo = ImageTk.PhotoImage(img)
        self.cv.delete("all")
        self.cv.create_image(0, 0, image=self._photo, anchor="nw")
        self.cv.configure(scrollregion=(0, 0, img.size[0], img.size[1]))
        mimg, self.map_xy = render_map(self.a, self.b, self.map_size, self.d, self.f)
        self._map_photo = ImageTk.PhotoImage(mimg)
        self.map_cv.delete("all")
        self.map_cv.create_image(0, 0, image=self._map_photo, anchor="nw")
        self.map_dot = None
        self.cursor_items = []

    def _clear_cursor(self):
        for it in self.cursor_items:
            self.cv.delete(it)
        self.cursor_items = []
        if getattr(self, "map_dot", None):
            self.map_cv.delete(self.map_dot)
            self.map_dot = None

    def _hover(self, e):
        if not self.layout:
            return
        x0, x1, ytop, ybot, n = self.layout["x0"], self.layout["x1"], self.layout["top"], self.layout["bottom"], \
            self.layout["n"]
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        self._clear_cursor()
        if not (x0 <= x <= x1 and ytop <= y <= ybot):
            return
        i = int(round((x - x0) / (x1 - x0) * (n - 1)))
        a, b = self.a, self.b
        j = min(i, len(b["spd"]) - 1)
        self.cursor_items.append(self.cv.create_line(x, ytop, x, ybot, fill="#ffffff", dash=(3, 3)))
        dist = i / (n - 1) * a["dist"]
        lines = [f"{dist:.0f} m   Δ {b['t'][j] - a['t'][i]:+.3f} s",
                 f"Speed   A {a['spd'][i] * 3.6:5.0f}   B {b['spd'][j] * 3.6:5.0f} km/h",
                 f"Throttle A {a['thr'][i] * 100:4.0f}%  B {b['thr'][j] * 100:4.0f}%",
                 f"Brake    A {a['brk'][i] * 100:4.0f}%  B {b['brk'][j] * 100:4.0f}%",
                 f"Gear     A {a['gear'][i]}   B {b['gear'][j]}"]
        tx = x + 12 if x < x1 - 230 * self.d else x - 230 * self.d
        ty = self.cv.canvasy(0) + 8
        self.cursor_items.append(self.cv.create_rectangle(tx - 6, ty - 4, tx + 222 * self.d, ty + 84 * self.d,
                                                          fill="#0b0b0d", outline="#2a2a30"))
        for k, ln in enumerate(lines):
            self.cursor_items.append(self.cv.create_text(tx, ty + k * 16 * self.d, text=ln, anchor="nw",
                                                         fill="#f0f0f0", font=("Consolas", int(9))))
        if self.map_xy:
            mx, my = self.map_xy[min(i, len(self.map_xy) - 1)]
            r = 5 * self.d
            self.map_dot = self.map_cv.create_oval(mx - r, my - r, mx + r, my + r, fill="#ffffff", outline="#000000")


# ===================================================================== drawing (PIL)

def render_charts(a, b, W, d, f):
    n = min(len(a["spd"]), len(b["spd"]))
    pad_l, pad_r = int(52 * d), int(14 * d)
    x0, x1 = pad_l, W - pad_r
    dl = teledata.delta(a, b)
    corners = teledata.compare_corners(a, b)
    panels = [("Delta (s)", 80), ("Speed (km/h)", 160), ("Throttle (%)", 80), ("Brake (%)", 80),
              ("Steering (°)", 75), ("Gear", 60)]
    gap = int(10 * d)
    heights = [int(h * d) for _, h in panels]
    table_h = int((34 + 24 * (len(corners) + 1)) * d)
    H = int(10 * d) + sum(heights) + gap * len(panels) + table_h + int(20 * d)

    big = Image.new("RGB", (W * SS, H * SS), BG)
    g = ImageDraw.Draw(big)
    texts = []

    def X(i):
        return x0 + (x1 - x0) * i / (n - 1)

    def T(x, y, s, font="s", fill=TXT, anchor="la"):
        texts.append((x, y, s, font, fill, anchor))

    y = int(10 * d)
    top = y
    step = a["dist"] / max(1, n - 1)
    for (title, _), h in zip(panels, heights):
        g.rectangle([x0 * SS, y * SS, x1 * SS, (y + h) * SS], fill=PANEL)
        T(x0 + 8 * d, y + 4 * d, title, "xs", DIM)

        def line(vals, col, lo, hi, width=1.6):
            pts = [(X(i) * SS, (y + h - (min(hi, max(lo, v)) - lo) / (hi - lo) * h) * SS) for i, v in
                   enumerate(vals[:n])]
            g.line(pts, fill=col, width=max(2, int(width * d * SS)), joint="curve")

        if title.startswith("Delta"):
            m = max(0.2, max(abs(v) for v in dl[:n]) * 1.15)
            zero = y + h / 2
            g.line([(x0 * SS, zero * SS), (x1 * SS, zero * SS)], fill=GRIDC, width=SS)
            for i in range(1, n):
                ya = zero - dl[i] / m * (h / 2)
                col = (*GREEN,) if dl[i] < 0 else (*RED,)
                g.line([(X(i - 1) * SS, zero * SS), (X(i - 1) * SS, ya * SS)], fill=tuple(c // 3 for c in col),
                       width=max(1, int((x1 - x0) / n * SS) + 1))
            line(dl, (240, 240, 240), -m, m, 1.4)
            T(x0 - 6 * d, y + 2 * d, f"+{m:.2f}", "xs", DIM, "ra")
            T(x0 - 6 * d, y + h - 14 * d, f"-{m:.2f}", "xs", DIM, "ra")
            fin = dl[n - 1]
            T(x1 - 6 * d, y + 4 * d, f"B vs A  {fin:+.3f} s", "b", GREEN if fin < 0 else RED, "ra")
        elif title.startswith("Speed"):
            hi = max(max(a["spd"][:n]), max(b["spd"][:n])) * 3.6 * 1.05
            for v in range(50, int(hi), 50):
                yy = y + h - v / hi * h
                g.line([(x0 * SS, yy * SS), (x1 * SS, yy * SS)], fill=GRIDC, width=1)
                T(x0 - 6 * d, yy - 7 * d, str(v), "xs", DIM, "ra")
            line([v * 3.6 for v in a["spd"]], C_A, 0, hi)
            line([v * 3.6 for v in b["spd"]], C_B, 0, hi)
            for r in corners:  # corner labels
                cx = X(min(n - 1, int(r["A"]["apex_m"] / step)))
                T(cx, y + h - (r["A"]["min_kmh"] / hi) * h + 6 * d, f"T{r['n']}", "xs", TXT, "ma")
        elif title.startswith("Throttle"):
            line([v * 100 for v in a["thr"]], C_A, 0, 102)
            line([v * 100 for v in b["thr"]], C_B, 0, 102)
        elif title.startswith("Brake"):
            line([v * 100 for v in a["brk"]], C_A, 0, 102)
            line([v * 100 for v in b["brk"]], C_B, 0, 102)
        elif title.startswith("Steering"):
            sa = [math.degrees(v) for v in a["str"]]
            sb = [math.degrees(v) for v in b["str"]]
            m = max(10, max(abs(v) for v in sa[:n] + sb[:n]) * 1.1)
            g.line([(x0 * SS, (y + h / 2) * SS), (x1 * SS, (y + h / 2) * SS)], fill=GRIDC, width=1)
            line(sa, C_A, -m, m)
            line(sb, C_B, -m, m)
        elif title == "Gear":
            hi = max(max(a["gear"][:n]), max(b["gear"][:n]), 1) + 0.5
            line(a["gear"], C_A, 0, hi, 1.3)
            line(b["gear"], C_B, 0, hi, 1.3)
        y += h + gap
    bottom = y - gap
    # corner markers across all panels
    for r in corners:
        cx = X(min(n - 1, int(r["A"]["apex_m"] / step)))
        g.line([(cx * SS, top * SS), (cx * SS, bottom * SS)], fill=(60, 60, 70), width=1)
    # distance axis
    for km in range(0, int(a["dist"]) + 1, 500):
        T(X(min(n - 1, int(km / step))), bottom + 3 * d, f"{km} m" if km else "0", "xs", DIM, "ma")

    # ---- corner table
    ty = bottom + int(26 * d)
    T(x0, ty, "CORNERS  (A / B)", "t", TXT)
    cols = [("Corner", 0.0), ("Brake point", 0.125), ("Max brake", 0.31), ("Min speed (km/h)", 0.45),
            ("Throttle in corner", 0.61), ("Exit speed", 0.77), ("Time", 0.915)]
    ty += int(24 * d)
    tw = x1 - x0
    for name, fx in cols:
        T(x0 + fx * tw, ty, name, "xs", DIM)
    ty += int(18 * d)

    def ab(va, vb, fmt, better_high=True):
        if va is None or vb is None:
            return [(fmt(va) if va is not None else "–", TXT), ("  /  ", DIM), (fmt(vb) if vb is not None else "–", TXT)]
        good = (vb > va) if better_high else (vb < va)
        same = abs(vb - va) < 1e-6 or fmt(va) == fmt(vb)
        return [(fmt(va), C_A), ("  /  ", DIM), (fmt(vb), TXT if same else (GREEN if good else RED))]

    for k, r in enumerate(corners):
        A, B = r["A"], r["B"]
        if k % 2 == 0:
            g.rectangle([x0 * SS, (ty - 4 * d) * SS, x1 * SS, (ty + 18 * d) * SS], fill=PANEL)
        cells = [
            [(f"T{r['n']}   {A['apex_m']:.0f} m", TXT)],
            ab(A["brake_m"], B["brake_m"], lambda v: f"{v:.0f} m", better_high=True),
            ab(A["brake_max"], B["brake_max"], lambda v: f"{v:.0f}%", better_high=True),
            ab(A["min_kmh"], B["min_kmh"], lambda v: f"{v:.0f}", better_high=True),
            ab(A["thr_corner"], B["thr_corner"], lambda v: f"{v:.0f}%", better_high=True),
            ab(A["exit_kmh"], B["exit_kmh"], lambda v: f"{v:.0f}", better_high=True),
            [(f"{r['dt']:+.3f} s", GREEN if r["dt"] < -0.005 else (RED if r["dt"] > 0.005 else TXT))],
        ]
        for (name, fx), parts in zip(cols, cells):
            texts.append((x0 + fx * tw, ty, parts, "s", None, "multi"))
        ty += int(24 * d)

    img = big.resize((W, H), Image.LANCZOS)
    dr = ImageDraw.Draw(img)
    for x, y, s, font, fill, anchor in texts:
        fnt = f[font].font
        if anchor == "multi":
            cx = x
            for part, col in s:
                dr.text((cx, y), part, font=fnt, fill=col)
                cx += fnt.getlength(part)
        else:
            dr.text((x, y), s, font=fnt, fill=fill, anchor=anchor)
    return img, {"x0": x0, "x1": x1, "top": top, "bottom": bottom, "n": n}


def render_map(a, b, size, d, f):
    xs, ys = a["x"], a["y"]
    if not xs or max(xs) == min(xs):
        return Image.new("RGB", (size, size), BG), []
    pad = 14 * d
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    sc = (size - 2 * pad) / max(maxx - minx, maxy - miny)
    ox = (size - (maxx - minx) * sc) / 2
    oy = (size - (maxy - miny) * sc) / 2
    pts = [(ox + (x - minx) * sc, size - (oy + (y - miny) * sc)) for x, y in zip(xs, ys)]
    big = Image.new("RGB", (size * SS, size * SS), BG)
    g = ImageDraw.Draw(big)
    dl = teledata.delta(a, b)
    n = min(len(pts), len(dl))
    g.line([(x * SS, y * SS) for x, y in pts], fill=(50, 50, 58), width=int(9 * d * SS))
    k = max(1, n // 400)
    for i in range(k, n, k):
        dd = dl[i] - dl[i - k]          # >0: B loses time here
        rate = max(-1.0, min(1.0, dd / (0.004 * k)))
        col = (int(60 + 195 * max(0, rate)), int(60 + 160 * max(0, -rate)), 70) if abs(rate) > 0.08 else (150, 150, 160)
        g.line([(pts[i - k][0] * SS, pts[i - k][1] * SS), (pts[i][0] * SS, pts[i][1] * SS)], fill=col,
               width=int(5 * d * SS))
    sx, sy = pts[0]
    g.rectangle([(sx - 5 * d) * SS, (sy - 2 * d) * SS, (sx + 5 * d) * SS, (sy + 2 * d) * SS], fill=(255, 255, 255))
    img = big.resize((size, size), Image.LANCZOS)
    dr = ImageDraw.Draw(img)
    step = a["dist"] / max(1, len(a["spd"]) - 1)
    for num, r in enumerate(teledata.find_corners(a), 1):
        x, y = pts[min(len(pts) - 1, r)]
        lx = x + 6 * d if x < size - 30 * d else x - 26 * d
        dr.text((lx, y - 6 * d), f"T{num}", font=f["xs"].font, fill=TXT)
    dr.text((6 * d, size - 16 * d), "green = B faster   red = B slower", font=f["xs"].font, fill=DIM)
    return img, pts
