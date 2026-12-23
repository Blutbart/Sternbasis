"""Die Teile des Lotsen, des kleinen Würfels, der durch die Reise führt. Eigener Entwurf. schiffe.py baut sie mit und legt sie zu den Schiffen.

Der Würfel ist 1 m breit und besteht aus einzelnen Stücken, die web/lotse.js bewegt: acht Ecken, zwölf Kanten, fünf Seiten, vorn eine Blende
mit acht Lamellen und dahinter das Auge, innen ein Kern in zwei Reifen. x zeigt zu seiner Linken, y nach oben, z nach vorn.
Jedes Stück ist um seine eigene Mitte gebaut (Lage am Würfel: PLACES in lotse.js) und so ebenmäßig, dass es nach einer Vierteldrehung
wieder genauso aussieht. Nur darum darf eine Lage des Würfels sich drehen, ohne dass sich jemand die neue Ordnung merken muss.
Stoffe wie in schiffe.py, dazu 15 Auge und 16 Glut.
"""
from math import cos, pi, sin, sqrt

import bauteile
import modelle
import numpy as np
from bauteile import DARK, METAL, PAINT
from mathutils import Matrix, Vector
from modelle import box, part, rings, tube

SECOND, GLASS, EYE, GLOW = 12, 14, 15, 16
IVORY, COPPER = PAINT, SECOND
CORNER, BEAM = 0.170, 0.150  # Breite einer Ecke und einer Kante


def few(a, b):
    return a if bauteile.fine else b


def turned(build, *turns):
    """Dasselbe Teil in mehreren Drehungen"""
    for turn in turns:
        start = len(modelle.parts)
        build()
        for i in range(start, len(modelle.parts)):
            v, f, k, a = modelle.parts[i]
            modelle.parts[i] = ([tuple(turn @ Vector(p)) for p in v], f, k, a)


QUARTERS = [Matrix.Rotation(pi / 2 * i, 4, "Z") for i in range(4)]


def outline(h, r, round_=None):
    """Umriss mit immer gleich vielen Punkten: ein Quadrat (halbe Breite h, Ecken mit Radius r) oder ein Kreis in denselben Richtungen"""
    arc, side, out = few(7, 2), few(14, 3), []
    for q in range(4):
        for i in range(arc):
            a = pi / 2 * (i / (arc - 1))
            out.append((h - r + r * cos(a), h - r + r * sin(a), q))
        for i in range(1, side):
            out.append((h - r - 2 * (h - r) * i / side, h, q))
    points = [(x * cos(pi / 2 * q) - y * sin(pi / 2 * q), x * sin(pi / 2 * q) + y * cos(pi / 2 * q)) for x, y, q in out]
    return points if round_ is None else [(x / np.hypot(x, y) * round_, y / np.hypot(x, y) * round_) for x, y in points]


def relief(rows, close=(True, True), angle=24):
    """Platte aus Stufen, von hinten außen nach vorn innen. Zeile: (halbe Breite, Eckradius, Höhe, Stoff bis zur nächsten Zeile), Eckradius None: Kreis"""
    sections = [[(x, y, z) for x, y in (outline(h, r) if r is not None else outline(0.3, 0.03, h))] for h, r, z, _ in rows]
    rings(sections, lambda s, k: rows[s][3], close=close, angle=angle)


def screw(x, y, z, r=0.0085):
    """Schraube mit Sechskant in einer Senkung"""
    ring = lambda q, h, n: [(x + q * cos(2 * pi * i / n), y + q * sin(2 * pi * i / n), z + h) for i in range(n)]
    if bauteile.fine:
        rings([ring(r * 1.5, -0.002, 18), ring(r * 1.5, 0.0016, 18), ring(r * 1.28, 0.0026, 18), ring(r * 1.12, 0.0006, 18)], METAL, close=(False, False), angle=30)
        rings([ring(r, 0.0, 6), ring(r, 0.0034, 6), ring(r * 0.86, 0.0044, 6)], METAL, close=(False, True), angle=20)


def slot(x, y, z, w, h, kind=DARK, deep=0.004, edge=METAL):
    """Schlitz mit Rahmen"""
    if not bauteile.fine:
        return
    r = min(w, h) / 2
    ring = lambda grow, up: [(x + sx * (w / 2 - r) + (r + grow) * cos(a), y + sy * (h / 2 - r) + (r + grow) * sin(a), z + up)
                             for sx, sy, a0 in ((1, 1, 0), (-1, 1, pi / 2), (-1, -1, pi), (1, -1, 3 * pi / 2)) for a in np.linspace(a0, a0 + pi / 2, 5)]
    rings([ring(0.0030, -0.001), ring(0.0028, 0.0016), ring(0.0008, 0.0020), ring(0, 0.0004)], edge, close=(False, False), angle=30)
    part(ring(0, 0.0005), [tuple(range(20))], kind)


