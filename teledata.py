"""
Telemetry recording and analysis.

Recorder  - background thread, samples the player's car at 60 Hz, splits laps at the
            start/finish line and saves each session to telemetry/<date>_<track>.json.gz
Analysis  - resampled laps (one point every few metres), time delta between two laps,
            corner detection with braking point, max brake %, min speed, throttle in the
            corner and exit speed.
"""
from __future__ import annotations

import datetime
import glob
import gzip
import json
import math
import os
import random
import re
import threading
import time

GRID_M = 4.0           # one resampled point every 4 m
CHANNELS = ("t", "spd", "thr", "brk", "clu", "str", "gear", "rpm", "lat", "lon", "x", "y")


# ============================================================================ recording

class Recorder:
    def __init__(self, get_source, get_snap, out_dir, enabled):
        self.get_source = get_source      # () -> data source (IRacingSource has read_tel())
        self.get_snap = get_snap          # () -> latest Snapshot (track, car, session)
        self.out_dir = out_dir
        self.enabled = enabled            # () -> bool
        self.alive = True
        self.session = None               # dict saved to disk
        self.session_key = None
        self.path = None
        self.cur = []                     # samples of the current lap
        self.cur_valid = True
        self.cur_full = False             # lap started at the start/finish line
        self.t_start = 0.0
        self.prev = None
        self.saved_laps = 0
        self.status = "idle"
        os.makedirs(out_dir, exist_ok=True)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        period = 1 / 60
        nxt = time.perf_counter()
        while self.alive:
            nxt += period
            try:
                self._step()
            except Exception:
                self._reset_lap()
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            else:
                nxt = time.perf_counter()

    def _reset_lap(self):
        self.cur, self.cur_full, self.cur_valid, self.prev = [], False, True, None

    def _step(self):
        src = self.get_source()
        if not self.enabled() or src is None or not hasattr(src, "read_tel"):
            self.status = "off" if not self.enabled() else "idle"
            self._reset_lap()
            return
        d = src.read_tel()
        if not d or not d["on_track"] or d["track_len"] <= 0:
            self.status = "waiting"
            self._reset_lap()
            return
        snap = self.get_snap()
        key = tuple(str(k) for k in (snap.event_key or ())) + (str(snap.track_name),)
        if key != self.session_key:
            self._new_session(key, snap, d)
        self.status = "recording"

        pct = d["pct"]
        p = self.prev
        if p is not None:
            dp = pct - p["pct"]
            if p["pct"] > 0.85 and pct < 0.15:            # crossed start/finish
                frac = (1.0 - p["pct"]) / max(1e-6, (1.0 - p["pct"]) + pct)
                t_cross = p["t"] + (d["t"] - p["t"]) * frac
                if self.cur_full and self.cur:
                    self._finish_lap(t_cross, d["track_len"])
                self.cur, self.cur_full, self.cur_valid = [], True, not d["pit"]
                self.t_start = t_cross
            elif dp < -0.02 or dp > 0.05 or d["t"] < p["t"]:  # reset / tow / replay jump
                self.cur, self.cur_full = [], False
        if d["surface"] == 0 or d["pit"]:
            self.cur_valid = False
        self.cur.append((d["t"], pct, d["spd"], d["thr"], d["brk"], d["clu"], d["str"], d["gear"], d["rpm"],
                         d["lat"], d["lon"], d["yaw"]))
        self.prev = d

    def _new_session(self, key, snap, d):
        self.session_key = key
        self._reset_lap()
        now = datetime.datetime.now()
        me = snap.player
        self.session = {
            "started": int(time.time()), "track": snap.track_name or "Unknown track",
            "car": me.car_name if me else "", "session_type": snap.session_type,
            "track_len": d["track_len"], "laps": [],
        }
        safe = re.sub(r"[^A-Za-z0-9]+", "_", self.session["track"])[:40].strip("_")
        self.path = os.path.join(self.out_dir, f"{now:%Y%m%d_%H%M%S}_{safe}.json.gz")
        self.saved_laps = 0

    def _finish_lap(self, t_end, track_len):
        s = self.cur
        if len(s) < 60:
            return
        lap_time = t_end - self.t_start
        if lap_time < 10:
            return
        lap = build_lap(s, self.t_start, lap_time, track_len)
        if lap is None:
            return
        lap["n"] = len(self.session["laps"]) + 1
        lap["valid"] = bool(self.cur_valid)
        self.session["laps"].append(lap)
        save_session(self.path, self.session)
        self.saved_laps += 1


