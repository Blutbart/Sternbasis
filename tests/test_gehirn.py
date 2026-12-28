"""Das Gehirn ohne Bild: Form, Stadt, Straßen und Kamera. Gerechnet wird in node, zuerst mit einer ausgedachten, glatten Form (gehirnform.py), dann alles noch einmal mit der echten."""
import gzip
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import gehirnform
from thebrain import layout

WEB = Path(__file__).resolve().parent.parent / "thebrain" / "web"
REAL = WEB / "gehirn"

START = """import { readFileSync } from 'node:fs';
globalThis.document = { createElement: () => ({ getContext: () => null }) };
const { unpackBrain, MM, GAP, pillar, tile } = await import('./gehirnform.js');
const { buildTown, createStreets, districts, hitHome } = await import('./gehirnstadt.js');
const { createView, farFor, STREET } = await import('./gehirnblick.js');
const { createAds } = await import('./gehirnwerbung.js');
const { add, cross, dot, length, sub, unit } = await import('./raum.js');
const given = JSON.parse(readFileSync('./eingabe.json'));
const head = JSON.parse(readFileSync('./form.json')), model = unpackBrain(head, new Uint8Array(readFileSync('./form.bin.gz')).buffer);

/** Ein Brain mit so vielen Seiten je Bereich, wie Python sie verteilt hat, siehe layout.arrange */
function brain({ region, areas, pages }, { core = 0, sources = 0, originals = 0 } = {}) {
  const points = [], all = areas.map((name, index) => ({ name, key: name, index, color: index, pages: [] }));
  const put = (kind, id, seat, area, degree = 0) => {
    const point = { gid: points.length, id, title: `Seite ${id}`, kind, seat, area, degree, words: 120, born: 1, day: 1 };
    points.push(point);
    if (kind === 'page') all[area].pages.push(point);
    return point;
  };
  pages.forEach(([id, seat, area], i) => put('page', id, seat, area, (i * 7) % 23));
  const many = (count, kind) => Array.from({ length: count }, (_, i) => put(kind, `${kind}${i}`, i, -1));
  const scene = { region, areas: all, points, core: many(core, 'core'), sources: many(sources, 'source'), originals: many(originals, 'raw'), links: [], inner: 0 };
  scene.near = points.map(() => []);
  return scene;
}
const measure = (text) => ({ text, px: 60, wide: 300, high: 90 });
const DEG = 180 / Math.PI, between = (a, b) => Math.acos(Math.max(-1, Math.min(1, dot(a, b)))) * DEG;

/** Eine Kamera in einer Stadt. go(Sekunden): laufen lassen. Dabei wird gemessen, was nie sein darf. */
function walk(scene) {
  const town = buildTown(model, scene), ads = createAds(model, scene, town, measure), solid = [...town.homes.filter((home) => home && !home.hidden && home.point.kind !== 'raw'), ...ads.lots];
  const view = createView(model, { solid: () => solid, frontOf: (home) => ads.frontOf(home) }), worst = { turn: 0, under: 0, inside: 0 };
  view.fit({ w: 1280, h: 800, sx: 0, sy: 0, limit: 4.4 }, true);
  let before = view.look();
  const go = (seconds) => {
    let frames = 0;
    for (let busy = true; busy && frames < seconds * 60; frames++) {
      busy = view.step(1 / 60);
      const s = view.look();
      busy = view.makeWay(s, 1 / 60) || busy;
      worst.turn = Math.max(worst.turn, between(s.z, before.z), between(s.y, before.y));
      worst.under = Math.max(worst.under, -model.hullAt(s.eye).h / MM);
      for (const home of solid) {
        const q = sub(s.eye, home.p), high = dot(q, home.t);
        if (high > 0 && high < home.high * (home.stand ?? 1) && Math.abs(dot(q, home.x)) < home.wide / 2 && Math.abs(dot(q, cross(home.t, home.x))) < home.deep / 2) worst.inside++;
      }
      before = s;
    }
    return frames / 60;
  };
  return { town, ads, solid, view, worst, go };
}
"""


def shared_out(sizes) -> dict:
    """So viele Seiten je Bereich, auf die Plätze verteilt wie im Kern"""
    names = [chr(65 + i) for i in range(len(sizes))]
    out = layout.arrange([(name, [f"{name}{k}" for k in range(n)]) for name, n in zip(names, sizes)])
    return {"region": "".join(key or "-" for key in out["region"]), "areas": names, "pages": [[page, seat, names.index(page[0])] for page, seat in out["pages"].items()]}


