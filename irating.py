"""
Szacowanie zmiany iRatingu - formuła społeczności iRacing (ta sama, której
używają RaceLab, iOverlay, Kapps itd.). Liczona osobno dla każdej klasy.

iRacing nie publikuje oficjalnego wzoru, ale ten daje wyniki zwykle w granicach
kilku punktów od rzeczywistych.
"""
import math

BR1 = 1600.0 / math.log(2)  # ~2308.3


def _chance(a: float, b: float) -> float:
    """Prawdopodobieństwo, że kierowca z iR `a` pokona kierowcę z iR `b`."""
    ea = math.exp(-a / BR1)
    eb = math.exp(-b / BR1)
    num = (1 - ea) * eb
    den = (1 - eb) * ea + (1 - ea) * eb
    return num / den if den else 0.5


def calc_irating_changes(entries):
    """
    entries: lista (id, irating, position, started)
        position - pozycja w klasie (1 = zwycięzca)
        started  - False dla kierowców, którzy nie wystartowali (DNS)
    zwraca: dict id -> zmiana iRatingu (float)
    """
    if len(entries) < 2:
        return {e[0]: 0.0 for e in entries}

    n = len(entries)
    ratings = [max(float(e[1]), 1.0) for e in entries]
    non_starters = sum(1 for e in entries if not e[3])
    starters = n - non_starters

    expected = []
    for i in range(n):
        s = sum(_chance(ratings[i], ratings[j]) for j in range(n)) - 0.5
        expected.append(s)

    changes = [0.0] * n
    # startujący
    for i, e in enumerate(entries):
        if not e[3] or starters == 0:
            continue
        pos = e[2]
        fudge = ((n - non_starters / 2) / 2 - pos) / 100.0
        changes[i] = (n - pos - expected[i] - fudge) * 200.0 / starters

    # nie startujący dostają średnią z "przegranej" rozłożoną po równo
    if non_starters:
        sum_starters = sum(changes[i] for i, e in enumerate(entries) if e[3])
        exp_ns = [expected[i] for i, e in enumerate(entries) if not e[3]]
        avg_exp_ns = sum(exp_ns) / len(exp_ns)
        for i, e in enumerate(entries):
            if e[3]:
                continue
            changes[i] = (-sum_starters / non_starters) * expected[i] / avg_exp_ns if avg_exp_ns else 0.0

    return {e[0]: changes[i] for i, e in enumerate(entries)}


def strength_of_field(iratings):
    """SOF wg iRacing: średnia 'eksponencjalna'."""
    vals = [max(float(r), 1.0) for r in iratings if r and r > 0]
    if not vals:
        return 0
    s = sum(math.exp(-r / BR1) for r in vals) / len(vals)
    return int(round(-BR1 * math.log(s)))
