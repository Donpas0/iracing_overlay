"""
Gridline - race overlays for iRacing: Standings, Relative, Inputs, Radar, Clock, telemetry + iRating prediction.

Hotkeys (work while the sim is focused):
  Ctrl+Shift+L  - edit mode: move / resize overlays
  Ctrl+Shift+H  - hide / show all overlays

Uruchom:  python main.py   (albo Gridline.exe)
          python main.py --demo
"""
from __future__ import annotations

import datetime
import json
import os
import sys
import threading
import time
import tkinter as tk

import overlays
from overlays import RelativeOverlay, StandingsOverlay, IS_WIN, lic_color
from telemetry import DemoSource, Snapshot, FastData
from widgets import InputsOverlay, RadarOverlay, ClockOverlay
from history import History, CATEGORIES, demo_races, demo_licenses
from obs import ObsServer
import teledata
from analysis import TelemetryPage
import brand
import render
from ui_fx import Animator, Toast, hover_fade, lerp_color, ease_out, ease_in_out, pointer_inside
from fx_menu import Lightning, Splash, Banner, scan_wipe, stagger_flash, wipe_transition
from PIL import ImageTk
import webbrowser

if getattr(sys, "frozen", False):  # uruchomione jako .exe (PyInstaller)
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))


def _data_dir() -> str:
    """Settings folder shared by every version of the .exe: %APPDATA%\\Gridline.
    Data from older versions (%APPDATA%\\iRacingOverlay or next to the .exe) is copied over once."""
    import shutil
    base = os.environ.get("APPDATA") if sys.platform.startswith("win") else os.path.expanduser("~/.config")
    if not base:
        return HERE
    d = os.path.join(base, "Gridline")
    try:
        if not os.path.exists(d):
            old = os.path.join(base, "iRacingOverlay")
            if os.path.isdir(old):
                shutil.copytree(old, d)
            else:
                os.makedirs(d, exist_ok=True)
                for name in ("config.json", "history.json"):
                    src = os.path.join(HERE, name)
                    if os.path.exists(src):
                        shutil.copy2(src, os.path.join(d, name))
        return d
    except OSError:
        return HERE


DATA_DIR = _data_dir()
CFG_PATH = os.path.join(DATA_DIR, "config.json")
overlays.LOG_PATH = os.path.join(DATA_DIR, "Gridline.log")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")

VERSION = "4.0"

# kolory panelu (styl RaceLab)
P_BG, P_TOP, P_CARD, P_LINE = "#111113", "#0a0a0b", "#19191c", "#2a2a30"
P_SIDE, P_HOVER, P_CARD_HI = "#0d0d0f", "#1d1d21", "#202025"
P_FG, P_DIM, P_RED, P_EDIT = "#f0f0f0", "#8a8a92", "#e10600", "#00d1ff"
PF = "Segoe UI"
PAGE_SUB = {
    "main": "Your licenses and latest races at a glance",
    "overlays": "Your licenses, live session and the overlays you show on screen",
    "races": "Saved automatically when you take the checkered flag with Gridline running",
    "telemetry": "Compare your laps: speed, throttle, brake, steering and time delta, corner by corner",
    "obs": "Add your overlays to OBS as browser sources with a transparent background",
    "settings": "Tune how the overlays look and behave",
    "help": "Hotkeys and tips for the best setup",
}
PFS = "Segoe UI Semibold"

