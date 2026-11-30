"""
Okna overlaya (tkinter). Każde okno:
  * jest zawsze na wierzchu, bez ramki, z przezroczystym tłem (Windows),
  * da się przeciągać myszką, gdy NIE jest zablokowane,
  * po zablokowaniu klik przechodzi przez overlay do gry (Windows).
"""
from __future__ import annotations

import sys
import threading
import tkinter as tk

from render import PFont, PilCanvas, LayeredWindow

from telemetry import Snapshot, lic_color, relative_rows

TRANSPARENT = "#010203"
BG = "#15161a"
BG_ALT = "#1b1c21"
BG_PLAYER = "#4a4224"     # podświetlenie gracza (jak w RaceLab)
BG_HEADER = "#0b0b0d"
SEP = "#0e0f12"           # cienka linia między wierszami
POS_BG = "#0f1013"
FG = "#f2f2f2"
FG_DIM = "#9a9ca3"
GREEN = "#3ddc84"
RED = "#ff5c5c"
PURPLE = "#c77dff"
LAPPING_US = "#ff8a80"   # auto okrążenie przed nami
LAPPED = "#7fb3ff"       # auto zdublowane przez nas
PIT_BG = "#e8c400"
EDIT = "#00d1ff"          # kolor trybu edycji
ACCENT = "#e10600"        # czerwony akcent (styl RaceLab)
YELLOW = "#ffd400"

IS_WIN = sys.platform.startswith("win")
DPI = 1.0  # ustawiane przez main.py (skalowanie ekranu Windows, np. 1.25 / 1.5)


# ------------------------------------------------------------------ formatowanie

def fmt_lap(t: float) -> str:
    if t is None or t <= 0:
        return "-:--.---"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}"