# --- Stücke ---------------------------------------------------------------------------------------------------------------------
def corner():
    """Ecke: dunkler Klotz, auf den drei Außenseiten je ein Schild, die Spitze gekappt, darin ein Licht"""
    h = CORNER / 2
    box((-0.010, -0.010, -0.010), (CORNER - 0.034,) * 3, DARK, 0.006)
    third = [Matrix.Rotation(2 * pi / 3 * i, 4, Vector((1, 1, 1))) for i in range(3)]

    def shield():  # nach +z, die Ecke bei (h, h) fehlt schräg
        cut, low, n = 0.052, h - 0.026, few(4, 2)
        def ring(inset, z, more=0.0):
            a, b = -h + inset, h - inset
            c = cut + more + inset * (2 - sqrt(2))
            pts = []
            for x, y, dx, dy in ((a, a, 1, 0), (b, a, 0, 1), (b, b - c, -1, 1), (b - c, b, -1, 0), (a, b, 0, -1)):
                before = {(1, 0): (0, -1), (0, 1): (1, 0), (-1, 1): (0, 1), (-1, 0): (-1, 1), (0, -1): (-1, 0)}[(dx, dy)]
                r = 0.010
                p0, p1 = Vector((x, y)) - Vector(before).normalized() * r, Vector((x, y)) + Vector((dx, dy)).normalized() * r
                pts += [tuple(p0 * (1 - t) ** 2 + Vector((x, y)) * 2 * t * (1 - t) + p1 * t * t) for t in np.linspace(0, 1, n)]
            return [(px, py, z) for px, py in pts]
        rows = [(0.003, low, DARK), (0.003, h - 0.007, IVORY), (0.0055, h - 0.002, IVORY), (0.009, h, IVORY)]
        if bauteile.fine:
            rows += [(0.027, h, IVORY), (0.0285, h - 0.004, DARK), (0.0325, h - 0.004, DARK), (0.034, h - 0.0005, COPPER), (0.037, h + 0.001, COPPER)]
        rings([ring(i, z) for i, z, _ in rows], lambda s, k: rows[s][2], angle=24)
        if bauteile.fine:
            screw(-h + 0.018, -h + 0.018, h)
            for k in range(3):
                slot(-0.024 + 0.013 * k, -0.026, h + 0.001, 0.0055, 0.034)
        for s in (0, 1):  # Zapfen nach innen, sichtbar, wenn der Würfel sich öffnet
            x, y = ((-h + 0.035, -h + 0.004), (-h + 0.004, -h + 0.035))[s]
            tube((x, y, -0.02), (x, y, -h - 0.004), 0.010, METAL, few(12, 6))
    turned(shield, *third)
    # Spitze: dreieckiges Fenster zwischen den Schilden
    way = Vector((1, 1, 1)).normalized()
    side = Vector((1, -1, 0)).normalized()
    up = way.cross(side)
    tip = lambda r, d: [tuple(way * d + (side * cos(a) + up * sin(a)) * r) for k in range(3) for a in np.linspace(pi / 2 + 2 * pi / 3 * k - 0.34, pi / 2 + 2 * pi / 3 * k + 0.34, few(6, 2))]
    top = h * sqrt(3) - 0.031
    rings([tip(0.050, top - 0.030), tip(0.047, top - 0.004), tip(0.043, top), tip(0.034, top), tip(0.032, top - 0.004)], lambda s, k: METAL if s != 2 else COPPER, close=(False, False), angle=26)
    part(tip(0.032, top - 0.0035), [tuple(range(len(tip(1, 0))))], GLOW)


