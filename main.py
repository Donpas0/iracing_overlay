"""
iRacing Overlay - Relative + Standings + prognoza iRatingu.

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
from overlays import RelativeOverlay, StandingsOverlay, IS_WIN
from telemetry import DemoSource, Snapshot

if getattr(sys, "frozen", False):  # uruchomione jako .exe (PyInstaller)
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")
overlays.LOG_PATH = os.path.join(HERE, "iRacingOverlay.log")

# kolory panelu (styl RaceLab)
P_BG, P_TOP, P_CARD, P_LINE = "#121214", "#0a0a0b", "#1a1a1d", "#2a2a2f"
P_FG, P_DIM, P_RED, P_EDIT = "#f0f0f0", "#8a8a92", "#e10600", "#00d1ff"
PF = "Segoe UI"

DEFAULT_CFG = {
    "opacity": 0.92,
    "fps": 10,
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
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


class App:
    def __init__(self, demo: bool):
        overlays.DPI = enable_dpi_awareness()
        self.cfg = load_cfg()
        if demo:
            self.cfg["demo"] = True
        self.cfg.pop("locked", None)
        self.cfg.pop("scale", None)

        self.root = tk.Tk()
        self.root.title("iRacing Overlay")
        self.root.resizable(False, False)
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

        self.overlays = [RelativeOverlay(self.root, self.cfg, self.mark_dirty),
                         StandingsOverlay(self.root, self.cfg, self.mark_dirty)]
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

    # --------------------------------------------------------------------- panel (styl RaceLab)
    def _build_panel(self):
        r = self.root
        r.configure(bg=P_BG)
        d = overlays.DPI
        r.geometry(f"{int(560 * d)}x{int(780 * d)}")
        F = lambda size, w="normal": (PF, size, w)

        # nagłówek
        top = tk.Frame(r, bg=P_TOP, height=int(64 * d))
        top.pack(fill="x")
        top.pack_propagate(False)
        tk.Frame(top, bg=P_RED, width=6).pack(side="left", fill="y")
        tk.Label(top, text="RACE OVERLAY", font=F(18, "bold"), fg=P_FG, bg=P_TOP).pack(side="left", padx=14)
        tk.Label(top, text="iRacing", font=F(9), fg=P_DIM, bg=P_TOP).pack(side="left", pady=(10, 0))
        tk.Frame(r, bg=P_RED, height=2).pack(fill="x")

        body = tk.Frame(r, bg=P_BG)
        body.pack(fill="both", expand=True, padx=16, pady=8)

        # kierowca / sesja
        self._section(body, "SESJA")
        card = tk.Frame(body, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        card.pack(fill="x", pady=(0, 10))
        self.status = tk.Label(card, text="○ Czekam na iRacing…", font=F(10, "bold"), fg=P_DIM, bg=P_CARD, anchor="w")
        self.status.pack(fill="x", padx=12, pady=(10, 2))
        self.driver = tk.Label(card, text="", font=F(9), fg=P_FG, bg=P_CARD, anchor="w")
        self.driver.pack(fill="x", padx=12, pady=(0, 10))

        # overlaye
        self._section(body, "OVERLAYE")
        for ov in self.overlays:
            c = tk.Frame(body, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
            c.pack(fill="x", pady=(0, 6))
            row = tk.Frame(c, bg=P_CARD)
            row.pack(fill="x", padx=12, pady=(8, 0))
            tk.Label(row, text=ov.title.title(), font=F(11, "bold"), fg=P_FG, bg=P_CARD).pack(side="left")
            tog = tk.Label(row, font=F(8, "bold"), padx=10, pady=2, cursor="hand2")
            tog.pack(side="right")

            def paint(tog=tog, ov=ov):
                on = ov.ocfg["visible"]
                tog.config(text="WŁĄCZONY" if on else "WYŁĄCZONY", bg=P_RED if on else P_LINE,
                           fg="#ffffff" if on else P_DIM)
            tog.bind("<Button-1>", lambda _e, ov=ov, paint=paint: (ov.set_visible(not ov.ocfg["visible"]), paint()))
            paint()

            row2 = tk.Frame(c, bg=P_CARD)
            row2.pack(fill="x", padx=12, pady=(0, 8))
            tk.Label(row2, text="Rozmiar", font=F(8), fg=P_DIM, bg=P_CARD).pack(side="left")
            sv = tk.DoubleVar(value=ov.ocfg["scale"])
            ov.scale_var = sv
            lbl = tk.Label(row2, width=5, font=F(8, "bold"), fg=P_FG, bg=P_CARD)
            self._slider(row2, sv, 0.5, 2.5, lambda val, o=ov: o.set_scale(float(val)))
            lbl.pack(side="left")
            sv.trace_add("write", lambda *_, sv=sv, lbl=lbl: lbl.config(text=f"{int(sv.get() * 100)}%"))
            lbl.config(text=f"{int(sv.get() * 100)}%")

        # ustawienia
        self._section(body, "USTAWIENIA")
        st = tk.Frame(body, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        st.pack(fill="x")
        row = tk.Frame(st, bg=P_CARD)
        row.pack(fill="x", padx=12, pady=(8, 2))
        tk.Label(row, text="Przezroczystość", font=F(9), fg=P_FG, bg=P_CARD, width=16, anchor="w").pack(side="left")
        op = tk.DoubleVar(value=self.cfg["opacity"])

        def op_changed(_=None):
            self._set("opacity", round(op.get(), 2))
            for ov in self.overlays:
                ov.apply_style()
        self._slider(row, op, 0.3, 1.0, op_changed)
        self._spin(st, "Aut przed / za (Relative)", "relative_rows", 1, 6)
        self._spin(st, "Wierszy na klasę (Standings)", "standings_rows", 5, 40)
        self._check(st, "Standings: tylko moja klasa", "standings_only_my_class")
        self._check(st, "Tryb demo (symulowany wyścig)", "demo", self._make_source)
        tk.Frame(st, bg=P_CARD, height=6).pack()

        # dolny pasek jak w RaceLab: licznik | kłódki | akcje
        bar = tk.Frame(r, bg=P_TOP, height=int(54 * d))
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        tk.Frame(r, bg=P_LINE, height=1).pack(fill="x", side="bottom")
        self.count_lbl = tk.Label(bar, font=F(10, "bold"), fg=P_FG, bg=P_TOP)
        self.count_lbl.pack(side="left", padx=(16, 10))
        seg = tk.Frame(bar, bg=P_LINE)
        seg.pack(side="left", pady=10)
        self.lock_btn = tk.Label(seg, text="🔒  Zablokuj", font=F(9, "bold"), padx=10, pady=6, cursor="hand2")
        self.unlock_btn = tk.Label(seg, text="🔓  Edytuj", font=F(9, "bold"), padx=10, pady=6, cursor="hand2")
        self.lock_btn.pack(side="left", padx=1, pady=1)
        self.unlock_btn.pack(side="left", padx=(0, 1), pady=1)
        self.lock_btn.bind("<Button-1>", lambda _e: self.set_edit(False))
        self.unlock_btn.bind("<Button-1>", lambda _e: self.set_edit(True))
        self.start_btn = tk.Label(bar, font=F(10, "bold"), padx=14, pady=6, cursor="hand2")
        self.start_btn.pack(side="right", padx=16, pady=10)
        self.start_btn.bind("<Button-1>", lambda _e: self.set_running(not self.running))
        self.hide_btn = self._bar_btn(bar, "👁  Ukryj", lambda: self.set_hidden(not self.hidden))
        self._bar_btn(bar, "↺  Reset", self.reset_positions)
        tk.Label(r, text="Ctrl+Shift+L  edycja      Ctrl+Shift+H  ukryj / pokaż", font=F(8),
                 fg=P_DIM, bg=P_BG).pack(side="bottom", pady=(0, 6))
        self._refresh_bar()

    def _section(self, parent, text):
        tk.Label(parent, text=text, font=(PF, 9, "bold"), fg=P_DIM, bg=P_BG, anchor="w").pack(fill="x", pady=(6, 4))

    def _slider(self, parent, var, lo, hi, command):
        tk.Scale(parent, from_=lo, to=hi, resolution=0.01, orient="horizontal", variable=var, command=command,
                 showvalue=False, bg=P_CARD, troughcolor=P_LINE, activebackground=P_RED, highlightthickness=0,
                 bd=0, sliderrelief="flat", sliderlength=16, width=8).pack(side="left", fill="x", expand=True, padx=8)

    def _check(self, parent, label, key, after=None):
        var = tk.BooleanVar(value=bool(self.cfg.get(key)))

        def changed():
            self._set(key, var.get())
            if after:
                after()
        tk.Checkbutton(parent, text=label, variable=var, command=changed, font=(PF, 9), fg=P_FG, bg=P_CARD,
                       selectcolor=P_BG, activebackground=P_CARD, activeforeground=P_FG, bd=0,
                       highlightthickness=0, anchor="w").pack(fill="x", padx=8, pady=1)

    def _bar_btn(self, bar, text, cmd):
        b = tk.Label(bar, text=text, font=(PF, 9, "bold"), fg=P_FG, bg=P_LINE, padx=10, pady=6, cursor="hand2")
        b.pack(side="left", padx=(8, 0), pady=10)
        b.bind("<Button-1>", lambda _e: cmd())
        return b

    def _refresh_bar(self):
        n = sum(1 for ov in self.overlays if ov.ocfg["visible"])
        self.count_lbl.config(text=f"◧ {n}")
        self.lock_btn.config(bg=P_TOP if self.edit else P_RED, fg=P_DIM if self.edit else "#ffffff")
        self.unlock_btn.config(bg=P_EDIT if self.edit else P_TOP, fg="#000000" if self.edit else P_DIM)
        self.hide_btn.config(text="👁  Pokaż" if self.hidden else "👁  Ukryj")
        self.start_btn.config(text="■  Stop Layouts" if self.running else "▶  Start Layouts",
                              bg=P_RED if self.running else P_LINE, fg="#ffffff")

    def _set(self, key, value):
        self.cfg[key] = value
        self.mark_dirty()

    def _spin(self, parent, label, key, lo, hi):
        row = tk.Frame(parent, bg=P_CARD)
        row.pack(fill="x", padx=12, pady=2)
        tk.Label(row, text=label, font=(PF, 9), fg=P_FG, bg=P_CARD).pack(side="left")
        var = tk.IntVar(value=self.cfg[key])

        def changed(*_):
            try:
                self._set(key, int(var.get()))
            except (tk.TclError, ValueError):
                pass
        var.trace_add("write", changed)
        tk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=4, font=(PF, 9), bg=P_LINE, fg=P_FG,
                   buttonbackground=P_LINE, relief="flat", insertbackground=P_FG).pack(side="right")

    # ------------------------------------------------------------------- akcje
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

    def set_running(self, v: bool):
        self.running = v
        if not v and self.edit:
            self.set_edit(False)
        for ov in self.overlays:
            ov.set_running(v)
        self._refresh_bar()

    def set_hidden(self, v: bool):
        self.hidden = v
        for ov in self.overlays:
            ov.set_hidden_all(v)
        self._refresh_bar()

    def reset_positions(self):
        for ov in self.overlays:
            ov.reset_position()

    def tick(self):
        self._ticks += 1
        for hk in self.hotkeys.poll():
            if hk == "edit":
                self.set_edit(not self.edit)
            elif hk == "hide":
                self.set_hidden(not self.hidden)

        try:
            snap = self.source.read() if self.source else Snapshot()
        except Exception as e:  # nie wywracaj UI na błędzie odczytu
            print("Błąd odczytu telemetrii:", e)
            snap = Snapshot()

        if self._ticks % 3 == 0:
            self._update_status(snap)

        # w trybie edycji bez iRacinga pokaż dane demo, żeby było widać pełny rozmiar
        draw = snap if (snap.connected or not self.edit) else self.preview.read()
        for ov in self.overlays:
            if self.running and ov.ocfg["visible"] and not self.hidden:
                ov.safe_update(draw)

        if self._ticks % 20 == 0:
            for ov in self.overlays:
                if not self.edit:
                    ov.keep_on_top()
        if self.dirty and self._ticks % 5 == 0:
            save_cfg(self.cfg)
            self.dirty = False

        delay = int(1000 / max(1, int(self.cfg.get("fps", 10))))
        if not draw.connected:
            delay = 250  # i tak sprawdzaj skróty klawiszowe
        self.root.after(delay, self.tick)

    def _update_status(self, snap):
        if self.iracing_error and not self.cfg.get("demo"):
            self.status.config(text=self.iracing_error, fg=P_RED)
            self.driver.config(text="")
        elif snap.connected:
            self.status.config(text=f"● {snap.source.upper()}  ·  {snap.session_type or '-'}  ·  {snap.track_name}",
                               fg="#3ddc84")
            me = snap.player
            if me:
                txt = f"P{me.class_pos} w klasie {me.class_name}   ·   Licencja {me.lic}   ·   iR {me.irating}"
                if me.ir_delta is not None:
                    d = int(round(me.ir_delta))
                    txt += f"   ·   prognoza {d:+d}"
                self.driver.config(text=txt)
        else:
            self.status.config(text="○ Czekam na iRacing (uruchom sesję)…", fg=P_DIM)
            self.driver.config(text="")

    def quit(self):
        save_cfg(self.cfg)
        if self.source and self.source is not self.preview:
            self.source.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App(demo="--demo" in sys.argv).run()
