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
from tkinter import ttk

from overlays import RelativeOverlay, StandingsOverlay, IS_WIN
from telemetry import DemoSource, Snapshot

if getattr(sys, "frozen", False):  # uruchomione jako .exe (PyInstaller)
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")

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


class App:
    def __init__(self, demo: bool):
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

    # --------------------------------------------------------------------- panel
    def _build_panel(self):
        r = self.root
        pad = {"padx": 12, "pady": 4}
        ttk.Label(r, text="iRacing Overlay", font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=12, pady=(12, 0))
        self.status = ttk.Label(r, text="…", foreground="#888")
        self.status.pack(anchor="w", **pad)

        style = ttk.Style()
        style.configure("Edit.TButton", font=("Segoe UI", 10, "bold"), padding=8)
        self.edit_btn = ttk.Button(r, style="Edit.TButton", command=lambda: self.set_edit(not self.edit))
        self.edit_btn.pack(fill="x", padx=12, pady=(6, 2))
        ttk.Label(r, text="Ctrl+Shift+L - edycja  ·  Ctrl+Shift+H - ukryj wszystko",
                  foreground="#888").pack(anchor="w", padx=12)

        box = ttk.LabelFrame(r, text="Overlaye  (widoczny · rozmiar)")
        box.pack(fill="x", **pad)
        for ov in self.overlays:
            row = ttk.Frame(box)
            row.pack(fill="x", padx=8, pady=3)
            v = tk.BooleanVar(value=ov.ocfg["visible"])
            ttk.Checkbutton(row, text=ov.title.title(), variable=v, width=11,
                            command=lambda o=ov, v=v: o.set_visible(v.get())).pack(side="left")
            sv = tk.DoubleVar(value=ov.ocfg["scale"])
            ov.scale_var = sv
            ttk.Scale(row, from_=0.5, to=2.5, variable=sv,
                      command=lambda val, o=ov: o.set_scale(float(val))).pack(side="left", fill="x", expand=True)
            lbl = ttk.Label(row, width=5)
            lbl.pack(side="left")
            sv.trace_add("write", lambda *_, sv=sv, lbl=lbl: lbl.config(text=f"{int(sv.get() * 100)}%"))
            lbl.config(text=f"{int(sv.get() * 100)}%")

        self.only_class = tk.BooleanVar(value=self.cfg.get("standings_only_my_class", False))
        ttk.Checkbutton(box, text="Standings: tylko moja klasa", variable=self.only_class,
                        command=lambda: self._set("standings_only_my_class", self.only_class.get())
                        ).pack(anchor="w", padx=8, pady=2)

        opts = ttk.LabelFrame(r, text="Wygląd")
        opts.pack(fill="x", **pad)
        row = ttk.Frame(opts)
        row.pack(fill="x", padx=8, pady=2)
        ttk.Label(row, text="Przezroczystość", width=16).pack(side="left")
        op = tk.DoubleVar(value=self.cfg["opacity"])

        def op_changed(_=None):
            self._set("opacity", round(op.get(), 2))
            for ov in self.overlays:
                ov.apply_style()
        ttk.Scale(row, from_=0.3, to=1.0, variable=op, command=op_changed).pack(side="left", fill="x", expand=True)
        self._spin(opts, "Aut przed/za (Relative)", "relative_rows", 1, 6)
        self._spin(opts, "Wierszy na klasę (Standings)", "standings_rows", 5, 40)

        bottom = ttk.Frame(r)
        bottom.pack(fill="x", **pad)
        ttk.Button(bottom, text="Resetuj pozycje", command=self.reset_positions).pack(side="left")
        self.demo_var = tk.BooleanVar(value=self.cfg.get("demo", False))
        ttk.Checkbutton(bottom, text="Tryb demo", variable=self.demo_var,
                        command=self.toggle_demo).pack(side="right")
        ttk.Label(r, text="W trybie edycji bez iRacinga overlaye pokazują dane demo.",
                  foreground="#888").pack(anchor="w", padx=12, pady=(0, 10))

    def _set(self, key, value):
        self.cfg[key] = value
        self.mark_dirty()

    def _spin(self, parent, label, key, lo, hi):
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=8, pady=2)
        ttk.Label(row, text=label).pack(side="left")
        var = tk.IntVar(value=self.cfg[key])

        def changed(*_):
            try:
                self._set(key, int(var.get()))
            except (tk.TclError, ValueError):
                pass
        var.trace_add("write", changed)
        ttk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=5).pack(side="right")

    # ------------------------------------------------------------------- akcje
    def set_edit(self, v: bool):
        self.edit = v
        if v and self.hidden:
            self.set_hidden(False)
        for ov in self.overlays:
            ov.set_edit(v)
        self.edit_btn.config(text="✔  Zakończ edycję (zablokuj overlaye)" if v
                             else "✥  Ustaw pozycje i rozmiar overlayów")
        if not v:
            self.mark_dirty()

    def set_hidden(self, v: bool):
        self.hidden = v
        for ov in self.overlays:
            ov.set_hidden_all(v)

    def reset_positions(self):
        for ov in self.overlays:
            ov.reset_position()

    def toggle_demo(self):
        self._set("demo", self.demo_var.get())
        self._make_source()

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

        if self.iracing_error and not self.cfg.get("demo"):
            self.status.config(text=self.iracing_error, foreground="#c0392b")
        elif snap.connected:
            me = snap.player
            txt = f"● {snap.source} · {snap.session_type or '-'}"
            if me:
                txt += f" · P{me.class_pos} · iR {me.irating}"
            self.status.config(text=txt, foreground="#27ae60")
        else:
            self.status.config(text="○ Czekam na iRacing (uruchom sesję)…", foreground="#888")

        # w trybie edycji bez iRacinga pokaż dane demo, żeby było widać pełny rozmiar
        draw = snap if (snap.connected or not self.edit) else self.preview.read()
        for ov in self.overlays:
            if ov.ocfg["visible"] and not self.hidden:
                try:
                    ov.update(draw)
                except Exception as e:
                    print(f"Błąd rysowania {ov.key}:", e)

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

    def quit(self):
        save_cfg(self.cfg)
        if self.source and self.source is not self.preview:
            self.source.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App(demo="--demo" in sys.argv).run()