class GehirnBase(unittest.TestCase):
    loose = 3  # so viele Millimeter liegt die glatte Hülle höchstens neben den Plätzen

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        (cls.folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        for file in WEB.glob("*.js"):
            (cls.folder / file.name).write_bytes(file.read_bytes())
        cls.shape(cls.folder)

    @staticmethod
    def shape(folder: Path):
        gehirnform.write(folder, packed=False)

    def node(self, code: str, given=None):
        """Rechnet code in node. given liegt dort als given bereit. Liefert, was code zurückgibt."""
        (self.folder / "eingabe.json").write_text(json.dumps(given), encoding="utf-8")
        (self.folder / "ablauf.mjs").write_text(f"{START}\nconst answer = await (async () => {{ {code} }})();\nprocess.stdout.write(JSON.stringify(answer));", encoding="utf-8")
        done = subprocess.run(["node", str(self.folder / "ablauf.mjs")], capture_output=True, text=True, timeout=100, cwd=self.folder)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout)


class FormTests(GehirnBase):
    def test_both_halves_and_every_place(self):
        out = self.node("""const { seats, base } = model, worst = [0, 0, 0];
          seats.forEach(({ p, t, x }, i) => {
            worst[0] = Math.max(worst[0], Math.abs(length(t) - 1), Math.abs(length(x) - 1), Math.abs(dot(t, x)));
            worst[1] = Math.max(worst[1], Math.abs(p[0] + seats[i ^ 1].p[0]));
            worst[2] = Math.max(worst[2], Math.abs(model.hullAt(p).h) / MM);
          });
          const around = [...base.shelves, ...Array.from({ length: 40 }, (_, i) => pillar(i, 40)), ...Array.from({ length: 300 }, (_, i) => tile(i))];
          return [seats.length, base.shelves.length, seats[0].p[0] > 0, seats[1].p[0] < 0, worst, around.every(({ p, t, x }) => [...p, ...t, ...x].every(Number.isFinite)), new Set(around.map(({ p }) => p.join())).size === around.length];""")
        self.assertEqual(out[:4], [2 * len(layout.seats().pos), 2 * layout.seats().back, True, True], "so viele Plätze, wie der Kern vergibt")
        self.assertLess(out[4][0], 0.02)
        self.assertEqual(out[4][1], 0)
        self.assertLess(out[4][2], self.loose, "die glatte Hülle folgt der Form")
        self.assertEqual(out[5:], [True, True])

    def test_nothing_stands_in_the_gaps(self):
        """Rinde, Kleinhirn und Stamm liegen dicht beieinander. Ein Haus dazwischen steckte im Teil gegenüber."""
        out = self.node("""const covered = ({ p, t }) => (model.hit(add(p, t, 3 * MM), t)?.t ?? 9) < 0.1;
          return [model.seats.filter((_, i) => i % 2 === 0).filter(covered).length, model.base.shelves.filter(covered).length];""")
        self.assertEqual(out, [0, 0])

    def test_neighbours_stay_neighbours(self):
        """Der Kern verteilt die Seiten so, dass Nachbarn zusammengehören. Hat plaetze.json eine neue Reihenfolge, muss werkzeuge/gehirn/form.py neu laufen."""
        pos = layout.seats().pos
        near = [sorted(range(len(pos)), key=lambda k: math.dist(pos[i], pos[k]))[1:5] for i in range(0, len(pos), 14)]
        out = self.node("""return given.flatMap((all, i) => all.map((k) => length(sub(model.seats[2 * 14 * i].p, model.seats[2 * k].p)) / MM));""", near)
        self.assertLess(sum(out) / len(out), 12, "im Mittel höchstens so viele Millimeter")

    def test_a_ray_meets_the_place_it_aims_at(self):
        out = self.node("""const { seats } = model;
          return Array.from({ length: 60 }, (_, i) => (i * 53) % seats.length).map((s) => {
            const { p, t } = seats[s], found = model.hit(add(p, t, 1.5), t.map((v) => -v));
            return [found.seat < 0 ? 99 : length(sub(seats[found.seat].p, p)) / MM, (found.seat ^ s) & 1];
          }).concat([[model.hit([5, 0, 3], [1, 0, 0]) === null ? 0 : 99, 0]]);""")
        self.assertLess(max(far for far, _ in out), 22, "das grobe Netz hat hier Maschen von gut einem Zentimeter")
        self.assertEqual({half for _, half in out}, {0}, "nie auf der anderen Hälfte")


