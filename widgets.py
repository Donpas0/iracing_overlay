"""
Dodatkowe widżety: Inputs (pedały + kierownica), Radar (auta wokół ciebie), Zegar.
"""
from __future__ import annotations

import datetime
import math
from collections import deque

from overlays import (OverlayWindow, is_quali, BG, BG_HEADER, FG, FG_DIM, ACCENT, YELLOW, EDIT, POS_BG,
                      fmt_session_time)
from telemetry import FastData, Snapshot, CAR_LEFT, CAR_RIGHT, CAR_LR, TWO_LEFT, TWO_RIGHT

C_THROTTLE = "#2bd96b"
C_BRAKE = "#ff3b3b"
C_CLUTCH = "#3fa9ff"
GRID = "#23252b"


# ------------------------------------------------------------------------- INPUTS

class InputsOverlay(OverlayWindow):
    key = "inputs"
    title = "INPUTS"
    desc = "Throttle, brake, clutch, input trace and steering wheel with angle"
    hz = 60
    fast = True
    HISTORY = 300  # ~5 s przy 60 Hz

    def __init__(self, *a, **k):
        self.hist = deque(maxlen=self.HISTORY)
        super().__init__(*a, **k)

    def default_position(self, sw, sh):
        return int(sw / 2 - 260 * self._dpi()), int(sh - 150 * self._dpi())

    @staticmethod
    def _dpi():
        import overlays
        return overlays.DPI

    def update(self, f: FastData):
        s = self.s
        show_delta = self.cfg.get("inputs_delta", True)
        H0 = int(96 * s)
        DH = int(30 * s) if show_delta else 0
        H = H0 + DH
        gw = 250 * s
        bar_w, bar_gap = 15 * s, 6 * s
        wheel_d = 70 * s
        width = int(14 * s + gw + 14 * s + 3 * bar_w + 2 * bar_gap + 16 * s + wheel_d + 16 * s + 70 * s + 10 * s)
        if not f.connected:
            self.draw_waiting(width, "Waiting for iRacing…")
            return
        self.hist.append((f.throttle, f.brake, f.clutch))

        cv = self.canvas
        cv.delete("all")
        self.rect(0, 0, width, H, BG)
        self.rect(0, 0, 4 * s, H, EDIT if self.edit else ACCENT)
        if DH:
            self.delta_bar(f, H0, width, DH)
        H = H0

        # --- wykres
        x0, y0, y1 = 14 * s, 10 * s, H - 10 * s
        gh = y1 - y0
        self.rrect(x0, y0, x0 + gw, y1, POS_BG, 4 * s)
        for q in (0.25, 0.5, 0.75):
            yy = y1 - gh * q
            cv.create_line(x0, yy, x0 + gw, yy, fill=GRID)
        n = len(self.hist)
        if n > 1:
            step = gw / (self.HISTORY - 1)
            xs = [x0 + gw - (n - 1 - i) * step for i in range(n)]
            for k, col, wd in ((2, C_CLUTCH, 1.4), (0, C_THROTTLE, 2.0), (1, C_BRAKE, 2.0)):
                pts = []
                for i, v in enumerate(self.hist):
                    pts += [xs[i], y1 - gh * max(0.0, min(1.0, v[k]))]
                if k != 2:
                    cv.create_polygon(*pts, xs[-1], y1, xs[0], y1, fill=col + "30")
                cv.create_line(*pts, fill=col, width=wd * s)

        # --- słupki
        x = x0 + gw + 14 * s
        for val, col, lbl in ((f.clutch, C_CLUTCH, "C"), (f.brake, C_BRAKE, "B"), (f.throttle, C_THROTTLE, "T")):
            by0, by1 = y0, y1 - 14 * s
            self.rrect(x, by0, x + bar_w, by1, POS_BG, 3 * s)
            v = max(0.0, min(1.0, val))
            if v > 0.005:
                self.rrect(x, by1 - (by1 - by0) * v, x + bar_w, by1, col, 3 * s)
            self.text(x + bar_w / 2, y1 - 5 * s, f"{int(round(v * 100))}", self.f_tiny, FG, "center")
            x += bar_w + bar_gap
        x += 16 * s - bar_gap

        # --- kierownica
        cx, cy, r = x + wheel_d / 2, H / 2 - 4 * s, wheel_d / 2 - 4 * s
        ring = max(3, int(7 * s))
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#d9dade", width=ring)
        a = f.steer  # + = w lewo -> obrót przeciwnie do wskazówek zegara
        # ramiona kierownicy
        for ang in (a + math.pi / 2, a - math.pi / 2, a + math.pi):
            ex, ey = cx - r * math.sin(ang), cy - r * math.cos(ang)
            cv.create_line(cx, cy, ex, ey, fill="#9fa2aa", width=max(2, 4.5 * s))
        mx, my = cx - r * math.sin(a), cy - r * math.cos(a)
        cv.create_line(cx - (r - ring / 2) * math.sin(a), cy - (r - ring / 2) * math.cos(a),
                       cx - (r + ring / 2) * math.sin(a), cy - (r + ring / 2) * math.cos(a),
                       fill=ACCENT, width=max(3, 9 * s))
        hub = 9 * s
        cv.create_oval(cx - hub, cy - hub, cx + hub, cy + hub, fill="#2a2b31", outline="")
        deg = math.degrees(f.steer)
        side = "L" if deg > 0.5 else ("P" if deg < -0.5 else "")
        self.text(cx, H - 9 * s, f"{abs(deg):.0f}° {side}".strip(), self.f_small, FG, "center")
        x += wheel_d + 16 * s

        # --- bieg i prędkość
        gear = "R" if f.gear < 0 else ("N" if f.gear == 0 else str(f.gear))
        self.text(x + 35 * s, H / 2 - 10 * s, gear, self.f_big, FG, "center")
        self.text(x + 35 * s, H / 2 + 20 * s, f"{f.speed * 3.6:.0f} km/h", self.f_small, FG_DIM, "center")
        self.finish(width, H + DH)

    REF_LABEL = {"best": "MY BEST", "session": "SESSION BEST", "optimal": "OPTIMAL"}

    def delta_bar(self, f: FastData, y, width, h):
        """Live delta strip: green bar to the left = gaining, red bar to the right = losing."""
        s = self.s
        self.rect(4 * s, y, width, y + h, BG_HEADER)
        self.rect(4 * s, y, width, y + 1, "#26272d")
        label = self.REF_LABEL.get(self.cfg.get("delta_ref", "session"), "SESSION BEST")
        self.text(14 * s, y + h * 0.32, "Δ " + label, self.f_tiny, FG_DIM)
        if f.ref_time and f.ref_time > 0:
            m, sec = divmod(f.ref_time, 60)
            self.text(14 * s, y + h * 0.72, f"{int(m)}:{sec:06.3f}", self.f_tiny, "#c77dff")
        lw = 92 * s
        tx0, tx1 = 14 * s + lw, width - 96 * s       # bar track
        cx = (tx0 + tx1) / 2
        ym, bh = y + h / 2, 10 * s
        self.rrect(tx0, ym - bh / 2, tx1, ym + bh / 2, "#1b1c21", 4 * s)
        rng = 1.0  # seconds at full bar
        if f.delta_ok:
            v = max(-rng, min(rng, f.delta))
            half = (tx1 - tx0) / 2
            if v < 0:
                self.rrect(cx + v / rng * half, ym - bh / 2, cx, ym + bh / 2, C_THROTTLE, 4 * s)
            elif v > 0:
                self.rrect(cx, ym - bh / 2, cx + v / rng * half, ym + bh / 2, C_BRAKE, 4 * s)
        self.rect(cx - 1 * s, ym - bh / 2 - 3 * s, cx + 1 * s, ym + bh / 2 + 3 * s, "#e8e8ec")
        if f.delta_ok:
            col = C_THROTTLE if f.delta < 0 else (C_BRAKE if f.delta > 0 else FG)
            txt = f"{f.delta:+.3f}"
            trend = "▼" if f.delta_rate < -0.005 else ("▲" if f.delta_rate > 0.005 else "")
        else:
            col, txt, trend = FG_DIM, "--.---", ""
        self.text(width - 30 * s, y + h / 2, txt, self.f_mono, col, "e")
        if trend:
            self.text(width - 12 * s, y + h / 2, trend, self.f_tiny,
                      C_THROTTLE if trend == "▼" else C_BRAKE, "e")


