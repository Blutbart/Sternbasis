"""Zeichnet das App-Symbol: die Raumstation vor dem Rand eines Planeten.

    python symbol.py [BILDPUNKTE [STRAHLEN]]      (braucht bpy, das ist Blender als Python-Paket, numpy, scipy und pillow)

mac/icon.png            1024 × 1024, runde Ecken und Rand nach Apples Maßen (Kachel 824, ringsum durchsichtig)
thebrain/web/symbol.png 180 × 180 ohne runde Ecken, die schneidet das iPhone selbst: Browser, Startbildschirm, Kopf der Hilfe

Die Formen kommen aus thebrain/web/sternenbasis/ (station.py und bauteile.py), das Symbol zeigt also dieselbe Station wie die App.
Mit Angaben entsteht nur eine Probe unter /tmp/symbol.png.
"""
import gzip
import json
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "thebrain/web/sternenbasis"
TILE, MARGIN, CORNER = 824, 100, 185.4
TURN = 60  # Grad: von wo man die Station sieht
EYE, AIM, WIDE = Vector((5.4 * sin(radians(TURN)), 2.2, 5.4 * cos(radians(TURN)))), Vector((0.0, 0.02, 0.0)), 2.82  # Standort, Blickpunkt, Bildbreite in Stationsmaß


# --- Formen lesen -------------------------------------------------------------------------------------------------
def directions(xy):
    e = xy / 127
    v = np.concatenate([e, 1 - np.abs(e).sum(1, keepdims=True)], 1)
    under = v[:, 2] < 0
    v[under, :2] = (1 - np.abs(v[under][:, [1, 0]])) * np.where(v[under][:, :2] >= 0, 1, -1)
    return v / np.linalg.norm(v, axis=1)[:, None]


class Columns:
    """Spalten, wie station.small() sie packt: Unterschiede zum Vorgänger, Bytes nach Stellenwert"""
    def __init__(self, data, at=0):
        self.data, self.at = np.frombuffer(data, np.uint8), at

    def take(self, count, kind):
        size = np.dtype(kind).itemsize
        raw = self.data[self.at:self.at + count * size].reshape(size, count).T.copy()
        self.at += count * size
        return np.cumsum(raw.view(kind).ravel(), dtype=kind)


def station():
    head = json.loads((DATA / "station.json").read_text())
    read, n = Columns(gzip.decompress((DATA / "station.bin.gz").read_bytes())), head["points"]
    p = np.stack([read.take(n, "<i2") for _ in range(3)], 1) / 32767 * head["scale"]
    read.take(n, "<u2")
    normal = directions(np.stack([read.take(n, "i1") for _ in range(2)], 1).astype(float))
    for _ in range(3):
        read.take(n, "u1")
    kind = read.take(n, "u1")
    return p, normal, kind, read.take(head["indices"], "<u4").reshape(-1, 3), head["scale"]


def parts(scale):
    """Alle Bauteile in feiner Fassung an ihrem Ort"""
    head, data = json.loads((DATA / "bauteile.json").read_text()), gzip.decompress((DATA / "bauteile.bin.gz").read_bytes())
    row = np.frombuffer(data, [("p", "<i2", 3), ("n", "i1", 2), ("s", "u1"), ("k", "u1"), ("x", "<u2")], head["points"])
    index = np.frombuffer(data, "<u2", head["indices"], head["points"] * 12)
    read, n = Columns(data, head["points"] * 12 + head["indices"] * 2), head["liste"]
    at = np.stack([read.take(n, "<i2") for _ in range(3)], 1) / 32767 * scale
    up = directions(np.stack([read.take(n, "i1") for _ in range(2)], 1).astype(float))
    turn, size = read.take(n, "u1") / 128 * pi, read.take(n, "u1") / 128
    u = np.cross(np.where(np.abs(up[:, 1:2]) < 0.9, [[0, 1, 0]], [[1, 0, 0]]), up)
    u /= np.linalg.norm(u, axis=1)[:, None]
    x = u * np.cos(turn)[:, None] + np.cross(up, u) * np.sin(turn)[:, None]
    z, P, N, K, T, base = np.cross(x, up), [], [], [], [], 0
    for name, own in head["teile"].items():
        m = head["modelle"][name]
        rows, tri = row[m["first"]:m["first"] + m["points"]], index[m["start"]:m["start"] + m["count"]].reshape(-1, 3).astype(int)
        p, normal = rows["p"] / 32767 * m["scale"], directions(rows["n"].astype(float))
        for i in range(own["first"], own["first"] + own["count"]):
            frame = np.stack([x[i], up[i], z[i]])
            P.append(p * size[i] @ frame + at[i]); N.append(normal @ frame); K.append(rows["k"]); T.append(tri + base)
            base += len(p)
    return np.concatenate(P), np.concatenate(N), np.concatenate(K), np.concatenate(T)


