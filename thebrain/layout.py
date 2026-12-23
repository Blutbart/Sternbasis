"""Verteilung der Seiten auf die Plätze der Station: jede bekommt einen festen Platz, jeder Bereich eine Region.

- Die Plätze gibt das Modell vor (plaetze.json, erzeugt von werkzeuge/modell.js), je Hälfte dieselben. Platz s ist
  Nummer s // 2 auf der rechten (s gerade) oder linken Hälfte (s ungerade). Ihre Reihenfolge ist so gewählt, dass
  jeder Anfang der Liste gleichmäßig verteilt ist.
- Eine Region wächst von einem Keim aus, bis sie einen Anteil an den Plätzen hat, der zur Zahl ihrer Seiten passt.
- Alles bleibt möglichst, wo es war: Neue Seiten nehmen freie Plätze. Neu gerechnet werden die Regionen nur, wenn
  ein Bereich dazukommt, wegfällt oder aus seiner Region herauswächst. Kein Zufall, keine Uhr.
"""
import heapq
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

LEAST = 8            # so viele Seiten zählt ein Bereich mindestens, damit man ihn sieht
LEAST_SHARE = 0.02
TOLERANCE = 2.5      # so weit darf die Größe einer Region vom Soll abweichen, bevor neu gerechnet wird


class Seats(NamedTuple):
    pos: list    # (x, y, z) der rechten Hälfte
    side: list   # wie weit der Platz zur Seite zeigt (x-Anteil der Richtung nach außen)
    near: list   # Nachbarn
    back: int    # Zahl der Plätze im Kleinhirn je Hälfte


@lru_cache(maxsize=1)
def seats() -> Seats:
    data = json.loads((Path(__file__).parent / "plaetze.json").read_text(encoding="utf-8"))
    rows = data["plaetze"]
    return Seats([tuple(r[:3]) for r in rows], [r[3] for r in rows], [r[4] for r in rows], data["kleinhirn"])


def back_seats() -> range:
    """Plätze im Kleinhirn (dort sitzen die Quellen)."""
    return range(2 * seats().back)


# --- Regionen --------------------------------------------------------------------------------------------
def _weights(areas: list) -> dict:
    total = sum(len(p) for _, p in areas)
    return {key: max(len(p), LEAST, LEAST_SHARE * total) for key, p in areas}


def _halves(weights: dict) -> list:
    """Bereiche auf beide Hälften aufteilen, die großen zuerst. Wer mehr als die Hälfte braucht, bekommt eine ganze
    Hälfte und seinen Rest auf der anderen: [{Bereich: Gewicht}, {Bereich: Gewicht}]."""
    order = sorted(weights, key=lambda k: (-weights[k], k))
    half = sum(weights.values()) / 2
    big = order[0]
    if weights[big] > half:
        rest = {k: weights[k] for k in order[1:]}
        if not rest:
            return [{big: 1}, {big: 1}]
        left = weights[big] - half
        return [{big: 1}, {**({big: left} if left > 0.05 * half else {}), **rest}]
    out, load = [{}, {}], [0, 0]
    for k in order:
        h = 0 if load[0] <= load[1] else 1
        out[h][k] = weights[k]
        load[h] += weights[k]
    return out


def _seeds(keys: list, old: dict) -> dict:
    """Keim je Bereich: der alte, sonst ein Platz, der von außen gut zu sehen und weit weg von den anderen ist."""
    s = seats()
    seen = [0.9 * x + 0.35 for x in s.side]
    out = {k: old[k] for k in keys if k in old}
    for k in keys:
        if k in out:
            continue
        if not out:
            value = lambda i: seen[i] - abs(s.pos[i][1] - 0.25) - abs(s.pos[i][2] - 0.35)
        else:
            value = lambda i: min(math.dist(s.pos[i], s.pos[j]) for j in out.values()) if seen[i] >= 0.2 else -1
        out[k] = max(range(len(s.pos)), key=lambda i: (value(i), -i))
    return out