def build_lap(samples, t_start, lap_time, track_len):
    """Raw 60 Hz samples -> channels on a fixed distance grid + track map from yaw integration."""
    # raw arrays
    dist = [s[1] * track_len for s in samples]
    tt = [s[0] - t_start for s in samples]
    # make distance strictly increasing
    clean = []
    last = -1.0
    for i, d in enumerate(dist):
        if d > last + 0.01:
            clean.append(i)
            last = d
    if len(clean) < 30:
        return None
    S = [samples[i] for i in clean]
    D = [dist[i] for i in clean]
    T = [tt[i] for i in clean]
    # track map: integrate speed along heading
    xs, ys = [0.0], [0.0]
    for i in range(1, len(S)):
        dd = D[i] - D[i - 1]
        yaw = S[i][11]
        xs.append(xs[-1] + dd * math.cos(yaw))
        ys.append(ys[-1] + dd * math.sin(yaw))
    # close the loop (spread drift)
    ex, ey = xs[-1] - xs[0], ys[-1] - ys[0]
    n = len(xs) - 1
    xs = [x - ex * i / n for i, x in enumerate(xs)]
    ys = [y - ey * i / n for i, y in enumerate(ys)]

    raw = {
        "t": T, "spd": [s[2] for s in S], "thr": [s[3] for s in S], "brk": [s[4] for s in S],
        "clu": [s[5] for s in S], "str": [s[6] for s in S], "gear": [s[7] for s in S], "rpm": [s[8] for s in S],
        "lat": [s[9] for s in S], "lon": [s[10] for s in S], "x": xs, "y": ys,
    }
    # add start / end so the grid covers the full lap
    D2 = [0.0] + D + [track_len]
    for k, v in raw.items():
        if k == "t":
            raw[k] = [0.0] + v + [lap_time]
        else:
            raw[k] = [v[0]] + v + [v[-1]]
    npts = max(200, int(track_len / GRID_M))
    grid = [track_len * i / (npts - 1) for i in range(npts)]
    out = {"time": round(lap_time, 3), "dist": round(track_len, 1)}
    for k, v in raw.items():
        res = _interp(grid, D2, v, step=(k == "gear"))
        nd = 0 if k in ("gear", "rpm") else (3 if k in ("t", "thr", "brk", "clu", "str") else 2)
        out[k] = [round(x, nd) if nd else int(round(x)) for x in res]
    return out


def _interp(grid, xs, ys, step=False):
    out, j, n = [], 0, len(xs)
    for g in grid:
        while j < n - 2 and xs[j + 1] < g:
            j += 1
        x0, x1 = xs[j], xs[j + 1]
        if step or x1 == x0:
            out.append(ys[j] if g < x1 else ys[j + 1])
        else:
            f = min(1.0, max(0.0, (g - x0) / (x1 - x0)))
            out.append(ys[j] + (ys[j + 1] - ys[j]) * f)
    return out


# ============================================================================== storage

def save_session(path, session):
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump(session, f, separators=(",", ":"))
    os.replace(tmp, path)


