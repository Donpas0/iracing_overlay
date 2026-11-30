"""
iRacing Overlay - Standings, Relative, Inputs, Radar, Zegar + prognoza iRatingu.

Skróty (działają też, gdy gra jest aktywna):
  Ctrl+Shift+L  - tryb edycji: przesuwanie / zmiana rozmiaru overlayów
  Ctrl+Shift+H  - ukryj / pokaż wszystkie overlaye

Uruchom:  python main.py   (albo iRacingOverlay.exe)
          python main.py --demo
"""
from __future__ import annotations

import json
import os
import sys
import tkinter as tk

import overlays
from overlays import RelativeOverlay, StandingsOverlay, IS_WIN, lic_color
from telemetry import DemoSource, Snapshot, FastData
from widgets import InputsOverlay, RadarOverlay, ClockOverlay

if getattr(sys, "frozen", False):  # uruchomione jako .exe (PyInstaller)
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")
overlays.LOG_PATH = os.path.join(HERE, "iRacingOverlay.log")

VERSION = "2.0"

# kolory panelu (styl RaceLab)
P_BG, P_TOP, P_CARD, P_LINE = "#111113", "#0a0a0b", "#19191c", "#2a2a30"
P_SIDE, P_HOVER, P_CARD_HI = "#0d0d0f", "#1d1d21", "#202025"
P_FG, P_DIM, P_RED, P_EDIT = "#f0f0f0", "#8a8a92", "#e10600", "#00d1ff"
PF = "Segoe UI"
PFS = "Segoe UI Semibold"

DEFAULT_CFG = {
    "opacity": 0.92,
    "radar_auto_hide": True,
    "relative_rows": 3,
    "standings_rows": 12,
    "standings_only_my_class": False,
    "demo": False,
    "overlays": {},
}

VK_SHIFT, VK_CONTROL = 0x10, 0x11
HOTKEYS = {"edit": ord("L"), "hide": ord("H")}


def load_cfg() -> dict:
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_cfg(cfg: dict):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except OSError as e:
        print("Nie udało się zapisać config.json:", e)


class Hotkeys:
    """Globalne skróty przez GetAsyncKeyState (nie blokują klawiszy w grze)."""

    def __init__(self):
        self.prev = {}
        self.user32 = None
        if IS_WIN:
            import ctypes
            self.user32 = ctypes.windll.user32

    def _down(self, vk):
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def poll(self):
        if not self.user32:
            return []
        fired = []
        mods = self._down(VK_CONTROL) and self._down(VK_SHIFT)
        for name, vk in HOTKEYS.items():
            now = mods and self._down(vk)
            if now and not self.prev.get(name):
                fired.append(name)
            self.prev[name] = now
        return fired


