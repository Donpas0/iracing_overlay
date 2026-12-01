"""Small animation toolkit for the Tk control panel: easing, colour fades, slides, toasts."""
from __future__ import annotations

import time
import tkinter as tk

FPS_MS = 15


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def lerp_color(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(ra, rb))


class Animator:
    """Runs named animations on the Tk loop; starting one with the same key cancels the old one."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.jobs: dict = {}

    def run(self, key, duration_ms: int, step, ease=ease_out, done=None):
        self.cancel(key)
        t0 = time.perf_counter()

        def tick():
            t = min(1.0, (time.perf_counter() - t0) * 1000 / max(1, duration_ms))
            try:
                step(ease(t))
            except tk.TclError:
                self.jobs.pop(key, None)
                return
            if t < 1.0:
                self.jobs[key] = self.root.after(FPS_MS, tick)
            else:
                self.jobs.pop(key, None)
                if done:
                    done()
        tick()

    def cancel(self, key):
        j = self.jobs.pop(key, None)
        if j:
            try:
                self.root.after_cancel(j)
            except tk.TclError:
                pass

    def fade(self, key, widgets_opts, start: str, end: str, ms=140):
        """Fade colour options, e.g. fade('x', [(lbl, 'bg'), (frame, 'bg')], '#111', '#222')."""
        def step(t):
            c = lerp_color(start, end, t)
            for w, opt in widgets_opts:
                w.config(**{opt: c})
        self.run(key, ms, step)


def pointer_inside(w: tk.Misc, e) -> bool:
    """True if the pointer is over w or one of its children (Leave also fires when entering a child)."""
    try:
        under = w.winfo_containing(e.x_root, e.y_root)
    except (tk.TclError, KeyError):
        return False
    while under is not None:
        if under is w:
            return True
        under = getattr(under, "master", None)
    return False


def hover_fade(anim: Animator, widgets, opt: str, normal: str, hover: str, ms=120, key=None, enabled=lambda: True):
    """Animated hover colour for a group of widgets (all share the hover state)."""
    key = key or ("hover", id(widgets[0]))
    state = {"c": normal}

    def go(target):
        start = state["c"]

        def step(t):
            c = lerp_color(start, target, t)
            state["c"] = c
            for w in widgets:
                w.config(**{opt: c})
        anim.run(key, ms, step)

    for w in widgets:
        w.bind("<Enter>", lambda _e: enabled() and go(hover), add="+")
        w.bind("<Leave>", lambda e, w=w: enabled() and not pointer_inside(w, e) and go(normal), add="+")
    return go


class Toast:
    """Notification that slides up in the bottom-right corner of a frame and hides itself."""

    def __init__(self, parent: tk.Misc, anim: Animator, d=1.0, font=("Segoe UI Semibold", 10)):
        self.parent, self.anim, self.d = parent, anim, d
        self.box = tk.Frame(parent, bg="#1f1f24", highlightbackground="#34343c", highlightthickness=1)
        self.bar = tk.Frame(self.box, bg="#e10600", width=int(4 * d))
        self.bar.pack(side="left", fill="y")
        self.lbl = tk.Label(self.box, font=font, fg="#f0f0f0", bg="#1f1f24", padx=int(14 * d), pady=int(9 * d))
        self.lbl.pack(side="left")
        self._hide_job = None

    def show(self, text: str, color="#e10600", ms=2200):
        self.lbl.config(text=text)
        self.bar.config(bg=color)
        self.box.update_idletasks()
        margin = int(18 * self.d)
        h = self.box.winfo_reqheight()

        def place(t):
            self.box.place(relx=1.0, rely=1.0, x=-margin, y=-margin + (1 - t) * (h + margin), anchor="se")
        self.anim.run(("toast", id(self)), 260, place)
        if self._hide_job:
            self.parent.after_cancel(self._hide_job)
        self._hide_job = self.parent.after(ms, self.hide)

    def hide(self):
        margin = int(18 * self.d)
        h = self.box.winfo_reqheight()

        def place(t):
            self.box.place(relx=1.0, rely=1.0, x=-margin, y=-margin + t * (h + margin * 2), anchor="se")
        self.anim.run(("toast", id(self)), 220, place, ease=ease_in_out, done=self.box.place_forget)
