"""
Okna overlaya (tkinter). Każde okno:
  * jest zawsze na wierzchu, bez ramki, z przezroczystym tłem (Windows),
  * da się przeciągać myszką, gdy NIE jest zablokowane,
  * po zablokowaniu klik przechodzi przez overlay do gry (Windows).
"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont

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
NAME_FONT = ("Segoe UI Semibold", "normal") if IS_WIN else ("DejaVu Sans", "bold")
NUM_FONTS = ["Bahnschrift SemiBold", "Bahnschrift", "Segoe UI Semibold"]


def _num_font_family():
    try:
        fams = set(tkfont.families())
    except Exception:
        fams = set()
    for f in NUM_FONTS:
        if f in fams:
            return f, "normal"
    return ("Segoe UI", "bold") if IS_WIN else ("DejaVu Sans", "bold")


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
    return f"{ir / 1000:.1f}k"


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


def trim(name: str, n: int) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


# ---------------------------------------------------------------- Windows: klik-przez

def _hwnd(win: tk.Toplevel) -> int:
    """Uchwyt okna najwyższego poziomu (ramka Tk), nie wewnętrznego widgetu."""
    try:
        return int(win.wm_frame(), 16)
    except Exception:
        import ctypes
        return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()


def set_click_through(win: tk.Toplevel, enabled: bool):
    if not IS_WIN:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        win.update_idletasks()
        hwnd = _hwnd(win)
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        # Tk sam robi okno "layered" (alpha + transparentcolor). Nie dokładamy tej flagi
        # sami - layered bez SetLayeredWindowAttributes jest niewidoczne.
        style |= WS_EX_TOOLWINDOW
        if enabled and (style & WS_EX_LAYERED):
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception as e:  # pragma: no cover
        log_error("click-through", e)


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
    Tryb normalny: okno przezroczyste dla myszy (klik idzie do gry).
    Tryb edycji (Ctrl+Shift+L): ramka, przeciąganie, uchwyt zmiany rozmiaru
    w prawym dolnym rogu, kółko myszy = skala, przyciąganie do krawędzi.
    """
    key = "base"
    title = "OVERLAY"
    desc = ""
    default_pos = (100, 100)
    every = 3          # rysuj co N ticków (tick = 1/30 s)
    fast = False       # True = dostaje FastData zamiast Snapshot
    SNAP = 12

    def default_position(self, sw, sh):
        return self.default_pos

    def __init__(self, root: tk.Tk, cfg: dict, on_change=None):
        self.cfg = cfg
        self.on_change = on_change or (lambda: None)
        self.peers: list[OverlayWindow] = []
        self.ocfg = cfg.setdefault("overlays", {}).setdefault(self.key, {})
        self._root = root
        dx, dy = self.default_position(root.winfo_screenwidth(), root.winfo_screenheight())
        self.ocfg.setdefault("x", int(dx))
        self.ocfg.setdefault("y", int(dy))
        self.ocfg.setdefault("visible", True)
        self.ocfg.setdefault("scale", 1.0)

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        if IS_WIN:
            self.win.attributes("-transparentcolor", TRANSPARENT)
        self.win.configure(bg=TRANSPARENT)
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.win.geometry(f"+{self.ocfg['x']}+{self.ocfg['y']}")
        self.w = self.h = 0

        self._drag = None
        self._resize = None
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Motion>", self._hover)

        self.edit = False
        self.hidden_all = False
        self.running = False
        self.scale_var = None  # podpinane przez panel
        self.apply_style()
        self.draw_waiting(420, "Uruchamianie…")
        self.set_visible(self.ocfg["visible"])

    # -- styl / skala
    def apply_style(self):
        # wszystko w pikselach * skala * DPI -> ostre na ekranach 125%/150%
        s = float(self.ocfg.get("scale", 1.0)) * DPI
        self.s = s
        self.row_h = int(round(28 * s))
        num_fam, num_w = _num_font_family()
        px = lambda v: -max(7, int(round(v * s)))  # ujemny rozmiar = piksele w Tk
        self.f_main = tkfont.Font(family=NAME_FONT[0], size=px(14), weight=NAME_FONT[1])
        self.f_small = tkfont.Font(family=num_fam, size=px(11.5), weight=num_w)
        self.f_mono = tkfont.Font(family=num_fam, size=px(14), weight=num_w)
        self.f_pos = tkfont.Font(family=num_fam, size=px(15), weight=num_w)
        self.f_tiny = tkfont.Font(family=num_fam, size=px(9.5), weight=num_w)
        self.f_big = tkfont.Font(family=num_fam, size=px(30), weight=num_w)
        self.win.attributes("-alpha", float(self.cfg.get("opacity", 0.92)))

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
        if self.ocfg["visible"] and not self.hidden_all and self.running:
            self.win.deiconify()
            self.win.after(50, lambda: set_click_through(self.win, not self.edit))
        else:
            self.win.withdraw()

    def set_edit(self, edit: bool):
        self.edit = edit
        set_click_through(self.win, not edit)
        self.win.lift()

    def keep_on_top(self):
        if self.ocfg["visible"] and not self.hidden_all and self.running:
            self.win.attributes("-topmost", True)
            self.win.lift()

    def reset_position(self):
        dx, dy = self.default_position(self._root.winfo_screenwidth(), self._root.winfo_screenheight())
        self.ocfg["x"], self.ocfg["y"] = int(dx), int(dy)
        self.ocfg["scale"] = 1.0
        self.apply_style()
        if self.scale_var is not None:
            self.scale_var.set(1.0)
        self.win.geometry(f"+{int(dx)}+{int(dy)}")
        self.on_change()

    # -- mysz (tylko w trybie edycji)
    def _in_grip(self, x, y):
        g = max(14, int(16 * self.s))
        return x >= self.w - g and y >= self.h - g

    def _hover(self, e):
        if not self.edit:
            return
        self.canvas.config(cursor="size_nw_se" if self._in_grip(e.x, e.y) else "fleur")

    def _press(self, e):
        if not self.edit:
            return
        if self._in_grip(e.x, e.y):
            self._resize = (e.x_root, float(self.ocfg["scale"]), max(self.w, 1))
        else:
            self._drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _snap(self, x, y):
        w, h, t = self.w, self.h, self.SNAP
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        xs = [(0, 0), (sw, w)]           # (krawędź, przesunięcie)
        ys = [(0, 0), (sh, h)]
        for p in self.peers:
            if p is self or not p.ocfg["visible"]:
                continue
            px, py = p.win.winfo_x(), p.win.winfo_y()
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
            self.win.geometry(f"+{x}+{y}")

    def _release(self, _e):
        if self._drag:
            self.ocfg["x"], self.ocfg["y"] = self.win.winfo_x(), self.win.winfo_y()
            self.on_change()
        self._drag = None
        self._resize = None

    def _wheel(self, e):
        if self.edit:
            self.set_scale(float(self.ocfg["scale"]) + (0.05 if e.delta > 0 else -0.05))

    # -- rysowanie pomocnicze
    def text(self, x, y, txt, font=None, fill=FG, anchor="w"):
        self.canvas.create_text(x, y, text=txt, font=font or self.f_main, fill=fill, anchor=anchor)

    def rect(self, x1, y1, x2, y2, fill):
        self.canvas.create_rectangle(int(x1), int(y1), int(x2), int(y2), fill=fill, outline="")

    def row_bg(self, y, width, bg, player=False):
        """Tło wiersza + separator; gracz dostaje jasny pasek z lewej."""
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
        self.rect(x, y_mid - h // 2, x + w, y_mid + h // 2, bg)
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
        h = int(self.row_h * 0.66)
        lw = int(w * 0.38)
        self.rect(x, y_mid - h // 2, x + w - lw, y_mid + h // 2, col)
        self.text(x + (w - lw) / 2, y_mid, sr, self.f_small, "#ffffff", "center")
        self.rect(x + w - lw, y_mid - h // 2, x + w, y_mid + h // 2, _lighten(col))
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

    def footer(self, y, width, items):
        h = int(self.row_h * 0.85)
        self.rect(0, y, width, y + h, BG_HEADER)
        x = int(8 * self.s)
        for label, value in items:
            self.text(x, y + h / 2, label, self.f_small, FG_DIM)
            x += self.f_small.measure(label) + int(4 * self.s)
            self.text(x, y + h / 2, value, self.f_small, FG)
            x += self.f_small.measure(value) + int(14 * self.s)
        return y + h

    def finish(self, width, height, border=True):
        width, height = int(width), int(height)
        if self.edit and border:
            self.canvas.create_rectangle(1, 1, width - 2, height - 2, outline=EDIT, width=2, dash=(6, 3))
            g = max(14, int(16 * self.s))
            self.canvas.create_polygon(width, height - g, width, height, width - g, height, fill=EDIT, outline="")
        self.w, self.h = width, height
        self.canvas.config(width=width, height=height)
        self.win.geometry(f"{width}x{height}")

    def draw_waiting(self, width, msg):
        self.canvas.delete("all")
        h = self.header(width, self.title)
        self.rect(0, h, width, h + self.row_h * 1.4, BG)
        self.text(width / 2, h + self.row_h * 0.7, msg, self.f_small, FG_DIM, "center")
        self.finish(width, h + self.row_h * 1.4)

    def safe_update(self, snap: Snapshot):
        try:
            self.update(snap)
            self._last_err = None
        except Exception as e:
            log_error(f"rysowanie {self.key}", e)
            err = f"Błąd: {type(e).__name__}: {e}"[:70]
            if getattr(self, "_last_err", None) != err:
                self._last_err = err
            self.draw_waiting(max(self.w, 420), err)

    def update(self, snap: Snapshot):
        raise NotImplementedError


# ----------------------------------------------------------------------- RELATIVE

class RelativeOverlay(OverlayWindow):
    key = "relative"
    title = "RELATIVE"
    desc = "Auta przed i za tobą, luki, licencja, iR i jego zmiana"
    every = 3

    def default_position(self, sw, sh):
        return 40, int(sh * 0.55)

    def update(self, snap: Snapshot):
        s = self.s
        rows_each = int(self.cfg.get("relative_rows", 3))
        # kolumny: poz | nr | nazwa | licencja | iR | ΔiR | luka
        c_pos, c_num, c_name = 38 * s, 44 * s, 180 * s
        c_lic, c_ir, c_dir, c_gap = 46 * s, 44 * s, 40 * s, 58 * s
        width = int(c_pos + c_num + c_name + c_lic + c_ir + c_dir + c_gap + 10 * s)

        if not snap.connected or not snap.player:
            self.draw_waiting(width, "Czekam na iRacing…")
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
        items = [("SOF", str(snap.class_sof.get(me.class_id, "-")))]
        if snap.laps_left >= 0:
            items.append(("OKR", str(snap.laps_left)))
        items.append(("CZAS", fmt_session_time(snap.time_left)))
        if snap.track_temp is not None:
            items.append(("TOR", f"{snap.track_temp:.0f}°C"))
        if me.ir_delta is not None:
            items.append(("iR", fmt_delta_ir(me.ir_delta)[0]))
        y = self.footer(y, width, items)
        self.finish(width, y)


# ---------------------------------------------------------------------- STANDINGS

class StandingsOverlay(OverlayWindow):
    key = "standings"
    title = "STANDINGS"
    desc = "Tabela wyników z klasami, czasami i prognozą iRatingu"
    every = 6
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
        c_lic, c_ir, c_dir = 46 * s, 44 * s, 40 * s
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

        items = []
        if snap.laps_left >= 0:
            items.append(("OKR", str(snap.laps_left)))
        items.append(("CZAS", fmt_session_time(snap.time_left)))
        if snap.track_temp is not None:
            items.append(("TOR", f"{snap.track_temp:.0f}°C"))
        me = snap.player
        if me and me.ir_delta is not None:
            items.append(("PROGNOZA iR", f"{me.irating} → {me.irating + int(round(me.ir_delta))}"))
        y = self.footer(y, width, items)
        self.finish(width, y)