def beam():
    """Kante längs x, außen liegt sie nach +y und +z: ein dunkler Träger, darauf Schalen, in der Schräge eine Lichtleiste"""
    long, w = 1 - 2 * CORNER - 0.012, BEAM / 2
    box((0, -0.012, -0.012), (long + 0.02, BEAM - 0.040, BEAM - 0.040), DARK, 0.006)
    for x in (-1, 1):  # Zapfen, die in den Ecken stecken
        tube((x * long / 2, 0, 0), (x * (long / 2 + 0.060), 0, 0), 0.030, METAL, few(24, 8))
        tube((x * (long / 2 + 0.030), 0, 0), (x * (long / 2 + 0.036), 0, 0), 0.034, COPPER, few(24, 8))

    def shell(a, b, kind, lift=0.0):
        """Winkelschale von x = a bis b, mit gekappter Kante"""
        t, cut, u = 0.024, 0.036, w + lift
        def ring(x, inset):
            q = u - inset
            return [(x, y, z) for y, z in ((-w + 0.004 + inset, q), (q - cut, q), (q, q - cut), (q, -w + 0.004 + inset), (u - t, -w + 0.004 + inset), (u - t, u - t), (-w + 0.004 + inset, u - t))]
        e = 0.004
        rings([ring(a, e), ring(a + e, 0), ring(b - e, 0), ring(b, e)], kind, angle=24)
    third = long / 2
    for s in (-1, 1):
        inner, outer = 0.078, third
        shell(*sorted((s * inner, s * (inner + 0.105))), IVORY)
        shell(*sorted((s * (inner + 0.113), s * (outer - 0.026))), IVORY)
        shell(*sorted((s * (outer - 0.020), s * outer)), COPPER, 0.0015)
    shell(-0.070, 0.070, COPPER, 0.0025)
    diag, c = Vector((0, 1, 1)).normalized(), (w - 0.018) * sqrt(2)
    across = Vector((0, 1, -1)).normalized()
    for a, b in ((-third + 0.040, -0.090), (0.090, third - 0.040)):
        q = lambda x, s, d: tuple(Vector((x, 0, 0)) + diag * (c + d) + across * s)
        frame = lambda g, d: [q(a - g, -0.0075 - g, d), q(b + g, -0.0075 - g, d), q(b + g, 0.0075 + g, d), q(a - g, 0.0075 + g, d)]
        rings([frame(0.006, -0.002), frame(0.0055, 0.0035), frame(0.001, 0.0035), frame(0, 0.001)], METAL, close=(False, False), angle=24)
        part(frame(0, 0.0012), [(0, 1, 2, 3)], GLOW)
    if bauteile.fine:
        out = [(Matrix(), 1), (Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1))), -1)]  # beide Außenseiten, gespiegelt an der Schräge
        for m, flip in out:
            def side():
                for s in (-1, 1):
                    for k in range(4):
                        slot(s * (0.232 + 0.012 * k), -0.006, w, 0.0055, 0.050)
                    screw(s * 0.092, -0.046, w, 0.006)
                    screw(s * 0.170, -0.046, w, 0.006)
                    slot(s * 0.130, -0.020, w, 0.046, 0.010, COPPER)
                    screw(s * 0.052, -0.044, w + 0.0025, 0.0065)
                slot(0, -0.012, w + 0.0025, 0.060, 0.008)
                slot(0, 0.008, w + 0.0025, 0.060, 0.008)
            start = len(modelle.parts)
            side()
            for i in range(start, len(modelle.parts)):
                v, f, k, a = modelle.parts[i]
                modelle.parts[i] = ([tuple(m @ Vector(p)) for p in v], [tuple(reversed(q)) for q in f] if flip < 0 else f, k, a)


def under():
    """Rückseite einer Seite: Halterung und vier Bolzen, sichtbar, wenn der Würfel sich öffnet"""
    relief([(0.100, None, -0.115, DARK), (0.110, None, -0.108, METAL), (0.110, None, -0.090, DARK), (0.170, None, -0.070, DARK), (0.170, None, -0.045, DARK)], close=(True, False))
    if bauteile.fine:
        for turn in QUARTERS:
            turned(lambda: tube((0.215, 0.215, -0.02), (0.215, 0.215, -0.095), 0.016, METAL, 16), turn)
            turned(lambda: tube((0.215, 0.215, -0.060), (0.215, 0.215, -0.068), 0.021, COPPER, 16), turn)
            turned(lambda: bauteile.pipe([(0.16, 0.05, -0.06), (0.235, 0.05, -0.075), (0.235, 0.15, -0.075), (0.215, 0.215, -0.07)], 0.006, COPPER, 8), turn)