def fmt_session_time(t: float) -> str:
    if t is None or t < 0:
        return "--:--"
    t = int(t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_ir(ir: int) -> str:
    if ir <= 0:
        return "-"
    return str(int(ir))


def fmt_delta_ir(d) -> tuple[str, str]:
    if d is None:
        return "", FG_DIM
    v = int(round(d))
    if v > 0:
        return f"+{v}", GREEN
    if v < 0:
        return f"{v}", RED
    return "0", FG_DIM


def short_lic(lic: str) -> str:
    # "A 3.45" -> "A 3.4"
    parts = (lic or "").split()
    if len(parts) == 2:
        try:
            return f"{parts[0]} {float(parts[1]):.1f}"
        except ValueError:
            pass
    return lic


def _lighten(hex_color: str, k: float = 0.3) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    r, g, b = (int(v + (255 - v) * k) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def session_progress(snap: Snapshot) -> dict:
    """Czas do końca, okrążenie X / Y i ile okrążeń zostało (dla wyścigów na czas - szacunek z tempa lidera)."""
    import math
    me = snap.player
    tl = snap.time_left if snap.time_left is not None else -1
    timed = 0 <= tl < 86400 * 2
    time_txt = fmt_session_time(tl) if timed else "—"
    lap_now = (me.lap + 1) if me else 0
    total = snap.laps_total if snap.laps_total and 0 < snap.laps_total < 10000 else -1
    leader = None
    if me:
        cls = [c for c in snap.cars.values() if c.class_id == me.class_id and c.class_pos > 0]
        leader = min(cls, key=lambda c: c.class_pos, default=None)
    left, final, approx = -1, False, False
    if total > 0:
        left = snap.laps_left if 0 <= snap.laps_left < 10000 else max(0, total - (leader.lap if leader else me.lap))
    elif timed and snap.is_race:
        pace = (leader.best if leader and leader.best > 0 else 0) or snap.class_lap_time.get(me.class_id if me else 0, 0)
        if pace > 0:
            frac = leader.pct if leader else 0.0
            left = max(0, math.ceil(tl / pace + frac))  # okrążenia lidera do flagi (+ dokończenie bieżącego)
            approx = True
    if total > 0:
        lap_txt = f"{min(lap_now, total)} / {total}"
    elif left >= 0 and me:
        lap_txt = f"{lap_now} / ~{lap_now - 1 + left + (0 if leader is None else max(0, me.lap - leader.lap))}"
    else:
        lap_txt = str(lap_now) if lap_now else "—"
    if left == 0 or snap.session_state >= 5:
        left_txt, final = "META", True
    elif left == 1:
        left_txt, final = ("~1 okr." if approx else "OSTATNIE"), True
    elif left > 1:
        left_txt = f"{'~' if approx else ''}{left} okr."
    else:
        left_txt = "—"
    progress = None
    if snap.time_total and snap.time_total > 0 and timed:
        progress = max(0.0, min(1.0, 1 - tl / snap.time_total))
    elif total > 0 and me:
        progress = max(0.0, min(1.0, (lap_now - 1) / total))
    return {"time": time_txt, "lap": lap_txt, "left": left_txt, "final": final, "progress": progress}


def is_quali(session_type: str) -> bool:
    return "qual" in (session_type or "").lower()


def trim(name: str, n: int) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


# ---------------------------------------------------------------- Windows: uchwyt okna

def _hwnd(win: tk.Toplevel) -> int:
    """Uchwyt okna najwyższego poziomu (ramka Tk), nie wewnętrznego widgetu."""
    try:
        return int(win.wm_frame(), 16)
    except Exception:
        import ctypes
        return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()


LOG_PATH = None


def log_error(where: str, e: BaseException):
    import traceback, datetime
    msg = f"[{datetime.datetime.now():%H:%M:%S}] {where}: {e!r}\n{traceback.format_exc()}\n"
    if LOG_PATH:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(msg)
        except OSError:
            pass


# ---------------------------------------------------------------------- baza okna

class OverlayWindow:
    """
    Overlay rysowany przez Pillow (wygładzony) i wyświetlany przez UpdateLayeredWindow
    (przezroczystość per piksel). update()/finish() mogą działać w wątku roboczym -
    gotowy obraz trafia do self.pending, a present() (wątek Tk) wyświetla go na ekranie.

    Tryb normalny: kliknięcia przechodzą do gry.
    Tryb edycji (Ctrl+Shift+L): ramka, przeciąganie, uchwyt rozmiaru, kółko myszy = skala.
    """
    key = "base"
    title = "OVERLAY"
    desc = ""
    default_pos = (100, 100)
    every = 3          # (nieużywane przy wątku) - częstotliwość w Hz niżej
    hz = 10            # ile razy na sekundę rysować
    fast = False       # True = dostaje FastData (rysowane w głównym wątku, do 60 Hz)
    radius = 8         # zaokrąglenie rogów całego overlaya
    SNAP = 12

    def default_position(self, sw, sh):
        return self.default_pos

    def __init__(self, root: tk.Tk, cfg: dict, on_change=None):
        self.cfg = cfg
        self.on_change = on_change or (lambda **_: None)
        self.peers: list[OverlayWindow] = []
        self.ocfg = cfg.setdefault("overlays", {}).setdefault(self.key, {})
        self._root = root
        dx, dy = self.default_position(root.winfo_screenwidth(), root.winfo_screenheight())
        self.ocfg.setdefault("x", int(dx))
        self.ocfg.setdefault("y", int(dy))
        self.ocfg.setdefault("visible", True)
        self.ocfg.setdefault("scale", 1.0)

        self.lock = threading.RLock()
        self.canvas = PilCanvas()
        self.layer = LayeredWindow()
        self.pending = None
        self.last_img = None
        self.frame = None      # ostatnia klatka dla OBS (bez ramki edycji)
        self.frame_id = 0
        self._geom = None
        self.next_due = 0.0

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#000000")
        self.tkc = tk.Canvas(self.win, bg="#000000", highlightthickness=0, bd=0, width=10, height=10)
        self.tkc.pack(fill="both", expand=True)
        self.win.geometry(f"+{self.ocfg['x']}+{self.ocfg['y']}")
        self.w = self.h = 0

        self._drag = None
        self._resize = None
        self.tkc.bind("<ButtonPress-1>", self._press)
        self.tkc.bind("<B1-Motion>", self._motion)
        self.tkc.bind("<ButtonRelease-1>", self._release)
        self.tkc.bind("<MouseWheel>", self._wheel)
        self.tkc.bind("<Motion>", self._hover)

        self.edit = False
        self.hidden_all = False
        self.running = False
        self.scale_var = None  # podpinane przez panel
        self.apply_style()
        self.draw_waiting(420, "Uruchamianie…")
        self.set_visible(self.ocfg["visible"])

    @property
    def shown(self):
        return self.ocfg["visible"] and not self.hidden_all and self.running

    # -- styl / skala
    def apply_style(self):
        with self.lock:
            s = float(self.ocfg.get("scale", 1.0)) * DPI
            self.s = s
            self.row_h = int(round(28 * s))
            self.f_main = PFont("name", 14 * s)
            self.f_small = PFont("num", 11.5 * s)
            self.f_mono = PFont("num", 14 * s)
            self.f_pos = PFont("num_bold", 15 * s)
            self.f_tiny = PFont("num", 9.5 * s)
            self.f_big = PFont("num_bold", 30 * s)
        self.next_due = 0.0

    def set_scale(self, v: float):
        v = round(min(2.5, max(0.5, v)), 2)
        if v != self.ocfg.get("scale"):
            self.ocfg["scale"] = v
            self.apply_style()
            if self.scale_var is not None:
                self.scale_var.set(v)
            self.on_change()

    def set_visible(self, v: bool):
        self.ocfg["visible"] = v
        self._apply_visibility()
        self.on_change()

    def set_running(self, running: bool):
        self.running = running
        self._apply_visibility()

    def set_hidden_all(self, hidden: bool):
        self.hidden_all = hidden
        self._apply_visibility()

    def _apply_visibility(self):
        if self.shown:
            self.win.deiconify()
            self._ensure_layer()
            self.next_due = 0.0
            if self.last_img is not None:
                self.layer.present(self.last_img, self.ocfg["x"], self.ocfg["y"], self.opacity())
        else:
            self.win.withdraw()

    def _ensure_layer(self):
        if IS_WIN and self.layer.hwnd is None:
            self.win.update_idletasks()
            self.layer.hwnd = _hwnd(self.win)
        self.layer.set_style(click_through=not self.edit)

    def opacity(self):
        return float(self.cfg.get("opacity", 0.95))

    def set_edit(self, edit: bool):
        self.edit = edit
        self.next_due = 0.0
        if self.shown:
            self._ensure_layer()
            self.win.lift()

    def keep_on_top(self):
        if self.shown:
            self.win.attributes("-topmost", True)
            self.win.lift()
            if self.layer.click_through != (not self.edit):
                self._ensure_layer()

    def reset_position(self):
        dx, dy = self.default_position(self._root.winfo_screenwidth(), self._root.winfo_screenheight())
        self.ocfg["x"], self.ocfg["y"] = int(dx), int(dy)
        self.ocfg["scale"] = 1.0
        self.apply_style()
        if self.scale_var is not None:
            self.scale_var.set(1.0)
        self._geom = None
        self.on_change()

    # -- wyświetlanie (wątek Tk)
    def present(self):
        with self.lock:
            img, self.pending = self.pending, None
        if img is None or not self.shown:
            return
        self.last_img = img
        x, y = int(self.ocfg["x"]), int(self.ocfg["y"])
        self.layer.present(img, x, y, self.opacity())
        g = (img.size[0], img.size[1], x, y)
        if g != self._geom:  # Tk musi znać rozmiar okna (zdarzenia myszy)
            self._geom = g
            self.tkc.config(width=g[0], height=g[1])
            self.win.geometry(f"{g[0]}x{g[1]}+{x}+{y}")

    # -- mysz (tylko w trybie edycji)
    def _in_grip(self, x, y):
        g = max(14, int(16 * self.s))
        return x >= self.w - g and y >= self.h - g

    def _hover(self, e):
        if not self.edit:
            return
        self.tkc.config(cursor="size_nw_se" if self._in_grip(e.x, e.y) else "fleur")

    def _press(self, e):
        if not self.edit:
            return
        if self._in_grip(e.x, e.y):
            self._resize = (e.x_root, float(self.ocfg["scale"]), max(self.w, 1))
        else:
            self._drag = (e.x_root - int(self.ocfg["x"]), e.y_root - int(self.ocfg["y"]))

    def _snap(self, x, y):
        w, h, t = self.w, self.h, self.SNAP
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        xs = [(0, 0), (sw, w)]           # (krawędź, przesunięcie)
        ys = [(0, 0), (sh, h)]
        for p in self.peers:
            if p is self or not p.ocfg["visible"]:
                continue
            px, py = int(p.ocfg["x"]), int(p.ocfg["y"])
            xs += [(px, 0), (px + p.w, 0), (px, w), (px + p.w, w)]
            ys += [(py, 0), (py + p.h, 0), (py, h), (py + p.h, h)]
        for edge, off in xs:
            if abs(x + off - edge) <= t:
                x = edge - off
                break
        for edge, off in ys:
            if abs(y + off - edge) <= t:
                y = edge - off
                break
        return x, y

    def _motion(self, e):
        if self._resize:
            x0, sc0, w0 = self._resize
            self.set_scale(sc0 * (w0 + e.x_root - x0) / w0)
        elif self._drag:
            x, y = e.x_root - self._drag[0], e.y_root - self._drag[1]
            x, y = self._snap(x, y)
            self.ocfg["x"], self.ocfg["y"] = int(x), int(y)
            if self.last_img is not None:
                self.layer.present(self.last_img, x, y, self.opacity())
            self.win.geometry(f"+{int(x)}+{int(y)}")
            self._geom = None

    def _release(self, _e):
        if self._drag or self._resize:
            self.on_change(save_now=True)
        self._drag = None
        self._resize = None

    def _wheel(self, e):
        if self.edit:
            self.set_scale(float(self.ocfg["scale"]) + (0.05 if e.delta > 0 else -0.05))

    # -- rysowanie pomocnicze
    def text(self, x, y, txt, font=None, fill=FG, anchor="w"):
        self.canvas.create_text(x, y, text=txt, font=font or self.f_main, fill=fill, anchor=anchor)

    def rect(self, x1, y1, x2, y2, fill):
        self.canvas.create_rectangle(x1, y1, x2, y2, fill=fill, outline="")

    def rrect(self, x1, y1, x2, y2, fill, r=None):
        self.canvas.create_round_rect(x1, y1, x2, y2, r if r is not None else 3 * self.s, fill=fill)

    def row_bg(self, y, width, bg, player=False):
        """Tło wiersza + separator; gracz dostaje złoty pasek z prawej."""
        rh = self.row_h
        self.rect(0, y, width, y + rh, bg)
        self.rect(0, y + rh - 1, width, y + rh, SEP)
        if player:
            self.rect(width - 3 * self.s, y, width, y + rh - 1, "#e8c400")

    def pos_box(self, x, y, w, txt, class_color):
        rh = self.row_h
        self.rect(x, y, x + w, y + rh - 1, POS_BG)
        self.rect(x, y, x + 3 * self.s, y + rh - 1, class_color)
        self.text(x + w / 2 + 1.5 * self.s, y + rh / 2, txt, self.f_pos, FG, "center")

    def badge(self, x, y_mid, w, txt, bg, fg="#ffffff"):
        h = int(self.row_h * 0.64)
        self.rrect(x, y_mid - h / 2, x + w, y_mid + h / 2, bg)
        self.text(x + w / 2, y_mid, txt, self.f_small, fg, "center")

    def lic_badge(self, x, y_mid, w, lic):
        """Licencja jak w RaceLab: [ 2.6 | B ] - SR na kolorze licencji, litera w jaśniejszym polu."""
        parts = (lic or "R 0.0").split()
        letter = parts[0][:1].upper() if parts else "R"
        try:
            sr = f"{float(parts[1]):.1f}"
        except (IndexError, ValueError):
            sr = ""
        col = lic_color(lic)
        h = int(self.row_h * 0.64)
        lw = int(w * 0.38)
        self.rrect(x, y_mid - h / 2, x + w, y_mid + h / 2, _lighten(col))
        self.rrect(x, y_mid - h / 2, x + w - lw, y_mid + h / 2, col)
        self.rect(x + w - lw - 3 * self.s, y_mid - h / 2, x + w - lw, y_mid + h / 2, col)
        self.text(x + (w - lw) / 2, y_mid, sr, self.f_small, "#ffffff", "center")
        self.text(x + w - lw / 2, y_mid, letter, self.f_small, "#ffffff", "center")

    def header(self, width, left, right=""):
        h = int(self.row_h * 1.1)
        acc = EDIT if self.edit else ACCENT
        self.rect(0, 0, width, h, BG_HEADER)
        self.rect(0, 0, 4 * self.s, h, acc)
        self.rect(0, h - 1, width, h, "#26272d")
        self.text(int(14 * self.s), h / 2, left, self.f_mono, FG)
        if self.edit:
            right = f"✥ przeciągnij   ⤡ róg / kółko = rozmiar   {int(self.ocfg['scale'] * 100)}%"
            self.text(width - int(8 * self.s), h / 2, right, self.f_small, EDIT, "e")
        elif right:
            self.text(width - int(8 * self.s), h / 2, right, self.f_small, FG_DIM, "e")
        return h

    def session_bar(self, y, width, snap: Snapshot, extra=()):
        """Pasek pod tabelą: czas do końca, okrążenie X / Y, okrążeń do końca + dodatki (SOF, tor, iR)."""
        s = self.s
        info = session_progress(snap)
        cells = [("POZOSTAŁO", info["time"], FG),
                 ("OKRĄŻENIE", info["lap"], FG),
                 ("DO KOŃCA", info["left"], YELLOW if info["final"] else FG)]
        cells += list(extra)
        h = int(self.row_h * 1.55)
        self.rect(0, y, width, y + h, BG_HEADER)
        self.rect(0, y, width, y + 1, "#26272d")
        # pasek postępu sesji
        if info["progress"] is not None:
            self.rect(0, y + h - 3 * s, width, y + h, "#1d1e23")
            self.rect(0, y + h - 3 * s, width * info["progress"], y + h, ACCENT)
        n = len(cells)
        cw = width / n
        for i, (label, value, col) in enumerate(cells):
            cx = cw * i + 12 * s
            if i:
                self.rect(cw * i, y + 7 * s, cw * i + 1, y + h - 9 * s, "#26272d")
            self.text(cx, y + h * 0.33, label, self.f_tiny, FG_DIM)
            self.text(cx, y + h * 0.68, value, self.f_mono, col)
        return y + h

    def footer(self, y, width, items):
        h = int(self.row_h * 0.85)
        self.rect(0, y, width, y + h, BG_HEADER)
        x = int(10 * self.s)
        for label, value in items:
            self.text(x, y + h / 2, label, self.f_small, FG_DIM)
            x += self.f_small.measure(label) + int(5 * self.s)
            self.text(x, y + h / 2, value, self.f_small, FG)
            x += self.f_small.measure(value) + int(16 * self.s)
        return y + h

    def finish(self, width, height, border=True, radius=None):
        width, height = max(1, int(width)), max(1, int(height))
        r = self.radius * self.s if radius is None else radius
        n_ops = len(self.canvas.ops)
        if self.edit and border:
            self.canvas.create_rectangle(1, 1, width - 1, height - 1, outline=EDIT, width=2, dash=(6, 3))
            g = max(14, int(16 * self.s))
            self.canvas.create_polygon(width, height - g, width, height, width - g, height, fill=EDIT)
        img = self.canvas.render(width, height, radius=r)
        frame = img
        if len(self.canvas.ops) != n_ops:  # ramka edycji nie trafia do OBS
            ops = self.canvas.ops
            self.canvas.ops = ops[:n_ops]
            frame = self.canvas.render(width, height, radius=r)
            self.canvas.ops = ops
        with self.lock:
            self.w, self.h = width, height
            self.pending = img
            self.frame = frame
            self.frame_id += 1

    def draw_waiting(self, width, msg):
        self.canvas.delete("all")
        h = self.header(width, self.title)
        self.rect(0, h, width, h + self.row_h * 1.4, BG)
        self.text(width / 2, h + self.row_h * 0.7, msg, self.f_small, FG_DIM, "center")
        self.finish(width, h + self.row_h * 1.4)

    def safe_update(self, data):
        with self.lock:
            try:
                self.update(data)
                self._last_err = None
            except Exception as e:
                log_error(f"rysowanie {self.key}", e)
                self._last_err = f"Błąd: {type(e).__name__}: {e}"[:70]
                try:
                    self.draw_waiting(max(self.w, 420), self._last_err)
                except Exception:
                    pass

    def update(self, snap: Snapshot):
        raise NotImplementedError


# ----------------------------------------------------------------------- RELATIVE

class RelativeOverlay(OverlayWindow):
    key = "relative"
    title = "RELATIVE"
    desc = "Auta przed i za tobą, luki, licencja, iR i jego zmiana"
    hz = 10

    def default_position(self, sw, sh):
        return 40, int(sh * 0.55)

    def update(self, snap: Snapshot):
        s = self.s
        rows_each = int(self.cfg.get("relative_rows", 3))
        # kolumny: poz | nr | nazwa | licencja | iR | ΔiR | luka
        c_pos, c_num, c_name = 38 * s, 44 * s, 180 * s
        c_lic, c_ir, c_dir, c_gap = 46 * s, 54 * s, 40 * s, 58 * s
        width = int(c_pos + c_num + c_name + c_lic + c_ir + c_dir + c_gap + 10 * s)

        if not snap.connected or not snap.player:
            self.draw_waiting(width, "Czekam na iRacing…")
            return
        if self.cfg.get("hide_in_quali", True) and is_quali(snap.session_type):
            if self.edit:
                self.draw_waiting(width, "Ukryty w kwalifikacjach (zmienisz w Ustawieniach)")
            else:
                self.canvas.delete("all")
                self.finish(width, 10, border=False)  # pusta, przezroczysta klatka
            return

        self.canvas.delete("all")
        right = snap.session_type.upper()
        h = self.header(width, self.title, right)
        rows = relative_rows(snap, rows_each, rows_each)
        y = h
        rh = self.row_h
        for i, (c, gap, lap_state) in enumerate(rows):
            bg = BG_PLAYER if c.is_player else (BG if i % 2 == 0 else BG_ALT)
            self.row_bg(y, width, bg, c.is_player)
            ym = y + rh / 2
            name_fg = FG
            if lap_state > 0:
                name_fg = LAPPING_US
            elif lap_state < 0:
                name_fg = LAPPED
            if c.on_pit:
                name_fg = FG_DIM

            x = 0
            # pasek koloru klasy + pozycja w klasie
            self.pos_box(x, y, c_pos - 2 * s, str(c.class_pos or "-"), c.class_color)
            x += c_pos
            self.badge(x + 2 * s, ym, c_num - 6 * s, f"#{c.number}", "#2e3036")
            x += c_num
            name = trim(c.name, 22)
            self.text(x + 4 * s, ym, name, self.f_main, name_fg)
            if c.on_pit:
                tw = self.f_main.measure(name)
                self.badge(x + 10 * s + tw, ym, 30 * s, "PIT", PIT_BG, "#000000")
            x += c_name
            self.lic_badge(x, ym, c_lic - 6 * s, c.lic)
            x += c_lic
            self.badge(x + 2 * s, ym, c_ir - 6 * s, fmt_ir(c.irating), "#ececec", "#111111")
            x += c_ir
            dtxt, dcol = fmt_delta_ir(c.ir_delta)
            self.text(x + c_dir / 2, ym, dtxt, self.f_small, dcol, "center")
            x += c_dir
            gtxt = "" if c.is_player else f"{gap:+.1f}"
            self.text(width - 8 * s, ym, gtxt, self.f_mono, name_fg if not c.is_player else FG, "e")
            y += rh

        me = snap.player
        extra = [("SOF", str(snap.class_sof.get(me.class_id, "-")), FG)]
        if me.ir_delta is not None:
            extra.append(("iR", *fmt_delta_ir(me.ir_delta)))
        y = self.session_bar(y, width, snap, extra)
        self.finish(width, y)


# ---------------------------------------------------------------------- STANDINGS

class StandingsOverlay(OverlayWindow):
    key = "standings"
    title = "STANDINGS"
    desc = "Tabela wyników z klasami, czasami i prognozą iRatingu"
    hz = 4
    default_pos = (40, 40)

    def _pick_rows(self, cars, max_rows):
        """Jak w RaceLab: czołówka + okno wokół gracza, gdy klasa jest długa."""
        if len(cars) <= max_rows:
            return cars, False
        pi = next((i for i, c in enumerate(cars) if c.is_player), None)
        if pi is None or pi < max_rows - 1:
            return cars[:max_rows], False
        top = 3
        rest = max_rows - top
        start = max(top, min(pi - rest // 2, len(cars) - rest))
        return cars[:top] + cars[start:start + rest], True

    def update(self, snap: Snapshot):
        s = self.s
        c_pos, c_gain, c_num, c_name = 38 * s, 32 * s, 44 * s, 180 * s
        c_lic, c_ir, c_dir = 46 * s, 54 * s, 40 * s
        c_last, c_best, c_gap = 80 * s, 80 * s, 70 * s
        width = int(c_pos + c_gain + c_num + c_name + c_lic + c_ir + c_dir + c_last + c_best + c_gap + 8 * s)

        if not snap.connected or not snap.cars:
            self.draw_waiting(width, "Czekam na iRacing…")
            return

        self.canvas.delete("all")
        right = snap.track_name
        h = self.header(width, f"{self.title}  ·  {snap.session_type.upper()}", trim(right, 40))
        y = h
        rh = self.row_h
        max_rows = int(self.cfg.get("standings_rows", 12))

        classes: dict[int, list] = {}
        for c in snap.cars.values():
            classes.setdefault(c.class_id, []).append(c)
        player_cls = snap.player.class_id if snap.player else None
        # klasa gracza pierwsza, potem wg szybkości (szac. czas okrążenia)
        order = sorted(classes, key=lambda k: (k != player_cls, snap.class_lap_time.get(k, 999)))
        if self.cfg.get("standings_only_my_class") and player_cls in classes:
            order = [player_cls]

        for cid in order:
            cars = sorted(classes[cid], key=lambda c: c.class_pos or 999)
            first = cars[0]
            # nagłówek klasy
            ch = int(rh * 0.8)
            self.rect(0, y, width, y + ch, "#202227")
            self.rect(0, y, 4 * s, y + ch, first.class_color)
            self.text(10 * s, y + ch / 2, first.class_name or f"Klasa {cid}", self.f_small, first.class_color)
            info = f"SOF {snap.class_sof.get(cid, 0)}   ·   {len(cars)} aut"
            self.text(width - 8 * s, y + ch / 2, info, self.f_small, FG_DIM, "e")
            y += ch

            # nagłówki kolumn
            hh = int(rh * 0.62)
            self.rect(0, y, width, y + hh, BG_HEADER)
            cols = [(c_pos / 2, "P", "center"), (c_pos + c_gain + c_num + 4 * s, "KIEROWCA", "w"),
                    (c_pos + c_gain + c_num + c_name + c_lic / 2, "LIC", "center"),
                    (c_pos + c_gain + c_num + c_name + c_lic + c_ir / 2, "iR", "center"),
                    (c_pos + c_gain + c_num + c_name + c_lic + c_ir + c_dir / 2, "±iR", "center"),
                    (c_pos + c_gain + c_num + c_name + c_lic + c_ir + c_dir + c_last - 4 * s, "OSTATNIE", "e"),
                    (c_pos + c_gain + c_num + c_name + c_lic + c_ir + c_dir + c_last + c_best - 4 * s, "NAJLEPSZE", "e"),
                    (width - 8 * s, "STRATA", "e")]
            for cx, label, anc in cols:
                self.text(cx, y + hh / 2, label, self.f_tiny, FG_DIM, anc)
            y += hh
            best_lap = min((c.best for c in cars if c.best > 0), default=-1)
            rows, gapped = self._pick_rows(cars, max_rows)
            prev_pos = 0
            for i, c in enumerate(rows):
                if gapped and prev_pos and c.class_pos != prev_pos + 1:
                    self.rect(0, y, width, y + 3 * s, "#3a3c42")
                    y += 3 * s
                prev_pos = c.class_pos
                bg = BG_PLAYER if c.is_player else (BG if i % 2 == 0 else BG_ALT)
                self.row_bg(y, width, bg, c.is_player)
                ym = y + rh / 2
                x = 0
                self.pos_box(x, y, c_pos - 2 * s, str(c.class_pos), c.class_color)
                x += c_pos
                # pozycje zyskane/stracone
                if snap.is_race and c.start_pos:
                    g = c.start_pos - c.class_pos
                    if g > 0:
                        self.text(x + c_gain / 2, ym, f"▲{g}", self.f_small, GREEN, "center")
                    elif g < 0:
                        self.text(x + c_gain / 2, ym, f"▼{-g}", self.f_small, RED, "center")
                    else:
                        self.text(x + c_gain / 2, ym, "–", self.f_small, FG_DIM, "center")
                x += c_gain
                self.badge(x + 2 * s, ym, c_num - 6 * s, f"#{c.number}", "#2e3036")
                x += c_num
                name = trim(c.name, 22)
                away = c.on_pit or not c.in_world
                self.text(x + 4 * s, ym, name, self.f_main, FG_DIM if away else FG)
                if c.on_pit:
                    self.badge(x + 10 * s + self.f_main.measure(name), ym, 30 * s, "PIT", PIT_BG, "#000000")
                elif not c.in_world:
                    self.badge(x + 10 * s + self.f_main.measure(name), ym, 36 * s, "GAR", "#3a3c42", "#cfcfcf")
                x += c_name
                self.lic_badge(x, ym, c_lic - 6 * s, c.lic)
                x += c_lic
                self.badge(x + 2 * s, ym, c_ir - 6 * s, fmt_ir(c.irating), "#ececec", "#111111")
                x += c_ir
                dtxt, dcol = fmt_delta_ir(c.ir_delta)
                self.text(x + c_dir / 2, ym, dtxt, self.f_small, dcol, "center")
                x += c_dir
                self.text(x + c_last - 4 * s, ym, fmt_lap(c.last), self.f_mono, FG_DIM, "e")
                x += c_last
                bcol = PURPLE if (c.best > 0 and abs(c.best - best_lap) < 1e-4) else FG
                self.text(x + c_best - 4 * s, ym, fmt_lap(c.best), self.f_mono, bcol, "e")
                x += c_best
                if c.class_pos == 1:
                    gtxt = "Lider" if snap.is_race else ""
                elif c.gap_laps > 0:
                    gtxt = f"+{c.gap_laps}L"
                else:
                    gtxt = f"+{c.gap:.1f}" if c.gap > 0 else ""
                self.text(width - 8 * s, ym, gtxt, self.f_mono, FG, "e")
                y += rh

        me = snap.player
        extra = []
        if snap.track_temp is not None:
            extra.append(("TOR", f"{snap.track_temp:.0f}°C", FG))
        if me and me.ir_delta is not None:
            d = int(round(me.ir_delta))
            extra.append(("PROGNOZA iR", f"{me.irating} → {me.irating + d}", GREEN if d > 0 else (RED if d < 0 else FG)))
        y = self.session_bar(y, width, snap, extra)
        self.finish(width, y)