class TownTests(GehirnBase):
    def test_every_page_gets_a_house_in_its_own_district(self):
        out = self.node("""const scene = brain(given, { core: 5, sources: 40, originals: 30 }), { homes, areas, boxes } = buildTown(model, scene), { placeOf } = districts(model, scene.region);
          const pages = scene.points.filter((p) => p.kind === 'page');
          return { all: homes.every((home) => home && [home.wide, home.deep, home.high].every((v) => v > 0)), boxes: boxes.length % 20 === 0 && boxes.every(Number.isFinite),
            own: pages.every((p) => scene.region[placeOf[p.seat]] === scene.areas[p.area].key), places: new Set(pages.map((p) => homes[p.gid].p.join())).size === pages.length,
            swapped: [...placeOf].sort((a, b) => a - b).every((s, i) => s === i), parts: areas.map(({ parts }) => parts.reduce((sum, part) => sum + part.count, 0)) };""", shared_out([60, 25, 7, 0]))
        self.assertEqual(out, {"all": True, "boxes": True, "own": True, "places": True, "swapped": True, "parts": [60, 25, 7, 0]})

    def test_a_house_stays_when_a_new_one_is_built(self):
        few = shared_out([30, 20])
        free = min(seat for seat, key in enumerate(few["region"]) if key == "A" and seat not in {seat for _, seat, _ in few["pages"]})
        more = {**few, "pages": [*few["pages"], ["A30", free, 0]]}
        out = self.node("""const [a, b] = given.map((one) => { const scene = brain(one); return new Map(buildTown(model, scene).homes.map((home) => [home.point.id, home.p.join()])); });
          return [...a].filter(([id, p]) => b.get(id) !== p).length;""", [few, more])
        self.assertEqual(out, 0)

    def test_empty_single_and_crowded(self):
        """Kein Haus, ein Haus, und mehr Seiten als Plätze: Dann teilen sie sich einen Platz und stehen trotzdem nebeneinander."""
        out = self.node("""return given.map((one) => {
            const { homes, boxes } = buildTown(model, brain(one));
            return [homes.length, boxes.every(Number.isFinite), new Set(homes.map(({ p }) => p.map((v) => v.toFixed(5)).join())).size, Math.min(9, ...homes.map(({ wide }) => wide / MM)) > 0];
          });""", [shared_out([]), shared_out([1]), shared_out([3600, 5])])
        self.assertEqual(out, [[0, True, 0, True], [1, True, 1, True], [3605, True, 3605, True]])

    def test_the_streets_connect_every_pair(self):
        out = self.node("""const scene = brain(given, { core: 3, sources: 6, originals: 4 }), { homes } = buildTown(model, scene), streets = createStreets(model), { cost } = streets.spread(0);
          let widest = 0, ends = 0;
          for (const from of homes) {
            const others = homes.filter((home) => home !== from), ways = streets.ways(from, others);
            const reached = others.filter((home) => ways.some(({ points }) => Math.min(length(sub(points.at(-1), home.p)), length(sub(points[0], home.p))) < 3 * MM));
            if (reached.length === others.length) ends++;
            for (const { points } of ways) for (let i = 1; i < points.length; i++) widest = Math.max(widest, points[i].every(Number.isFinite) ? 0 : 99);
          }
          return [cost.every(Number.isFinite), ends === homes.length, widest, streets.ways(homes[0], []).length];""", shared_out([12, 6]))
        self.assertEqual(out, [True, True, 0, 0])