def plates(p, t):
    """Lage der Platten wie in stationshader.js: gemessen wird um die Hochachse, in der Höhe und nach außen"""
    c = p[t]
    r, turn = np.hypot(c[..., 0], c[..., 2]), np.arctan2(c[..., 0], c[..., 2])
    turn = turn[:, :1] + (turn - turn[:, :1] + pi) % (2 * pi) - pi
    mid = c.mean(1)
    far = np.hypot(mid[:, 0], mid[:, 2])
    q = np.stack([turn * np.where(far < 0.33, 0.199, np.where(far < 0.8, 0.597, 1.127))[:, None], c[..., 1], r], -1) * 2.4
    n = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    out = np.stack([mid[:, 0], 0 * far, mid[:, 2]], 1) / np.maximum(far, 1e-6)[:, None]
    along = np.stack([out[:, 2], 0 * far, -out[:, 0]], 1)
    w = np.abs(np.stack([(n * along).sum(1), n[:, 1], (n * out).sum(1)], 1))
    flat, side = (w.argmax(1) == 1)[:, None], (w.argmax(1) == 0)[:, None]
    return np.where(flat[..., None], np.stack([q[..., 0], -q[..., 2]], -1), np.where(side[..., None], np.stack([q[..., 2], q[..., 1]], -1), q[..., :2]))


# --- Stoffe und Licht ---------------------------------------------------------------------------------------------
def picture(name, change=lambda a: a):
    a = np.asarray(Image.open(DATA / name).convert("RGB"), np.float32) / 255
    a = change(a)[::-1].astype(np.float32)
    image = bpy.data.images.new(name, a.shape[1], a.shape[0], float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(np.concatenate([a, np.ones((*a.shape[:2], 1), np.float32)], 2).ravel())
    image.pack()
    return image


def paint(name, color, rough, metal=0.35, glow=None, strength=0.0, maps=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, link = m.node_tree.nodes, m.node_tree.links.new
    b = nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value, b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = (*color, 1), rough, metal
    if glow:
        b.inputs["Emission Color"].default_value, b.inputs["Emission Strength"].default_value = (*glow, 1), strength
    if maps:
        def image(which):
            n = nodes.new("ShaderNodeTexImage")
            n.image = maps[which]
            return n.outputs["Color"]
        link(image("ton"), b.inputs["Base Color"])
        normal = nodes.new("ShaderNodeNormalMap")
        normal.inputs["Strength"].default_value = 0.8
        link(image("form"), normal.inputs["Color"])
        link(normal.outputs["Normal"], b.inputs["Normal"])
        link(image("fenster"), b.inputs["Emission Color"])
        b.inputs["Emission Strength"].default_value = 3.5
    return m


def mesh(name, p, n, k, t, uv, stuff):
    m = bpy.data.meshes.new(name)
    m.from_pydata(p.tolist(), [], t.tolist())
    m.uv_layers.new().data.foreach_set("uv", uv.reshape(-1).astype(np.float32))
    kinds = sorted(set(k.tolist()))
    for kind in kinds:
        m.materials.append(stuff.get(kind, stuff[0]))
    m.polygons.foreach_set("material_index", np.searchsorted(kinds, k[t[:, 0]]).astype(np.int32))
    m.polygons.foreach_set("use_smooth", np.ones(len(t), bool))
    m.normals_split_custom_set_from_vertices(n.tolist())
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, m))