def enable_dpi_awareness() -> float:
    """Bez tego Windows rozciąga okno jak bitmapę przy skalowaniu 125/150% -> rozmyte/pikselowate."""
    if not IS_WIN:
        return 1.0
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)
        ctypes.windll.user32.ReleaseDC(0, hdc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


class Switch(tk.Canvas):
    """Przełącznik ON/OFF w stylu nowoczesnych aplikacji."""

    def __init__(self, parent, value: bool, command, bg, d=1.0):
        self.w, self.h = int(42 * d), int(22 * d)
        super().__init__(parent, width=self.w, height=self.h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.value, self.command = value, command
        self.bind("<Button-1>", self._toggle)
        self.draw()

    def _toggle(self, _e=None):
        self.value = not self.value
        self.draw()
        self.command(self.value)

    def draw(self):
        self.delete("all")
        w, h = self.w, self.h
        col = P_RED if self.value else "#3a3a41"
        self.create_oval(0, 0, h, h, fill=col, outline="")
        self.create_oval(w - h, 0, w, h, fill=col, outline="")
        self.create_rectangle(h / 2, 0, w - h / 2, h, fill=col, outline="")
        k = h - 6
        x = w - h + 3 if self.value else 3
        self.create_oval(x, 3, x + k, 3 + k, fill="#ffffff", outline="")


class App:
    def __init__(self, demo: bool):
        overlays.DPI = enable_dpi_awareness()
        self.d = overlays.DPI
        self.cfg = load_cfg()
        if demo:
            self.cfg["demo"] = True
        for k in ("locked", "scale", "fps"):
            self.cfg.pop(k, None)

        self.root = tk.Tk()
        self.root.title("iRacing Overlay")
        self.root.configure(bg=P_BG)
        self.root.geometry(f"{int(900 * self.d)}x{int(640 * self.d)}")
        self.root.minsize(int(860 * self.d), int(600 * self.d))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.dirty = False
        self.running = False
        self.edit = False
        self.hidden = False
        self.source = None
        self.preview = DemoSource()
        self.iracing_error = None
        self._make_source()
        self.hotkeys = Hotkeys()
        self._ticks = 0
        self.snap = Snapshot()
        self._next_snap = 0

        self.overlays = [cls(self.root, self.cfg, self.mark_dirty) for cls in
                         (StandingsOverlay, RelativeOverlay, InputsOverlay, RadarOverlay, ClockOverlay)]
        for ov in self.overlays:
            ov.peers = self.overlays
        self._build_panel()
        self.set_edit(False)
        self.tick()

    def mark_dirty(self):
        self.dirty = True

    # ----------------------------------------------------------------- źródło danych
    def _make_source(self):
        if self.source and self.source is not self.preview:
            self.source.close()
        if self.cfg.get("demo"):
            self.source = self.preview
            return
        try:
            from telemetry import IRacingSource
            self.source = IRacingSource()
            self.iracing_error = None
        except ImportError:
            self.source = None
            self.iracing_error = "Brak pyirsdk - uruchom: pip install pyirsdk"

    # ======================================================================= PANEL
    def F(self, size, bold=False):
        return (PFS if bold else PF, size)

    def _build_panel(self):
        r, d = self.root, self.d

        # ---------------- dolny pasek (pakowany pierwszy, żeby był zawsze widoczny)
        bar = tk.Frame(r, bg=P_TOP, height=int(58 * d))
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        tk.Frame(r, bg=P_LINE, height=1).pack(fill="x", side="bottom")
        self.count_lbl = tk.Label(bar, font=self.F(11, True), fg=P_FG, bg=P_TOP)
        self.count_lbl.pack(side="left", padx=(18, 12))
        seg = tk.Frame(bar, bg=P_LINE)
        seg.pack(side="left", pady=12)
        self.lock_btn = tk.Label(seg, text="🔒  Zablokuj", font=self.F(9, True), padx=12, pady=6, cursor="hand2")
        self.unlock_btn = tk.Label(seg, text="🔓  Edytuj", font=self.F(9, True), padx=12, pady=6, cursor="hand2")
        self.lock_btn.pack(side="left", padx=1, pady=1)
        self.unlock_btn.pack(side="left", padx=(0, 1), pady=1)
        self.lock_btn.bind("<Button-1>", lambda _e: self.set_edit(False))
        self.unlock_btn.bind("<Button-1>", lambda _e: self.set_edit(True))
        self.hide_btn = self._bar_btn(bar, "👁  Ukryj", lambda: self.set_hidden(not self.hidden))
        self._bar_btn(bar, "↺  Reset pozycji", self.reset_positions)
        self.start_btn = tk.Label(bar, font=self.F(10, True), padx=18, pady=7, cursor="hand2")
        self.start_btn.pack(side="right", padx=18, pady=11)
        self.start_btn.bind("<Button-1>", lambda _e: self.set_running(not self.running))

        # ---------------- menu boczne
        side = tk.Frame(r, bg=P_SIDE, width=int(200 * d))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = tk.Frame(side, bg=P_SIDE)
        logo.pack(fill="x", padx=18, pady=(22, 26))
        tk.Label(logo, text="RACE", font=("Bahnschrift SemiBold", 20), fg=P_FG, bg=P_SIDE).pack(side="left")
        tk.Label(logo, text="//", font=("Bahnschrift SemiBold", 20), fg=P_RED, bg=P_SIDE).pack(side="left")
        tk.Label(logo, text="LAB", font=("Bahnschrift Light", 20), fg=P_FG, bg=P_SIDE).pack(side="left")

        self.pages, self.nav = {}, {}
        content = tk.Frame(r, bg=P_BG)
        content.pack(side="left", fill="both", expand=True)
        self._build_hero(content)
        holder = tk.Frame(content, bg=P_BG)
        holder.pack(fill="both", expand=True, padx=22, pady=(4, 10))
        for key, label, icon, builder in (("overlays", "Overlaye", "◧", self._page_overlays),
                                          ("settings", "Ustawienia", "⚙", self._page_settings),
                                          ("help", "Skróty i pomoc", "⌨", self._page_help)):
            page = tk.Frame(holder, bg=P_BG)
            builder(page)
            self.pages[key] = page
            self.nav[key] = self._nav_item(side, f"{icon}   {label}", key)
        tk.Label(side, text=f"iRacing Overlay  v{VERSION}", font=self.F(8), fg="#55555c", bg=P_SIDE
                 ).pack(side="bottom", anchor="w", padx=18, pady=14)
        self.show_page("overlays")
        self._refresh_bar()

    def _nav_item(self, side, text, key):
        row = tk.Frame(side, bg=P_SIDE, cursor="hand2")
        row.pack(fill="x")
        mark = tk.Frame(row, bg=P_SIDE, width=int(4 * self.d))
        mark.pack(side="left", fill="y")
        lbl = tk.Label(row, text=text, font=self.F(11, True), fg=P_DIM, bg=P_SIDE, anchor="w", padx=16, pady=11)
        lbl.pack(side="left", fill="x", expand=True)
        for w in (row, lbl):
            w.bind("<Button-1>", lambda _e: self.show_page(key))
            w.bind("<Enter>", lambda _e: self._nav_paint(key, hover=True))
            w.bind("<Leave>", lambda _e: self._nav_paint(key))
        return row, mark, lbl

    def _nav_paint(self, key, hover=False):
        row, mark, lbl = self.nav[key]
        active = key == self.page
        bg = P_HOVER if (active or hover) else P_SIDE
        row.config(bg=bg)
        lbl.config(bg=bg, fg=P_FG if active else (P_FG if hover else P_DIM))
        mark.config(bg=P_RED if active else bg)

    def show_page(self, key):
        self.page = key
        for k, p in self.pages.items():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for k in self.nav:
            self._nav_paint(k)

    def _build_hero(self, parent):
        d = self.d
        hero = tk.Frame(parent, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        hero.pack(fill="x", padx=22, pady=(20, 12))
        tk.Frame(hero, bg=P_RED, width=int(4 * d)).pack(side="left", fill="y")
        left = tk.Frame(hero, bg=P_CARD)
        left.pack(side="left", fill="both", expand=True, padx=16, pady=12)
        self.status = tk.Label(left, text="", font=self.F(9, True), fg=P_DIM, bg=P_CARD, anchor="w")
        self.status.pack(fill="x")
        self.track_lbl = tk.Label(left, text="Brak sesji", font=self.F(15, True), fg=P_FG, bg=P_CARD, anchor="w")
        self.track_lbl.pack(fill="x", pady=(2, 0))
        self.session_lbl = tk.Label(left, text="Uruchom iRacing i wejdź do sesji", font=self.F(9), fg=P_DIM,
                                    bg=P_CARD, anchor="w")
        self.session_lbl.pack(fill="x")
        stats = tk.Frame(hero, bg=P_CARD)
        stats.pack(side="right", padx=16, pady=12)
        self.stat = {}
        for key, label in (("pos", "POZYCJA"), ("lic", "LICENCJA"), ("ir", "iRATING"), ("gain", "PROGNOZA iR")):
            box = tk.Frame(stats, bg="#141417", highlightbackground=P_LINE, highlightthickness=1)
            box.pack(side="left", padx=4)
            tk.Label(box, text=label, font=self.F(7, True), fg=P_DIM, bg="#141417").pack(anchor="w", padx=10,
                                                                                        pady=(6, 0))
            v = tk.Label(box, text="–", font=("Bahnschrift SemiBold", 17), fg=P_FG, bg="#141417", width=6,
                         anchor="w")
            v.pack(anchor="w", padx=10, pady=(0, 6))
            self.stat[key] = v

    def _card(self, parent):
        c = tk.Frame(parent, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        return c

    def _page_overlays(self, page):
        tk.Label(page, text="OVERLAYE", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(fill="x",
                                                                                                pady=(0, 8))
        grid = tk.Frame(page, bg=P_BG)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1, uniform="c")
        grid.columnconfigure(1, weight=1, uniform="c")
        for n, ov in enumerate(self.overlays):
            c = self._card(grid)
            c.grid(row=n // 2, column=n % 2, sticky="nsew", padx=(0 if n % 2 == 0 else 6, 6 if n % 2 == 0 else 0),
                   pady=(0, 10))
            top = tk.Frame(c, bg=P_CARD)
            top.pack(fill="x", padx=14, pady=(12, 0))
            tk.Label(top, text=ov.title.title() if ov.key != "clock" else "Zegar", font=self.F(12, True),
                     fg=P_FG, bg=P_CARD).pack(side="left")
            Switch(top, ov.ocfg["visible"], lambda v, o=ov: (o.set_visible(v), self._refresh_bar()),
                   P_CARD, self.d).pack(side="right")
            tk.Label(c, text=ov.desc, font=self.F(9), fg=P_DIM, bg=P_CARD, anchor="w", justify="left",
                     wraplength=int(300 * self.d)).pack(fill="x", padx=14, pady=(2, 6))
            row = tk.Frame(c, bg=P_CARD)
            row.pack(fill="x", padx=14, pady=(0, 12))
            tk.Label(row, text="Rozmiar", font=self.F(8), fg=P_DIM, bg=P_CARD).pack(side="left")
            sv = tk.DoubleVar(value=ov.ocfg["scale"])
            ov.scale_var = sv
            self._slider(row, sv, 0.5, 2.5, lambda val, o=ov: o.set_scale(float(val)))
            lbl = tk.Label(row, width=5, font=self.F(9, True), fg=P_FG, bg=P_CARD)
            lbl.pack(side="left")
            sv.trace_add("write", lambda *_, sv=sv, lbl=lbl: lbl.config(text=f"{int(sv.get() * 100)}%"))
            lbl.config(text=f"{int(sv.get() * 100)}%")

    def _page_settings(self, page):
        tk.Label(page, text="USTAWIENIA", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(fill="x",
                                                                                                  pady=(0, 8))
        st = self._card(page)
        st.pack(fill="x")
        row = tk.Frame(st, bg=P_CARD)
        row.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(row, text="Przezroczystość overlayów", font=self.F(10), fg=P_FG, bg=P_CARD, width=24,
                 anchor="w").pack(side="left")
        op = tk.DoubleVar(value=self.cfg["opacity"])

        def op_changed(_=None):
            self._set("opacity", round(op.get(), 2))
            for ov in self.overlays:
                ov.apply_style()
        self._slider(row, op, 0.3, 1.0, op_changed)
        self._spin(st, "Aut przed / za w Relative", "relative_rows", 1, 6)
        self._spin(st, "Wierszy na klasę w Standings", "standings_rows", 5, 40)
        self._switch_row(st, "Standings: tylko moja klasa", "standings_only_my_class")
        self._switch_row(st, "Radar: pokazuj tylko gdy ktoś jest blisko", "radar_auto_hide")
        self._switch_row(st, "Tryb demo (symulowany wyścig)", "demo", self._make_source)
        tk.Frame(st, bg=P_CARD, height=10).pack()

    def _page_help(self, page):
        tk.Label(page, text="SKRÓTY KLAWISZOWE", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(
            fill="x", pady=(0, 8))
        c = self._card(page)
        c.pack(fill="x")
        for keys, what in (("Ctrl + Shift + L", "Tryb edycji: przesuwanie i zmiana rozmiaru"),
                           ("Ctrl + Shift + H", "Ukryj / pokaż wszystkie overlaye"),
                           ("Kółko myszy", "Zmiana rozmiaru overlaya (w trybie edycji)"),
                           ("Róg overlaya", "Przeciągnij, żeby zmienić rozmiar (w trybie edycji)")):
            row = tk.Frame(c, bg=P_CARD)
            row.pack(fill="x", padx=14, pady=6)
            tk.Label(row, text=keys, font=("Bahnschrift SemiBold", 10), fg=P_FG, bg=P_LINE, padx=8, pady=3,
                     width=16).pack(side="left")
            tk.Label(row, text=what, font=self.F(10), fg=P_FG, bg=P_CARD, padx=12).pack(side="left")
        tk.Label(page, text="WSKAZÓWKI", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(
            fill="x", pady=(16, 8))
        c2 = self._card(page)
        c2.pack(fill="x")
        for tip in ("Ustaw iRacing w trybie okna bez ramki (borderless) - w pełnym ekranie overlaye są niewidoczne.",
                    "Kliknij Start Layouts, potem Edytuj i ułóż overlaye na ekranie. Pozycje zapisują się same.",
                    "Prognoza iRatingu liczona jest tylko w wyścigu, osobno dla każdej klasy.",
                    "Problemy? Szczegóły błędów są w pliku iRacingOverlay.log obok programu."):
            tk.Label(c2, text="•  " + tip, font=self.F(9), fg=P_FG, bg=P_CARD, anchor="w", justify="left",
                     wraplength=int(600 * self.d)).pack(fill="x", padx=14, pady=4)
        tk.Frame(c2, bg=P_CARD, height=6).pack()

    # --------------------------------------------------------------- kontrolki
    def _slider(self, parent, var, lo, hi, command):
        tk.Scale(parent, from_=lo, to=hi, resolution=0.01, orient="horizontal", variable=var, command=command,
                 showvalue=False, bg=P_CARD, troughcolor="#2c2c33", activebackground=P_RED, highlightthickness=0,
                 bd=0, sliderrelief="flat", sliderlength=int(18 * self.d), width=int(8 * self.d)
                 ).pack(side="left", fill="x", expand=True, padx=10)

    def _switch_row(self, parent, label, key, after=None):
        row = tk.Frame(parent, bg=P_CARD)
        row.pack(fill="x", padx=14, pady=5)
        tk.Label(row, text=label, font=self.F(10), fg=P_FG, bg=P_CARD).pack(side="left")

        def changed(v):
            self._set(key, v)
            if after:
                after()
        Switch(row, bool(self.cfg.get(key)), changed, P_CARD, self.d).pack(side="right")

    def _spin(self, parent, label, key, lo, hi):
        row = tk.Frame(parent, bg=P_CARD)
        row.pack(fill="x", padx=14, pady=5)
        tk.Label(row, text=label, font=self.F(10), fg=P_FG, bg=P_CARD).pack(side="left")
        var = tk.IntVar(value=self.cfg[key])

        def changed(*_):
            try:
                self._set(key, int(var.get()))
            except (tk.TclError, ValueError):
                pass
        var.trace_add("write", changed)
        tk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=4, font=("Bahnschrift SemiBold", 10), bg=P_LINE,
                   fg=P_FG, buttonbackground=P_LINE, relief="flat", insertbackground=P_FG,
                   justify="center").pack(side="right")

    def _bar_btn(self, bar, text, cmd):
        b = tk.Label(bar, text=text, font=self.F(9, True), fg=P_FG, bg=P_LINE, padx=12, pady=6, cursor="hand2")
        b.pack(side="left", padx=(8, 0), pady=12)
        b.bind("<Button-1>", lambda _e: cmd())
        b.bind("<Enter>", lambda _e: b.config(bg="#3a3a42"))
        b.bind("<Leave>", lambda _e: b.config(bg=P_LINE))
        return b

    def _refresh_bar(self):
        n = sum(1 for ov in self.overlays if ov.ocfg["visible"])
        self.count_lbl.config(text=f"◧  {n}")
        self.lock_btn.config(bg=P_TOP if self.edit else P_RED, fg=P_DIM if self.edit else "#ffffff")
        self.unlock_btn.config(bg=P_EDIT if self.edit else P_TOP, fg="#000000" if self.edit else P_DIM)
        self.hide_btn.config(text="👁  Pokaż" if self.hidden else "👁  Ukryj")
        self.start_btn.config(text="■   Stop Layouts" if self.running else "▶   Start Layouts",
                              bg=P_RED if self.running else "#2f2f36", fg="#ffffff")

    def _set(self, key, value):
        self.cfg[key] = value
        self.mark_dirty()

    # ------------------------------------------------------------------- akcje
    def set_running(self, v: bool):
        self.running = v
        if not v and self.edit:
            self.set_edit(False)
        for ov in self.overlays:
            ov.set_running(v)
        self._refresh_bar()

    def set_edit(self, v: bool):
        if v and not self.running:
            self.set_running(True)
        self.edit = v
        if v and self.hidden:
            self.set_hidden(False)
        for ov in self.overlays:
            ov.set_edit(v)
        self._refresh_bar()
        if not v:
            self.mark_dirty()

    def set_hidden(self, v: bool):
        self.hidden = v
        for ov in self.overlays:
            ov.set_hidden_all(v)
        self._refresh_bar()

    def reset_positions(self):
        for ov in self.overlays:
            ov.reset_position()

    # -------------------------------------------------------------------- pętla
    def tick(self):
        self._ticks += 1
        for hk in self.hotkeys.poll():
            if hk == "edit":
                self.set_edit(not self.edit)
            elif hk == "hide":
                self.set_hidden(not self.hidden)

        if self._ticks >= self._next_snap:
            try:
                self.snap = self.source.read() if self.source else Snapshot()
            except Exception as e:
                overlays.log_error("odczyt telemetrii", e)
                self.snap = Snapshot()
            self._next_snap = self._ticks + (3 if self.snap.connected else 30)
        snap = self.snap
        if self._ticks % 15 == 0:
            self._update_status(snap)

        active = self.running and not self.hidden
        if active:
            preview = self.edit and not snap.connected
            draw = self.preview.read() if preview and self._ticks % 3 == 0 else (snap if not preview else None)
            if preview and draw is None:
                draw = getattr(self, "_preview_snap", None) or self.preview.read()
            if preview:
                self._preview_snap = draw
            fast = None
            for ov in self.overlays:
                if not ov.ocfg["visible"] or self._ticks % ov.every:
                    continue
                if ov.fast:
                    if fast is None:
                        try:
                            fast = self.preview.read_fast() if preview else (
                                self.source.read_fast() if self.source else FastData())
                        except Exception as e:
                            overlays.log_error("odczyt inputów", e)
                            fast = FastData()
                    ov.safe_update(fast)
                else:
                    ov.safe_update(draw)

        if self._ticks % 60 == 0 and not self.edit:
            for ov in self.overlays:
                ov.keep_on_top()
        if self.dirty and self._ticks % 30 == 0:
            save_cfg(self.cfg)
            self.dirty = False

        self.root.after(33 if active else 100, self.tick)

    def _update_status(self, snap):
        if self.iracing_error and not self.cfg.get("demo"):
            self.status.config(text="● BŁĄD", fg=P_RED)
            self.session_lbl.config(text=self.iracing_error)
            return
        if not snap.connected:
            self.status.config(text="○  NIEPOŁĄCZONO", fg=P_DIM)
            self.track_lbl.config(text="Czekam na iRacing")
            self.session_lbl.config(text="Uruchom iRacing i wejdź do sesji")
            for v in self.stat.values():
                v.config(text="–", fg=P_FG)
            return
        self.status.config(text=f"●  POŁĄCZONO · {snap.source.upper()}", fg="#3ddc84")
        self.track_lbl.config(text=snap.track_name or "—")
        sess = snap.session_type or "—"
        if 0 <= snap.time_left < 86400:
            sess += f"   ·   do końca {overlays.fmt_session_time(snap.time_left)}"
        me = snap.player
        if me:
            sess += f"   ·   SOF {snap.class_sof.get(me.class_id, '-')}"
        self.session_lbl.config(text=sess)
        if me:
            self.stat["pos"].config(text=f"P{me.class_pos}")
            self.stat["lic"].config(text=overlays.short_lic(me.lic), fg=overlays._lighten(lic_color(me.lic), 0.35))
            self.stat["ir"].config(text=str(me.irating))
            if me.ir_delta is not None:
                dd = int(round(me.ir_delta))
                self.stat["gain"].config(text=f"{dd:+d}", fg="#3ddc84" if dd > 0 else (P_RED if dd < 0 else P_FG))
            else:
                self.stat["gain"].config(text="–", fg=P_DIM)

    def quit(self):
        save_cfg(self.cfg)
        if self.source and self.source is not self.preview:
            self.source.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App(demo="--demo" in sys.argv).run()
