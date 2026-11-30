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
    car_name: str = ""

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
    time_total: float = -1.0
    laps_left: int = -1
    laps_total: int = -1
    track_temp: float | None = None
    track_name: str = ""
    player_idx: int = -1
    cars: dict = field(default_factory=dict)        # idx -> Car
    class_sof: dict = field(default_factory=dict)   # class_id -> sof
    class_lap_time: dict = field(default_factory=dict)  # class_id -> szac. czas okrążenia
    category: str = ""          # Road / SportsCar / FormulaCar / Oval / DirtRoad / DirtOval
    session_state: int = 0      # 4 = wyścig trwa, 5 = flaga w szachownicę, 6 = cool down
    event_key: tuple = ()       # (SubSessionID, SessionNum) - identyfikator sesji
    incidents: int = 0
    series: str = ""

    @property
    def player(self) -> Car | None:
        return self.cars.get(self.player_idx)


@dataclass
class FastData:
    """Dane odświeżane 30x/s: pedały, kierownica i otoczenie auta (radar)."""
    connected: bool = False
    throttle: float = 0.0     # 0..1
    brake: float = 0.0
    clutch: float = 0.0       # 0..1 = wciśnięcie pedału
    steer: float = 0.0        # rad, + = w lewo
    steer_max: float = 0.0    # rad
    gear: int = 0
    speed: float = 0.0        # m/s
    rpm: float = 0.0
    left_right: int = 0       # iRacing CarLeftRight (0 off, 1 clear, 2 L, 3 R, 4 LR, 5 2xL, 6 2xR)
    near: list = field(default_factory=list)  # [(odległość_m, idx)], + = przed nami
    on_track: bool = False
    delta: float = 0.0        # live delta to the reference lap [s], - = faster
    delta_ok: bool = False
    delta_rate: float = 0.0   # d(delta)/dt: < 0 = gaining right now
    ref_time: float = -1.0    # lap time of the delta reference lap
    session_type: str = ""    # uzupełniane z ostatniego Snapshot (np. do ukrywania radaru w kwalifikacjach)


CAR_LEFT, CAR_RIGHT, CAR_LR, TWO_LEFT, TWO_RIGHT = 2, 3, 4, 5, 6
RADAR_RANGE = 30.0  # m


def _near_cars(me_idx, pcts, on_pit, surface, track_len):
    if me_idx < 0 or me_idx >= len(pcts) or track_len <= 0:
        return []
    me = pcts[me_idx]
    if me < 0:
        return []
    out = []
    for i, p in enumerate(pcts):
        if i == me_idx or p < 0:
            continue
        if (i < len(on_pit) and on_pit[i]) or (i < len(surface) and surface[i] in (-1, 1, 2)):
            continue  # pit / garaż / nie na torze
        d = p - me
        if d > 0.5:
            d -= 1.0
        elif d < -0.5:
            d += 1.0
        d *= track_len
        if abs(d) <= RADAR_RANGE:
            out.append((d, i))
    out.sort(key=lambda x: abs(x[0]))
    return out


