"""Rechnet die Außenhaut der Sternenbasis: drei kachelbare Bilder für die Oberfläche.

    python huelle.py ZIELORDNER            (braucht numpy, scipy, pillow)

huelle-form.webp   Neigung quer und hoch, Schatten in Fugen und Nischen
huelle-stoff.webp  Helligkeit der Platte, Rauheit, Farbstreifen (nimmt die Farbe des Bereichs an)
huelle-licht.webp  Fenster, Zufallszahl je Fenster, Lichtleiste

Eine Kachel hat 32 Decks. Alles ist gerechnet, nichts übernommen. Derselbe Aufruf ergibt dieselben Bilder.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

SIZE, DECKS = 4096, 32  # gerechnet wird doppelt so fein wie gespeichert
D = SIZE // DECKS       # ein Deck in Bildpunkten
rng = np.random.default_rng(1701)

height = np.zeros((SIZE, SIZE), np.float32)
tone = np.full((SIZE, SIZE), 0.5, np.float32)
rough = np.full((SIZE, SIZE), 0.42, np.float32)
paint, window, chance, strip = (np.zeros((SIZE, SIZE), np.float32) for _ in range(4))


def area(x, y, w, h):
    """Zeilen und Spalten eines Rechtecks, über den Rand hinweg fortgesetzt."""
    x, y, w, h = (int(round(v)) for v in (x, y, w, h))
    return np.ix_(np.arange(y, y + max(h, 1)) % SIZE, np.arange(x, x + max(w, 1)) % SIZE)


def inside(w, h, radius=0.0):
    """Abstand jedes Punkts zum Rand des (abgerundeten) Rechtecks, innen positiv."""
    w, h = max(int(round(w)), 1), max(int(round(h)), 1)
    px, py = np.abs(np.arange(w) + 0.5 - w / 2)[None, :], np.abs(np.arange(h) + 0.5 - h / 2)[:, None]
    qx, qy = px - w / 2 + radius, py - h / 2 + radius
    out = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - radius
    return -out.astype(np.float32)


def box(x, y, w, h, lift, soft=3.0, radius=0.0):
    """Hebt ein Rechteck an oder senkt es ab, mit schräger Kante."""
    height[area(x, y, w, h)] += lift * np.clip(inside(w, h, radius) / soft, 0, 1)


def groove(x, y, w, h, wide=3.0, deep=3.0):
    """Fuge rund um eine Platte."""
    height[area(x, y, w, h)] -= deep * np.clip(1 - inside(w, h) / wide, 0, 1)


def windows(x, y, w):
    """Eine Reihe Fenster auf einem Deck. Manche Räume haben große Scheiben, manche keine."""
    pitch, wide, high = [(44, 26, 26), (60, 42, 30), (34, 16, 34), (92, 74, 32)][rng.choice(4, p=[0.46, 0.27, 0.17, 0.10])]
    count = int((w - 36) // pitch)
    start, room = x + (w - count * pitch) / 2 + (pitch - wide) / 2, rng.random()
    gone = False
    for i in range(count):
        if rng.random() < 0.18:
            gone = not gone
        if rng.random() < 0.22:
            room = rng.random()  # benachbarte Fenster gehören oft zum selben Raum
        if gone and rng.random() < 0.85:
            continue
        px, py = start + i * pitch, y + (D - high) / 2
        r = min(wide, high) * 0.42
        box(px - 6, py - 6, wide + 12, high + 12, 2.2, 4, r + 4)
        box(px, py, wide, high, -7, 4, r)
        pane, spot = np.clip((inside(wide, high, r) - 2.5) / 2, 0, 1), area(px, py, wide, high)
        window[spot] = np.maximum(window[spot], pane)
        chance[area(px - 5, py - 5, wide + 10, high + 10)] = np.clip(room * 0.8 + 0.2 * rng.random(), 0.02, 0.98)
        rough[spot] = np.where(pane > 0.3, 0.12, rough[spot])
        tone[spot] = np.where(pane > 0.3, 0.12, tone[spot])


def pattern(x, y, w, h):
    """Feine Lackfelder: nur Helligkeit und Glanz, keine Stufe."""
    step = D // 4
    for _ in range(int(w * h / (step * step) * 0.16)):
        a, b = rng.choice([1, 1, 2, 3, 4]), rng.choice([1, 1, 2])
        px, py = rng.integers(0, max(1, int(w // step) - a + 1)), rng.integers(0, max(1, int(h // step) - b + 1))
        spot = area(x + px * step + 2, y + py * step + 2, min(a * step - 4, w - px * step - 4), min(b * step - 4, h - py * step - 4))
        tone[spot] += rng.choice([-0.045, -0.025, 0.03, 0.05])
        rough[spot] += rng.choice([-0.10, -0.05, 0.05, 0.09])


def machines(x, y, w, h):
    """Offene Technik: Kästen, Rohre, Rippen in einer Vertiefung."""
    box(x + 8, y + 8, w - 16, h - 16, -13, 7)
    tone[area(x + 8, y + 8, w - 16, h - 16)] -= 0.13
    rough[area(x + 8, y + 8, w - 16, h - 16)] = 0.5
    for _ in range(int(w * h / 1500)):
        a, b = rng.integers(10, 64), rng.integers(8, 30)
        if rng.random() < 0.4:
            a, b = b, a
        if a > w - 30 or b > h - 30:
            continue
        px, py = x + rng.integers(14, w - a - 13), y + rng.integers(14, h - b - 13)
        box(px, py, a, b, rng.uniform(1.5, 5), 3)
        tone[area(px, py, a, b)] += rng.uniform(-0.05, 0.09)
    for _ in range(int(h // 60) + 1):
        py, thick = y + rng.integers(14, max(15, h - 24)), rng.integers(6, 12)
        across = np.arange(thick) + 0.5 - thick / 2
        height[area(x + 12, py, w - 24, thick)] += (5 * np.sqrt(np.maximum(0, 1 - (across / (thick / 2)) ** 2)))[:, None]


def louvres(x, y, w, h):
    box(x + 14, y + 14, w - 28, h - 28, -8, 5)
    rows = np.arange(int(h - 28))
    height[area(x + 16, y + 14, w - 32, h - 28)] += (((rows % 16) / 16) * 7)[:, None].astype(np.float32)
    tone[area(x + 14, y + 14, w - 28, h - 28)] -= 0.08


def disc(x, y, w, h):
    """Runde Luke, Kuppel oder Sensor."""
    r = min(min(w, h) / 2 - 16, D * 0.95)
    n = int(2 * r)
    ax = np.arange(n) + 0.5 - n / 2
    d = np.hypot(ax[None, :], ax[:, None]).astype(np.float32)
    spot = area(x + w / 2 - r, y + h / 2 - r, n, n)
    kind = rng.integers(3)
    if kind == 0:
        height[spot] += 16 * np.sqrt(np.maximum(0, 1 - (d / r) ** 2))
        rough[spot] = np.where(d < r, 0.24, rough[spot])
    else:
        rings = np.clip((r - d) / 4, 0, 1) * 5 - np.clip((r * 0.78 - d) / 4, 0, 1) * 9 + np.clip((r * 0.45 - d) / 4, 0, 1) * 6
        height[spot] += rings
        tone[spot] -= np.where((d < r * 0.78) & (d > r * 0.45), 0.12, 0)
        if kind == 1:
            strip[spot] = np.maximum(strip[spot], np.clip(1 - np.abs(d - r * 0.61) / 5, 0, 1))


# --- Platten legen: große zuerst, dann die Lücken füllen. Einheit: halbes Deck quer, ein Deck hoch
W, H = DECKS * 2, DECKS
taken = np.zeros((H, W), bool)
plates = []
for sizes, tries in [([(16, 4), (20, 3), (12, 5), (14, 6)], 26), ([(8, 3), (10, 2), (6, 4), (12, 2), (9, 3)], 160),
                     ([(6, 1), (4, 2), (5, 2), (8, 1), (3, 2)], 900), ([(2, 1), (3, 1), (4, 1), (2, 2)], 4000), ([(1, 1)], 0)]:
    spots = [(rng.integers(W), rng.integers(H)) for _ in range(tries)] or [(x, y) for y in range(H) for x in range(W)]
    for x, y in spots:
        w, h = sizes[rng.integers(len(sizes))]
        spot = np.ix_(np.arange(y, y + h) % H, np.arange(x, x + w) % W)
        if not taken[spot].any():
            taken[spot] = True
            plates.append((x * D // 2, y * D, w * D // 2, h * D))

for x, y, w, h in plates:
    spot = area(x, y, w, h)
    height[spot] += rng.choice([0, 0, 2, 4, 6])
    tone[spot] += rng.normal(0, 0.035)
    rough[spot] += rng.normal(0, 0.04)
    kind, small = rng.random(), h == D and w <= D * 2
    if kind < 0.40 and w >= D * 1.5:
        for deck in range(h // D):
            if rng.random() < 0.80:
                windows(x, y + deck * D, w)
            if deck:
                height[area(x + 4, y + deck * D - 2, w - 8, 3)] -= 1.6
    elif kind < (0.62 if small else 0.52):
        machines(x, y, w, h)
    elif kind < 0.60 and h <= 2 * D:
        louvres(x, y, w, h)
    elif kind < 0.66 and 0.6 < w / h < 2.2:
        disc(x, y, w, h)
    else:
        pattern(x, y, w, h)
        if rng.random() < 0.5:
            box(x + 14, y + 14, w - 28, h - 28, rng.choice([-2.5, 3]), 4)
        if rng.random() < 0.16:  # lackierte Platte in der Farbe des Bereichs
            paint[spot] = np.clip((inside(w, h) - 9) / 2, 0, 1)
    if w >= 4 * D and rng.random() < 0.34:  # Leiste am Fuß der Platte, sie leuchtet in der Farbe des Bereichs
        box(x + 24, y + h - 20, w - 48, 12, -4, 3, 5)
        bar = area(x + 28, y + h - 17, w - 56, 6)
        strip[bar] = 1
    groove(x, y, w, h, 3.2, 5)

tone += gaussian_filter(rng.standard_normal((SIZE, SIZE)).astype(np.float32), 90, mode="wrap") * 2.6  # leichte Flecken
fine = gaussian_filter(rng.standard_normal((SIZE, SIZE)).astype(np.float32), (1.2, 14), mode="wrap")
tone += fine * 0.05

# --- Neigung und Schatten aus der Höhe
shade = np.ones((SIZE, SIZE), np.float32)
for radius, force in [(5, 0.050), (14, 0.045), (34, 0.030)]:
    shade -= np.clip(gaussian_filter(height, radius, mode="wrap") - height, 0, None) * force
half = lambda a: a.reshape(SIZE // 2, 2, SIZE // 2, 2).mean((1, 3))
low = gaussian_filter(height, 0.9, mode="wrap")
slope = [half((np.roll(low, -1, a) - np.roll(low, 1, a)) / 2) for a in (1, 0)]
long = np.sqrt(1 + slope[0] ** 2 + slope[1] ** 2)

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)


def save(name, *channels):
    data = np.stack([np.clip(c, 0, 1) for c in channels], -1)
    Image.fromarray((data * 255 + 0.5).astype(np.uint8)).save(target / f"{name}.webp", quality=90, method=5)


save("huelle-form", -slope[0] / long * 0.5 + 0.5, slope[1] / long * 0.5 + 0.5, half(np.clip(shade, 0.12, 1)))
save("huelle-stoff", half(tone), half(rough), half(paint))
save("huelle-licht", half(window), half(chance), half(strip))
print(len(plates), "Platten")