DEFAULT_CFG = {
    "opacity": 0.92,
    "radar_auto_hide": True,
    "hide_in_quali": True,
    "autostart_layouts": False,
    "record_telemetry": True,
    "inputs_delta": True,
    "intro_animation": True,
    "menu_effects": True,
    "delta_ref": "session",
    "obs_enabled": True,
    "obs_port": 8186,
    "obs_lan": False,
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
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CFG_PATH)
    except OSError as e:
        overlays.log_error("zapis config.json", e)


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
    """Animated ON/OFF switch."""

    def __init__(self, parent, value: bool, command, bg, d=1.0, anim=None):
        self.w, self.h = int(42 * d), int(22 * d)
        super().__init__(parent, width=self.w, height=self.h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.value, self.command, self.anim = value, command, anim
        self.pos = 1.0 if value else 0.0
        self.bind("<Button-1>", self._toggle)
        self.draw()

    def _toggle(self, _e=None):
        self.value = not self.value
        start, end = self.pos, (1.0 if self.value else 0.0)
        if self.anim:
            def step(t):
                self.pos = start + (end - start) * t
                self.draw()
            self.anim.run(("switch", id(self)), 160, step)
        else:
            self.pos = end
            self.draw()
        self.command(self.value)

    def draw(self):
        self.delete("all")
        w, h = self.w, self.h
        col = lerp_color("#3a3a41", P_RED, self.pos)
        self.create_oval(0, 0, h, h, fill=col, outline="")
        self.create_oval(w - h, 0, w, h, fill=col, outline="")
        self.create_rectangle(h / 2, 0, w - h / 2, h, fill=col, outline="")
        k = h - 6
        x = 3 + (w - h) * self.pos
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
        if not self.cfg.get("delta_ref_v2"):  # new default: fastest lap of the current session
            self.cfg["delta_ref"] = "session"
            self.cfg["delta_ref_v2"] = True

        self.root = tk.Tk()
        self.root.title(f"{brand.APP_NAME} - {brand.APP_TAGLINE}")
        self.anim = Animator(self.root)
        try:
            self._icon = ImageTk.PhotoImage(brand.mark(64))
            self.root.iconphoto(True, self._icon)
        except Exception:
            pass
        try:
            self.root.attributes("-alpha", 0.0)  # fade in once the panel is built
        except tk.TclError:
            pass
        self.root.configure(bg=P_BG)
        self.root.geometry(f"{int(1040 * self.d)}x{int(740 * self.d)}")
        self.root.minsize(int(940 * self.d), int(660 * self.d))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.dirty = False
        self.running = False
        self.edit = False
        self.hidden = False
        self.source = None
        self.preview = DemoSource()
        self.iracing_error = None
        self._make_source()
        self._apply_delta_ref()
        self.hotkeys = Hotkeys()
        self._ticks = 0
        self.snap = Snapshot()
        self.preview_snap = Snapshot()
        self.history = History(HISTORY_PATH)
        self.tel_dir = os.path.join(DATA_DIR, "telemetry")
        self.recorder = teledata.Recorder(
            lambda: None if self.cfg.get("demo") else self.source, lambda: self.snap, self.tel_dir,
            lambda: bool(self.cfg.get("record_telemetry", True)))
        self.recorder.start()
        self._races_shown = None
        self._races_known = None

        self.overlays = [cls(self.root, self.cfg, self.mark_dirty) for cls in
                         (StandingsOverlay, RelativeOverlay, InputsOverlay, RadarOverlay, ClockOverlay)]
        for ov in self.overlays:
            ov.peers = self.overlays
        self.obs = ObsServer(lambda: self.overlays,
                             lambda: (self.root.winfo_screenwidth(), self.root.winfo_screenheight()),
                             int(self.cfg.get("obs_port", 8186)), bool(self.cfg.get("obs_lan")))
        if self.cfg.get("obs_enabled", True):
            self.obs.start()
        self._build_panel()
        self.set_edit(False)
        self.alive = True
        threading.Thread(target=self._worker, daemon=True).start()
        self.root.after(60, lambda: self.anim.run("win-fade", 320,
                                                  lambda k: self.root.attributes("-alpha", k)))
        self.splash = None
        if self.cfg.get("intro_animation", True):
            try:
                self.splash = Splash(self.root, self.anim, self.d, VERSION)
            except Exception as e:  # never let eye-candy stop the app
                overlays.log_error("intro", e)
                self.splash = None
        try:
            self.lightning = Lightning(
                self.root, lambda: [self.side, self.side, self.content, self.pages.get(self.page)], self.d,
                intensity=0.7, enabled=self._fx_allowed)
        except Exception as e:
            overlays.log_error("lightning", e)
        if self.cfg.get("autostart_layouts"):
            self.set_running(True)
        self.tick()

    def mark_dirty(self, save_now=False):
        self.dirty = True
        if save_now:
            save_cfg(self.cfg)
            self.dirty = False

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
            self.source.delta_ref = self.cfg.get("delta_ref", "session")
            self.iracing_error = None
        except ImportError:
            self.source = None
            self.iracing_error = "pyirsdk missing - run: pip install pyirsdk"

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
        self.lock_btn = tk.Label(seg, text="🔒  Lock", font=self.F(9, True), padx=12, pady=6, cursor="hand2")
        self.unlock_btn = tk.Label(seg, text="🔓  Edit", font=self.F(9, True), padx=12, pady=6, cursor="hand2")
        self.lock_btn.pack(side="left", padx=1, pady=1)
        self.unlock_btn.pack(side="left", padx=(0, 1), pady=1)
        self.lock_btn.bind("<Button-1>", lambda _e: self.set_edit(False))
        self.unlock_btn.bind("<Button-1>", lambda _e: self.set_edit(True))
        self.hide_btn = self._bar_btn(bar, "👁  Hide", lambda: self.set_hidden(not self.hidden))
        self._bar_btn(bar, "↺  Reset positions", self.reset_positions)
        self.start_btn = tk.Label(bar, font=self.F(10, True), padx=18, pady=7, cursor="hand2")
        self.start_btn.pack(side="right", padx=18, pady=11)
        self.start_btn.bind("<Button-1>", lambda _e: self.set_running(not self.running))

        # ---------------- menu boczne
        side = tk.Canvas(r, bg=P_SIDE, width=int(200 * d), highlightthickness=0, bd=0)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.side = side
        lh = int(32 * d)
        self._logo = ImageTk.PhotoImage(brand.logo(lh, render._load("num_bold", int(24 * d)),
                                                   render._load("light", int(24 * d))))
        tk.Label(side, image=self._logo, bg=P_SIDE).pack(anchor="w", padx=18, pady=(24, 4))
        tk.Label(side, text=brand.APP_TAGLINE.upper(), font=self.F(7, True), fg="#55555c", bg=P_SIDE).pack(
            anchor="w", padx=20, pady=(0, 22))
        self.nav_box = tk.Frame(side, bg=P_SIDE)
        self.nav_box.pack(fill="x")
        self.nav_ind = tk.Frame(self.nav_box, bg=P_RED, width=int(4 * d))

        self.pages, self.nav, self.page_meta = {}, {}, {}
        self.page_order, self._cards, self._building = [], {}, None
        self.page = None
        content = tk.Canvas(r, bg=P_BG, highlightthickness=0, bd=0)
        content.pack(side="left", fill="both", expand=True)
        self.content = content
        # page header (title + subtitle)
        ph = tk.Frame(content, bg=P_BG)
        ph.pack(fill="x", padx=22, pady=(18, 0))
        self.page_title = tk.Label(ph, text="", font=self.F(18, True), fg=P_FG, bg=P_BG, anchor="w")
        self.page_title.pack(fill="x")
        self.page_sub = tk.Label(ph, text="", font=self.F(9), fg=P_DIM, bg=P_BG, anchor="w")
        self.page_sub.pack(fill="x")
        holder = tk.Canvas(content, bg=P_BG, highlightthickness=0, bd=0)
        holder.pack(fill="both", expand=True, padx=22, pady=(4, 10))
        self.holder = holder
        for key, label, icon, builder in (("main", "Main", "⌂", self._page_main),
                                          ("overlays", "Overlays", "◧", self._page_overlays),
                                          ("races", "Recent races", "⚑", self._page_races),
                                          ("telemetry", "Telemetry", "∿", self._page_telemetry),
                                          ("obs", "OBS / Stream", "⦿", self._page_obs),
                                          ("settings", "Settings", "⚙", self._page_settings),
                                          ("help", "Hotkeys & help", "⌨", self._page_help)):
            page = tk.Canvas(holder, bg=P_BG, highlightthickness=0, bd=0)
            self._building = key
            builder(page)
            self._building = None
            page.place_forget()
            self.page_order.append(key)
            self.pages[key] = page
            self.nav[key] = self._nav_item(self.nav_box, f"{icon}   {label}", key)
            self.page_meta[key] = (label, PAGE_SUB.get(key, ""))
        foot = tk.Frame(side, bg=P_SIDE)
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        tk.Label(foot, text=f"{brand.APP_NAME}  v{VERSION}", font=self.F(8, True), fg="#6a6a72", bg=P_SIDE).pack(
            anchor="w")
        tk.Label(foot, text="Not affiliated with iRacing.com", font=self.F(7), fg="#46464d", bg=P_SIDE).pack(
            anchor="w")
        self.toast = Toast(content, self.anim, d, font=self.F(10, True))
        self.show_page("main")
        self._refresh_bar()

    def _nav_item(self, side, text, key):
        row = tk.Frame(side, bg=P_SIDE, cursor="hand2")
        row.pack(fill="x")
        lbl = tk.Label(row, text=text, font=self.F(11, True), fg=P_DIM, bg=P_SIDE, anchor="w", padx=22, pady=11)
        lbl.pack(side="left", fill="x", expand=True)
        state = {"c": P_SIDE}

        def fade(target, fg):
            start = state["c"]

            def step(t):
                c = lerp_color(start, target, t)
                state["c"] = c
                row.config(bg=c)
                lbl.config(bg=c)
            self.anim.run(("nav", key), 130, step)
            lbl.config(fg=fg)

        def click(_e):
            if key != self.page and self.cfg.get("menu_effects", True):
                self.anim.run(("nav", key), 380, lambda t: (row.config(bg=lerp_color("#5a0d08", P_HOVER, t)),
                                                            lbl.config(bg=lerp_color("#5a0d08", P_HOVER, t))))
                state["c"] = P_HOVER
            self.show_page(key)

        for w in (row, lbl):
            w.bind("<Button-1>", click)
            w.bind("<Enter>", lambda _e: key != self.page and fade(P_HOVER, P_FG))
            w.bind("<Leave>", lambda e: key != self.page and not pointer_inside(row, e) and fade(P_SIDE, P_DIM))
        return {"row": row, "lbl": lbl, "fade": fade}

    def _move_indicator(self, key):
        row = self.nav[key]["row"]
        self.nav_box.update_idletasks()
        y1, h = row.winfo_y(), row.winfo_height()
        ind = self.nav_ind
        try:
            y0 = int(ind.place_info().get("y", y1))
        except (ValueError, TypeError):
            y0 = y1
        if not ind.winfo_ismapped():
            y0 = y1
        self.anim.run("nav-ind", 240, lambda t: ind.place(x=0, y=int(y0 + (y1 - y0) * t), height=h),
                      ease=ease_in_out)
        ind.lift()

    def show_page(self, key):
        prev = self.page
        if key == prev:
            return
        self.page = key
        fx = bool(self.cfg.get("menu_effects", True)) and prev is not None
        # a previous transition still running? remove its overlay first, so it never ends up
        # stuck on screen or inside the next screenshot
        import time as _time
        now = _time.perf_counter()
        rapid = now - getattr(self, "_last_switch", 0.0) < 0.35
        self._last_switch = now
        old_ov = getattr(self, "_wipe_ov", None)
        if old_ov is not None:
            self.anim.cancel(("wipe", id(self.holder)))
            try:
                old_ov.destroy()
            except tk.TclError:
                pass
            self._wipe_ov = None
            self.holder.update_idletasks()
        # screenshot of the old page for the wipe transition (taken before anything changes)
        shot = None
        if fx and not rapid and prev in self.pages:
            try:
                from PIL import ImageGrab
                h = self.holder
                h.update_idletasks()
                x, y, w, hh = h.winfo_rootx(), h.winfo_rooty(), h.winfo_width(), h.winfo_height()
                if w > 20 and hh > 20:
                    shot = ImageGrab.grab(bbox=(x, y, x + w, y + hh), all_screens=True).convert("RGB")
                    if shot.size != (w, hh):
                        shot = shot.resize((w, hh))
            except Exception:
                shot = None
        if key == "races":
            self._fill_races()
        if key == "main" and getattr(self, "_main_races_n", None) != len(self.history.races):
            self._fill_main_races()
        if key == "telemetry":
            self.tel_page.refresh()
        # nav colours + sliding indicator
        for k, n in self.nav.items():
            if k == key:
                if not fx:
                    n["fade"](P_HOVER, P_FG)
                else:
                    n["lbl"].config(fg=P_FG)
            elif k == prev:
                n["fade"](P_SIDE, P_DIM)
        self._move_indicator(key)
        # header: title slides in from the left and fades in
        title, sub = self.page_meta.get(key, (key, ""))
        self.page_title.config(text=title)
        self.page_sub.config(text=sub)
        dx = int(18 * self.d)
        self.anim.run("ph-title", 380, lambda t: (
            self.page_title.config(fg=lerp_color(P_BG, P_FG, t)),
            self.page_title.pack_configure(padx=(int(dx * (1 - t)), 0))))
        self.anim.run("ph-sub", 460, lambda t: (
            self.page_sub.config(fg=lerp_color(P_BG, P_DIM, t)),
            self.page_sub.pack_configure(padx=(int(dx * 1.6 * (1 - t)), 0))))
        # swap pages
        self.anim.cancel("page")
        for k, p in self.pages.items():
            if k != key:
                p.place_forget()
        page = self.pages[key]
        forward = prev is None or self.page_order.index(key) >= self.page_order.index(prev)
        if shot is not None:
            page.place(x=0, y=0, relwidth=1, relheight=1)
            try:
                self._wipe_ov = wipe_transition(self.holder, shot, self.anim, self.d, forward=forward)
            except Exception as e:
                overlays.log_error("transition", e)
            stagger_flash(self.root, self.anim, [c for c in self._cards.get(key, []) if c.winfo_exists()][:10],
                          "#7a0d08", P_LINE, delay=70, ms=700)
        elif rapid:
            self.anim.cancel("page")
            page.place(x=0, y=0, relwidth=1, relheight=1)   # fast clicking: switch instantly
        else:
            off = int(36 * self.d) * (1 if forward else -1)
            self.anim.run("page", 260, lambda t: page.place(x=int(off * (1 - t)), y=0, relwidth=1, relheight=1))

    def _fx_allowed(self):
        splash = getattr(self, "splash", None)
        intro_running = splash is not None and not splash.done
        return bool(self.cfg.get("menu_effects", True)) and self.root.state() == "normal" and not intro_running

    def notify(self, text, color=P_RED):
        if hasattr(self, "toast"):
            self.toast.show(text, color)

    # -------------------------------------------------------------- telemetry
    def _page_telemetry(self, page):
        self.tel_page = TelemetryPage(page, self)

    # -------------------------------------------------------------------- OBS
    def _page_obs(self, page):
        c = self._card(page)
        c.pack(fill="x")
        self._switch_row(c, "OBS server enabled", "obs_enabled", self._obs_restart)
        self._switch_row(c, "Allow LAN access (streaming from a second PC)", "obs_lan", self._obs_restart)
        self.obs_status = tk.Label(c, font=self.F(9, True), bg=P_CARD, anchor="w")
        self.obs_status.pack(fill="x", padx=14, pady=(2, 10))

        tk.Label(page, text="OBS URLS  (Sources → + → Browser)", font=self.F(9, True), fg=P_DIM,
                 bg=P_BG, anchor="w").pack(fill="x", pady=(14, 8))
        self.obs_rows = tk.Frame(page, bg=P_BG)
        self.obs_rows.pack(fill="x")
        tips = self._card(page)
        tips.pack(fill="x", pady=(12, 0))
        for tip in ("In OBS: Sources → + → Browser → paste the URL. The background is transparent.",
                    "Set “All overlays” to your screen resolution - overlays appear where they are on screen.",
                    "Single overlay: set width/height a bit larger than the overlay (e.g. 800×800).",
                    "Overlays still go to OBS after “Hide” - you can stream with a clean screen."):
            tk.Label(tips, text="•  " + tip, font=self.F(9), fg=P_FG, bg=P_CARD, anchor="w", justify="left",
                     wraplength=int(640 * self.d)).pack(fill="x", padx=14, pady=3)
        tk.Frame(tips, bg=P_CARD, height=6).pack()
        self._fill_obs()

    def _fill_obs(self):
        for w in self.obs_rows.winfo_children():
            w.destroy()
        if self.obs.running:
            host = "LAN and this PC" if self.cfg.get("obs_lan") else "this PC only"
            self.obs_status.config(text=f"●  Running on port {self.obs.port} ({host})", fg="#3ddc84")
        else:
            self.obs_status.config(text="○  Disabled" + (f" - {self.obs.error}" if self.obs.error else ""),
                                   fg=P_DIM)
            return
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        rows = [("All overlays", "stream", f"{sw}×{sh}")] + \
               [(o.title.title(), "overlay/" + o.key, "") for o in self.overlays]
        for name, path, size in rows:
            row = self._card(self.obs_rows)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(row, text=name, font=self.F(10, True), fg=P_FG, bg=P_CARD, width=18, anchor="w").pack(
                side="left", padx=(14, 6), pady=8)
            url = self.obs.url(path)
            tk.Label(row, text=url, font=("Consolas", 10), fg="#c9c9d1", bg=P_CARD, anchor="w").pack(
                side="left")
            if size:
                tk.Label(row, text=size, font=self.F(8), fg=P_DIM, bg=P_CARD).pack(side="left", padx=8)
            for label, cmd in (("Open", lambda u=url: webbrowser.open(u)),
                               ("Copy", lambda u=url: self._copy(u))):
                b = tk.Label(row, text=label, font=self.F(9, True), fg=P_FG, bg=P_LINE, padx=10, pady=4,
                             cursor="hand2")
                b.pack(side="right", padx=(0, 10))
                b.bind("<Button-1>", lambda _e, cmd=cmd: cmd())

    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.obs_status.config(text=f"✓  Copied: {text}", fg="#3ddc84")
        self.notify("✓  URL copied - paste it into an OBS Browser source", "#3ddc84")

    def _obs_restart(self):
        self.obs.lan = bool(self.cfg.get("obs_lan"))
        if self.cfg.get("obs_enabled", True):
            self.obs.start()
        else:
            self.obs.stop()
        self._fill_obs()

    # ------------------------------------------------------------------ licencje
    def _build_licenses(self, parent):
        wrap = tk.Frame(parent, bg=P_BG)
        wrap.pack(fill="x", pady=(0, 12))
        self.lic_wrap = wrap
        head = tk.Frame(wrap, bg=P_BG)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(head, text="LICENSES", font=self.F(9, True), fg=P_DIM, bg=P_BG).pack(side="left")
        edit = tk.Label(head, text="✎  Edit", font=self.F(9, True), fg=P_RED, bg=P_BG, cursor="hand2")
        edit.pack(side="right")
        edit.bind("<Button-1>", lambda _e: self.edit_licenses())
        hover_fade(self.anim, [edit], "fg", P_RED, "#ff6a5a")
        bar = tk.Frame(wrap, bg="#0b0b0d", highlightbackground=P_LINE, highlightthickness=1, cursor="hand2")
        bar.pack(fill="x")
        hover_fade(self.anim, [bar], "highlightbackground", P_LINE, "#4a4a54", ms=160)
        self.lic_widgets = {}
        for i, (key, name, short) in enumerate(CATEGORIES):
            cell = tk.Frame(bar, bg="#0b0b0d")
            cell.pack(side="left", fill="x", expand=True, padx=(10 if i == 0 else 0, 0), pady=8)
            tk.Label(cell, text=name.upper(), font=self.F(7, True), fg="#6b6b73", bg="#0b0b0d").pack(anchor="w")
            row = tk.Frame(cell, bg="#0b0b0d")
            row.pack(anchor="w", pady=(2, 0))
            letter = tk.Label(row, text="–", font=("Bahnschrift SemiBold", 10), fg="#ffffff", bg="#2a2a30",
                              width=2)
            letter.pack(side="left")
            sr = tk.Label(row, text="", font=("Bahnschrift SemiBold", 11), fg=P_FG, bg="#0b0b0d", padx=6)
            sr.pack(side="left")
            ir = tk.Label(row, text="", font=("Bahnschrift", 11), fg=P_DIM, bg="#0b0b0d")
            ir.pack(side="left")
            self.lic_widgets[key] = (letter, sr, ir)
            for w in (cell, row, letter, sr, ir) + tuple(cell.winfo_children()):
                w.bind("<Button-1>", lambda _e: self.edit_licenses())
        bar.bind("<Button-1>", lambda _e: self.edit_licenses())
        self._refresh_licenses()

    def edit_licenses(self):
        """Dialog to enter licenses once - later they update automatically from your sessions."""
        if getattr(self, "_lic_dlg", None) is not None and self._lic_dlg.winfo_exists():
            self._lic_dlg.lift()
            return
        d = self.d
        dlg = tk.Toplevel(self.root, bg=P_BG)
        self._lic_dlg = dlg
        dlg.title("Gridline - licenses")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        tk.Frame(dlg, bg=P_RED, height=int(3 * d)).pack(fill="x")
        tk.Label(dlg, text="Your licenses", font=self.F(15, True), fg=P_FG, bg=P_BG).pack(anchor="w", padx=20,
                                                                                        pady=(16, 0))
        tk.Label(dlg, text="Enter them once (from your iRacing profile). Gridline keeps them up to date "
                           "automatically whenever you drive a session in that category.", font=self.F(9),
                 fg=P_DIM, bg=P_BG, wraplength=int(460 * d), justify="left").pack(anchor="w", padx=20, pady=(2, 12))
        card = tk.Frame(dlg, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        card.pack(fill="x", padx=20)
        hdr = tk.Frame(card, bg=P_CARD)
        hdr.pack(fill="x", padx=14, pady=(10, 2))
        for txt, w in (("CATEGORY", 14), ("CLASS", 8), ("SAFETY RATING", 13), ("iRATING", 8)):
            tk.Label(hdr, text=txt, font=self.F(7, True), fg=P_DIM, bg=P_CARD, width=w, anchor="w").pack(side="left")
        entries = {}
        cur = self.history.licenses
        for key, name, _ in CATEGORIES:
            v = cur.get(key) or {}
            parts = (v.get("lic") or "").split()
            row = tk.Frame(card, bg=P_CARD)
            row.pack(fill="x", padx=14, pady=4)
            tk.Label(row, text=name, font=self.F(10, True), fg=P_FG, bg=P_CARD, width=14, anchor="w").pack(side="left")
            lv = tk.StringVar(value=(parts[0][:1].upper() if parts else "R"))
            om = tk.OptionMenu(row, lv, "R", "D", "C", "B", "A", "P")
            om.config(bg=P_LINE, fg=P_FG, activebackground="#3a3a42", activeforeground=P_FG, highlightthickness=0,
                      relief="flat", bd=0, width=3, font=("Bahnschrift SemiBold", 10))
            om["menu"].config(bg=P_CARD, fg=P_FG, activebackground=P_RED)
            om.pack(side="left", padx=(0, 24))
            sv = tk.StringVar(value=parts[1] if len(parts) > 1 else "")
            iv = tk.StringVar(value=str(v.get("ir") or ""))
            for var, w, padr in ((sv, 8, 34), (iv, 8, 0)):
                tk.Entry(row, textvariable=var, width=w, font=("Bahnschrift", 11), bg="#0b0b0d", fg=P_FG,
                         insertbackground=P_FG, relief="flat", highlightthickness=1, highlightbackground=P_LINE,
                         highlightcolor=P_RED).pack(side="left", padx=(0, padr), ipady=3)
            entries[key] = (lv, sv, iv)
        tk.Frame(card, bg=P_CARD, height=8).pack()
        msg = tk.Label(dlg, text="", font=self.F(9, True), fg=P_RED, bg=P_BG)
        msg.pack(anchor="w", padx=20, pady=(6, 0))

        def save():
            import time as _t
            new = {}
            for key, (lv, sv, iv) in entries.items():
                s, i = sv.get().strip().replace(",", "."), iv.get().strip()
                if not s and not i:
                    continue
                try:
                    srf = float(s or 0)
                    irv = int(float(i or 0))
                    if not (0 <= srf <= 4.99) or not (0 <= irv <= 15000):
                        raise ValueError
                except ValueError:
                    msg.config(text=f"Check the values for {dict((k, n) for k, n, _ in CATEGORIES)[key]} "
                                    "(SR 0.00-4.99, iRating 0-15000)")
                    return
                new[key] = {"lic": f"{lv.get()} {srf:.2f}", "ir": irv, "t": int(_t.time()), "manual": True}
            for k, v in new.items():
                self.history.licenses[k] = v
            self.history.changed = True
            self.history.save()
            self._refresh_licenses()
            dlg.destroy()
            self.notify("✓  Licenses saved", "#3ddc84")

        btns = tk.Frame(dlg, bg=P_BG)
        btns.pack(fill="x", padx=20, pady=(8, 18))
        for text, cmd, bg in (("Save", save, P_RED), ("Cancel", dlg.destroy, P_LINE)):
            b = tk.Label(btns, text=text, font=self.F(10, True), fg="#ffffff", bg=bg, padx=18, pady=7,
                         cursor="hand2")
            b.pack(side="right", padx=(8, 0))
            b.bind("<Button-1>", lambda _e, cmd=cmd: cmd())
        dlg.bind("<Return>", lambda _e: save())
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        try:
            dlg.iconphoto(False, self._icon)
        except Exception:
            pass
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dlg.winfo_height()) // 3
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        dlg.grab_set()

    def _refresh_licenses(self):
        lic = demo_licenses() if self.cfg.get("demo") and not self.history.licenses else self.history.licenses
        for key, (letter, sr, ir) in self.lic_widgets.items():
            v = lic.get(key)
            if not v:
                letter.config(text="–", bg="#2a2a30")
                sr.config(text="click to add", fg="#55555c", font=self.F(8))
                ir.config(text="")
                continue
            parts = (v.get("lic") or "R 0.00").split()
            l = parts[0][:1].upper()
            letter.config(text=l, bg=lic_color(v.get("lic", "R")))
            try:
                srt = f"{float(parts[1]):.2f}"
            except (IndexError, ValueError):
                srt = ""
            sr.config(text=srt, fg=P_FG, font=("Bahnschrift SemiBold", 11))
            ir.config(text=str(v.get("ir")) if v.get("ir") else "–")

    # ---------------------------------------------------------- ostatnie wyścigi
    def _page_races(self, page):
        head = tk.Frame(page, bg=P_BG)
        head.pack(fill="x", pady=(0, 8))

        box = tk.Frame(page, bg=P_BG)
        box.pack(fill="both", expand=True)
        self.races_cv = tk.Canvas(box, bg=P_BG, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(box, orient="vertical", command=self.races_cv.yview, width=int(10 * self.d))
        self.races_cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.races_cv.pack(side="left", fill="both", expand=True)
        self.races_inner = tk.Frame(self.races_cv, bg=P_BG)
        win = self.races_cv.create_window(0, 0, window=self.races_inner, anchor="nw")
        self.races_inner.bind("<Configure>", lambda _e: self.races_cv.configure(
            scrollregion=self.races_cv.bbox("all")))
        self.races_cv.bind("<Configure>", lambda e: self.races_cv.itemconfig(win, width=e.width))
        self.races_cv.bind_all("<MouseWheel>", self._races_wheel)

    def _races_wheel(self, e):
        if getattr(self, "page", "") == "races":
            self.races_cv.yview_scroll(int(-e.delta / 120), "units")

    @staticmethod
    def _ago(ts):
        dt = time.time() - ts
        if dt < 3600:
            return f"{max(1, int(dt // 60))} min ago"
        if dt < 86400:
            h = int(dt // 3600)
            return f"{h} hour{'s' if h > 1 else ''} ago"
        dd = int(dt // 86400)
        return "yesterday" if dd == 1 else f"{dd} days ago"

    def _fill_races(self):
        for w in self.races_inner.winfo_children():
            w.destroy()
        self._cards["races"] = []
        races = self.history.races or (demo_races() if self.cfg.get("demo") else [])
        self._races_shown = len(self.history.races)
        if not races:
            c = self._card(self.races_inner)
            c.pack(fill="x")
            tk.Label(c, text="No saved races yet", font=self.F(13, True), fg=P_FG, bg=P_CARD).pack(
                anchor="w", padx=16, pady=(14, 2))
            tk.Label(c, text="A race is saved automatically when you take the checkered flag with the app running. "
                             "You will see track, car, SOF, position, lap times, incidents and iRating change here.",
                     font=self.F(9), fg=P_DIM, bg=P_CARD, wraplength=int(620 * self.d), justify="left").pack(
                anchor="w", padx=16, pady=(0, 14))
            return
        self.races_inner.columnconfigure(0, weight=1, uniform="r")
        self.races_inner.columnconfigure(1, weight=1, uniform="r")
        for n, r in enumerate(races[:40]):
            self._race_card(self.races_inner, r).grid(row=n // 2, column=n % 2, sticky="nsew",
                                                      padx=(0, 6) if n % 2 == 0 else (6, 0), pady=(0, 12))

    def _race_card(self, parent, r):
        c = self._card(parent)
        top = tk.Frame(c, bg=P_CARD)
        top.pack(fill="x", padx=14, pady=(12, 4))
        when = datetime.datetime.fromtimestamp(r.get("t", 0))
        tk.Label(top, text=f"🗓  {self._ago(r.get('t', 0))}   🕒  {when:%H:%M}", font=self.F(9), fg=P_DIM,
                 bg=P_CARD).pack(side="left")
        sof = tk.Frame(top, bg=P_CARD)
        sof.pack(side="right")
        tk.Label(sof, text="SOF", font=self.F(7, True), fg="#e8a000", bg=P_CARD, bd=1, relief="solid",
                 padx=2).pack(side="left", padx=(0, 5))
        tk.Label(sof, text=str(r.get("sof", "–")), font=("Bahnschrift SemiBold", 12), fg="#e8a000",
                 bg=P_CARD).pack(side="left")
        tk.Label(c, text=r.get("track", "—"), font=self.F(13, True), fg=P_FG, bg=P_CARD, anchor="w").pack(
            fill="x", padx=14)
        tk.Label(c, text=f"🏎  {r.get('car') or r.get('class', '')}", font=self.F(10), fg=P_FG, bg=P_CARD,
                 anchor="w").pack(fill="x", padx=14, pady=(2, 0))
        if r.get("series"):
            tk.Label(c, text=f"🏁  {r['series']}", font=self.F(9), fg=P_DIM, bg=P_CARD, anchor="w").pack(
                fill="x", padx=14, pady=(2, 0))
        grid = tk.Frame(c, bg=P_CARD)
        grid.pack(fill="x", padx=14, pady=(10, 14))
        for i in range(3):
            grid.columnconfigure(i, weight=1, uniform="t")
        best, sbest = r.get("best", -1) or -1, r.get("session_best", -1) or -1
        diff = (best - sbest) if best > 0 and sbest > 0 else None
        gain = r.get("ir_gain")
        tiles = [
            ("Your best lap", overlays.fmt_lap(best) if best > 0 else "–", "#3ddc84"),
            ("Session best lap", overlays.fmt_lap(sbest) if sbest > 0 else "–", "#c77dff"),
            ("Diff.", "0" if diff is not None and abs(diff) < 0.0005 else (f"+{diff:.3f}" if diff else "–"),
             P_RED if diff and diff > 0.0005 else P_FG),
            ("Finished", f"{r.get('finish', '–')}  / {r.get('cars', '–')}", P_FG),
            ("iRating gain", "–" if gain is None else (f"▲ {gain}" if gain > 0 else (f"▼ {-gain}" if gain < 0
                                                                                          else "0")),
             "#3ddc84" if (gain or 0) > 0 else (P_RED if (gain or 0) < 0 else P_FG)),
            ("Incidents", str(r.get("inc", "–")), P_FG),
        ]
        for i, (label, value, col) in enumerate(tiles):
            tile = tk.Frame(grid, bg="#0c0c0e", highlightbackground=P_LINE, highlightthickness=1)
            tile.grid(row=i // 3, column=i % 3, sticky="nsew", padx=2, pady=2)
            tk.Label(tile, text=label, font=self.F(8), fg=P_DIM, bg="#0c0c0e").pack(anchor="w", padx=8, pady=(6, 0))
            tk.Label(tile, text=value, font=("Bahnschrift SemiBold", 15), fg=col, bg="#0c0c0e").pack(
                anchor="w", padx=8, pady=(0, 6))
        return c

    # ------------------------------------------------------------------- main
    def _page_main(self, page):
        d = self.d
        bcv = tk.Canvas(page, height=int(150 * d), bg="#0d0d0f", highlightthickness=0, bd=0)
        bcv.pack(fill="x", pady=(0, 14))
        self.banner = Banner(bcv, self.root, d, enabled=self._fx_allowed)
        self.banner_cv = bcv
        x = int(26 * d)
        self.b_hello = bcv.create_text(x, int(34 * d), anchor="w", text="WELCOME BACK", fill="#b9b9c2",
                                       font=self.F(9, True), tags=("txt",))
        self.b_name = bcv.create_text(x, int(66 * d), anchor="w", text="Driver", fill="#ffffff",
                                      font=(PFS, 24), tags=("txt",))
        self.b_status = bcv.create_text(x, int(104 * d), anchor="w", text="○  Waiting for iRacing", fill=P_DIM,
                                        font=self.F(10, True), tags=("txt",))
        self.b_session = bcv.create_text(x, int(126 * d), anchor="w", text="", fill="#9a9aa2", font=self.F(9),
                                         tags=("txt",))
        self._build_licenses(page)
        head = tk.Frame(page, bg=P_BG)
        head.pack(fill="x", pady=(2, 6))
        tk.Label(head, text="RECENT RACES", font=self.F(9, True), fg=P_DIM, bg=P_BG).pack(side="left")
        more = tk.Label(head, text="View all  →", font=self.F(9, True), fg=P_RED, bg=P_BG, cursor="hand2")
        more.pack(side="right")
        more.bind("<Button-1>", lambda _e: self.show_page("races"))
        hover_fade(self.anim, [more], "fg", P_RED, "#ff6a5a")
        self.main_races = tk.Frame(page, bg=P_BG)
        self.main_races.pack(fill="both", expand=True)
        self.main_races.columnconfigure(0, weight=1, uniform="m")
        self.main_races.columnconfigure(1, weight=1, uniform="m")
        self._fill_main_races()

    def _fill_main_races(self):
        for w in self.main_races.winfo_children():
            w.destroy()
        races = self.history.races or (demo_races() if self.cfg.get("demo") else [])
        prev_build, self._building = self._building, "main"
        self._cards["main"] = [c for c in self._cards.get("main", []) if c.winfo_exists()]
        if not races:
            c = self._card(self.main_races)
            c.grid(row=0, column=0, columnspan=2, sticky="nsew")
            tk.Label(c, text="No races yet", font=self.F(13, True), fg=P_FG, bg=P_CARD).pack(anchor="w", padx=16,
                                                                                         pady=(14, 2))
            tk.Label(c, text="Finish a race with Gridline running and it will show up here with your position, "
                             "best lap, incidents and iRating change.", font=self.F(9), fg=P_DIM, bg=P_CARD,
                     wraplength=int(620 * self.d), justify="left").pack(anchor="w", padx=16, pady=(0, 14))
        for n, r in enumerate(races[:2]):
            self._race_card(self.main_races, r).grid(row=0, column=n, sticky="nsew",
                                                     padx=(0, 6) if n == 0 else (6, 0))
        self._building = prev_build
        self._main_races_n = len(self.history.races)

    def _build_hero(self, parent):
        d = self.d
        hero = tk.Frame(parent, bg=P_CARD, highlightbackground=P_LINE, highlightthickness=1)
        hero.pack(fill="x", pady=(0, 12))
        self.hero = hero
        tk.Frame(hero, bg=P_RED, width=int(4 * d)).pack(side="left", fill="y")
        left = tk.Frame(hero, bg=P_CARD)
        left.pack(side="left", fill="both", expand=True, padx=16, pady=12)
        self.status = tk.Label(left, text="", font=self.F(9, True), fg=P_DIM, bg=P_CARD, anchor="w")
        self.status.pack(fill="x")
        self.track_lbl = tk.Label(left, text="No session", font=self.F(15, True), fg=P_FG, bg=P_CARD, anchor="w")
        self.track_lbl.pack(fill="x", pady=(2, 0))
        self.session_lbl = tk.Label(left, text="Start iRacing and join a session", font=self.F(9), fg=P_DIM,
                                    bg=P_CARD, anchor="w")
        self.session_lbl.pack(fill="x")
        stats = tk.Frame(hero, bg=P_CARD)
        stats.pack(side="right", padx=16, pady=12)
        self.stat = {}
        for key, label in (("pos", "POSITION"), ("lic", "LICENSE"), ("ir", "iRATING"), ("gain", "iR PREDICTION")):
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
        hover_fade(self.anim, [c], "highlightbackground", P_LINE, "#4a4a54", ms=160)
        self._cards.setdefault(self._building or self.page, []).append(c)
        return c

    def _page_overlays(self, page):
        self._build_hero(page)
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
            tk.Label(top, text=ov.title.title(), font=self.F(12, True),
                     fg=P_FG, bg=P_CARD).pack(side="left")
            Switch(top, ov.ocfg["visible"], lambda v, o=ov: (o.set_visible(v), self._refresh_bar()),
                   P_CARD, self.d, self.anim).pack(side="right")
            tk.Label(c, text=ov.desc, font=self.F(9), fg=P_DIM, bg=P_CARD, anchor="w", justify="left",
                     wraplength=int(300 * self.d)).pack(fill="x", padx=14, pady=(2, 6))
            row = tk.Frame(c, bg=P_CARD)
            row.pack(fill="x", padx=14, pady=(0, 12))
            tk.Label(row, text="Size", font=self.F(8), fg=P_DIM, bg=P_CARD).pack(side="left")
            sv = tk.DoubleVar(value=ov.ocfg["scale"])
            ov.scale_var = sv
            self._slider(row, sv, 0.5, 2.5, lambda val, o=ov: o.set_scale(float(val)))
            lbl = tk.Label(row, width=5, font=self.F(9, True), fg=P_FG, bg=P_CARD)
            lbl.pack(side="left")
            sv.trace_add("write", lambda *_, sv=sv, lbl=lbl: lbl.config(text=f"{int(sv.get() * 100)}%"))
            lbl.config(text=f"{int(sv.get() * 100)}%")

    def _section(self, parent, title):
        c = self._card(parent)
        head = tk.Frame(c, bg=P_CARD)
        head.pack(fill="x", padx=14, pady=(12, 4))
        tk.Frame(head, bg=P_RED, width=int(3 * self.d), height=int(14 * self.d)).pack(side="left", padx=(0, 8))
        tk.Label(head, text=title, font=self.F(9, True), fg=P_DIM, bg=P_CARD).pack(side="left")
        return c

    def _page_settings(self, page):
        grid = tk.Frame(page, bg=P_BG)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1, uniform="s")
        grid.columnconfigure(1, weight=1, uniform="s")
        left = tk.Frame(grid, bg=P_BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        right = tk.Frame(grid, bg=P_BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ov = self._section(left, "OVERLAYS")
        ov.pack(fill="x")
        row = tk.Frame(ov, bg=P_CARD)
        row.pack(fill="x", padx=14, pady=(6, 4))
        tk.Label(row, text="Opacity", font=self.F(10), fg=P_FG, bg=P_CARD).pack(side="left")
        op = tk.DoubleVar(value=self.cfg["opacity"])

        def op_changed(_=None):
            self._set("opacity", round(op.get(), 2))
            for o in self.overlays:
                o.apply_style()
        self._slider(row, op, 0.3, 1.0, op_changed)
        self._spin(ov, "Cars ahead / behind in Relative", "relative_rows", 1, 6)
        self._spin(ov, "Rows per class in Standings", "standings_rows", 5, 40)
        self._switch_row(ov, "Standings: my class only", "standings_only_my_class")
        self._switch_row(ov, "Hide Relative and Radar in qualifying", "hide_in_quali")
        self._switch_row(ov, "Radar: only when a car is close", "radar_auto_hide")
        tk.Frame(ov, bg=P_CARD, height=8).pack()

        dl = self._section(right, "INPUTS & DELTA")
        dl.pack(fill="x")
        self._switch_row(dl, "Show live delta bar", "inputs_delta")
        self._choice_row(dl, "Delta to", "delta_ref",
                         [("session", "Fastest lap in this session"), ("best", "My best lap in this session"),
                          ("optimal", "My optimal lap (best sectors)")], self._apply_delta_ref)
        tk.Frame(dl, bg=P_CARD, height=8).pack()

        app = self._section(right, "APP")
        app.pack(fill="x", pady=(12, 0))
        self._switch_row(app, "Start layouts when Gridline opens", "autostart_layouts")
        self._switch_row(app, "Record telemetry (Telemetry tab)", "record_telemetry")
        self._switch_row(app, "Intro animation on start", "intro_animation")
        self._switch_row(app, "Menu effects (transitions, lightning)", "menu_effects")
        self._switch_row(app, "Demo mode (simulated race)", "demo",
                         lambda: (self._make_source(), self._refresh_licenses()))
        tk.Frame(app, bg=P_CARD, height=8).pack()

    def _page_help(self, page):
        tk.Label(page, text="HOTKEYS", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(
            fill="x", pady=(0, 8))
        c = self._card(page)
        c.pack(fill="x")
        for keys, what in (("Ctrl + Shift + L", "Edit mode: move and resize overlays"),
                           ("Ctrl + Shift + H", "Hide / show all overlays"),
                           ("Mouse wheel", "Resize an overlay (in edit mode)"),
                           ("Overlay corner", "Drag to resize (in edit mode)")):
            row = tk.Frame(c, bg=P_CARD)
            row.pack(fill="x", padx=14, pady=6)
            tk.Label(row, text=keys, font=("Bahnschrift SemiBold", 10), fg=P_FG, bg=P_LINE, padx=8, pady=3,
                     width=16).pack(side="left")
            tk.Label(row, text=what, font=self.F(10), fg=P_FG, bg=P_CARD, padx=12).pack(side="left")
        tk.Label(page, text="TIPS", font=self.F(9, True), fg=P_DIM, bg=P_BG, anchor="w").pack(
            fill="x", pady=(16, 8))
        c2 = self._card(page)
        c2.pack(fill="x")
        for tip in ("Run iRacing in borderless windowed mode - overlays are not visible in exclusive fullscreen.",
                    "Click Start Layouts, then Edit and arrange the overlays. Positions are saved automatically.",
                    "The iRating prediction is calculated in races only, separately for each class.",
                    f"Settings, overlay positions and history: {DATA_DIR} - shared by every version of the app.",
                    "Problems? Error details are in Gridline.log in the same folder."):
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
        lbl = tk.Label(row, text=label, font=self.F(10), fg=P_FG, bg=P_CARD)
        lbl.pack(side="left")

        sw_holder = {}

        def changed(v):
            self._set(key, v)
            if self.cfg.get("menu_effects", True):
                widgets = [(row, "bg"), (lbl, "bg")] + ([(sw_holder["sw"], "bg")] if "sw" in sw_holder else [])
                self.anim.fade(("rowflash", id(row)), widgets, "#3a0d09" if v else "#26262b", P_CARD, 480)
            if after:
                after()
        sw = Switch(row, bool(self.cfg.get(key)), changed, P_CARD, self.d, self.anim)
        sw.pack(side="right")
        sw_holder["sw"] = sw

    def _choice_row(self, parent, label, key, options, after=None):
        row = tk.Frame(parent, bg=P_CARD)
        row.pack(fill="x", padx=14, pady=5)
        tk.Label(row, text=label, font=self.F(10), fg=P_FG, bg=P_CARD).pack(side="left")
        names = dict(options)
        var = tk.StringVar(value=names.get(self.cfg.get(key), options[0][1]))

        def pick(k):
            var.set(names[k])
            self._set(key, k)
            if after:
                after()
        m = tk.OptionMenu(row, var, *[n for _, n in options])
        menu = m["menu"]
        menu.delete(0, "end")
        for k, n in options:
            menu.add_command(label=n, command=lambda k=k: pick(k))
        m.config(bg=P_LINE, fg=P_FG, activebackground="#3a3a42", activeforeground=P_FG, highlightthickness=0,
                 relief="flat", font=self.F(9, True), bd=0)
        menu.config(bg=P_CARD, fg=P_FG, activebackground=P_RED)
        m.pack(side="right")

    def _delta_ref_time(self, snap):
        """Lap time of the delta reference (shown on the Inputs delta bar)."""
        if not snap or not snap.cars:
            return -1.0
        me = snap.player
        ref = self.cfg.get("delta_ref", "session")
        if ref == "best" and me:
            return me.best
        if ref == "session":
            return min((c.best for c in snap.cars.values() if c.best > 0), default=-1.0)
        return -1.0

    def _apply_delta_ref(self):
        if self.source is not None:
            self.source.delta_ref = self.cfg.get("delta_ref", "session")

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
        hover_fade(self.anim, [b], "bg", P_LINE, "#3c3c45")
        return b

    def _refresh_bar(self):
        n = sum(1 for ov in self.overlays if ov.ocfg["visible"])
        self.count_lbl.config(text=f"◧  {n}")
        self.lock_btn.config(bg=P_TOP if self.edit else P_RED, fg=P_DIM if self.edit else "#ffffff")
        self.unlock_btn.config(bg=P_EDIT if self.edit else P_TOP, fg="#000000" if self.edit else P_DIM)
        self.hide_btn.config(text="👁  Show" if self.hidden else "👁  Hide")
        self.start_btn.config(text="■   Stop Layouts" if self.running else "▶   Start Layouts",
                              bg=P_RED if self.running else "#2f2f36", fg="#ffffff")

    def _set(self, key, value):
        self.cfg[key] = value
        self.mark_dirty()

    # ------------------------------------------------------------------- akcje
    def set_running(self, v: bool):
        if v != self.running and hasattr(self, "toast"):
            self.notify("▶  Layouts started" if v else "■  Layouts stopped", P_RED if v else "#55555c")
        self.running = v
        if v:
            self._pulse()
        if not v and self.edit:
            self.set_edit(False)
        for ov in self.overlays:
            ov.set_running(v)
        self._refresh_bar()

    def set_edit(self, v: bool):
        if v != self.edit and hasattr(self, "toast"):
            self.notify("🔓  Edit mode - drag and resize overlays" if v else "🔒  Overlays locked",
                        P_EDIT if v else P_RED)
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
        self.notify("↺  Overlay positions reset", "#55555c")

    def _pulse(self):
        """Gentle 'live' pulse on the Start/Stop button while layouts run."""
        if not self.running or not hasattr(self, "start_btn"):
            return
        import math as _m
        self.anim.run("pulse", 1400, lambda t: self.start_btn.config(
            bg=lerp_color(P_RED, "#ff4a3a", _m.sin(_m.pi * t))), ease=lambda t: t, done=self._pulse)

    # -------------------------------------------------------------------- pętle
    def _worker(self):
        """Wątek tła: odczyt telemetrii + rysowanie ciężkich overlayów (Standings, Relative, Zegar)."""
        next_read = 0.0
        while self.alive:
            now = time.perf_counter()
            if now >= next_read:
                try:
                    snap = self.source.read() if self.source else Snapshot()
                except Exception as e:
                    overlays.log_error("odczyt telemetrii", e)
                    snap = Snapshot()
                self.snap = snap
                try:
                    self.history.observe(snap, demo=bool(self.cfg.get("demo")))
                except Exception as e:
                    overlays.log_error("historia", e)
                if self.edit and not snap.connected:
                    self.preview_snap = self.preview.read()
                next_read = now + (0.1 if snap.connected or self.edit else 1.0)

            if (self.running and not self.hidden) or self.obs.active():
                draw = self.snap if (self.snap.connected or not self.edit) else self.preview_snap
                for ov in self.overlays:
                    if ov.fast or not ov.ocfg["visible"] or now < ov.next_due:
                        continue
                    ov.next_due = now + 1.0 / ov.hz
                    ov.safe_update(draw)
            time.sleep(0.01)

    def tick(self):
        t0 = time.perf_counter()
        self._ticks += 1
        for hk in self.hotkeys.poll():
            if hk == "edit":
                self.set_edit(not self.edit)
            elif hk == "hide":
                self.set_hidden(not self.hidden)

        active = self.running and not self.hidden
        if active or self.obs.active():
            preview = self.edit and not self.snap.connected
            fast = None
            for ov in self.overlays:
                if ov.fast and ov.ocfg["visible"] and t0 >= ov.next_due:
                    ov.next_due = t0 + 1.0 / ov.hz - 0.004
                    if fast is None:
                        try:
                            fast = self.preview.read_fast() if preview else (
                                self.source.read_fast() if self.source else FastData())
                        except Exception as e:
                            overlays.log_error("odczyt inputów", e)
                            fast = FastData()
                        fast.session_type = "" if preview else self.snap.session_type
                        fast.ref_time = self._delta_ref_time(self.preview_snap if preview else self.snap)
                    ov.safe_update(fast)
            for ov in self.overlays:
                if ov.ocfg["visible"] and active:
                    try:
                        ov.present()
                    except Exception as e:
                        overlays.log_error(f"wyświetlanie {ov.key}", e)

        if self._ticks % 30 == 0:
            self._update_status(self.snap)
            if self._races_known is not None and len(self.history.races) > self._races_known:
                r = self.history.races[0]
                self.notify(f"⚑  Race saved: P{r.get('finish')} at {r.get('track')}", "#e8a000")
            self._races_known = len(self.history.races)
            if self.page == "races" and self._races_shown != len(self.history.races):
                self._fill_races()
            if self.page == "main" and getattr(self, "_main_races_n", None) != len(self.history.races):
                self._fill_main_races()
            if self.page == "telemetry":
                self.tel_page.update_status()
        if self._ticks % 240 == 0 and not self.edit:
            for ov in self.overlays:
                ov.keep_on_top()
        if self.dirty and self._ticks % 20 == 0:  # zapis ~3x/s, gdy coś się zmieniło
            save_cfg(self.cfg)
            self.dirty = False
        if self._ticks % 120 == 0:
            self.history.save()

        spent = (time.perf_counter() - t0) * 1000
        fast_loop = active or self.obs.active()
        self.root.after(max(1, int((16 if fast_loop else 60) - spent)), self.tick)

    def _update_banner(self, snap):
        if not hasattr(self, "banner_cv"):
            return
        cv = self.banner_cv
        me = snap.player if snap.connected else None
        if me and me.name and me.name != self.cfg.get("driver_name") and snap.source != "Demo":
            self._set("driver_name", me.name)
        name = (me.name if me else None) or self.cfg.get("driver_name") or "Driver"
        cv.itemconfig(self.b_name, text=name)
        if snap.connected:
            cv.itemconfig(self.b_status, text=f"●  CONNECTED  ·  {snap.source.upper()}", fill="#3ddc84")
            parts = [snap.track_name or "", snap.session_type or ""]
            if me:
                parts.append(f"P{me.class_pos} in {me.class_name}" if me.class_name else f"P{me.class_pos}")
                if me.ir_delta is not None:
                    parts.append(f"iR {me.irating} ({int(round(me.ir_delta)):+d})")
            cv.itemconfig(self.b_session, text="   ·   ".join(p for p in parts if p))
        else:
            cv.itemconfig(self.b_status, text="○  Waiting for iRacing", fill=P_DIM)
            cv.itemconfig(self.b_session, text="Start iRacing and join a session - Gridline connects automatically")

    def _update_status(self, snap):
        self._update_banner(snap)
        self._refresh_licenses()
        if self.iracing_error and not self.cfg.get("demo"):
            self.status.config(text="● ERROR", fg=P_RED)
            self.session_lbl.config(text=self.iracing_error)
            return
        if not snap.connected:
            self.status.config(text="○  NOT CONNECTED", fg=P_DIM)
            self.track_lbl.config(text="Waiting for iRacing")
            self.session_lbl.config(text="Start iRacing and join a session")
            for v in self.stat.values():
                v.config(text="–", fg=P_FG)
            return
        self.status.config(text=f"●  CONNECTED · {snap.source.upper()}", fg="#3ddc84")
        self.track_lbl.config(text=snap.track_name or "—")
        sess = snap.session_type or "—"
        if 0 <= snap.time_left < 86400:
            sess += f"   ·   {overlays.fmt_session_time(snap.time_left)} left"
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
        self.alive = False
        self.recorder.alive = False
        self.obs.stop()
        save_cfg(self.cfg)
        self.history.save()
        if self.source and self.source is not self.preview:
            self.source.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App(demo="--demo" in sys.argv).run()