def plate():
    """Seite nach +z: Schild mit rundem Schacht, darin ein leuchtender Ring und eine Nabe. Mitte liegt auf der Außenfläche."""
    rows = [(0.314, 0.030, -0.052, DARK), (0.314, 0.030, -0.018, IVORY), (0.308, 0.028, -0.012, IVORY), (0.272, 0.022, -0.012, IVORY), (0.270, 0.021, -0.022, DARK), (0.260, 0.020, -0.022, DARK), (0.258, 0.020, -0.009, IVORY),
            (0.253, 0.018, -0.004, IVORY), (0.172, None, -0.004, COPPER), (0.166, None, -0.001, COPPER), (0.156, None, -0.001, COPPER), (0.152, None, -0.006, DARK), (0.150, None, -0.026, GLOW), (0.139, None, -0.026, DARK),
            (0.137, None, -0.008, METAL), (0.131, None, -0.004, METAL), (0.118, None, -0.004, IVORY), (0.074, None, -0.004, IVORY), (0.070, None, -0.012, DARK), (0.060, None, -0.012, DARK), (0.058, None, -0.002, COPPER),
            (0.052, None, 0.002, COPPER), (0.030, None, 0.002, METAL), (0.027, None, -0.003, DARK)]
    relief(rows if bauteile.fine else [rows[i] for i in (0, 1, 2, 7, 8, 11, 12, 13, 14, 17, 21, 23)], close=(False, True))
    under()
    if not bauteile.fine:
        return
    for k in range(24):  # Kerben auf der Nabe
        a = 2 * pi * (k + 0.5) / 24
        box((0.096 * cos(a), 0.096 * sin(a), -0.0035), (0.034, 0.0055, 0.003), DARK if k % 2 else COPPER, 0, Matrix.Rotation(a, 4, "Z"))

    def quarter():
        screw(0.291, 0.291 - 0.010, -0.012, 0.0085)
        screw(0.222, 0.222, -0.004, 0.0095)
        for k in range(5):
            slot(0.205 - 0.011 * k, 0.235, -0.004, 0.0052, 0.020)
            slot(-0.205 + 0.011 * k, 0.235, -0.004, 0.0052, 0.020)
        slot(0, 0.232, -0.004, 0.120, 0.012, GLOW)
        slot(0, 0.205, -0.004, 0.060, 0.007)
        for s in (-1, 1):
            box((s * 0.200, 0.168, -0.004), (0.052, 0.040, 0.008), IVORY, 0.0025)
            box((s * 0.200, 0.168, 0.0005), (0.030, 0.006, 0.002), COPPER)
        box((0, 0.291, -0.0115), (0.180, 0.012, 0.007), COPPER, 0.002)
    turned(quarter, *QUARTERS)


def front():
    """Vorderseite: Schild mit weiter Öffnung, gestufter Tubus aus Metall und ein Strichkranz. Dahinter liegen Lamellen und Auge."""
    rows = [(0.170, None, -0.110, DARK), (0.262, None, -0.108, DARK), (0.262, None, -0.052, DARK), (0.314, 0.030, -0.052, DARK), (0.314, 0.030, -0.018, IVORY), (0.308, 0.028, -0.012, IVORY), (0.284, 0.024, -0.012, IVORY),
            (0.282, 0.024, -0.020, DARK), (0.276, 0.024, -0.020, DARK), (0.274, 0.024, -0.008, IVORY), (0.269, 0.022, -0.003, IVORY), (0.258, None, -0.003, IVORY), (0.254, None, -0.010, DARK), (0.248, None, -0.010, COPPER), (0.246, None, 0.010, COPPER),
            (0.241, None, 0.015, COPPER), (0.232, None, 0.015, METAL), (0.228, None, 0.009, METAL), (0.216, None, 0.004, DARK), (0.213, None, -0.006, GLOW), (0.206, None, -0.008, METAL), (0.203, None, -0.020, DARK), (0.200, None, -0.034, DARK), (0.200, None, -0.040, DARK)]
    relief(rows if bauteile.fine else [rows[i] for i in (1, 2, 3, 4, 5, 10, 11, 13, 14, 16, 19, 20, 23)], close=(False, False))
    if not bauteile.fine:
        return
    for k in range(72):
        a = 2 * pi * k / 72
        box((0.2215 * cos(a), 0.2215 * sin(a), 0.0068), (0.012 if k % 9 == 0 else 0.007, 0.0022, 0.003), COPPER if k % 9 == 0 else METAL, 0, Matrix.Rotation(a, 4, "Z") @ Matrix.Rotation(-0.40, 4, "Y"))

    def quarter():
        screw(0.247, 0.247, -0.003, 0.0105)
        screw(0.296, 0.262, -0.012, 0.0065)
        screw(0.262, 0.296, -0.012, 0.0065)
        slot(0.247, 0.206, -0.003, 0.012, 0.028, GLOW)
        slot(0.206, 0.247, -0.003, 0.028, 0.012, GLOW)
        box((0, 0.296, -0.0115), (0.150, 0.010, 0.007), COPPER, 0.002)
    turned(quarter, *QUARTERS)