class CameraTests(GehirnBase):
    """Die Kamera ruckt nicht, taucht nicht ein und steht nie in einem Haus, wohin man auch zoomt."""
    def held(self, worst, turn=8):
        self.assertLess(worst["turn"], turn, f"höchstens {turn} Grad von Bild zu Bild")
        self.assertLess(worst["under"], 0.5, "nie unter der Hülle")
        self.assertEqual(worst["inside"], 0, "nie in einem Haus")

    def test_zooming_in_and_out_again(self):
        out = self.node("""const world = walk(brain(given)), { view, go } = world, seen = [];
          for (const [x, y] of [[640, 400], [470, 330], [800, 300], [610, 560], [900, 420]]) {
            view.toWhole({ yaw: x / 200, pitch: 0.2, seconds: 0.01 });
            go(1);
            for (let i = 0; i < 40; i++) { view.push(-0.12, x, y); go(0.05); }
            go(4);
            const near = [view.cam.far < 0.12, Boolean(view.cam.home)];
            for (let i = 0; i < 45; i++) { view.push(0.12, x, y); go(0.05); }
            go(4);
            seen.push([...near, view.whole, view.cam.home === null]);
          }
          return { seen, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertEqual(out["seen"], [[True, True, True, True]] * 5, "am Ende steht man vor einem Haus und kommt wieder ganz hinaus")

    def test_the_spot_under_the_pointer_stays_there(self):
        out = self.node("""const { view, go } = walk(brain(given));
          let worst = 0;
          for (const [x, y] of [[700, 300], [520, 380], [760, 470]]) {
            view.toWhole({ yaw: 0.3, seconds: 0.01 });
            go(1);
            const spot = view.under(x, y).spot.p;
            for (let i = 0; i < 9; i++) { view.push(-0.12, x, y); go(0.05); }
            go(2);
            const at = view.project(spot, view.look());
            worst = Math.max(worst, Math.hypot(at.x - x, at.y - y));
          }
          return worst;""", shared_out([40]))
        self.assertLess(out, 120)

    def test_flying_from_house_to_house(self):
        out = self.node("""const world = walk(brain(given, { core: 4, sources: 20 })), { view, go, town, ads } = world, seen = [];
          for (const i of [0, 95, 31, 160, 4, 191, 195, 100]) {
            const home = town.homes[i];
            view.toHome(home);
            go(6);
            const s = view.look(), at = view.project(add(home.p, home.t, home.high * 0.5), s);
            seen.push([view.cam.home === home, view.flying, at.x > 0 && at.x < s.w && at.y > 0 && at.y < s.h, dot(s.z, ads.frontOf(home).n) > 0.6, home.stand > 0.9]);
          }
          return { seen, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertEqual(out["seen"], [[True, False, True, True, True]] * 8, "das Haus steht im Bild, mit der Schauseite nach vorn")
        self.held(out["worst"])

    def test_changing_your_mind_in_mid_flight(self):
        """Kreuz und quer durch die Stadt, jeder dritte Flug wird unterbrochen: durch Ziehen, Zoomen oder ein anderes Ziel."""
        out = self.node("""const world = walk(brain(given, { core: 5, sources: 40 })), { view, go, town } = world, dice = (k) => (k * 0.618034 + 1 + 0.1 * Math.sin(k * 12.9)) % 1;
          for (let k = 0; k < 90; k++) {
            const home = town.homes[Math.floor(dice(k) * 235)];
            if (k % 4 === 3) view.fly({ p: home.p, n: home.t, far: 1.12, seconds: 2.4 });
            else if (k % 8 === 5) view.toWhole();
            else view.toHome(home);
            if (k % 3 === 2) {
              go(0.3 + dice(k + 7) * 2);
              if (k % 9 === 2) view.drag(5, 3);
              else if (k % 9 === 5) view.push(-0.5, 700, 350);
              else view.toHome(town.homes[Math.floor(dice(k + 3) * 190)]);
            }
            go(5);
          }
          return world.worst;""", shared_out([90, 60, 40]))
        self.held(out)

    def test_grips_in_quick_succession(self):
        """Fliegen, zoomen, ziehen und umsehen durcheinander, oft bevor das Vorige zu Ende ist"""
        for seed in (3, 13, 36, 85): # mit diesen sprang das Bild einmal, oder die Kamera stand im Haus
            with self.subTest(seed=seed):
                out = self.node("""const world = walk(brain(given.town, { core: 5, sources: 40 })), { view, go, town } = world;
                  let seed = given.seed;
                  const dice = (from, to) => { seed = (seed * 16807) % 2147483647; return from + (to - from) * (seed / 2147483647); };
                  for (let k = 0; k < 60; k++) {
                    const what = Math.floor(dice(0, 8)), home = town.homes[Math.floor(dice(0, 190))], x = dice(200, 1100), y = dice(120, 680);
                    if (what < 2) view.toHome(home);
                    else if (what === 2) view.toWhole(dice(0, 1) < 0.5 ? {} : { yaw: dice(0, 6) });
                    else if (what < 6) view.push(dice(-2.1, 1.4), x, y);
                    else for (let i = 0; i < 8; i++) {
                      if (what === 6) view.drag(dice(-12, 12), dice(-8, 8));
                      else view.twist(dice(-0.06, 0.06), dice(-0.03, 0.03));
                      go(1 / 60);
                    }
                    go(dice(0, 1) < 0.5 ? dice(0, 1.5) : 4);
                  }
                  return world.worst;""", {"town": shared_out([90, 60, 40]), "seed": seed})
                self.held(out, 12)

    def test_looking_round_in_mid_flight(self):
        """Wer in einen Flug hineingreift und weit herumschwenkt, sieht keinen Sprung, auch nicht, wenn der kürzere Weg zur alten Haltung dabei die Seite wechselt."""
        for turning in (True, False):
            with self.subTest(turning=turning):
                out = self.node("""const world = walk(brain(given.town, { core: 5, sources: 40 })), { view, go, town } = world;
                  let seed = 90210;
                  const dice = (from, to) => { seed = (seed * 16807) % 2147483647; return from + (to - from) * (seed / 2147483647); };
                  for (let k = 0; k < 60; k++) {
                    const { turn } = world.worst;
                    view.toHome(town.homes[Math.floor(dice(0, 235))], { seconds: 0.01 });
                    go(1);
                    world.worst.turn = turn; // der Sprung zum Start zählt nicht
                    view.toHome(town.homes[Math.floor(dice(0, 235))]);
                    go(dice(0.1, 2.5));
                    const dx = dice(4, 14) * (dice(0, 1) < 0.5 ? -1 : 1), dy = dice(-5, 5);
                    for (let i = dice(15, 50); i > 0; i--) { view.drag(dx, dy, given.turning); go(1 / 60); }
                    view.halt();
                  }
                  return world.worst;""", {"town": shared_out([90, 60, 40]), "turning": turning})
                self.held(out, 12)

    def test_an_interrupted_flight_stays_where_it_is(self):
        """Wer einen Flug anhält, bleibt auf der Seite des Gehirns, die er gerade sieht."""
        out = self.node("""const { view, go, town } = walk(brain(given, { core: 5, sources: 40 })), seen = [];
          for (let k = 0; k < 60; k++) {
            view.toHome(town.homes[(k * 53) % 235], { seconds: 0.01 });
            go(1);
            view.toHome(town.homes[(k * 91 + 40) % 235]);
            go(0.4 + (k % 8) * 0.2);
            const s = view.look();
            view.halt();
            go(4);
            if (s.low <= 0.5) seen.push(between(unit(s.eye), unit(view.look().eye)));
          }
          return seen;""", shared_out([90, 60, 40]))
        self.assertGreater(len(out), 10, "so viele Flüge führten weit genug hinaus")
        self.assertLess(max(out), 30)

    def test_it_comes_to_rest(self):
        """Steht die Kamera, steht auch das Bild, sonst rechnete die Grafikkarte weiter. Häuser und Auge weichen einander aus und dürfen sich dabei nicht im Kreis schieben."""
        out = self.node("""const { view, town } = walk(brain(given, { core: 5, sources: 40 })), late = [];
          const still = (seconds, fps, calm) => {
            for (let i = 0; i < seconds * fps; i++) if (![view.step(1 / fps, 0, calm), view.makeWay(view.look(), calm ? 9 : 1 / fps)].some(Boolean)) return i / fps;
            return seconds;
          };
          for (const [i, far, fps] of [[27, 0.443, 30], [27, 0.445, 30], [1, 0.419, 60], ...Array.from({ length: 120 }, (_, k) => [(k * 41) % 235, 0.17 + (k % 44) / 100, [20, 30, 60, 120][k % 4]])]) {
            view.toHome(town.homes[i], { far, seconds: 0.15 });
            if (still(20, fps, false) > 6) late.push([i, far, fps]);
          }
          const calm = Array.from({ length: 235 }, (_, i) => { view.toHome(town.homes[i], { seconds: 0.01 }); return still(20, 60, true) * 60; });
          return [late, Math.max(...calm)];""", shared_out([90, 60, 40]))
        self.assertEqual(out[0], [], "Haus, Abstand, Bilder je Sekunde")
        self.assertLess(out[1], 20, "Bei wenig Bewegung gleitet nichts nach")

    def test_every_source_shows_its_face(self):
        """Die Quellen stehen in den Regalen am Kleinhirn, dicht unter der Rinde. Auch vor ihnen ist Platz für die Kamera."""
        out = self.node("""const { view, go, town, ads } = walk(brain(given, { sources: 248 })), bad = [];
          for (const home of town.homes.filter((one) => one?.point.kind === 'source' && !one.hidden)) {
            view.toHome(home, { seconds: 0.05 });
            go(5);
            const s = view.look(), at = view.project(add(home.p, home.t, home.high * 0.5), s);
            if (!(at.x > 0 && at.x < s.w && at.y > 0 && at.y < s.h && dot(s.z, ads.frontOf(home).n) > 0.6)) bad.push(home.point.id);
          }
          return bad.length;""", shared_out([90, 60, 40]))
        self.assertLessEqual(out, 8)

    def test_walking_through_the_streets(self):
        out = self.node("""const world = walk(brain(given)), { view, go, town } = world;
          view.toHome(town.homes[10], { far: 0.3 });
          go(6);
          for (let i = 0; i < 400; i++) { view.drag(6 * Math.cos(i / 40), 9 * Math.sin(i / 55)); go(1 / 60); }
          for (let i = 0; i < 100; i++) { view.drag(7, 3 * Math.cos(i / 9), true); go(1 / 60); }
          return { far: view.cam.far, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertAlmostEqual(out["far"], 0.3)
        self.held(out["worst"])

    def test_small_steps_add_up(self):
        """Sanftes Scrollen, langsames Spreizen und die Pfeiltasten am Regler: Auch so kommt man vom ganzen Gehirn weg."""
        out = self.node("""const { view, go } = walk(brain(given)), seen = [];
          for (let i = 0; i < 60; i++) { view.push(-0.01, 640, 400); go(1 / 60); }
          go(1);
          seen.push(view.level);
          view.pushTo(view.farOf(0), 640, 400);
          go(3);
          for (let i = 1; i < 6; i++) { view.pushTo(view.farOf(Math.round(view.level * 100 + 1) / 100), 640, 400); go(0.5); }
          return [...seen, view.level];""", shared_out([40]))
        self.assertGreater(out[0], 0.12)
        self.assertAlmostEqual(out[1], 0.05, places=2)

    def test_the_whole_brain_stays_whole_when_the_window_changes(self):
        out = self.node("""const { view, go } = walk(brain(given)), seen = [];
          for (const limit of [6, 3.2]) { view.fit({ limit }); go(3); seen.push([view.whole, view.cam.far]); }
          view.pushTo(3, 640, 400); go(2);
          view.fit({ limit: 2 }); go(3);
          return [...seen, [view.whole, view.cam.far]];""", shared_out([40]))
        for (whole, far), limit in zip(out, (6, 3.2, 2)):
            self.assertTrue(whole)
            self.assertAlmostEqual(far, limit, places=2)

    def test_the_slider_from_end_to_end(self):
        out = self.node("""const world = walk(brain(given)), { view, go } = world, seen = [];
          for (const level of [1, 0, 0.6, 0.2, 1]) { view.pushTo(view.farOf(level), 640, 400); go(4); seen.push(Math.abs(view.level - level) < 0.01); }
          return { seen, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertEqual(out["seen"], [True] * 5)
        self.held(out["worst"])

    def test_turning_the_brain_from_every_distance(self):
        out = self.node("""const world = walk(brain(given)), { view, go } = world, seen = [];
          for (const level of [0, 0.2, 0.28, 0.32, 0.36, 0.42]) {
            view.toWhole({ yaw: 0.36, seconds: 0.01 });
            go(1);
            view.pushTo(view.farOf(level), 640, 400);
            go(4);
            Object.assign(world.worst, { turn: 0 });
            for (let i = 0; i < 240; i++) { view.drag(8, i % 60 < 30 ? 2 : -2); go(1 / 60); }
            const s = view.look();
            seen.push([world.worst.turn, level ? dot(unit(sub(s.eye, view.cam.at)), view.cam.up) : 1]);
          }
          return { seen, worst: world.worst };""", shared_out([90, 60, 40]))
        for turn, facing in out["seen"]:
            self.assertLess(turn, 8)
            self.assertGreater(facing, 0.3, "die Kamera steht auf der Seite, die sie zeigt")
        self.held(out["worst"])

    def test_looking_round_is_not_wound_back(self):
        out = self.node("""const world = walk(brain(given)), { view, go, town } = world;
          view.toHome(town.homes[10], { far: 0.3 });
          go(6);
          for (let i = 0; i < 200; i++) { view.drag(8, 0, true); go(1 / 60); }
          view.pushTo(view.farOf(0), 640, 400);
          go(4);
          for (let i = 0; i < 200; i++) { view.drag(8, 0, true); view.twist(0.05, 0.01); go(1 / 60); }
          const hidden = Math.abs(view.cam.turn) + Math.abs(view.cam.tilt);
          view.pushTo(view.farOf(0.9), 640, 400);
          go(4);
          return { hidden, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertLess(out["hidden"], 0.02, "von weitem sammelt sich nichts an")
        self.held(out["worst"])

    def test_zooming_into_the_gap_between_the_halves(self):
        out = self.node("""const world = walk(brain(given)), { view, go } = world, seen = [];
          for (const yaw of [Math.PI / 2, -Math.PI / 2, 1.45]) {
            view.toWhole({ yaw, seconds: 0.01 });
            go(1);
            Object.assign(world.worst, { turn: 0 });
            for (let i = 0; i < 12; i++) { view.push(-0.3, 640, 400); go(0.1); }
            go(3);
            seen.push(world.worst.turn);
          }
          return { seen, worst: world.worst };""", shared_out([90, 60, 40]))
        self.assertLess(out["worst"]["under"], 0.5, "nicht mitten durch das Gehirn")
        self.assertLess(max(out["seen"]), 13)

    def test_pulling_upwards_does_not_turn_sideways(self):
        """In der Ansicht der Regeln blickt die Kamera fast senkrecht auf den Stamm. Ein Zug nach oben bleibt trotzdem ein Zug nach oben."""
        out = self.node("""const world = walk(brain(given, { core: 4 })), { view, go } = world, n = unit([0.72, 0.69, 0.04]);
          view.fit({ limit: 6.3 }, true); // so weit, wenn die Tafel offen ist
          view.fly({ p: add([0, -0.224, -0.76], n, 0.14), n, far: 1.55 });
          go(5);
          const { yaw } = view.cam;
          world.worst.turn = 0;
          for (let i = 0; i < 10; i++) { view.drag(0, -8); go(1 / 60); }
          return [Math.abs(view.cam.yaw - yaw) * DEG, world.worst.turn];""", shared_out([90, 60, 40]))
        self.assertLess(out[0], 5)
        self.assertLess(out[1], 8)

    def test_an_original_on_the_ground_is_no_house(self):
        out = self.node("""const { view, go, town } = walk(brain(given, { originals: 6 })), raw = town.homes.find((home) => home?.point.kind === 'raw');
          view.toWhole({ yaw: 0.4, seconds: 0.01 });
          go(1);
          for (let i = 0; i < 40; i++) { view.push(-0.1, 640, 400, raw); go(0.05); }
          go(2);
          return [view.level, view.cam.home?.point.kind];""", shared_out([90, 60, 40]))
        self.assertGreater(out[0], 0.9)
        self.assertIn(out[1], ("page", "lot"))

    def test_a_sunken_house_is_not_hit(self):
        out = self.node("""const { view, go, town, solid } = walk(brain(given)), seen = [];
          view.toHome(town.homes[10], { far: 0.4 });
          go(6);
          for (const home of solid) home.stand = 1;
          const hit = view.under(640, 400).home;
          hit.stand = 0;
          return [Boolean(hit), view.under(640, 400).home === hit];""", shared_out([90, 60, 40]))
        self.assertEqual(out, [True, False])

    def test_the_town_is_built_anew_while_you_stand_there(self):
        out = self.node("""const { view, go, town } = walk(brain(given)), [old, other] = town.homes, fresh = { ...old };
          view.toHome(old);
          view.swap((home) => (home === old ? fresh : null));
          go(6);
          const seen = [view.cam.home === fresh];
          view.swap(() => null);
          return [...seen, view.cam.home];""", shared_out([90, 60, 40]))
        self.assertEqual(out, [True, None])


class AdvertTests(GehirnBase):
    """Was auf den Plakaten steht. Gemalt wird mit einem Stift, der sich nur die Wörter merkt. Buchstaben sind halb so breit wie hoch."""
    PAINT = """let words = [];
      const size = (font) => Number(/([\\d.]+)px/.exec(font)[1]), pen = () => {
        const own = { font: '10px', measureText(text) { return { width: text.length * 0.5 * size(this.font) }; }, fillText: (text) => { words.push(text); } };
        return new Proxy(own, { get: (_, name) => own[name] ?? (() => null), set: (_, name, value) => { own[name] = value; return true; } });
      };
      Object.assign(globalThis, { window: globalThis, addEventListener() {} });
      Object.assign(document, { createElement: () => ({ getContext: () => pen() }), querySelector: () => null, addEventListener() {} });
      const { createBillboards, fitted, headOf, measureTitle, pieces } = await import('./gehirnplakat.js');
      const gl = new Proxy({}, { get: (_, name) => (/^create/.test(name) ? () => { made++; return {}; } : () => null) });
      let made = 0;
      /** Die Werbung einer Stadt, von einer Stelle auf der Straße aus. all(): alle Wörter, die dabei gemalt werden */
      const street = (scene, more = {}) => {
        const town = buildTown(model, scene), ads = createAds(model, scene, town, measureTitle), solid = [...town.homes.filter((home) => home && !home.hidden && home.point.kind !== 'raw'), ...ads.lots];
        const boards = createBillboards({ gl, lost: false, mesh: () => ({ free() {}, draw() {} }), ...more });
        boards.show(ads, scene, () => solid, () => null);
        const around = (home) => ({ s: { eye: add(home.p, home.t, 0.02), z: [0, 0, 0], x: [0, 0, 0], y: [0, 0, 0], low: 1, field: 0.8, w: 1280, h: 800 } }), at = (home) => around(home).s;
        const all = (home, still = true) => { words = []; boards.hurry = true; boards.tend(at(home), 0.1, still); boards.hurry = false; return words; };
        return { town, ads, solid, boards, at, all };
      };
      """

    def advert(self, code, sizes=(60, 40)):
        return self.node(self.PAINT + code, shared_out(sizes))

    def test_long_words_are_divided_where_one_may(self):
        out = self.advert("""const lines = (text, wide = 300) => fitted(text, wide, 400, 90).lines;
          return [pieces('Mecklenburg-Vorpommern').map(({ text }) => text), lines('Mecklenburg-Vorpommern', 200), lines('Softwareentwicklung.', 200), lines('Persönlichkeitsentwicklung', 200), lines('Haus und Garten'), pieces('E-Mail').length, lines('Donaudampfschifffahrtsgesellschaft', 5000)];""")
        self.assertEqual(out[0], ["Mecklenburg-", "Vorpommern"])
        self.assertEqual(out[1], ["Mecklenburg-", "Vorpommern"], "kein zweiter Strich")
        self.assertEqual(out[2], ["Softwareent-", "wicklung."])
        self.assertEqual("".join(line.removesuffix("-") for line in out[3]), "Persönlichkeitsentwicklung")
        self.assertTrue(all(line.endswith("-") for line in out[3][:-1]) and len(out[3]) > 1)
        self.assertEqual((" ".join(out[4]), out[5]), ("Haus und Garten", 1))
        self.assertEqual(out[6], ["Donaudampfschifffahrtsgesellschaft"], "in einer Zeile bleibt das Wort ganz")

    def test_an_emoji_is_never_cut_in_half(self):
        out = self.advert("""const title = `${'ab'.repeat(16)}a\\u{1F600}xx`;
          return [measureTitle(title).text, measureTitle('Kurzer Titel').text, headOf('Familie \\u{1F468}\\u200D\\u{1F469}\\u200D\\u{1F467} am See', 9)];""")
        self.assertEqual(out[0], "ab" * 16 + "a\U0001F600 …")
        self.assertEqual(out[1], "Kurzer Titel")
        self.assertEqual(out[2], "Familie \U0001F468\u200d\U0001F469\u200d\U0001F467")

    def test_without_names_no_board_tells_one(self):
        """Mit ausgeblendeten Namen steht weder ein Titel noch ein Bereich an einer Wand oder auf einer Bautafel."""
        out = self.advert("""const scene = brain(given);
          scene.areas.forEach((area, i) => { area.name = `Bereich${i}`; });
          const { town, ads, boards, all } = street(scene), seen = [];
          for (const names of [true, false]) {
            boards.setNames(names);
            boards.clear();
            for (const home of [...ads.lots.slice(0, 40), town.homes[3], town.homes[70]]) seen.push(...all(home).map((text) => [names, /Bereich|Seite [AB]/.test(text)]));
          }
          return [true, false].map((names) => seen.filter(([on, told]) => on === names && told).length);""")
        self.assertGreater(out[0], 20)
        self.assertEqual(out[1], 0)

    def test_every_slogan_is_true(self):
        """Regelseiten zählt der Kern ohne ihre Verweise, und ein älterer Kern kennt die Zahl der Wörter nicht."""
        out = self.advert("""const scene = brain(given, { core: 4 });
          for (const point of scene.points) delete point.words;
          const { town, all } = street(scene), core = town.homes.filter((home) => home?.point.kind === 'core');
          return core.flatMap((home) => all(home));""", (3,))
        self.assertGreater(len(out), 4)
        self.assertEqual([text for text in out if "allein" in text or "Wörter" in text or "Anschluss" in text or "ohne Verweis" in text], [])

    def test_a_column_names_no_page_of_the_future(self):
        out = self.advert("""const scene = brain(given);
          scene.points.forEach((point) => { point.born = 10 + point.gid; });
          for (const a of scene.points) scene.near[a.gid] = scene.points.filter((b) => b !== a && Math.abs(a.gid - b.gid) < 4).map((point) => ({ point }));
          const { ads, town, boards, all } = street(scene), home = town.homes.find((one) => one && ads.planOf(one).column && one.point.gid > 5), later = ads.planOf(home).targets.filter((target) => target.home.point.gid > home.point.gid);
          const column = (words) => words.filter((text) => /^nur /.test(text)).length;
          const alone = (day) => { boards.setDay(day); boards.show(ads, scene, () => [home], () => null); return column(all(home)); };
          return [later.length > 0, alone(null), alone(home.point.born)];""")
        self.assertTrue(out[0])
        self.assertEqual(out[1], 4)
        self.assertLess(out[2], 4, "nur, was es an diesem Tag schon gab")

    def test_reading_the_folder_again_keeps_the_boards(self):
        """Neu gemalt wird nur, was sich geändert hat, und bis dahin hängt das alte Blatt."""
        out = self.advert("""const scene = brain(given), first = street(scene), home = first.town.homes[5];
          first.all(home);
          const before = first.boards.ready.size, next = brain(given), town = buildTown(model, next), ads = createAds(model, next, town, measureTitle), solid = town.homes.filter(Boolean);
          next.points[5].title = 'Ganz neu';
          made = 0;
          first.boards.show(ads, next, () => solid, (old) => (old.lot ? null : town.homes[old.point.gid]));
          const kept = first.boards.ready.size, on = [...first.boards.ready.values()].every((entry) => entry.on === 1);
          for (let i = 0; i < 60; i++) first.boards.tend(first.at(home), 0.02);
          return [before > 4, kept > 4, on, first.boards.ready.has(town.homes[5]), made];""")
        self.assertEqual(out[:4], [True, True, True, True])
        self.assertLess(out[4], 12, "nicht alles neu gemalt")

    def test_after_an_outage_nothing_old_is_handed_back(self):
        out = self.advert("""const { town, boards, all } = street(brain(given));
          all(town.homes[5]);
          let freed = 0;
          for (const entry of boards.ready.values()) entry.mesh = { free() { freed++; } };
          boards.clear(true);
          return [boards.ready.size, freed];""")
        self.assertEqual(out, [0, 0])


class RealForm:
    """Dieselben Prüfungen mit der Form, die die App ausliefert"""
    loose = 5

    @staticmethod
    def shape(folder: Path):
        (folder / "form.json").write_bytes((REAL / "form.json").read_bytes())
        (folder / "form.bin.gz").write_bytes(gzip.decompress((REAL / "form.bin.gz").read_bytes()))


class RealFormTests(RealForm, FormTests):
    def test_the_files_fit_together(self):
        head, data = json.loads((REAL / "form.json").read_text(encoding="utf-8")), gzip.decompress((REAL / "form.bin.gz").read_bytes())
        invented, _ = gehirnform.build()
        self.assertEqual(head["plaetze"], len(layout.seats().pos))
        self.assertEqual(sorted(head["teile"]), sorted(invented["teile"]))
        end = max(at + count * {"int16": 2, "uint16": 2, "uint32": 4}.get(kind, 1) for at, count, kind in head["teile"].values())
        self.assertEqual(end, len(data))
        for name, (at, count, kind) in head["teile"].items():
            self.assertEqual((at % 4, kind), (0, invented["teile"][name][2]), name)
        self.assertEqual([sum(head["linien"][name]) * 4 for name in ("haupt", "neben")], [head["teile"][name][1] for name in ("haupt", "neben")])


class RealTownTests(RealForm, TownTests):
    pass


class RealCameraTests(RealForm, CameraTests):
    pass


class RealAdvertTests(RealForm, AdvertTests):
    pass


if __name__ == "__main__":
    unittest.main()