def _grow(weights: dict, seeds: dict) -> list:
    """Regionen einer Hälfte: Immer der Bereich, dem am meisten fehlt, nimmt seinen nächsten Nachbarplatz."""
    s = seats()
    n, total = len(s.pos), sum(weights.values())
    owner = [""] * n
    quota = {k: max(1e-9, n * w / total) for k, w in weights.items()}
    size = dict.fromkeys(weights, 0)
    front = {k: [(0.0, seeds[k])] for k in weights}
    known = {k: {seeds[k]} for k in weights}
    open_areas = list(weights)
    while open_areas:
        k = min(open_areas, key=lambda a: (size[a] / quota[a], a))
        while front[k] and owner[front[k][0][1]]:
            heapq.heappop(front[k])
        if not front[k]:
            open_areas.remove(k)
            continue
        _, i = heapq.heappop(front[k])
        owner[i] = k
        size[k] += 1
        for j in s.near[i]:
            if not owner[j] and j not in known[k]:
                known[k].add(j)
                # leicht unruhiger Rand, damit die Grenzen natürlich aussehen
                heapq.heappush(front[k], (math.dist(s.pos[j], s.pos[seeds[k]]) * (1 + 0.25 * math.sin(j * 12.9898)), j))
    biggest = max(weights, key=lambda a: (weights[a], a))
    return [o or biggest for o in owner]


def _regions(areas: list, old_region: list) -> list:
    n = len(seats().pos)
    if not areas:
        return [""] * (2 * n)
    sides = _halves(_weights(areas))
    out = [""] * (2 * n)
    for h in (0, 1):
        old = {}
        for i in range(n):  # der erste (am besten verteilte) alte Platz eines Bereichs dient wieder als Keim
            key = old_region[2 * i + h] if old_region else ""
            if key in sides[h] and key not in old and seats().side[i] > 0:
                old[key] = _middle([j for j in range(n) if old_region[2 * j + h] == key])
        grown = _grow(sides[h], _seeds(list(sides[h]), old))
        for i in range(n):
            out[2 * i + h] = grown[i]
    return out


def _middle(own: list) -> int:
    """Platz, der der Mitte einer Region am nächsten liegt."""
    pos = seats().pos
    c = [sum(pos[i][k] for i in own) / len(own) for k in range(3)]
    return min(own, key=lambda i: (math.dist(pos[i], c), i))


def _fits(areas: list, region: list) -> bool:
    """Passt die gemerkte Aufteilung noch zu den Bereichen und ihren Größen?"""
    size: dict = {}
    for key in region:
        size[key] = size.get(key, 0) + 1
    if set(size) != ({key for key, _ in areas} or {""}):
        return False
    weights = _weights(areas)
    total = sum(weights.values())
    for key, pages in areas:
        want = len(region) * weights[key] / total
        if len(pages) > size[key] and size[key] < 0.9 * want:
            return False
        if not want / TOLERANCE <= size[key] <= want * TOLERANCE:
            return False
    return True


# --- Plätze ------------------------------------------------------------------------------------------------
def spread(pages, free, old=None) -> dict:
    """Verteilt Seiten auf Plätze (in deren Reihenfolge). Wer schon einen davon hat, behält ihn. Gibt es mehr Seiten
    als Plätze, teilen sich mehrere einen."""
    pages, free = list(pages), list(free)
    allowed, used, out = set(free), {}, {}
    for p in pages:
        seat = (old or {}).get(p)
        if type(seat) is int and seat in allowed and seat not in used:
            out[p] = seat
            used[seat] = 1
    level, k = 0, 0
    for p in pages:
        if p in out or not free:
            continue
        while used.get(free[k], 0) > level:
            k += 1
            if k == len(free):
                k, level = 0, level + 1
        out[p] = free[k]
        used[free[k]] = used.get(free[k], 0) + 1
    return out


def arrange(areas: list, old=None) -> dict:
    """areas: [(Kennung, [Seiten, wichtigste zuerst])], old: früheres Ergebnis.
    Liefert {"region": [Kennung je Platz], "pages": {Seite: Platz}}."""
    n = 2 * len(seats().pos)
    old = old if isinstance(old, dict) else {}
    region, pages = old.get("region"), old.get("pages")
    if not isinstance(region, list) or len(region) != n or not all(isinstance(r, str) for r in region):
        region = []
    if not isinstance(pages, dict):
        pages = {}
    if not region or not _fits(areas, region):
        region = _regions(areas, region)
    own: dict = {}
    for seat, key in enumerate(region):
        own.setdefault(key, []).append(seat)
    out = {}
    for key, ids in areas:
        out.update(spread(ids, own.get(key, ()), pages))
    return {"region": region, "pages": out}
