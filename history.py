"""
Historia wyścigów i licencje - zapisywane lokalnie (history.json obok programu).

iRacing podaje w sesji tylko licencję i iRating dla kategorii, w której jeździsz,
więc pasek licencji uzupełnia się po wejściu do sesji danej kategorii.
Wyścig zapisuje się, gdy dojedziesz do flagi w szachownicę z włączoną aplikacją.
"""
from __future__ import annotations

import json
import os
import time

from telemetry import Snapshot

CATEGORIES = [  # (klucz, nazwa wyświetlana, skrót)
    ("Oval", "Oval", "OVAL"),
    ("SportsCar", "Sports Car", "SPORTS"),
    ("FormulaCar", "Formula", "FORMULA"),
    ("DirtOval", "Dirt Oval", "D-OVAL"),
    ("DirtRoad", "Dirt Road", "D-ROAD"),
]
_ALIASES = {"road": "SportsCar", "sportscar": "SportsCar", "sports_car": "SportsCar",
            "formulacar": "FormulaCar", "formula_car": "FormulaCar", "formula": "FormulaCar",
            "oval": "Oval", "dirtoval": "DirtOval", "dirt_oval": "DirtOval",
            "dirtroad": "DirtRoad", "dirt_road": "DirtRoad"}


def norm_category(c: str) -> str:
    return _ALIASES.get((c or "").replace(" ", "").lower(), c or "")


class History:
    MAX_RACES = 100

    def __init__(self, path: str):
        self.path = path
        self.data = {"licenses": {}, "races": []}
        self._recorded = set()
        self.changed = False
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.data["licenses"] = d.get("licenses", {}) or {}
            self.data["races"] = d.get("races", []) or []
        except (OSError, ValueError):
            pass
        self._recorded = {tuple(r.get("key", [])) for r in self.data["races"]}

    @property
    def races(self):
        return self.data["races"]

    @property
    def licenses(self):
        return self.data["licenses"]

    def save(self):
        if not self.changed:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1, ensure_ascii=False)
            self.changed = False
        except OSError:
            pass

    # ---------------------------------------------------------------- aktualizacja
    def observe(self, snap: Snapshot, demo: bool = False):
        """Wołane po każdym odczycie: zapamiętuje licencję i zapisuje zakończony wyścig."""
        if not snap.connected or demo:
            return
        me = snap.player
        if not me:
            return
        cat = norm_category(snap.category)
        if cat and me.irating > 0:
            cur = self.licenses.get(cat)
            new = {"lic": me.lic, "ir": me.irating, "t": int(time.time())}
            if not cur or cur.get("lic") != me.lic or cur.get("ir") != me.irating:
                self.licenses[cat] = new
                self.changed = True

        key = tuple(str(k) for k in snap.event_key)
        if (snap.is_race and snap.session_state >= 5 and me.class_pos > 0 and key
                and key not in self._recorded and me.lap > 0):
            self._recorded.add(key)
            cls = [c for c in snap.cars.values() if c.class_id == me.class_id]
            session_best = min((c.best for c in cls if c.best > 0), default=-1)
            self.races.insert(0, {
                "key": list(key),
                "t": int(time.time()),
                "track": snap.track_name,
                "car": me.car_name,
                "class": me.class_name,
                "series": snap.series,
                "category": cat,
                "sof": snap.class_sof.get(me.class_id, 0),
                "start": me.start_pos,
                "finish": me.class_pos,
                "cars": len(cls),
                "best": me.best,
                "session_best": session_best,
                "inc": snap.incidents,
                "ir": me.irating,
                "ir_gain": round(me.ir_delta) if me.ir_delta is not None else None,
                "lic": me.lic,
            })
            del self.races[self.MAX_RACES:]
            self.changed = True
            self.save()


def demo_races():
    """Przykładowe wyścigi do podglądu w trybie demo."""
    now = int(time.time())
    return [
        {"t": now - 3600, "track": "Motorsport Arena Oschersleben", "car": "Porsche 911 Cup (992.2)",
         "class": "Cup", "series": "iRacing Porsche Cup", "sof": 2978, "start": 6, "finish": 3, "cars": 24,
         "best": 82.682, "session_best": 82.682, "inc": 10, "ir_gain": 26, "ir": 5483, "lic": "B 2.23"},
        {"t": now - 7200, "track": "Sebring International Raceway", "car": "Ferrari 296 GT3",
         "class": "GT3", "series": "GT Sprint Series", "sof": 4853, "start": 15, "finish": 24, "cars": 30,
         "best": 118.510, "session_best": 117.764, "inc": 14, "ir_gain": -67, "ir": 5550, "lic": "B 2.31"},
        {"t": now - 10800, "track": "Sebring International Raceway", "car": "Ferrari 296 GT3",
         "class": "GT3", "series": "GT3 Challenge", "sof": 4120, "start": 9, "finish": 8, "cars": 22,
         "best": 119.364, "session_best": 118.902, "inc": 4, "ir_gain": 12, "ir": 5538, "lic": "B 2.40"},
        {"t": now - 90000, "track": "Circuit de Spa-Francorchamps", "car": "BMW M4 GT3 EVO",
         "class": "GT3", "series": "IMSA Sportscar", "sof": 3550, "start": 4, "finish": 1, "cars": 18,
         "best": 137.215, "session_best": 137.215, "inc": 0, "ir_gain": 71, "ir": 5467, "lic": "B 2.10"},
    ]


def demo_licenses():
    return {"Oval": {"lic": "D 2.82", "ir": 2084}, "SportsCar": {"lic": "B 2.23", "ir": 5483},
            "FormulaCar": {"lic": "A 2.51", "ir": 2640}, "DirtOval": {"lic": "R 2.50", "ir": 0},
            "DirtRoad": {"lic": "C 1.51", "ir": 3250}}