def blade():
    """Lamelle der Blende. Ihre innere Kante liegt bei y = 0, nach außen wird sie breiter. Leicht verdreht, damit jede unter der nächsten liegt."""
    inner, outer, long, tilt = 0.088, 0.150, 0.235, 0.055
    shape = [(-inner, 0), (inner, 0), (outer, long), (-outer, long)]
    rows = [[(x * (1 - g), y + (g * 0.06 if y == 0 else -g * 0.06), z + x * tilt) for x, y in shape] for g, z in ((0, -0.0022), (0, 0.0014), (0.03, 0.0026))]
    rings(rows, lambda s, k: METAL if s else DARK, angle=20)
    if bauteile.fine:
        for x in (-0.045, 0.045):
            box((x, 0.10, 0.0026 + x * tilt), (0.003, 0.15, 0.0012), DARK, 0, Matrix.Rotation(-0.18 * np.sign(x), 4, "Z"))
        box((0, 0.012, 0.0028), (0.140, 0.004, 0.0014), COPPER, 0, Matrix.Rotation(-tilt, 4, "Y"))


def eye():
    """Augapfel: Kugel mit flacher Linse vorn, gefasst in zwei Ringe. Er dreht sich um seine Mitte."""
    n, r = few(64, 20), 0.196
    ring = lambda q, z: [(q * cos(2 * pi * k / n), q * sin(2 * pi * k / n), z) for k in range(n)]
    back = [(r * sin(t), r * cos(t)) for t in np.linspace(pi - 0.05, 0.92, few(18, 7))]
    rings([ring(q, z) for q, z in back], DARK, close=(True, False), angle=60)
    q, z = back[-1]
    rows = [(q, z), (q * 1.012, z + 0.004), (q * 0.985, z + 0.010), (q * 0.93, z + 0.011), (q * 0.915, z + 0.006)]
    rings([ring(*row) for row in rows], lambda s, k: METAL if s != 2 else COPPER, close=(False, False), angle=26)
    lens = [(q * 0.915 * u, z + 0.006 + 0.034 * (1 - u * u)) for u in np.linspace(1, 0.01, few(12, 5))]
    rings([ring(*row) for row in lens], EYE, close=(False, True), angle=80)


def heart():
    """Kern: eine leuchtende Kugel in einem Käfig"""
    modelle.ball((0, 0, 0), 0.075, GLOW, few(20, 8))
    n = few(56, 16)

    def hoop(r, wide, thick, kind):
        ring = lambda q, h: [(q * cos(2 * pi * k / n), q * sin(2 * pi * k / n), h) for k in range(n)]
        rings([ring(r, -wide), ring(r, wide), ring(r + thick, wide), ring(r + thick, -wide)], kind, loop=True, angle=24)
    for turn in (Matrix(), Matrix.Rotation(pi / 2, 4, "X"), Matrix.Rotation(pi / 2, 4, "Y")):
        turned(lambda: hoop(0.084, 0.008, 0.007, METAL), turn)


def hoop():
    """Reif um den Kern, mit Gelenken"""
    n = few(96, 24)
    ring = lambda q, h: [(q * cos(2 * pi * k / n), q * sin(2 * pi * k / n), h) for k in range(n)]
    rows = [(0.128, -0.010, IVORY), (0.128, 0.010, METAL), (0.131, 0.013, IVORY), (0.143, 0.013, METAL), (0.146, 0.010, COPPER), (0.146, 0.004, DARK), (0.143, 0.003, GLOW), (0.143, -0.003, DARK), (0.146, -0.004, COPPER), (0.146, -0.010, METAL), (0.143, -0.013, IVORY), (0.131, -0.013, METAL)]
    rings([ring(q, h) for q, h, _ in rows], lambda s, k: rows[s][2], loop=True, angle=24)
    for x in (-1, 1):
        tube((x * 0.120, 0, 0), (x * 0.156, 0, 0), 0.012, COPPER, few(16, 6))


# Bau, Maßstab der Zahlen, Reichweite der Umgebungsschatten. Der Maßstab ist überall gleich: So werden alle Stücke auf einmal fein oder grob.
PIECES = {f"lotse_{name}": (build, 0.42, reach) for name, build, reach in
          (("ecke", corner, 0.05), ("kante", beam, 0.05), ("seite", plate, 0.05), ("vorn", front, 0.06), ("lamelle", blade, 0.05), ("auge", eye, 0.05), ("kern", heart, 0.06), ("reif", hoop, 0.04))}