# -------------------------------------------------------------------------- RADAR

class RadarOverlay(OverlayWindow):
    key = "radar"
    title = "RADAR"
    desc = "Cars close to you (behind, alongside, ahead) highlighted in yellow"
    hz = 60
    fast = True
    radius = 0
    RANGE = 16.0     # m widoczne w górę i w dół
    WARN = 8.0       # m - od tej odległości auto robi się żółte
    SIDE = 6.5       # m - auto uznane za "obok"

    def default_position(self, sw, sh):
        import overlays
        return int(sw / 2 - 90 * overlays.DPI), int(sh * 0.52)

    def update(self, f: FastData):
        s = self.s
        W, H = int(200 * s), int(270 * s)
        cv = self.canvas
        auto_hide = self.cfg.get("radar_auto_hide", True)
        if not f.connected:
            if self.edit:
                self.draw_waiting(W, "Waiting for iRacing…")
            else:
                cv.delete("all")
                self.finish(W, H, border=False)
            return

        if self.cfg.get("hide_in_quali", True) and is_quali(f.session_type):
            cv.delete("all")
            if self.edit:
                cv.create_round_rect(0, 0, W, H, 10 * s, fill="#00000070")
                self.text(W / 2, H / 2, "Hidden in qualifying", self.f_tiny, EDIT, "center")
            self.finish(W, H, border=self.edit)
            return

        near = [(d, i) for d, i in f.near if abs(d) <= self.RANGE]
        lr = f.left_right
        side_active = lr in (CAR_LEFT, CAR_RIGHT, CAR_LR, TWO_LEFT, TWO_RIGHT)
        cv.delete("all")
        if auto_hide and not self.edit and not side_active and not any(abs(d) <= self.RANGE * 0.8 for d, _ in near):
            self.finish(W, H, border=False)  # nic w pobliżu -> overlay niewidoczny
            return

        cx, cy = W / 2, H / 2
        ppm = (H / 2 - 14 * s) / self.RANGE
        car_w, car_l = 22 * s, max(34 * s, 4.6 * ppm)
        lane = 36 * s

        # tło przezroczyste - w trybie edycji lekko przyciemnione, żeby dało się chwycić
        if self.edit:
            cv.create_round_rect(0, 0, W, H, 10 * s, fill="#00000070")
        for lx in (cx - lane / 2 - car_w / 2 - 2 * s, cx + lane / 2 + car_w / 2 + 2 * s):
            cv.create_line(lx, 10 * s, lx, H - 10 * s, fill="#ffffff28", width=1.5 * s, dash=(5 * s, 5 * s))
        cv.create_line(cx - 26 * s, cy - self.WARN * ppm, cx + 26 * s, cy - self.WARN * ppm, fill="#ffd40040",
                       width=1.2 * s)
        cv.create_line(cx - 26 * s, cy + self.WARN * ppm, cx + 26 * s, cy + self.WARN * ppm, fill="#ffd40040",
                       width=1.2 * s)

        # przypisz auta obok (wg CarLeftRight) do najbliższych aut
        want_left = {CAR_LEFT: 1, CAR_LR: 1, TWO_LEFT: 2}.get(lr, 0)
        want_right = {CAR_RIGHT: 1, CAR_LR: 1, TWO_RIGHT: 2}.get(lr, 0)
        pool = sorted((n for n in near if abs(n[0]) <= self.SIDE), key=lambda n: abs(n[0]))
        side_cars, assigned = [], set()
        for side, cnt in ((-1, want_left), (1, want_right)):
            for _ in range(cnt):
                if pool:
                    d, i = pool.pop(0)
                    assigned.add(i)
                else:
                    d = 0.0
                side_cars.append((side, d))
        rest = [(d, i) for d, i in near if i not in assigned]

        def draw_car(x, d, color, glow=False):
            y = cy - d * ppm
            if glow:  # poświata wokół auta, które jest za blisko
                g = 6 * s
                cv.create_round_rect(x - car_w / 2 - g, y - car_l / 2 - g, x + car_w / 2 + g, y + car_l / 2 + g,
                                     8 * s, fill="#ffd40038")
            cv.create_round_rect(x - car_w / 2 - 1.5 * s, y - car_l / 2 - 1.5 * s, x + car_w / 2 + 1.5 * s,
                                 y + car_l / 2 + 1.5 * s, 5 * s, fill="#000000b0")  # obrys dla kontrastu
            cv.create_round_rect(x - car_w / 2, y - car_l / 2, x + car_w / 2, y + car_l / 2, 4 * s, fill=color)

        # auta przed/za
        for d, _ in rest:
            close = abs(d) <= self.WARN
            draw_car(cx, d, YELLOW if close else "#b9bcc4", glow=close)
        # auta obok
        for side, d in side_cars:
            draw_car(cx + side * lane, d, YELLOW, glow=True)
            bx = 6 * s if side < 0 else W - 12 * s
            cv.create_round_rect(bx, cy - car_l, bx + 6 * s, cy + car_l, 3 * s, fill=YELLOW)
        # nasze auto
        draw_car(cx, 0, "#ffffff")
        self.rrect(cx - car_w / 2 + 3 * s, cy - car_l / 2 + 5 * s, cx + car_w / 2 - 3 * s, cy - car_l / 2 + 10 * s,
                   "#3a3d45", 2 * s)  # szyba

        # odległość najbliższego auta przed/za
        if rest:
            d = min(rest, key=lambda n: abs(n[0]))[0]
            yy = cy - d * ppm
            lbl = f"{d:+.1f} m"
            tw = self.f_tiny.measure(lbl)
            self.rrect(cx + car_w / 2 + 5 * s, yy - 8 * s, cx + car_w / 2 + 11 * s + tw, yy + 8 * s, "#000000a0",
                       4 * s)
            self.text(cx + car_w / 2 + 8 * s, yy, lbl, self.f_tiny, YELLOW if abs(d) <= self.WARN else "#d0d2d8", "w")
        if self.edit:
            self.text(W / 2, 12 * s, "RADAR", self.f_tiny, EDIT, "center")
        self.finish(W, H)


# -------------------------------------------------------------------------- ZEGAR

DNI = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class ClockOverlay(OverlayWindow):
    key = "clock"
    title = "CLOCK"
    desc = "Current time and session time remaining"
    hz = 2

    def default_position(self, sw, sh):
        import overlays
        return int(sw - 250 * overlays.DPI), 40

    def update(self, snap: Snapshot):
        s = self.s
        W, H = int(210 * s), int(78 * s)
        now = datetime.datetime.now()
        cv = self.canvas
        cv.delete("all")
        self.rect(0, 0, W, H, BG)
        self.rect(0, 0, 4 * s, H, EDIT if self.edit else ACCENT)
        self.text(W / 2 + 2 * s, H * 0.40, now.strftime("%H:%M:%S"), self.f_big, FG, "center")
        info = f"{DNI[now.weekday()]} {now:%d %b}"
        if snap.connected and snap.time_left is not None and 0 <= snap.time_left < 86400:
            info += f"   ·   session {fmt_session_time(snap.time_left)}"
        self.rect(4 * s, H - 22 * s, W, H, BG_HEADER)
        self.text(W / 2 + 2 * s, H - 11 * s, info, self.f_tiny, FG_DIM, "center")
        self.finish(W, H)