def _track_len_m(s) -> float:
    try:
        v, unit = str(s).split()[:2]
        v = float(v)
        return v * 1000 if unit.lower().startswith("km") else v * 1609.34
    except (ValueError, AttributeError):
        return 0.0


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
        self._track_len = 0.0
        self._player = -1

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
        snap.category = str(wi.get("Category", "") or "")
        snap.session_state = int(ir["SessionState"] or 0)
        snap.event_key = (wi.get("SubSessionID"), snum)
        snap.incidents = int(ir["PlayerCarMyIncidentCount"] or 0)
        snap.series = str(wi.get("SeriesName", "") or wi.get("EventType", "") or "")
        self._track_len = _track_len_m(wi.get("TrackLength", ""))
        self._player = di.get("DriverCarIdx", -1)
        snap.player_idx = di.get("DriverCarIdx", -1)
        snap.time_left = ir["SessionTimeRemain"] or -1
        try:
            snap.time_total = float(str(sess.get("SessionTime", "")).split()[0])
        except (ValueError, IndexError):
            snap.time_total = -1.0
        try:
            snap.laps_total = int(sess.get("SessionLaps"))
        except (TypeError, ValueError):
            snap.laps_total = -1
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
                car_name=d.get("CarScreenName", "") or "",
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

    def read_tel(self):
        """Player car channels for telemetry recording (60 Hz)."""
        if not (self.started and self.ir.is_initialized and self.ir.is_connected):
            return None
        ir = self.ir
        g = lambda k, d=0: (ir[k] if ir[k] is not None else d)
        surf = g("PlayerTrackSurface", -1)
        return {
            "t": float(g("SessionTime", 0.0)), "pct": float(g("LapDistPct", 0.0)),
            "spd": float(g("Speed", 0.0)), "thr": float(g("Throttle", 0.0)), "brk": float(g("Brake", 0.0)),
            "clu": 1.0 - float(g("Clutch", 1.0)), "str": float(g("SteeringWheelAngle", 0.0)),
            "gear": int(g("Gear", 0)), "rpm": float(g("RPM", 0.0)), "lat": float(g("LatAccel", 0.0)),
            "lon": float(g("LongAccel", 0.0)), "yaw": float(g("Yaw", 0.0)),
            "surface": int(surf), "pit": bool(g("OnPitRoad", False)),
            "on_track": bool(g("IsOnTrack", False)) and int(surf) != -1, "track_len": self._track_len,
        }

    def read_fast(self) -> FastData:
        if not (self.started and self.ir.is_initialized and self.ir.is_connected):
            return FastData()
        ir = self.ir
        g = lambda k, d=0: (ir[k] if ir[k] is not None else d)
        f = FastData(connected=True)
        f.throttle = float(g("Throttle", 0.0))
        f.brake = float(g("Brake", 0.0))
        f.clutch = 1.0 - float(g("Clutch", 1.0))
        f.steer = float(g("SteeringWheelAngle", 0.0))
        f.steer_max = float(g("SteeringWheelAngleMax", 0.0))
        f.gear = int(g("Gear", 0))
        f.speed = float(g("Speed", 0.0))
        f.rpm = float(g("RPM", 0.0))
        f.left_right = int(g("CarLeftRight", 0))
        f.on_track = bool(g("IsOnTrack", False))
        ref = {"session": "LapDeltaToSessionBestLap", "optimal": "LapDeltaToOptimalLap"}.get(
            getattr(self, "delta_ref", "session"), "LapDeltaToBestLap")
        f.delta = float(g(ref, 0.0))
        f.delta_ok = bool(g(ref + "_OK", False))
        f.delta_rate = float(g(ref + "_DD", 0.0))
        if f.on_track:
            f.near = _near_cars(self._player, g("CarIdxLapDistPct", []) or [], g("CarIdxOnPitRoad", []) or [],
                                g("CarIdxTrackSurface", []) or [], self._track_len)
        return f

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
            name = "You (demo)" if i == 7 else _NAMES[i % len(_NAMES)]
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
                        time_left=max(0.0, 40 * 60 - t), time_total=40 * 60.0, track_temp=31.4,
                        track_name="Circuit de Spa-Francorchamps", player_idx=self.player,
                        category="SportsCar", session_state=4, event_key=("demo", 0), incidents=2,
                        series="GT Sprint Series")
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
                car_name="Porsche 911 GT3 R (992)" if d["cls"] == 1 else "BMW M4 GT4",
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

    def read_fast(self) -> FastData:
        t = time.time() - self.t0
        ph = t % 12.0  # 12-sekundowy "zakręt": hamowanie -> skręt -> gaz
        f = FastData(connected=True, on_track=True)
        f.brake = max(0.0, min(1.0, 1.0 - abs(ph - 2.0) / 1.2)) if ph < 3.2 else 0.0
        f.throttle = 0.0 if ph < 3.3 else min(1.0, (ph - 3.3) / 2.0) * (0.85 + 0.15 * math.sin(t * 3))
        f.clutch = max(0.0, 1.0 - abs(ph - 1.6) / 0.25) if 1.3 < ph < 1.9 else 0.0
        f.steer_max = math.radians(270)
        f.steer = math.radians(95) * math.sin(max(0.0, ph - 2.0) / 5.0 * math.pi) if ph > 2.0 and ph < 7.0 else 0.0
        f.gear = 2 if ph < 4 else (3 if ph < 7 else 4)
        f.speed = (120 - 60 * f.brake + 40 * f.throttle) / 3.6
        f.rpm = 5200 + 2000 * f.throttle
        f.delta = 0.45 * math.sin(t / 9.0) - 0.1
        f.delta_rate = 0.05 * math.cos(t / 9.0)
        f.delta_ok = True
        # radar: auto, które dojeżdża z tyłu, jedzie obok i wychodzi przed nas
        d = 14.0 * math.sin(t / 3.0)
        f.near = [(d, 99)]
        if abs(d) < 5.5:
            f.left_right = CAR_LEFT
        d2 = -22.0 + (t * 3.0) % 40
        f.near.append((d2, 98))
        f.near.sort(key=lambda x: abs(x[0]))
        return f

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
