"""
Źródła danych dla overlaya:
  * IRacingSource - prawdziwe dane z iRacing (pamięć współdzielona przez pyirsdk)
  * DemoSource    - symulowany wyścig, żeby można było ustawić overlaye bez iRacinga

Oba zwracają ten sam obiekt Snapshot, więc okna overlaya nie wiedzą skąd są dane.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from irating import calc_irating_changes, strength_of_field


# --------------------------------------------------------------------------- model

@dataclass
class Car:
    idx: int
    number: str
    name: str
    irating: int
    lic: str            # np. "A 3.45"
    class_id: int
    class_name: str
    class_color: str    # "#rrggbb"
    lap: int = 0        # okrążenia ukończone
    pct: float = 0.0    # pozycja na okrążeniu 0..1
    est_time: float = 0.0
    last: float = -1.0
    best: float = -1.0
    on_pit: bool = False
    in_world: bool = True
    pos: int = 0        # pozycja ogólna
    class_pos: int = 0  # pozycja w klasie
    gap: float = 0.0    # strata do lidera klasy [s]
    gap_laps: int = 0   # strata w okrążeniach do lidera klasy
    start_pos: int = 0  # pozycja startowa w klasie
    ir_delta: float | None = None
    is_player: bool = False

    @property
    def dist(self) -> float:
        return self.lap + self.pct


@dataclass
class Snapshot:
    connected: bool = False
    source: str = ""
    session_type: str = ""          # "Race", "Practice", "Qualify", ...
    is_race: bool = False
    time_left: float = -1.0
    laps_left: int = -1
    track_temp: float | None = None
    track_name: str = ""
    player_idx: int = -1
    cars: dict = field(default_factory=dict)        # idx -> Car
    class_sof: dict = field(default_factory=dict)   # class_id -> sof
    class_lap_time: dict = field(default_factory=dict)  # class_id -> szac. czas okrążenia

    @property
    def player(self) -> Car | None:
        return self.cars.get(self.player_idx)


# --------------------------------------------------------------------- wspólna logika

LIC_COLORS = {
    "R": "#c8102e", "D": "#f2711c", "C": "#e8c400",
    "B": "#21ba45", "A": "#2185d0", "P": "#1b1c1d", "W": "#555555",
}
DEFAULT_CLASS_COLORS = ["#ffda59", "#33ceff", "#ff5888", "#ae6bff", "#53ff77", "#ff9a3c"]


def lic_color(lic: str) -> str:
    return LIC_COLORS.get((lic or "R")[0].upper(), "#555555")


def finalize(snap: Snapshot) -> Snapshot:
    """Uzupełnia pozycje w klasie, luki, SOF i prognozę iRatingu."""
    by_class: dict[int, list[Car]] = {}
    for c in snap.cars.values():
        by_class.setdefault(c.class_id, []).append(c)

    for cid, cars in by_class.items():
        # jeśli sim nie podał pozycji w klasie - sortuj po pozycji/dystansie/okrążeniu
        if not snap.is_race or not all(c.class_pos > 0 for c in cars):
            if snap.is_race:
                cars.sort(key=lambda c: (c.pos if c.pos > 0 else 999, -c.dist))
            else:
                cars.sort(key=lambda c: (c.best if c.best > 0 else 1e9, c.pos or 999))
            for i, c in enumerate(cars, 1):
                c.class_pos = i
        cars.sort(key=lambda c: c.class_pos)

        leader = cars[0]
        for c in cars:
            if snap.is_race:
                lap_diff = leader.dist - c.dist
                c.gap_laps = int(lap_diff) if lap_diff >= 1.0 else 0
            else:
                c.gap_laps = 0
                if c.best > 0 and leader.best > 0:
                    c.gap = c.best - leader.best
            if c.start_pos <= 0:
                c.start_pos = c.class_pos

        snap.class_sof[cid] = strength_of_field([c.irating for c in cars])

        if snap.is_race:
            entries = [(c.idx, c.irating if c.irating > 0 else 1350, c.class_pos, True) for c in cars]
            for idx, d in calc_irating_changes(entries).items():
                snap.cars[idx].ir_delta = d
    return snap


# ------------------------------------------------------------------------ iRacing

def _hex_color(v, fallback: str) -> str:
    try:
        if isinstance(v, str):
            v = int(v, 16)
        v = int(v)
        if v <= 0:
            return fallback
        return "#%06x" % (v & 0xFFFFFF)
    except (TypeError, ValueError):
        return fallback


class IRacingSource:
    name = "iRacing"

    def __init__(self):
        import irsdk  # pyirsdk
        self.ir = irsdk.IRSDK()
        self.started = False
        self._start_positions: dict[int, int] = {}
        self._session_key = None
        self._best: dict[int, float] = {}   # pamięć czasów - nie znikają po zjeździe do pitu/garażu
        self._last: dict[int, float] = {}

    def _ensure(self) -> bool:
        if self.started and not (self.ir.is_initialized and self.ir.is_connected):
            self.ir.shutdown()
            self.started = False
        if not self.started:
            self.started = self.ir.startup()
        return self.started and self.ir.is_initialized and self.ir.is_connected

    def read(self) -> Snapshot:
        if not self._ensure():
            return Snapshot(connected=False, source=self.name)
        ir = self.ir
        ir.freeze_var_buffer_latest()
        try:
            return self._read(ir)
        finally:
            ir.unfreeze_var_buffer_latest()

    def _read(self, ir) -> Snapshot:
        snap = Snapshot(connected=True, source=self.name)
        di = ir["DriverInfo"] or {}
        si = ir["SessionInfo"] or {}
        wi = ir["WeekendInfo"] or {}
        snum = ir["SessionNum"] or 0
        sessions = si.get("Sessions") or []
        sess = sessions[snum] if snum < len(sessions) else {}

        snap.session_type = sess.get("SessionType", "") or ""
        snap.is_race = "race" in snap.session_type.lower()
        snap.track_name = wi.get("TrackDisplayName", "")
        snap.player_idx = di.get("DriverCarIdx", -1)
        snap.time_left = ir["SessionTimeRemain"] or -1
        laps = ir["SessionLapsRemainEx"]
        snap.laps_left = laps if laps is not None and laps < 10000 else -1
        snap.track_temp = ir["TrackTempCrew"]

        lap_c = ir["CarIdxLapCompleted"] or []
        pct = ir["CarIdxLapDistPct"] or []
        est = ir["CarIdxEstTime"] or []
        last = ir["CarIdxLastLapTime"] or []
        best = ir["CarIdxBestLapTime"] or []
        pit = ir["CarIdxOnPitRoad"] or []
        pos = ir["CarIdxPosition"] or []
        cpos = ir["CarIdxClassPosition"] or []
        f2 = ir["CarIdxF2Time"] or []
        surf = ir["CarIdxTrackSurface"] or []

        # pozycje z wyników sesji (practice/quali albo gdy live pozycje są 0)
        # reset pamięci przy nowej sesji
        key = (wi.get("SessionID"), wi.get("SubSessionID"), snum)
        if key != self._session_key:
            self._session_key = key
            self._best, self._last = {}, {}
            self._start_positions = {}
            qual = (ir["QualifyResultsInfo"] or {}).get("Results") or []
            for r in qual:
                self._start_positions[r.get("CarIdx")] = r.get("ClassPosition", -1) + 1

        res_pos, res = {}, {}
        for r in sess.get("ResultsPositions") or []:
            res_pos[r.get("CarIdx")] = (r.get("Position", 0), r.get("ClassPosition", -1) + 1)
            res[r.get("CarIdx")] = r

        class_colors = {}
        for d in di.get("Drivers") or []:
            idx = d.get("CarIdx", -1)
            if idx < 0 or d.get("CarIsPaceCar") or d.get("IsSpectator") or d.get("UserID", 0) == -1:
                continue
            cid = d.get("CarClassID", 0)
            if cid not in class_colors:
                class_colors[cid] = _hex_color(
                    d.get("CarClassColor"), DEFAULT_CLASS_COLORS[len(class_colors) % len(DEFAULT_CLASS_COLORS)])
            est_lap = d.get("CarClassEstLapTime") or 0
            if est_lap:
                snap.class_lap_time[cid] = float(est_lap)

            g = lambda arr, default=0: arr[idx] if idx < len(arr) else default
            c = Car(
                idx=idx,
                number=str(d.get("CarNumber", "")),
                name=d.get("UserName", "") or d.get("TeamName", ""),
                irating=int(d.get("IRating", 0) or 0),
                lic=d.get("LicString", "R 0.00") or "R 0.00",
                class_id=cid,
                class_name=d.get("CarClassShortName") or d.get("CarScreenNameShort") or "",
                class_color=class_colors[cid],
                lap=max(int(g(lap_c, 0)), 0),
                pct=max(float(g(pct, 0.0)), 0.0),
                est_time=float(g(est, 0.0)),
                last=float(g(last, -1.0)),
                best=float(g(best, -1.0)),
                on_pit=bool(g(pit, False)),
                in_world=int(g(surf, -1)) != -1,
                pos=int(g(pos, 0)),
                class_pos=int(g(cpos, 0)),
                is_player=(idx == snap.player_idx),
            )
            if c.pos <= 0 and idx in res_pos:
                c.pos, c.class_pos = res_pos[idx]
            # czasy: telemetria daje -1 gdy auto jest w garażu -> bierz z wyników sesji / pamięci
            r = res.get(idx) or {}
            for t_ in (r.get("FastestTime", -1) or -1, self._best.get(idx, -1)):
                if t_ and t_ > 0 and (c.best <= 0 or t_ < c.best):
                    c.best = float(t_)
            if c.best > 0:
                self._best[idx] = c.best
            if c.last <= 0:
                c.last = float(r.get("LastTime", -1) or -1)
                if c.last <= 0:
                    c.last = self._last.get(idx, -1.0)
            if c.last > 0:
                self._last[idx] = c.last
            if snap.is_race:
                c.gap = float(g(f2, 0.0))
            snap.cars[idx] = c

        finalize(snap)

        if snap.is_race:
            # luka do lidera klasy (F2Time jest do lidera ogólnego)
            leaders = {}
            for c in snap.cars.values():
                if c.class_pos == 1:
                    leaders[c.class_id] = c.gap
            for c in snap.cars.values():
                c.gap = max(c.gap - leaders.get(c.class_id, 0.0), 0.0)
                if c.idx not in self._start_positions and c.class_pos > 0:
                    self._start_positions[c.idx] = c.class_pos
                c.start_pos = self._start_positions.get(c.idx, c.class_pos)
        return snap

    def close(self):
        if self.started:
            self.ir.shutdown()


# --------------------------------------------------------------------------- demo

_NAMES = [
    "Max Verstappen", "Jan Kowalski", "Lando Norris", "Piotr Nowak", "Charles Leclerc",
    "Anna Wiśniewska", "Oscar Piastri", "Tomasz Zieliński", "George Russell", "Kamil Mazur",
    "Lewis Hamilton", "Ewa Kamińska", "Fernando Alonso", "Michał Lewandowski", "Carlos Sainz",
    "Paweł Wójcik", "Kimi Antonelli", "Marta Dąbrowska", "Pierre Gasly", "Adam Szymański",
    "Esteban Ocon", "Robert Kubica", "Nico Hulkenberg", "Karol Krawczyk",
]


class DemoSource:
    """Symulowany wyścig multiclass (GT3 + GT4), gracz to 'Ty (demo)'."""
    name = "Demo"

    def __init__(self, n_cars: int = 24):
        rnd = random.Random(7)
        self.t0 = time.time()
        self.cars = []
        lics = ["A", "A", "B", "B", "B", "C", "C", "D", "P"]
        for i in range(n_cars):
            gt3 = i < n_cars * 0.6
            ir = int(max(600, rnd.gauss(2400 if gt3 else 1700, 700)))
            name = "Ty (demo)" if i == 7 else _NAMES[i % len(_NAMES)]
            self.cars.append(dict(
                idx=i, name=name, ir=ir, lic=f"{rnd.choice(lics)} {rnd.uniform(1.5, 4.99):.2f}",
                cls=(1 if gt3 else 2), lap_t=(rnd.uniform(98.5, 101.5) if gt3 else rnd.uniform(106, 110)),
                offset=rnd.uniform(0, 0.25), number=str(rnd.randint(1, 99)),
                best=None, last=None,
            ))
        self.player = 7

    def read(self) -> Snapshot:
        t = time.time() - self.t0
        snap = Snapshot(connected=True, source=self.name, session_type="Race", is_race=True,
                        time_left=max(0.0, 40 * 60 - t), track_temp=31.4,
                        track_name="Circuit de Spa-Francorchamps", player_idx=self.player)
        snap.class_lap_time = {1: 100.0, 2: 108.0}
        for d in self.cars:
            # lekka zmienność tempa, żeby pozycje się zmieniały
            lap_t = d["lap_t"] + 0.8 * math.sin(t / 37 + d["idx"])
            dist = t / lap_t + d["offset"]
            lap, p = int(dist), dist % 1.0
            if lap >= 1:
                lt = lap_t + random.uniform(-0.3, 0.3)
                if d["last"] is None or int(d.get("_lap", 0)) != lap:
                    d["last"] = lt
                    d["best"] = lt if d["best"] is None else min(d["best"], lt)
                    d["_lap"] = lap
            snap.cars[d["idx"]] = Car(
                idx=d["idx"], number=d["number"], name=d["name"], irating=d["ir"], lic=d["lic"],
                class_id=d["cls"], class_name="GT3" if d["cls"] == 1 else "GT4",
                class_color=DEFAULT_CLASS_COLORS[0] if d["cls"] == 1 else DEFAULT_CLASS_COLORS[1],
                lap=lap, pct=p, est_time=p * lap_t,
                last=d["last"] or -1, best=d["best"] or -1,
                on_pit=(0.97 < p or p < 0.02) and d["idx"] % 5 == 0,
                is_player=d["idx"] == self.player,
            )
        # pozycje ogólne wg dystansu
        order = sorted(snap.cars.values(), key=lambda c: -c.dist)
        for i, c in enumerate(order, 1):
            c.pos = i
        finalize(snap)
        # luka do lidera klasy w sekundach
        for cid in (1, 2):
            cls = [c for c in snap.cars.values() if c.class_id == cid]
            leader = min(cls, key=lambda c: c.class_pos)
            for c in cls:
                c.gap = (leader.dist - c.dist) * snap.class_lap_time[cid]
                # pozycje startowe = kolejność z offsetu (stała)
            for i, c in enumerate(sorted(cls, key=lambda c: -self.cars[c.idx]["offset"]), 1):
                c.start_pos = i
        return snap

    def close(self):
        pass


# ------------------------------------------------------------------- relative calc

def relative_rows(snap: Snapshot, ahead: int = 3, behind: int = 3):
    """
    Zwraca listę (car, gap_s, lap_state) posortowaną od auta najdalej z przodu.
    gap_s < 0 -> auto przed nami; lap_state: +1 dubluje nas / jest okrążenie przed,
    -1 zdublowany przez nas, 0 to samo okrążenie.
    """
    me = snap.player
    if not me:
        return []
    lap_t = snap.class_lap_time.get(me.class_id) or (me.best if me.best > 0 else 100.0)
    rows = []
    for c in snap.cars.values():
        if not c.in_world and not c.is_player:
            continue
        dpct = c.pct - me.pct
        if dpct > 0.5:
            dpct -= 1.0
        elif dpct < -0.5:
            dpct += 1.0
        if c.is_player:
            gap = 0.0
        else:
            gap = c.est_time - me.est_time
            if gap > lap_t / 2:
                gap -= lap_t
            elif gap < -lap_t / 2:
                gap += lap_t
            if gap == 0.0:  # brak est_time - przelicz z dystansu
                gap = dpct * lap_t
        lap_state = 0
        if snap.is_race and not c.is_player:
            diff = c.dist - me.dist
            lap_state = 1 if diff > 0.5 else (-1 if diff < -0.5 else 0)
        rows.append((c, -gap, lap_state, dpct))

    rows.sort(key=lambda r: -r[3])
    i_me = next(i for i, r in enumerate(rows) if r[0].is_player)
    sel = rows[max(0, i_me - ahead): i_me + behind + 1]
    return [(c, g, s) for c, g, s, _ in sel]