def load_session(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


_index_cache = {}


def list_sessions(folder):
    """[(path, meta)] newest first; meta = started, track, car, laps, best."""
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "*.json.gz")), reverse=True):
        try:
            m = os.path.getmtime(p)
            c = _index_cache.get(p)
            if not c or c[0] != m:
                s = load_session(p)
                laps = s.get("laps", [])
                valid = [l["time"] for l in laps if l.get("valid")]
                meta = {"started": s.get("started", 0), "track": s.get("track", "?"), "car": s.get("car", ""),
                        "session_type": s.get("session_type", ""), "laps": len(laps),
                        "best": min(valid or [l["time"] for l in laps] or [0])}
                c = (m, meta)
                _index_cache[p] = c
            if c[1]["laps"]:
                out.append((p, c[1]))
        except Exception:
            continue
    return out


# ============================================================================= analysis

def delta(ref, cmp):
    """Time difference cmp - ref at every grid point (negative = cmp is faster)."""
    a, b = ref["t"], cmp["t"]
    n = min(len(a), len(b))
    return [b[i] - a[i] for i in range(n)]


def _smooth(v, w=5):
    out, n = [], len(v)
    for i in range(n):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        out.append(sum(v[lo:hi]) / (hi - lo))
    return out


def find_corners(lap, min_drop_kmh=12.0, merge_m=120.0):
    """Corners = local speed minima with a real drop before them."""
    spd = _smooth([v * 3.6 for v in lap["spd"]], 4)
    n = len(spd)
    step = lap["dist"] / max(1, n - 1)
    win = max(3, int(60 / step))
    minima = []
    for i in range(win, n - win):
        if spd[i] == min(spd[i - win:i + win + 1]):
            before = max(spd[max(0, i - int(400 / step)):i + 1])
            if before - spd[i] >= min_drop_kmh:
                if minima and (i - minima[-1]) * step < merge_m:
                    if spd[i] < spd[minima[-1]]:
                        minima[-1] = i
                else:
                    minima.append(i)
    return minima


def corner_stats(lap, apex, step, ref_apex=None):
    """Stats for one corner around apex index (uses ref_apex window if given)."""
    a = ref_apex if ref_apex is not None else apex
    n = len(lap["spd"])
    lo = max(0, a - int(350 / step))
    hi = min(n - 1, a + int(250 / step))
    w0 = max(1, int(60 / step))
    a0, a1 = max(0, a - w0), min(n - 1, a + w0)
    seg_spd = lap["spd"][a0:a1 + 1]
    i_min = a0 + seg_spd.index(min(seg_spd)) if seg_spd else a
    # braking point: going back from apex, start of the continuous braking zone
    bp = None
    j = i_min
    while j > lo and lap["brk"][j] < 0.05:
        j -= 1
    if lap["brk"][j] >= 0.05:
        while j > lo and lap["brk"][j - 1] >= 0.05:
            j -= 1
        bp = j
    brk_zone = lap["brk"][bp:i_min + 1] if bp is not None else [0.0]
    # throttle in the corner: average throttle +-40 m around the apex
    w = max(1, int(40 / step))
    thr_mid = lap["thr"][max(0, i_min - w):min(n, i_min + w + 1)]
    # full throttle point after apex
    k = i_min
    while k < hi and lap["thr"][k] < 0.95:
        k += 1
    exit_i = min(n - 1, i_min + int(150 / step))
    return {
        "apex_m": i_min * step,
        "brake_m": bp * step if bp is not None else None,
        "brake_max": max(brk_zone) * 100,
        "min_kmh": lap["spd"][i_min] * 3.6,
        "thr_corner": sum(thr_mid) / len(thr_mid) * 100,
        "full_thr_m": k * step if k < hi else None,
        "exit_kmh": lap["spd"][exit_i] * 3.6,
        "gear": lap["gear"][i_min],
        "t_in": lap["t"][lo], "t_out": lap["t"][hi],
    }


def compare_corners(ref, cmp):
    step = ref["dist"] / max(1, len(ref["spd"]) - 1)
    rows = []
    for n, apex in enumerate(find_corners(ref), 1):
        A = corner_stats(ref, apex, step)
        B = corner_stats(cmp, apex, step, ref_apex=apex)
        dt = (B["t_out"] - B["t_in"]) - (A["t_out"] - A["t_in"])
        rows.append({"n": n, "A": A, "B": B, "dt": dt})
    return rows