def sun(toward, color, strength, soft):
    """toward: wo das Licht steht, vom Betrachter aus (rechts, oben, nach vorn)"""
    x, y, z = toward
    toward = (x * cos(radians(TURN)) + z * sin(radians(TURN)), y, z * cos(radians(TURN)) - x * sin(radians(TURN)))
    lamp = bpy.data.lights.new("Licht", "SUN")
    lamp.color, lamp.energy, lamp.angle = color, strength, soft
    o = bpy.data.objects.new("Licht", lamp)
    o.rotation_euler = Vector(toward).to_track_quat("Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(o)


def render(pixels, samples):
    """Die Station allein auf durchsichtigem Grund, linear, mit Deckung"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    crown = np.array([0.40, 0.43, 0.50])
    def lamps(a):
        warm, cool, g = np.array([1.0, 0.62, 0.26]), np.array([0.62, 0.84, 1.0]), a[..., 1:2]
        return a[..., :1] * (g < 0.72) * np.where((g * 7.13) % 1 < 0.72, warm, cool) * (0.5 + (g * 13.7) % 1)
    maps = dict(ton=picture("huelle-stoff.webp", lambda a: np.clip(crown * (0.5 + a[..., :1]), 0, 1)), fenster=picture("huelle-licht.webp", lamps),
                form=picture("huelle-form.webp", lambda a: np.concatenate([a[..., :2], np.full_like(a[..., :1], 1.0)], 2)))
    dark, warm = paint("dunkel", (0.05, 0.055, 0.07), 0.5), paint("Fenster", (0.02, 0.02, 0.02), 0.2, 0, (1.0, 0.58, 0.22), 3.6)
    stuff = {0: paint("Huelle", (0.6, 0.64, 0.72), 0.42, maps=maps), 1: paint("blau", (0.02, 0.05, 0.1), 0.3, 0, (0.25, 0.62, 1.0), 6), 3: warm, 4: dark, 8: warm,
             7: paint("Licht", (1, 1, 1), 0.3, 0, (1, 1, 1), 8), 9: paint("Lack", (0.30, 0.42, 0.62), 0.45), 10: paint("Metall", (0.55, 0.57, 0.6), 0.3, 0.8), 11: paint("Warnung", (0.75, 0.45, 0.08), 0.5)}
    p, n, k, t, scale = station()
    mesh("Station", p, n, k, t.astype(int), plates(p, t), stuff)
    p, n, k, t = parts(scale)
    plain = {**stuff, 0: paint("Teile", (0.36, 0.385, 0.45), 0.42)}
    mesh("Bauteile", p, n, k, t.astype(int), np.zeros((len(t), 3, 2)), plain)

    sun((-0.75, 0.85, 0.55), (1.0, 0.95, 0.88), 3.3, 0.03)    # Hauptlicht von links oben
    sun((0.9, 0.25, -0.75), (0.30, 0.62, 1.0), 5.0, 0.12)     # Rand der Lufthülle von hinten rechts
    sun((0.2, -0.8, 0.5), (0.25, 0.45, 0.85), 0.7, 0.6)       # Widerschein des Planeten von unten
    scene = bpy.context.scene
    world = bpy.data.worlds.new("Himmel")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.10, 0.15, 0.26, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.28
    scene.world = world
    lens = bpy.data.cameras.new("Auge")
    lens.sensor_width, lens.lens = 36, 18 / (WIDE / 2 / (EYE - AIM).length)
    eye = bpy.data.objects.new("Auge", lens)
    # In den Modellen zeigt y nach oben, in Blender z: Die Kamera richtet sich nach y
    back = (EYE - AIM).normalized()
    right = Vector((0, 1, 0)).cross(back).normalized()
    eye.matrix_world = Matrix.Translation(EYE) @ Matrix((right, back.cross(right), back)).transposed().to_4x4()
    scene.collection.objects.link(eye)
    scene.camera, scene.render.engine = eye, "CYCLES"
    scene.cycles.samples, scene.cycles.use_denoising, scene.cycles.seed = samples, True, 7
    scene.cycles.max_bounces = 4
    scene.render.resolution_x = scene.render.resolution_y = pixels
    scene.render.film_transparent = True
    scene.render.image_settings.file_format, scene.render.image_settings.color_depth = "OPEN_EXR", "32"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.filepath = "/tmp/symbol.exr"
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load("/tmp/symbol.exr")
    a = np.empty(pixels * pixels * 4, np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(pixels, pixels, 4)[::-1]


# --- Bild zusammensetzen ------------------------------------------------------------------------------------------
def backdrop(size):
    """Nachthimmel und der Rand eines Planeten, hinter dem gleich die Sonne aufgeht. Linear, eigene Rechnung"""
    y, x = np.mgrid[0:size, 0:size] / size
    sky = np.array([0.004, 0.008, 0.022]) + np.array([0.012, 0.030, 0.085]) * np.exp(-((x - 0.75) ** 2 + (y - 0.75) ** 2) / 0.22)[..., None]
    mx, my, radius = 0.30, 2.02, 1.36
    d = np.hypot(x - mx, y - my) - radius                      # Abstand vom Horizont, außen positiv
    sunny = np.exp(-((x - 0.80) ** 2) / 0.10)[..., None]       # dort steht die Sonne dicht unter dem Rand
    air = np.exp(-np.maximum(d, 0) / 0.030)[..., None] * np.array([0.05, 0.24, 0.95]) + np.exp(-np.maximum(d, 0) / 0.009)[..., None] * np.array([0.35, 0.75, 1.1])
    air += np.exp(-np.maximum(d, 0) / 0.10)[..., None] * np.array([0.01, 0.05, 0.22])
    ground = np.array([0.006, 0.016, 0.045]) + np.exp(np.minimum(d, 0) / 0.05)[..., None] * np.array([0.03, 0.16, 0.50]) + np.exp(np.minimum(d, 0) / 0.010)[..., None] * np.array([0.3, 0.6, 0.9])
    cover = np.clip(d * size / 1.5 + 0.5, 0, 1)[..., None]
    light = 0.30 + 1.25 * sunny
    out = (sky + air * light) * cover + ground * light * (1 - cover)
    rng = np.random.default_rng(1701)                          # wenige Sterne, die auch klein nicht flimmern
    stars = np.zeros((size, size))
    for _ in range(46):
        sx, sy = rng.random(2)
        if np.hypot(sx - mx, sy - my) - radius > 0.09:
            stars[int(sy * size), int(sx * size)] = rng.uniform(0.2, 1) ** 2
    return out + (gaussian_filter(stars, size / 900) * (size / 900) ** 2 * 9)[..., None] * np.array([0.85, 0.92, 1.0])


def develop(light):
    """Lineares Licht in ein Bild: weicher Schein um helle Stellen, sanfte Lichter, sRGB"""
    size = len(light)
    bright = np.maximum(light - 0.9, 0)
    light = light + sum(np.stack([gaussian_filter(bright[..., c], size * s) for c in range(3)], 2) * w for s, w in ((0.003, 0.25), (0.014, 0.12)))
    a = light * (2.51 * light + 0.03) / (light * (2.43 * light + 0.59) + 0.14)
    a = np.clip(a, 0, 1)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055)


def picture_of(values):
    return Image.fromarray(np.round(np.clip(values, 0, 1) * 255).astype(np.uint8))


def tile(art):
    """Die Kachel für den Mac: runde Ecken, feiner heller Rand, ringsum Luft"""
    many = 4
    mask = Image.new("L", (1024 * many,) * 2)
    box = [MARGIN * many, MARGIN * many, (MARGIN + TILE) * many - 1, (MARGIN + TILE) * many - 1]
    ImageDraw.Draw(mask).rounded_rectangle(box, CORNER * many, 255)
    line = Image.new("L", mask.size)
    ImageDraw.Draw(line).rounded_rectangle(box, CORNER * many, None, 255, 2 * many)
    mask, line = (m.resize((1024, 1024), Image.LANCZOS) for m in (mask, line))
    out = Image.new("RGB", (1024, 1024))
    out.paste(art.resize((TILE, TILE), Image.LANCZOS), (MARGIN, MARGIN))
    fade = np.asarray(line, float)[..., None] / 255 * np.linspace(0.34, 0.10, 1024)[:, None, None]
    out = Image.fromarray(np.round(np.asarray(out) * (1 - fade) + 255 * fade).astype(np.uint8))
    out.putalpha(mask)
    return out


if __name__ == "__main__":
    trial = [int(v) for v in sys.argv[1:]]
    pixels, samples = (trial + [1648, 96][len(trial):])[:2]
    a = render(pixels, samples)
    art = picture_of(develop(a[..., :3] + backdrop(pixels) * (1 - a[..., 3:])))  # die Farben sind schon mit der Deckung malgenommen
    if trial:
        tile(art).save("/tmp/symbol.png")
    else:
        tile(art).save(ROOT / "mac/icon.png", optimize=True)
        art.resize((180, 180), Image.LANCZOS).save(ROOT / "thebrain/web/symbol.png", optimize=True)