# =========================================================================== demo data

def demo_session():
    """Synthetic 4.3 km track with 9 corners and 6 laps - lets you try the analysis without iRacing."""
    L = 4300.0
    corners = [(380, 95, 0.9), (900, 140, 0.6), (1350, 70, 1.2), (1800, 180, -0.5), (2250, 110, 0.8),
               (2650, 85, 1.0), (3100, 160, -0.4), (3550, 65, 1.1), (3950, 120, 0.7)]
    rnd = random.Random(3)
    laps = []
    npts = int(L / GRID_M)
    for lapn in range(1, 7):
        # each lap: slightly different braking points / corner speeds
        cs = [(d + rnd.uniform(-8, 8), v + rnd.uniform(-4, 3) - (3 if lapn == 1 else 0), k) for d, v, k in corners]
        dist = [L * i / (npts - 1) for i in range(npts)]
        vmax, acc, dec = 255 / 3.6, 6.5, 13.0 + rnd.uniform(-0.8, 0.8)
        v = []
        for d in dist:
            lim = vmax
            for cd, cv, _ in cs:
                cv /= 3.6
                dd = d - cd
                lim = min(lim, math.sqrt(cv * cv + 2 * (acc if dd > 0 else dec) * abs(dd)))
            v.append(lim)
        t, tt = 0.0, [0.0]
        for i in range(1, npts):
            ds = dist[i] - dist[i - 1]
            t += ds / max(1.0, (v[i] + v[i - 1]) / 2)
            tt.append(t)
        thr, brk, stv, gear, rpm, lat, lon, xs, ys = [], [], [], [], [], [], [], [], []
        turn_k = 2 * math.pi / (sum(k for _, _, k in cs) * 60 * math.sqrt(math.pi))  # loop closes at 360°
        heading, x, y = 0.0, 0.0, 0.0
        for i in range(npts):
            dv = (v[min(npts - 1, i + 1)] - v[max(0, i - 1)])
            if dv < -0.15:
                b = min(1.0, -dv / 1.2) * (0.9 + 0.08 * math.sin(i / 9))
                brk.append(b)
                thr.append(0.0)
            elif dv > 0.05:
                brk.append(0.0)
                thr.append(min(1.0, 0.55 + dv / 0.6))
            else:
                brk.append(0.0)
                thr.append(0.35 if v[i] < vmax * 0.9 else 1.0)
            curv = 0.0
            for cd, cv, k in cs:
                curv += k * math.exp(-((dist[i] - cd) / 60) ** 2)
            stv.append(curv * 1.4)
            g = 1 + min(5, int(v[i] * 3.6 / 45))
            gear.append(g)
            rpm.append(int(4200 + (v[i] * 3.6 % 45) / 45 * 3800))
            lat.append(curv * 9)
            lon.append(dv * 5)
            heading += curv * GRID_M * turn_k
            x += GRID_M * math.cos(heading)
            y += GRID_M * math.sin(heading)
            xs.append(x)
            ys.append(y)
        ex, ey = xs[-1] - xs[0], ys[-1] - ys[0]
        xs = [a - ex * i / (npts - 1) for i, a in enumerate(xs)]
        ys = [a - ey * i / (npts - 1) for i, a in enumerate(ys)]
        laps.append({"n": lapn, "valid": lapn != 4, "time": round(tt[-1], 3), "dist": L, "t": tt, "spd": v,
                     "thr": thr, "brk": brk, "clu": [0.0] * npts, "str": stv, "gear": gear, "rpm": rpm,
                     "lat": lat, "lon": lon, "x": xs, "y": ys})
    return {"started": int(time.time()) - 1800, "track": "Demo Raceway", "car": "Porsche 911 GT3 R (992)",
            "session_type": "Practice", "track_len": L, "laps": laps}
