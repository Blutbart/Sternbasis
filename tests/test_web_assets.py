"""Prüft die Oberfläche (thebrain/web), soweit das ohne Browser geht: Dateien, Bausteine, Adressen, Sicherheit, Farben.

Die Rechnungen einzelner Bausteine laufen in Node, falls es da ist. Angesehen wird die Oberfläche mit
werkzeuge/safari.py auf dem Mac.
"""
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from thebrain import api, api_app, api_arbeit, brains, layout, vorlagen  # noqa: F401  (api_app und api_arbeit melden ihre Wege an)

WEB = Path(__file__).resolve().parent.parent / "thebrain" / "web"
TEXT = {p.name: p.read_text(encoding="utf-8") for p in sorted(WEB.iterdir()) if p.suffix in (".js", ".css", ".html", ".svg")}
JS = {name: text for name, text in TEXT.items() if name.endswith(".js")}


def without_comments(name: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", TEXT[name], flags=re.S)
    if name.endswith((".html", ".svg")):
        return re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"(^|[^:\\'\"`])//[^\n]*", r"\1", text) if name.endswith(".js") else text


class Page(HTMLParser):
    """Alle Elemente einer Seite mit ihren Angaben und ihrem Text."""

    def __init__(self, text: str):
        super().__init__()
        self.found, self.open = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        entry = {"tag": tag, "text": "", **dict(attrs)}
        self.found.append(entry)
        if tag not in ("meta", "link", "input", "img", "br", "hr"):
            self.open.append(entry)

    def handle_endtag(self, tag):
        while self.open and self.open.pop()["tag"] != tag:
            pass

    def handle_data(self, data):
        for entry in self.open:
            entry["text"] += data.strip()


class PageTests(unittest.TestCase):
    def setUp(self):
        self.page = Page(TEXT["index.html"]).found

    def test_files_exist(self):
        refs = [e.get("src") or e["href"] for e in self.page if e.get("src") or (e["tag"] == "link")]
        self.assertIn("/static/app.js", refs)
        self.assertIn("/static/app.css", refs)
        for ref in refs:
            self.assertTrue(ref.startswith("/static/") and (WEB / ref[len("/static/"):]).is_file(), ref)
        for ref in re.findall(r'url\("([^"]+)"\)', TEXT["app.css"]):
            self.assertTrue((WEB / ref).is_file(), ref)

    def test_every_control_has_a_name(self):
        labelled = {e["for"] for e in self.page if e["tag"] == "label"}
        for e in self.page:
            if e["tag"] in ("a", "button", "input"):
                named = e.get("aria-label") or e["text"] or e.get("id") in labelled or e.get("id") == "wahl"
                self.assertTrue(named, e)   # „wahl“ trägt den Namen des offenen Brains

    def test_names_are_unique_and_used(self):
        ids = [e["id"] for e in self.page if "id" in e]
        self.assertEqual(sorted(set(ids)), sorted(ids))
        code = "".join(JS.values())
        for name in set(re.findall(r"\$\('#(\w+)", code)):
            self.assertIn(name, ids)


class ModuleTests(unittest.TestCase):
    """Ohne Bauschritt meldet niemand einen Tippfehler in einem Import. Das übernehmen diese Prüfungen."""

    IMPORT = re.compile(r"^import (?:\{([^}]*)\} )?from '\./([\w.]+)';$|^import '\./([\w.]+)';$", re.M)
    LATER = re.compile(r"(?:const \{ ([^}]*) \} = |\()await import\('\./([\w.]+)'\)(?:\)\.(\w+))?")   # erst bei Bedarf geladen
    EXPORT = re.compile(r"^export (?:async )?(?:const|let|function|class) (\$?\$?\w*)", re.M)

    def imports(self, name):
        for names, source, bare in self.IMPORT.findall(JS[name]):
            yield source or bare, [n.strip() for n in names.split(",") if n.strip()]

    def later(self, name):
        for names, source, one in self.LATER.findall(JS[name]):
            yield source, [n.strip() for n in (names or one).split(",") if n.strip()]

    def test_every_import_exists_and_is_used(self):
        for name, text in JS.items():
            self.assertEqual(len(re.findall(r"^import ", text, re.M)), len(self.IMPORT.findall(text)), name)
            code = self.IMPORT.sub("", without_comments(name)).replace("...", " ")
            for source, names in self.imports(name):
                exported = self.EXPORT.findall(JS[source])
                for one in names:
                    self.assertIn(one, exported, f"{name} aus {source}")
                    self.assertRegex(code, rf"(?<![\w$.'-]){re.escape(one)}(?![\w$])", f"{name}: {one} aus {source} ist ungenutzt")

    def test_what_another_module_offers_is_imported(self):
        """Ein vergessener Import fällt sonst erst auf, wenn jemand genau diese Stelle öffnet."""
        offered = {one for text in JS.values() for one in self.EXPORT.findall(text)}
        for name in JS.keys() - {"shader.js", "stationshader.js", "wuerfelshader.js", "effektshader.js", "optik.js"}:   # dort stehen Programme für die Grafikkarte
            code = self.IMPORT.sub("", without_comments(name))
            called = set(re.findall(r"(?<![\w$.'/-])(\$?\$?\w*)\(", code)) & offered
            for one in called - {n for _, names in self.imports(name) for n in names}:
                word = re.escape(one)
                own = rf"\b(?:const|let|function\*?|class) {word}(?![\w$])|[({{\[,]\s*{word}\s*[,)}}\]=]|^\s*{word}\([^()]*\) \{{$"
                self.assertTrue(re.search(own, code, re.M), f"{name}: {one} ist nicht importiert")

    def test_no_flat_values_between_the_shaders(self):
        """Safari und das Fenster der App rechnen dafür vor jedem Zeichnen die Reihenfolge der Ecken um. Das bremst."""
        for name in ("shader.js", "stationshader.js", "wuerfelshader.js", "effektshader.js", "optik.js"):
            self.assertNotRegex(JS[name], r"\bflat\b")

    def test_every_module_and_export_is_used(self):
        seen, todo = set(), ["app.js"]
        while todo:
            name = todo.pop()
            if name not in seen:
                seen.add(name)
                todo += [source for source, _ in (*self.imports(name), *self.later(name))]
        self.assertEqual(sorted(seen), sorted(JS))
        wanted = {(source, one) for name in JS for source, names in (*self.imports(name), *self.later(name)) for one in names}
        for source, one in wanted:
            self.assertIn(one, self.EXPORT.findall(JS[source]), source)
        for name, text in JS.items():
            for one in self.EXPORT.findall(text):
                inside = len(re.findall(rf"(?<![\w$]){re.escape(one)}(?![\w$])", without_comments(name))) > 1
                self.assertTrue((name, one) in wanted or inside, f"{name}: {one}")

    def test_every_icon_exists(self):
        icons = set(re.findall(r"^  (\w+): 'M", JS["basis.js"], re.M))
        self.assertGreater(len(icons), 15)
        used = set(re.findall(r"\b(?:icon|knob)\('(\w+)'", "".join(JS.values())))
        used |= {name for name in re.findall(r"\['#\w+', '(\w+)'\]", JS["app.js"])}
        used |= {name for pair in re.findall(r"\bicon\([^()]*\? '(\w+)' : '(\w+)'\)", "".join(JS.values())) for name in pair}
        self.assertEqual(used - icons, set())
        self.assertEqual(icons - used, set())

    def test_every_address_exists_in_the_core(self):
        """Jede Anfrage der Oberfläche trifft einen Weg des Kerns, und kein Weg des Kerns ist übrig."""
        calls = set()
        for name in JS:
            code = re.sub(r"\$\{vaultUrl\([\w.]+\)\}", "/api/v/x", without_comments(name))
            code = re.sub(r"vaultUrl\([\w.]+\)", "'/api/v/x'", code)
            for verb, method, where, _, address in re.findall(
                    r"(?:(?<![.\w])(get|post)\(|\bapi\('([A-Z]+)', )(?:(inVault|inBrain)\()?(['`])(.*?)\4", code):
                calls.add((name, {"get": "GET", "post": "POST"}.get(verb, method), where, address))
            for where, _, address in re.findall(r"(?<!get\()(?<!post\()(?<!', )\b(inVault|inBrain)\((['`])(.*?)\2", code):
                calls.add((name, "", where, address))   # Adresse für ein Bild oder für später
        self.assertGreater(len(calls), 50)
        calls.remove(("geraet.js", "POST", "", "/koppeln"))   # beantwortet server.py selbst, noch vor der Anmeldung
        met = set()
        for name, method, where, address in calls:
            path = re.sub(r"\$\{[^}]*\}+", "x", address).split("?")[0]
            path = ("/api/v/x/" if where else "") + path
            fits = [r for r in api.ROUTES if method in ("", r.method) and r.pattern.fullmatch(path)]
            self.assertTrue(fits, f"{name}: {method} {path}")
            met.update((r.method, r.path) for r in fits[:1])
        self.assertEqual({(r.method, r.path) for r in api.ROUTES} - met,
                         {("POST", "/api/v/{vid}/where"), ("PUT", "/api/care/rest"),        # fragt nur die Mac-App selbst (vermittler.py, leitung.py)
                          ("POST", "/api/claude/check"), ("POST", "/api/claude/try")})      # fragt nur ein Fenster mit den Seiten von 1.3.0


class SafetyTests(unittest.TestCase):
    def test_nothing_from_outside(self):
        for name in TEXT:
            text = without_comments(name).replace("http://www.w3.org/2000/svg", "")   # Namensraum, kein Netzzugriff
            self.assertNotRegex(text, r"https?://", name)
            self.assertNotIn("@import", text, name)

    def test_no_code_or_style_inside_the_page(self):
        for tag in re.findall(r"<script\b[^>]*>", TEXT["index.html"]):
            self.assertIn("src=", tag)
        for name, text in TEXT.items():
            self.assertNotIn("<style", text, name)
            self.assertNotRegex(text, r"\bstyle=|\son[a-z]+=\"", name)
        for name, text in JS.items():
            for bad in ("eval(", "new Function", "localStorage", "sessionStorage", "document.write", "document.cookie", "alert(", "confirm(", "prompt("):
                self.assertNotIn(bad, text, name)

    def test_html_only_from_the_core(self):
        """Fertiges HTML kommt nur aus dem Kern (render.py, store.py), der alles Fremde vorher unschädlich macht."""
        lines = [f"{name}: {line.strip().split(';')[0]}" for name, text in JS.items() for line in text.splitlines()
                 if re.search(r"(inner|outer)HTML\s*=(?!=)|insertAdjacentHTML", line)]
        self.assertEqual(lines, ["frage.js: answer.innerHTML = html = entry.html", "seite.js: reading.innerHTML = note.html",
                                 "suche.js: snippet.innerHTML = found.snippet"])

    def test_links_to_the_web_are_closed_off(self):
        for name, text in JS.items():
            for props in re.findall(r"\{[^{}]*target: '_blank'[^{}]*\}", text):
                self.assertTrue("noopener" in props or "href: url" in props, f"{name}: {props}")   # url: eigene Datei

    def test_nobody_is_asked_for_a_key(self):
        """Claude läuft über das eigene Abo. Die Oberfläche fragt nirgends nach Passwort oder Schlüssel."""
        for name, text in TEXT.items():
            self.assertNotRegex(text, r"(?i)type: 'password'|type=\"password\"|api_?key|api\.anthropic", name)


class LookTests(unittest.TestCase):
    """Text und Punkte bleiben hell wie dunkel gut zu erkennen (WCAG AA)."""

    def setUp(self):
        css = TEXT["app.css"]
        base = dict(re.findall(r"(--[\w-]+): ([^;]+);", css.split(":root {")[1].split("}")[0]))
        dark = dict(re.findall(r"(--[\w-]+): ([^;]+);", css.split(':root[data-theme="dark"] {')[1].split("}")[0]))
        self.themes = {"light": base, "dark": {**base, **dark}}

    @staticmethod
    def rgb(color, ground=None):
        if color.startswith("#"):
            return [int(color[i:i + 2], 16) for i in (1, 3, 5)]
        *parts, alpha = (float(x) for x in re.findall(r"[\d.]+", color))
        return [c * alpha + g * (1 - alpha) for c, g in zip(parts, ground)]

    @staticmethod
    def contrast(one, two):
        def light(c):
            r, g, b = (x / 255 / 12.92 if x / 255 <= 0.04045 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in c)
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        a, b = sorted((light(one), light(two)))
        return (b + 0.05) / (a + 0.05)

    def test_text_is_readable(self):
        for theme, colors in self.themes.items():
            grounds = {g: self.rgb(colors[g]) for g in ("--stage", "--flaeche", "--solid")}
            grounds["--soft"] = self.rgb(colors["--soft"], grounds["--flaeche"])
            for ground, below in grounds.items():
                for text in ("--ink", "--muted", "--bad", "--good", "--warn"):
                    self.assertGreaterEqual(self.contrast(self.rgb(colors[text]), below), 4.5, (theme, text, ground))
                self.assertGreaterEqual(self.contrast(self.rgb(colors["--faint"]), below), 4.4, (theme, "--faint", ground))
            self.assertGreaterEqual(self.contrast(self.rgb(colors["--btn-ink"]), self.rgb(colors["--btn"])), 4.5, theme)
            self.assertRegex(TEXT["app.css"], r"\nmark \{[^}]*color: var\(--ink\)", "auch in grauem Text gut zu lesen")
            for ground in ("--del", "--ins", "--del-stark", "--ins-stark", "--treffer"):
                below = self.rgb(colors[ground], grounds["--solid"])
                self.assertGreaterEqual(self.contrast(self.rgb(colors["--ink"]), below), 4.5, (theme, ground))

    def test_area_colors_are_visible_and_enough(self):
        for theme in ("light", "dark"):
            block = JS["farben.js"].split(f"  {theme}: {{")[1].split("\n  },")[0]
            areas = re.findall(r"#[0-9a-f]{6}", block.split("areas: [")[1])
            others = re.findall(r"(?:core|source|raw|neutral): '(#[0-9a-f]{6})'", block)
            self.assertEqual((len(areas), len(set(areas)), len(others)), (brains.COLORS, brains.COLORS, 4))
            for color in areas + others:
                self.assertGreaterEqual(self.contrast(self.rgb(color), self.rgb(self.themes[theme]["--flaeche"])), 3, (theme, color))


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class CalculationTests(unittest.TestCase):
    """Rechnet einzelne Bausteine in Node nach. Datum und Uhrzeit sind dabei fest."""

    CLOCK = """globalThis.window = globalThis;
globalThis.addEventListener = () => {};
const Real = Date;
globalThis.Date = class extends Real { constructor(...a) { super(...(a.length ? a : [2030, 0, 6, 9, 0])); } static now() { return new Date().getTime(); } };
"""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.web = Path(tmp.name)
        (cls.web / "package.json").write_text('{"type": "module"}', encoding="utf-8")   # ältere Fassungen von Node brauchen das
        for name, text in JS.items():
            (cls.web / name).write_text(text, encoding="utf-8")

    def node(self, *args):
        env = {**os.environ, "TZ": "Europe/Berlin"}
        done = subprocess.run(["node", *map(str, args)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(done.returncode, 0, f"{args[-1]}: {done.stderr}")
        return done.stdout

    def run_js(self, module: str, names: str, code: str):
        test = self.web / "pruefung.js"   # erst die feste Uhr, dann der Baustein: deshalb kein festes „import“
        test.write_text(f"{self.CLOCK}const {{ {names} }} = await import('./{module}');\n"
                        f"process.stdout.write(JSON.stringify({code}));\n", encoding="utf-8")
        return json.loads(self.node(test))

    def test_every_module_can_be_read(self):
        for name in JS:
            self.node("--check", self.web / name)

    def test_every_page_has_its_own_place_on_the_station(self):
        """Oberfläche und Kern rechnen mit denselben Plätzen. Nachbarn bleiben beieinander, Wege nutzen die Brücken."""
        from thebrain import layout
        near = layout.seats().near
        folder = json.dumps(str(WEB / "sternenbasis"))
        out = self.run_js("stationsbau.js", "stationRegions, stationShape, unpackStation", f"""await (async () => {{
          const {{ readFileSync }} = await import('node:fs'), {{ gunzipSync }} = await import('node:zlib');
          const head = JSON.parse(readFileSync({folder} + '/station.json')), data = new Uint8Array(gunzipSync(readFileSync({folder} + '/station.bin.gz')));
          const model = unpackStation(head, data.buffer), near = {json.dumps(near)}, far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
          const seats = model.seats.map((s) => s.p), shape = stationShape(model, () => () => 0.5);
          let closest = 9;
          seats.forEach((p, i) => {{ for (let j = 0; j < i; j++) closest = Math.min(closest, far(p, seats[j])); }});
          const steps = near.flatMap((list, i) => list.flatMap((j) => [0, 1].map((half) => far(seats[2 * i + half], seats[2 * j + half])))).sort((a, b) => a - b);
          const page = (i) => ({{ kind: 'page', ...shape.seat(i) }}), ends = [{{ kind: 'core', p: [0, 0.07, 0], n: [0, 1, 0] }}, {{ kind: 'source', ...shape.source(3) }},
            {{ kind: 'raw', ...shape.original('a.pdf', 1) }}];
          let wrong = 0, aside = 0, longest = 0;
          for (let i = 0; i < 3368; i += 7) {{
            const a = page(i);
            for (const b of [page((i * 31 + 5) % 3368), ...ends]) {{
              const path = shape.route({{ a, b }}, a.p, b.p, () => 0.5);
              if (far(path[0], a.p) > 1e-6 || far(path.at(-1), b.p) > 1e-6 || !path.flat().every(Number.isFinite)) wrong++;
              path.forEach((p, k) => {{
                if (k) longest = Math.max(longest, far(p, path[k - 1]));
                const r = Math.hypot(p[0], p[2]), sixth = Math.PI / 3, angle = Math.atan2(p[0], p[2]);
                if (r > 0.76 && r < 0.98 && Math.abs(p[1]) < 0.05 && Math.abs(angle - Math.round(angle / sixth) * sixth) * r > 0.08) aside++;
              }});
            }}
          }}
          const region = 'A'.repeat(1684) + 'B'.repeat(1684), kinds = [...new Set(stationRegions(model.slot, region, {{ store: 18, neutral: 19 }}))].sort((a, b) => a - b);
          return {{ size: [data.length, head.points * 14 + head.indices * 4 + head.places * 12], count: seats.length, last: model.index.reduce((a, b) => Math.max(a, b), 0), points: head.points,
            closest, middle: steps[steps.length >> 1], wrong, aside, longest, kinds, anchors: shape.anchors(region, 1).length }};
        }})()""")
        self.assertEqual(out["size"][0], out["size"][1])
        self.assertEqual(out["count"], 2 * (len(near) + layout.seats().back))
        self.assertEqual(out["last"], out["points"] - 1)
        self.assertGreater(out["closest"], 0.014)
        self.assertLess(out["middle"], 0.12, "Nachbarn liegen auseinander")
        self.assertEqual((out["wrong"], out["aside"]), (0, 0))
        self.assertLess(out["longest"], 0.13)
        self.assertEqual(out["kinds"], [0, 1, 18, 19])
        self.assertEqual(out["anchors"], 2)

    def test_the_small_parts_sit_on_the_station_and_make_room_for_pages(self):
        """Jedes Bauteil hat einen Ort und eine Richtung. Liegt dort eine Seite, wird es ausgeblendet."""
        folder = json.dumps(str(WEB / "sternenbasis"))
        out = self.run_js("bauteile.js", "hiddenBy, unpackParts", f"""await (async () => {{
          const {{ readFileSync }} = await import('node:fs'), {{ gunzipSync }} = await import('node:zlib');
          const read = (name) => readFileSync({folder} + '/' + name), head = JSON.parse(read('bauteile.json')), data = new Uint8Array(gunzipSync(read('bauteile.bin.gz')));
          const parts = unpackParts(head, data.buffer, JSON.parse(read('station.json')).scale), size = (a) => Math.hypot(...a);
          const high = parts.findIndex((p) => p.high > 0.01), spot = parts[high].p, away = spot.map((v) => v * 3);
          return {{ count: [parts.length, head.liste], shapes: Object.keys(head.teile).every((name) => head.modelle[name].count > head.modelle[name + '-grob'].count),
            straight: parts.every((p) => Math.abs(size(p.n) - 1) < 1e-6 && Math.abs(size(p.x) - 1) < 1e-6 && Math.abs(p.n[0] * p.x[0] + p.n[1] * p.x[1] + p.n[2] * p.x[2]) < 1e-6),
            inside: parts.every((p) => size(p.p) < 1.6 && (p.slot < 3368 || p.slot >= 65534) && p.reach > 0),
            hidden: [hiddenBy(parts, [spot])[high], hiddenBy(parts, [away])[high]] }};
        }})()""")
        self.assertEqual(out["count"][0], out["count"][1])
        self.assertGreater(out["count"][0], 2000)
        self.assertTrue(out["shapes"], "die grobe Form muss einfacher sein")
        self.assertTrue(out["straight"] and out["inside"])
        self.assertEqual(out["hidden"], [1, 0])

    def test_every_ship_is_there_and_stays_clear_of_the_station(self):
        """Alle Schiffe liegen fein und grob in der Datei, kein Dreieck zeigt ins Leere, und keine Runde führt durch die Ringe."""
        folder = json.dumps(str(WEB / "sternenbasis"))
        out = self.run_js("schiffe.js", "FLEET, KIND, placed, unfold", f"""await (async () => {{
          const {{ readFileSync }} = await import('node:fs'), {{ gunzipSync }} = await import('node:zlib');
          const read = (name) => readFileSync({folder} + '/' + name), head = JSON.parse(read('schiffe.json')), raw = gunzipSync(read('schiffe.bin.gz'));
          const data = new Uint8Array(raw).buffer, wide = unfold(head, new Uint16Array(data, head.points * 12, head.indices)), m = placed([1, 2, 3], [0, 0, 1], 0, 230);
          const within = Object.values(head.modelle).every((s) => {{ for (let i = s.start; i < s.start + s.count; i++) if (wide[i] < s.first || wide[i] >= s.first + s.points) return false; return true; }});
          return {{ bytes: [raw.length, head.points * 12 + head.indices * 2], within, names: Object.keys(KIND).sort(),
            coarse: Object.keys(KIND).every((name) => head.modelle[name].count / head.modelle[name + '-grob'].count >= (name.startsWith('lotse_') ? 1 : 3) && (/^(kiste|lager|lotse_.*)$/.test(name) || head.modelle[name].duesen.length > 0)),
            known: FLEET.every((ship) => KIND[ship.model]), place: [...m].map((v) => Math.round(v * 1000) / 1000),
            low: Math.min(...FLEET.filter((ship) => ship.model === 'fernschiff').flatMap((ship) => Array.from({{ length: 300 }}, (_, t) => Math.hypot(ship.at(t)[12], ship.at(t)[14])))) }};
        }})()""")
        self.assertEqual(out["bytes"][0], out["bytes"][1])
        self.assertTrue(out["within"], "ein Dreieck zeigt auf einen Punkt eines anderen Schiffs")
        self.assertEqual(out["names"], ["beiboot", "drohne", "eilbote", "fachschiff", "faehre", "fernschiff", "frachter", "hafen", "kiste", "lager", *(f"lotse_{piece}" for piece in ("auge", "ecke", "kante", "kern", "lamelle", "reif", "seite", "vorn"))])
        self.assertTrue(out["coarse"] and out["known"])
        self.assertEqual(out["place"], [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1, 2, 3, 1])
        self.assertGreater(out["low"], 1.4, "das Fernschiff kommt dem Ring zu nah")

    def test_the_wormhole_and_the_ships_lie_within_the_focus(self):
        """Scharf ist ein Bereich, nicht eine einzelne Entfernung: Das ganze Wurmloch und der Frachter daneben passen hinein."""
        out = self.run_js("wurmloch.js", "GATE, SIZE, loadArrival, shipAt", """await (async () => {
          const { DEPTH_OF_FIELD } = await import('./optik.js'), [low, high] = [...DEPTH_OF_FIELD.matchAll(/focus \\* ([\\d.]+)/g)].map((m) => Number(m[1]));
          const story = loadArrival(null, { seat: () => ({ p: [1, 0, 0], n: [1, 0, 0] }), look: (p, n) => n }), far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
          const near = [14, 16, 18, 20].map((t) => { const c = story.camera(t, false, 1); return (far(c.eye, GATE) - SIZE) / (c.focus * low); });
          const ship = [22, 24, 26].map((t) => { const c = story.camera(t, false, 1), m = shipAt(t); return far(c.eye, [m[12], m[13], m[14]]) / (c.focus * high); });
          return { low, high, near, ship };
        })()""")
        self.assertTrue(out["low"] < 1 < out["high"])
        self.assertGreater(min(out["near"]), 0.98, "die Vorderseite der Kugel verschwimmt")
        self.assertLess(max(out["ship"]), 1.0, "die Mitte des Frachters verschwimmt")

    def test_the_shadow_map_covers_the_station(self):
        out = self.run_js("optik.js", "SHADOW, shadowView", """(() => {
          const view = shadowView([0.6, 0.64, 0.48], SHADOW.middle, SHADOW.reach), at = (p) => [0, 1, 2].map((r) => view[r] * p[0] + view[4 + r] * p[1] + view[8 + r] * p[2] + view[12 + r]);
          return { middle: at(SHADOW.middle), nearer: at([0.6, 0.6, 0.48])[2] < at([0, 0, 0])[2], ring: [0, 1, 2, 3, 4, 5].every((k) => at([Math.sin(k) * 1.25, 0, Math.cos(k) * 1.25]).every((v) => Math.abs(v) < 1)) };
        })()""")
        self.assertTrue(all(abs(v) < 1e-6 for v in out["middle"]))
        self.assertTrue(out["nearer"] and out["ring"])

    def test_the_cube_fits_its_files_and_the_graphics_card(self):
        """Jede Kachel des Würfelschiffs hat ein Modell, fein und grob, und die Blöcke passen in das Programm der Grafikkarte."""
        folder = json.dumps(str(WEB / "sternenbasis"))
        out = self.run_js("wuerfel.js", "buildCube, poseOf, PANES, SIDE", f"""await (async () => {{
          const {{ readFileSync }} = await import('node:fs'), {{ gunzipSync }} = await import('node:zlib');
          const read = (name) => readFileSync({folder} + '/' + name), head = JSON.parse(read('wuerfel.json')), size = (a) => Math.hypot(...a);
          let s = 7;
          const {{ blocks, tiles }} = buildCube(() => (s = (s * 16807) % 2147483647) / 2147483647, head.felder), poses = [0, 3, 11, 40].flatMap((t) => blocks.map((b) => poseOf(b, t, 1, 0.1)));
          return {{ bytes: [gunzipSync(read('wuerfel.bin.gz')).length, head.points * 12 + head.indices * 2], blocks: blocks.length,
            shapes: [...new Set(tiles.map((t) => t.shape))].every((name) => head.modelle[name].count > head.modelle[name + '-grob'].count || name === 'boden'),
            whole: tiles.every((t) => Math.abs(size(t.x) - 1) < 1e-9 && Math.abs(size(t.n) - 1) < 1e-9 && t.block < blocks.length && t.reach > 0),
            closed: blocks.reduce((sum, b) => sum + b.size.reduce((a, v) => a * v), 0) <= SIDE ** 3, still: poses.every((p) => Math.abs(size(p.q) - 1) < 1e-9 && size(p.p) < SIDE * 1.5),
            panes: PANES.map((p, i) => [size(p), Math.min(...PANES.flatMap((q, k) => (k === i ? [] : [size(p.map((v, c) => v - q[c]))])))]) }};
        }})()""")
        self.assertEqual(out["bytes"][0], out["bytes"][1])
        self.assertTrue(20 < out["blocks"] <= 60, out["blocks"])
        self.assertTrue(out["shapes"] and out["whole"] and out["closed"] and out["still"])
        self.assertEqual(len(out["panes"]), 12)
        self.assertTrue(all(abs(long - 1) < 1e-9 and abs(near - 1.0515) < 1e-3 for long, near in out["panes"]))

    def test_every_field_of_the_shield_is_one_rule(self):
        """Zwölf Felder, zwölf Regeln. Ein Klick von außen oder von innen trifft die richtige."""
        out = self.run_js("angriff.js", "TITLES, PANE_OF, RULE_OF, HOLD, paneSpot, ruleAt", """(() => {
          const rules = TITLES.map((_, i) => i + 1), away = (a, s) => a.map((v) => v * s), unit = (a) => away(a, 1 / Math.hypot(...a));
          return { titles: TITLES, panes: [...PANE_OF].sort((a, b) => a - b), back: rules.map((r) => RULE_OF[PANE_OF[r - 1]]),
            outside: rules.map((r) => ruleAt(away(paneSpot(r), 3), unit(away(paneSpot(r), -1)), HOLD)), inside: rules.map((r) => ruleAt([0, 0, 0], unit(paneSpot(r)), HOLD)),
            early: rules.map((r) => ruleAt([0, 0, 0], unit(paneSpot(r)), 5)), beside: ruleAt([0, 9, 0], [1, 0, 0], HOLD), behind: ruleAt([0, 9, 0], [0, 1, 0], HOLD) };
        })()""")
        numbers = list(range(1, 13))
        self.assertEqual(out["titles"], [title for _, title, _ in vorlagen.RULES.values()])
        self.assertEqual(out["panes"], list(range(12)))
        for way in ("back", "outside", "inside"):
            self.assertEqual(out[way], numbers, way)
        self.assertEqual((out["early"], out["beside"], out["behind"]), ([0] * 12, 0, 0))

    def test_the_attack_runs_without_gaps(self):
        """Kamera, Texte und Kapitel zu jeder Zehntelsekunde: nichts springt, nichts überlappt, jeder Text ist zu schaffen."""
        out = self.run_js("angriff.js", "CHAPTERS, HOLD, LINES, LONG, SHOTS, attackAt, cameraAt, stateAt", """(() => {
          const times = Array.from({ length: LONG * 10 }, (_, i) => i / 10), flat = (c) => [...c.eye, ...c.target, c.focus, c.blur, c.field], far = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
          const starts = SHOTS.map((s) => s.keys[0][0]), shot = (t) => starts.findLastIndex((s) => t >= s);
          return { whole: times.every((t) => flat(cameraAt(t)).every(Number.isFinite) && [...stateAt(t).matrix].every(Number.isFinite)),
            leaps: times.filter((t) => shot(t) === shot(t + 0.1) && far(cameraAt(t).eye, cameraAt(t + 0.1).eye) > 0.35), calm: new Set(times.map((t) => cameraAt(t, true).field)).size <= SHOTS.length,
            joined: SHOTS.every((s, i) => s.keys.at(-1)[0] === (starts[i + 1] ?? LONG) && s.keys.every((k, j) => !j || k[0] > s.keys[j - 1][0])),
            sharp: SHOTS.every((s) => s.keys.every((k, j) => !j || [0.2, 0.5, 0.8].every((u) => { const f = cameraAt(s.keys[j - 1][0] + u * (k[0] - s.keys[j - 1][0])).focus, [a, b] = [s.keys[j - 1][3], k[3]].sort((x, y) => x - y); return f > a - 1e-6 && f < b + 1e-6; }))),
            back: Math.hypot(...cameraAt(30, false, 2).eye) > 1.5 * Math.hypot(...cameraAt(30).eye), cuts: CHAPTERS.map((c) => starts.includes(c.at)), lines: LINES.map(([a, b, text]) => [a, b, text.length]),
            attacked: [...new Set(times.map(attackAt))], empty: LINES.filter(([a, b]) => 3.4 >= a && 3.4 < b), shield: [Math.max(...stateAt(20).panes), Math.min(...stateAt(HOLD).panes), Math.max(...stateAt(LONG).panes)] };
        })()""")
        self.assertTrue(out["whole"] and out["calm"] and out["joined"] and out["sharp"] and out["back"])
        self.assertEqual((out["leaps"], out["empty"]), ([], []))
        self.assertTrue(all(out["cuts"]), "jedes Kapitel beginnt mit einer neuen Einstellung")
        self.assertEqual(out["attacked"], [0, 9, 10, 11, 12])
        self.assertEqual(out["shield"], [0, 1, 0])
        for (start, end, size), after in zip(out["lines"], [*out["lines"][1:], [81, 82, 0]]):
            self.assertLessEqual(end, after[0])
            self.assertLess(size / (end - start), 19.5, f"zu schnell weg: Text ab Sekunde {start}")

    # Ein Ereignis von Anfang bis Ende: Kamera zu jeder Zehntelsekunde, Texte, Knöpfe am Halt. Ein Schnitt ist ein einzelner Sprung, zwei hintereinander sind ein Ruck.
    WALK = """const { readFileSync } = await import('node:fs'), { gunzipSync } = await import('node:zlib'), read = (name) => readFileSync(FOLDER + '/' + name);
      const shape = stationShape(unpackStation(JSON.parse(read('station.json')), new Uint8Array(gunzipSync(read('station.bin.gz'))).buffer), () => () => 0.5), far = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
      const walk = (story) => {
        const tenths = Array.from({ length: story.long * 10 }, (_, i) => i / 10), flat = (c) => [...c.eye, ...c.target, c.focus, c.blur, c.field, c.pages], said = [];
        for (const t of tenths) if (story.line(t) !== said.at(-1)?.[2]) said.push([t, t, story.line(t)]); else said.at(-1)[1] = t;
        return { whole: tenths.every((t) => (story.set(t, 0), flat(story.camera(t)).every(Number.isFinite))), jerks: tenths.filter((t) => [t, t + 0.1].every((u) => far(story.camera(u).eye, story.camera(u + 0.1).eye) > 0.35)),
          fast: said.filter(([a, b, text]) => text.length / (b - a + 0.1) >= 19.5), marks: story.marks(story.hold).map((id) => story.cards(id)[0].title), said: said.map(([, , text]) => text).filter(Boolean) };
      };
      """

    def play(self, code: str):
        out = self.run_js("stationsbau.js", "unpackStation, stationShape", "await (async () => {" + self.WALK.replace("FOLDER", json.dumps(str(WEB / "sternenbasis"))) + code + "})()")
        for story in out["stories"]:
            self.assertTrue(story["whole"])
            self.assertEqual((story["jerks"], story["fast"]), ([], []))
        return out

    def test_the_arrival_runs_without_gaps(self):
        """Das Wurmloch mit und ohne Originale: Kamera, Texte und Kapitel ohne Sprünge, und jedes Licht endet auf seiner Seite."""
        out = self.play("""const { loadArrival, exampleOf, shipAt, GATE, SIZE, DOCKED, LONG } = await import('./wurmloch.js'), point = (kind, id, title, spot) => ({ kind, id, title, ...spot, look: shape.look(spot.p, spot.n) });
          const pages = [7, 900, 2101, 3000].map((n) => point('page', 'wiki/' + n, 'Seite ' + n, shape.seat(n))), source = point('source', 'wiki/q', 'Rechnung', shape.source(3)), raw = point('raw', 'raw/a.pdf', '', shape.original('raw/a.pdf', 1));
          const link = (a, b) => ({ a, b, path: shape.route({ a, b }, a.p, b.p, () => 0.5) }), inside = pages.slice(0, 3).map((page) => link(page, source));
          const scenes = [null, { links: [...inside, link(raw, source)], inner: 3 }, { links: [link(raw, pages[3])], inner: 0 }, { links: [], inner: 0 }], stories = scenes.map((scene) => loadArrival(scene, shape));
          const way = Array.from({ length: LONG * 10 }, (_, i) => shipAt(i / 10)).filter(Boolean).map((m) => [...m].slice(12, 15)), { branches } = exampleOf(scenes[1]);
          return { early: stories.map((s) => s.marks(DOCKED - 1).length), stories: stories.map(walk), example: [branches.length, branches.every((b) => far(b.path[0], source.p) < 1e-6 && far(b.path.at(-1), b.b.p) < 1e-6)],
            ship: [far(way[0], GATE) < SIZE, far(way.at(-1), GATE) < SIZE, way.every((p, i) => !i || far(p, way[i - 1]) < 0.12), Math.min(...way.map((p) => Math.hypot(p[0], p[2]))) > 0.3] };""")
        self.assertEqual([sorted(story["marks"]) for story in out["stories"]], [[], ["Rechnung", "Seite 2101", "Seite 7", "Seite 900", "raw/a.pdf"], ["Seite 3000", "raw/a.pdf"], []])
        self.assertIn("Platz für deine Originale", out["stories"][0]["said"][0])
        self.assertEqual((out["early"], out["example"], out["ship"]), ([0] * 4, [3, True], [True] * 4))

    def test_every_connection_has_its_own_channel(self):
        """Der Warp-Kanal: eigene MCP-Server zuerst, höchstens sechs, sonst gekennzeichnete Beispiele. Kein Name verrät mehr als die Einstellungen."""
        out = self.play("""const { loadChannels, purposeOf, HOLD, LONG } = await import('./warpkanal.js'), own = (...names) => names.map((name) => ({ kind: 'mcp', name, origin: 'Claude Code', desc: 'stdio' }));
          const lists = [null, [], own('gitea'), own('Kalender', 'kalender', 'paperless', 'eigenes'), own(...'abcdefgh')], stories = lists.map((list) => loadChannels(list, shape));
          return { stories: stories.map(walk), kinds: stories.map((s) => s.cards(1)[0].kind), text: stories[3].cards(1)[0].text, plain: purposeOf('eigenes') !== purposeOf('paperless'), open: stories.map((s) => s.marks(5).length) };""")
        self.assertEqual([len(story["marks"]) for story in out["stories"]], [4, 4, 1, 3, 6])
        self.assertEqual((out["kinds"], out["open"], out["plain"]), (["Beispiel", "Beispiel", "MCP-Server", "MCP-Server", "MCP-Server"], [0] * 5, True))
        self.assertEqual(out["text"], "Kennt deine Termine. Läuft auf deinem Mac. Eingetragen in: Claude Code")
        for story, part in zip(out["stories"], ["So sieht das mit vier Diensten aus", "Noch hast du keine Verbindung", "Eine Verbindung hast du", "Du hast drei Verbindungen", "Du hast acht Verbindungen. Sechs davon"]):
            self.assertTrue(any(text.startswith(part) for text in story["said"]), part)

    def test_the_boats_are_the_real_backups(self):
        """Das Beiboot: im Hafen liegen die zehn neuesten Sicherungen, jede führt zu ihrem Stand. Das Boot springt nie."""
        out = self.play("""const { loadBoats, LONG } = await import('./beiboot.js'), stock = (n, keep = 10) => ({ keep, backups: Array.from({ length: n }, (_, i) => ({ id: 'b' + i, created: '2030-01-06T20:05:00', reason: 'vor dem Lauf', count: i + 1 })) });
          const stories = [null, stock(0), stock(1), stock(3, 5), stock(12, 20)].map((list) => loadBoats(null, shape, list)), jumps = [];
          for (let t = 0; t < LONG; t += 0.1) { const at = (u) => { stories[0].set(u, 0); return [...stories[0].now().ships[1].matrix]; }, a = at(t), b = at(t + 0.1); if (far(a.slice(12, 15), b.slice(12, 15)) > 0.06 || far(a.slice(8, 11), b.slice(8, 11)) > 0.0009) jumps.push(+t.toFixed(1)); }
          return { stories: stories.map(walk), jumps, card: stories[3].cards(2)[0], kinds: stories.map((s) => s.cards(1)[0].kind), ids: stories[4].marks(60).map((id) => stories[4].cards(id)[0].link.split('/').at(-1)) };""")
        self.assertEqual([len(story["marks"]) for story in out["stories"]], [4, 4, 1, 3, 10])
        self.assertEqual(out["kinds"], ["Beispiel", "Beispiel", *["Sicherung"] * 3])
        self.assertEqual((out["card"]["text"], out["card"]["link"]), ("2 Dateien. Vor dem Lauf", "#/einstellungen/sicherungen/b1"))
        self.assertEqual(out["ids"], [f"b{i}" for i in range(10)])
        self.assertTrue(all(56.5 < t < 57.5 for t in out["jumps"]), out["jumps"])  # nur beim Schnitt zurück in den Hafen
        self.assertTrue(any("letzten 5 Stände" in text for text in out["stories"][3]["said"]))
        for story, part in zip(out["stories"], ["So sieht das mit vier", "Noch liegt hier nichts", "Eine Sicherung liegt", "Drei Sicherungen", "12 Sicherungen hast du"]):
            self.assertTrue(any(text.startswith(part) for text in story["said"]), part)

    def test_the_boats_know_where_the_backups_are(self):
        """Läuft der Kern auf der NAS, liegen auch die Sicherungen dort."""
        out = self.play("""const { loadBoats } = await import('./beiboot.js'), { app } = await import('./zustand.js');
          return { stories: ['mac', 'nas'].map((ort) => { app.info = { ort }; return walk(loadBoats(null, shape, null)); }) };""")
        mac, nas = [" ".join(story["said"]) for story in out["stories"]]
        self.assertIn("Sicherung deines Macs", mac)
        self.assertIn("Sicherung deiner NAS", nas)

    def test_the_journey_has_a_guide_between_all_flights(self):
        """Begrüßung, ein Zwischenstück vor jedem Flug, Abschied: Kamera, Texte und Bewegungen ohne Sprünge. Zum Schluss läuft das Licht des Lotsen zu Seiten."""
        out = self.play("""const { PARTS, loadPart } = await import('./reise.js'), { MOODS } = await import('./lotse.js'), names = Object.keys(PARTS), stories = [];
          for (const name of names) stories.push(await loadPart(name, null, shape));
          const wild = [], seen = new Set();
          names.forEach((name, i) => { let last = null; for (let t = 0; t < stories[i].long; t += 0.02) {
            stories[i].set(t, 0);
            const { ships, flares, guide } = stories[i].now(), size = PARTS[name].size / 230;
            ships.forEach((s) => seen.add(s.model));
            const good = ships.every((s) => [...s.matrix, s.glow].every(Number.isFinite)) && (flares ?? []).every((f) => f.force >= 0 && f.p.every(Number.isFinite));
            // Nach einer Vierteldrehung sitzt ein gleiches Stück an derselben Stelle: Darum zählt nur, ob dort eben schon eines war
            const near = !last || ships.length !== last.length || ships.every((s) => last.some((o) => o.model === s.model && Math.hypot(...[12, 13, 14].map((k) => s.matrix[k] - o.matrix[k])) < 0.16 * size));
            if (!good || !near) wild.push(name + ' ' + t.toFixed(2));
            last = guide >= 1 ? ships : null;
          } });
          stories.at(-1).set(21.5, 0);
          const { trails } = stories.at(-1).now(), used = names.flatMap((name) => PARTS[name].moods.map(([, mood]) => mood));
          return { names, stories: stories.map(walk), wild, lights: trails.length, moods: [...new Set(used)].sort().join(), known: Object.keys(MOODS).sort().join(), pieces: [...seen].sort() };""")
        order = re.search(r"const ORDER = \[([^\]]+)\]", JS["ereignisse.js"])[1].replace("'", "").split(", ")
        self.assertEqual(out["names"], ["begruessung", *order, "abschied"])
        self.assertEqual(sorted(order), sorted(re.findall(r"^  \{ id: '(\w+)'", JS["ereignisse.js"], re.M)), "die Reise zeigt jedes Ereignis")
        self.assertEqual((out["wild"], out["moods"]), ([], out["known"]))
        self.assertGreater(out["lights"], 20)
        self.assertEqual(out["pieces"], sorted(name for name in json.loads((WEB / "sternenbasis" / "schiffe.json").read_text(encoding="utf-8"))["modelle"] if name.startswith("lotse_") and "-grob" not in name))

    def test_the_guide_is_a_whole_cube(self):
        """26 Stücke liegen rundum, jedes an seinem Platz, und nach einer Vierteldrehung einer Lage passt wieder alles zusammen."""
        out = self.run_js("lotse.js", "PLACES, spin, blink", """(() => {
          const turn = (m, v) => [0, 1, 2].map((k) => m[0][k] * v[0] + m[1][k] * v[1] + m[2][k] * v[2]), size = (a) => Math.hypot(...a), sub = (a, b) => a.map((v, i) => v - b[i]);
          const right = ({ r }) => r.every((a, i) => Math.abs(size(a) - 1) < 1e-9 && Math.abs(a.reduce((sum, v, k) => sum + v * r[(i + 1) % 3][k], 0)) < 1e-9) && Math.abs(turn([r[0], r[1], r[2]], [0, 0, 1]).reduce((sum, v, k) => sum + v * [r[0][1] * r[1][2] - r[0][2] * r[1][1], r[0][2] * r[1][0] - r[0][0] * r[1][2], r[0][0] * r[1][1] - r[0][1] * r[1][0]][k], 0) - 1) < 1e-9;
          const fits = [0, 1, 2].every((axis) => [1, -1].every((side) => { const m = spin([0, 1, 2].map((i) => Number(i === axis)), Math.PI / 2), layer = PLACES.filter((p) => Math.round(p.side[axis]) === side);
            return layer.length === 9 && layer.every((p) => layer.some((q) => q.model === p.model && size(sub(turn(m, p.at), q.at)) < 1e-9)); }));
          const eyes = Array.from({ length: 4000 }, (_, i) => blink(i * 0.01));
          return { count: PLACES.length, right: PLACES.every(right), fits, open: eyes.filter((v) => v > 0.99).length / eyes.length, shut: Math.min(...eyes), good: eyes.every((v) => v >= 0 && v <= 1) };
        })()""")
        self.assertEqual((out["count"], out["right"], out["fits"], out["good"]), (26, True, True, True))
        self.assertGreater(out["open"], 0.85)
        self.assertLess(out["shut"], 0.05, "er blinzelt")

    def test_the_sound_follows_the_picture(self):
        """Nahe Triebwerke sind laut, ferne nicht. Ein Licht klingt einmal, wenn es ankommt, nicht beim Springen."""
        out = self.run_js("ton.js", "createSound, mixOf, newsOf", """(() => {
          const ship = (z, drive) => ({ ships: [{ matrix: [0.05, 0, 0, 0, 0, 0.05, 0, 0, 0, 0, 0.05, 0, 0, 0, z, 1], drive }] }), light = (head) => ({ trails: [{ points: [[0, 0, 0], [1, 2, 3]], head }] }), seen = new Map();
          const spark = (age) => ({ sparks: [{ p: [1, 0, 0], age, force: 1 }] }), other = new Map(), engine = (z, drive) => mixOf(ship(z, drive), [0, 0, 0]).engine;
          return { near: engine(0.2, 1), far: engine(9, 1), off: engine(0.2, 0), rest: Object.values(mixOf({}, [0, 0, 0])),
            lights: [0.5, 0.9, 1, 1, 0.2, 1].map((head) => newsOf(light(head), seen).length), late: newsOf(light(1), new Map()).length, sparks: [0.05, 0.1, 0.5, 0.05].map((age) => newsOf(spark(age), other).length), silent: createSound() };
        })()""")
        self.assertGreater(out["near"], 0.8)
        self.assertLess(out["far"], 0.1)
        self.assertEqual((out["off"], out["rest"], out["silent"]), (0, [0] * 5, None))
        self.assertEqual((out["lights"], out["late"], out["sparks"]), ([0, 0, 1, 0, 0, 1], 0, [1, 0, 0, 1]))

    def test_the_voice_follows_the_story(self):
        """Ein Satz je Zeile, beim Anhalten Pause an derselben Stelle, beim Springen Stille. Das Bild wartet auf das Satzende. Ohne Aufnahme bleibt es still."""
        out = self.run_js("stimme.js", "createVoice, paceFor", """await (async () => {
          const node = (more = {}) => ({ gain: { value: 1, setTargetAtTime() {} }, connect: (to) => to, getFloatTimeDomainData: (wave) => wave.fill(0.1), ...more }), heard = [], asked = [];
          let audio;
          globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
          globalThis.removeEventListener = () => {};
          globalThis.AudioContext = class {
            constructor() { audio = this; this.state = 'running'; this.currentTime = 0; }
            createGain() { return node(); } createAnalyser() { return node(); }
            createBufferSource() { const s = node({ start: (_, from) => heard.push([s.buffer.name, +from.toFixed(1)]), stop: () => heard.push('still') }); return s; }
            decodeAudioData(name) { return Promise.resolve({ name, duration: 3.6 }); }
            resume() { return Promise.resolve(); } suspend() { return Promise.resolve(); } close() { return Promise.resolve(); }
          };
          globalThis.fetch = (path) => { asked.push(path); return Promise.resolve({ ok: true, json: () => Promise.resolve({ Eins: ['a', 4], Laut: ['c', 4] }), arrayBuffer: () => Promise.resolve(path.split('/').at(-1)) }); };
          const lines = [[1, 3, 'Eins'], [4, 6, 'Zwei'], [7, 9, '99 Skills', 'Laut']], voice = createVoice(() => {}), breath = () => new Promise((done) => setTimeout(done, 5));
          let t = 0, slowest = 1, last = 0;
          const run = (seconds, paused = false) => { for (let i = 0; i < seconds * 100; i++) { const pace = voice.follow(t, paused); slowest = Math.min(slowest, pace); if (voice.speaks) last = t; audio.currentTime += 0.01; if (!paused) t += 0.01 * pace; } };
          voice.begin(lines);
          audio.state = 'suspended'; run(0.5); const before = heard.length; audio.state = 'running';
          run(0.1); await breath(); run(0.1); await breath();
          run(2); const mid = t, level = voice.level(); run(3, true); const held = t === mid; run(2.4); const after = [last, voice.speaks];
          run(6); const all = [...heard];
          t = 0; voice.begin(); heard.length = 0; t = 1; run(1); voice.begin(); t = 2.9; run(0.05); const jumped = [...heard];
          voice.end();
          return { before, held, after, all, jumped, slowest, level, asked, pace: [paceFor(5, 0), paceFor(5, 2), paceFor(2, 4.2), paceFor(0.1, 9)] };
        })()""")
        self.assertEqual((out["before"], out["held"]), (0, True))
        self.assertEqual([one[0] for one in out["all"] if one != "still"], ["a.mp3", "a.mp3", "c.mp3"], "angehalten, fortgesetzt, dann der Satz mit eigenem Wortlaut")
        self.assertEqual(out["all"][0], ["a.mp3", 0])
        self.assertGreater(next(one for one in out["all"][1:] if one != "still")[1], 1, "nach der Pause geht es mitten im Satz weiter")
        self.assertLessEqual(out["after"][0], 3.2, "nur der Nachhall klingt länger, als der Text steht")
        self.assertFalse(out["after"][1])
        self.assertEqual(out["jumped"], [["a.mp3", 0], "still"], "für den Rest eines Texts fängt kein Satz mehr an")
        self.assertGreaterEqual(out["slowest"], 0.4)
        self.assertTrue(0 < out["level"] <= 1)
        self.assertEqual(out["pace"], [1, 1, 0.5, 0.5])
        self.assertEqual(sorted(out["asked"]), ["/static/stimme/a.mp3", "/static/stimme/c.mp3", "/static/stimme/stimme.json"])

    def test_every_sentence_has_its_recording(self):
        """Wer einen Text ändert, braucht eine neue Aufnahme (werkzeuge/stimme/LIESMICH.md). Sonst bliebe die Stimme an dieser Stelle stumm."""
        shutil.copy(WEB.parent.parent / "werkzeuge" / "stimme" / "saetze.mjs", self.web / "saetze.mjs")
        lines = json.loads(self.node(self.web / "saetze.mjs", self.web, WEB / "sternenbasis"))
        book, files = json.loads((WEB / "stimme" / "stimme.json").read_text(encoding="utf-8")), {p.stem: p.stat().st_size for p in (WEB / "stimme").glob("*.mp3")}
        lines = [line for line in lines if line["text"] in book or "ChatGPT" not in line["text"]]      # die mit ChatGPT dürfen noch fehlen
        self.assertEqual({line["text"]: line["id"] for line in lines}, {text: name for text, (name, _) in book.items()})
        self.assertEqual(set(files), {name for name, _ in book.values()})
        self.assertGreater(min(files.values()), 4000)
        self.assertLess(sum(files.values()), 10_000_000)
        for line in lines:
            length = book[line["text"]][1]
            self.assertLessEqual(length, 1.8 * line["platz"], f"zu lang für sein Bild: {line['text']}")
            self.assertGreater(length, len(line["text"]) / 25, f"abgeschnitten: {line['text']}")

    def test_every_skill_brings_its_guide(self):
        """Die Fachleute: höchstens acht eigene Skills, beschriebene zuerst, lange Texte gekürzt. Offen ist beim Lesen nur die Anleitung, die passt."""
        out = self.play("""const { loadExperts } = await import('./fachleute.js'), own = (n, desc = 'Kann etwas.') => Array.from({ length: n }, (_, i) => ({ kind: 'skill', name: 'skill-' + i, origin: 'Persönlich', desc: i ? desc : '' }));
          const stories = [null, [], own(1), own(2), own(9, 'Wort '.repeat(60))].map((list) => loadExperts(list, shape)), opened = (story, t) => { story.set(t, 0); return story.now().sheets.map((s) => +s.open.toFixed(1)); };
          return { stories: stories.map(walk), kinds: stories.map((s) => s.cards(1)[0].kind), last: stories[3].cards(2)[0], text: stories[4].cards(1)[0].text, open: [opened(stories[4], 40), opened(stories[4], 48), opened(stories[2], 48)] };""")
        self.assertEqual([len(story["marks"]) for story in out["stories"]], [4, 4, 1, 2, 8])
        self.assertEqual(out["kinds"], ["Beispiel", "Beispiel", "Skill", "Skill", "Skill"])
        self.assertEqual(out["last"], {"kind": "Skill", "title": "skill-0", "text": "Eine Beschreibung steht nicht dabei. Liegt in: Persönlich"})
        self.assertRegex(out["text"], r"^(Wort ){40,42}… Liegt in: Persönlich$")
        self.assertEqual(out["open"], [[0, 0, 0], [0, 0, 1], [1]])
        for story, part in zip(out["stories"], ["So sieht das mit vier Skills aus", "Noch hast du keinen Skill", "Einen Skill hast du", "Du hast zwei Skills. Alle", "Du hast neun Skills. Acht"]):
            self.assertTrue(any(text.startswith(part) for text in story["said"]), part)

    def test_the_crew_shows_what_is_waiting(self):
        """Der Wartungstrupp: fünf Aufgaben an fünf Stellen, die Zahlen kommen aus der Pflege. Ohne Auskunft steht keine Zahl da."""
        out = self.play("""const { loadCrew, sitesOf } = await import('./wartung.js'), care = (on, corrections, findings = {}, questions = []) => ({ plan: { an: on }, corrections, findings, questions });
          const pages = Array.from({ length: 40 }, (_, i) => ({ kind: 'page', ...shape.seat(i * 7) })), full = care(true, 2, { stale: { count: 1 }, broken: { count: 3 }, thin: { count: 4 }, conflicts: { count: 1 } }, [{}]);
          const stories = [loadCrew(null, shape, null), loadCrew({ points: pages }, shape, full), loadCrew({ points: [] }, shape, care(false, 0))];
          return { stories: stories.map(walk), notes: stories.map((s) => [1, 2, 3, 4, 5].map((id) => s.cards(id)[0].text.match(/ (Gerade .*)$/)?.[1] ?? '')), apart: [[], pages].map((list) => new Set(sitesOf(list, shape).map((s) => s.p.join())).size) };""")
        self.assertEqual([len(story["marks"]) for story in out["stories"]], [5, 5, 5])
        self.assertEqual(out["apart"], [5, 5])
        self.assertEqual(out["notes"][0], [""] * 5)
        self.assertEqual(out["notes"][1], ["Gerade warten hier 2 Korrekturen.", "", "Gerade wartet hier eine alte Seite.", "Gerade warten hier 7 Auffälligkeiten.", "Gerade warten hier 2 offene Punkte."])
        self.assertEqual(out["notes"][2], ["Gerade wartet hier nichts.", "", *["Gerade wartet hier nichts."] * 3])
        self.assertIn("Einschalten", out["stories"][2]["said"][-1])

    def test_the_shield_follows_the_own_rules(self):
        """Fehlende Regeln sind Löcher, eigene kommen dazu, und die Texte versprechen nichts, was nicht dasteht."""
        out = self.run_js("angriff.js", "fitRules, stateAt, TITLES, PANE_OF, HOLD", """(() => {
          const full = TITLES.map((title, i) => ({ nr: String(i + 1), title, text: 'Archiv, Original, ungeprüft', there: true })), lack = (...gone) => full.map((f, i) => ({ ...f, there: !gone.includes(i + 1) }));
          const own = { nr: '13', title: 'Hier steht nur Privates.', text: '' }, at = (fit, from) => fit.lines.find((l) => l[0] === from)[2];
          const same = fitRules(full), holes = fitRules(lack(3, 9)), more = fitRules(full, [own, own]), none = fitRules(lack(...full.map((_, i) => i + 1)), [own]), plain = fitRules(full.map((f) => ({ ...f, text: 'Anders.' })));
          const panes = stateAt(HOLD, 0, holes.holes).panes, all = [same, holes, more, none, plain, fitRules(lack(11), [own]), ...full.map((_, i) => fitRules(lack(...full.slice(0, i + 1).map((f) => Number(f.nr)))))];
          return { same: [same.holes, same.first(11).nr, same.cards.map((c) => c.length)], holes: holes.holes, open: [...PANE_OF].map((p, i) => panes[p] ? 0 : i + 1).filter(Boolean),
            says: [at(holes, 24.4), at(holes, 38.6), at(more, 24.4), at(plain, 38.6)], more: [more.first(11).nr, more.cards[10].length, more.cards[0].length, more.first(9).nr], none: [none.holes.length, none.cards.every((c) => c.length === 1), none.first(11).title],
            hit: [stateAt(39, 0, [9]).sparks.length, stateAt(39).sparks.length > 0], fast: all.flatMap((f) => f.lines.filter(([a, b, text]) => text.length / (b - a) >= 19.5)) };
        })()""")
        self.assertEqual(out["same"], [[], "11", [1] * 12])
        self.assertEqual((out["holes"], out["open"]), ([3, 9], [3, 9]))
        self.assertIn("Zehn von zwölf Feldern", out["says"][0])
        self.assertIn("fehlt dir eine Regel", out["says"][1])
        self.assertIn("zwei eigene", out["says"][2])
        self.assertNotIn("Archiv", out["says"][3])
        self.assertEqual(out["more"], ["13", 2, 2, "9"])
        self.assertEqual(out["none"], [12, True, "Hier fehlt eine Regel"])
        self.assertEqual(out["hit"], [0, True], "durch ein Loch geht der Strahl ohne Einschlag")
        self.assertEqual(out["fast"], [])

    def test_the_daily_scenes_begin_and_end_cleanly(self):
        """Kurze Szenen im Alltag: Nichts steht ohne Zahl da, jede hört auf, und zum Schluss ist kein Schiff mehr in der Nähe."""
        out = self.play("""const { SCENES, clockOf, dress } = await import('./alltag.js'), { loadCrew } = await import('./wartung.js'), { loadArrival } = await import('./wurmloch.js');
          const { loadBoats } = await import('./beiboot.js'), { loadExperts } = await import('./fachleute.js'), { loadChannels } = await import('./warpkanal.js');
          const stories = { wartungstrupp: loadCrew(null, shape, null), wurmloch: loadArrival(null, shape), beiboot: loadBoats(null, shape, null), fachleute: loadExperts([{ kind: 'skill', name: 'a' }], shape), warpkanal: loadChannels([{ kind: 'mcp', name: 'b' }], shape) }, seen = {};
          for (const [id, story] of Object.entries(stories)) {
            const scene = SCENES[id], long = scene.acts.reduce((sum, [d]) => sum + d, 0), bad = [];
            let jumps = 0, before = null, last = [], far = 0;
            for (let i = 0; i < long * 50; i++) {
              const s = i / 50, now = clockOf(scene, s);
              story.set(now.t, now.more);
              const { ships, flares } = dress(scene, story.now(), s, long, now.cut), size = (m) => Math.hypot(m[0], m[1], m[2]) * 230;
              if ([...ships.flatMap((x) => [...x.matrix, ...x.at()]), ...(flares ?? []).flatMap((f) => [...f.p, f.force])].some((v) => !Number.isFinite(v))) bad.push(s);
              const sum = scene.small ? 4 * ships.reduce((all, x) => all + Math.min(1, size(x.matrix)), 0) / Math.max(1, ships.length) : ships.length; // kleine Schiffe schrumpfen, sie verschwinden nicht
              if (before !== null && Math.abs(sum - before) > 1.05) jumps++;
              before = sum;
              last = ships.map((x) => size(x.matrix) < 0.1 ? 99 : Math.hypot(...x.matrix.slice(12, 15)));
            }
            seen[id] = { long, bad, jumps, near: Math.min(99, ...last) > 2.2, over: clockOf(scene, long + 0.01) };
          }
          const crew = SCENES.wartungstrupp;
          return { stories: [], seen, stay: [clockOf(crew, 300, true).t, clockOf(crew, 300, true).waiting, clockOf(crew, 300, false, 286).t > 71, clockOf(crew, 6, true).cut] };""")
        for name, scene in out["seen"].items():
            self.assertEqual((scene["bad"], scene["jumps"], scene["near"], scene["over"]), ([], 0, True, None), name)
            self.assertLess(scene["long"], 50, name)
        self.assertEqual(out["stay"], [64, True, True, 0], "der Trupp bleibt, solange der Lauf dauert")

    def test_a_changed_rule_is_forged_again(self):
        """Welche Felder leuchten, wenn sich Regeln ändern, und was dazu gesagt wird."""
        out = self.run_js("alltag.js", "changedRules, tellRules", """await (async () => {
          const { forgeAt, PANE_OF } = await import('./angriff.js');
          const rules = Array.from({ length: 12 }, (_, i) => ({ text: `Regel ${i}` })), titles = rules.map((_, i) => `Titel ${i}.`);
          const answer = (texts, gone = [], extra = []) => ({ rules: [...texts, ...extra].map((text) => ({ text })), shield: { fields: titles.map((title, i) => ({ title, there: !gone.includes(i), rule: gone.includes(i) ? null : i })), extra: extra.map((_, i) => 12 + i) } });
          const plain = rules.map((r) => r.text), other = plain.map((t, i) => (i === 3 ? 'Anders' : t)), now = (a, b) => changedRules(a, b), full = answer(plain);
          const cases = [now(full, full), now(full, answer(other)), now(answer(plain, [8]), full), now(full, answer(plain, [8])), now(full, answer(plain, [], ['Eigene'])), now(answer(plain, [], ['Eigene']), full), now(full, answer(other, [8]))];
          const there = Array(12).fill(true), at = (kind, t) => forgeAt(t, there.map((v, i) => (i === 3 && kind === 'weg' ? false : v)), [{ field: 3, kind }]), pane = (kind, t) => +at(kind, t).panes[PANE_OF[3]].toFixed(2);
          return { cases, said: cases.slice(1).map((c) => tellRules(c, titles)), panes: ['anders', 'neu', 'weg'].map((kind) => [1.65, 2.5, 6, 9].map((t) => pane(kind, t))), others: +at('anders', 5).panes[PANE_OF[6]].toFixed(2),
            finite: Array.from({ length: 180 }, (_, i) => at('anders', i / 20)).every((s) => [...s.panes, ...s.glow, ...s.flares.flatMap((f) => [...f.p, f.force]), ...s.sparks.flatMap((f) => [...f.p, f.age])].every(Number.isFinite)) };
        })()""")
        self.assertEqual(out["cases"][0], [])
        self.assertEqual([[(c["field"], c["kind"]) for c in case] for case in out["cases"][1:]],
                         [[(3, "anders")], [(8, "neu")], [(8, "weg")], [(10, "anders")], [(10, "anders")], [(3, "anders"), (8, "weg")]])
        self.assertEqual(out["said"], ["„Titel 3“ ist neu geschmiedet.", "„Titel 8“ ist dazugekommen.", "„Titel 8“ fehlt jetzt.", "Eine eigene Regel ist dazugekommen.",
                                       "Eine eigene Regel fehlt jetzt.", "Zwei Felder im Schild haben sich geändert."])
        self.assertEqual(out["panes"], [[1, 0, 1, 0], [0, 0, 1, 0], [1, 0, 0, 0]])
        self.assertEqual((out["others"], out["finite"]), (1, True))

    def test_dates_read_like_speech(self):
        out = self.run_js("basis.js", "ago, today, dayOf, longDate, moment, lasting, plural, listed, bytes", """{
          ago: [0, 1, 5, 13, 14, 59, 60, 364, 365, 547, 548, 1100].map((n) => ago(today() - n)),
          same: today() === dayOf('2030-01-06'),
          long: longDate(dayOf('2025-03-03')),
          moment: ['2030-01-06T20:05:00', '2030-01-05T07:30:00', '2030-01-07T00:00:00', '2030-01-13T20:00:00', 'kaputt'].map(moment),
          lasting: [1, 89, 90, 3600].map(lasting), plural: [plural(1, 'Seite', 'Seiten'), plural(1234, 'Seite', 'Seiten')],
          listed: [listed([]), listed(['a']), listed(['a', 'b', 'c'])], bytes: [999, 1500, 25_300_000, 3.4e9].map(bytes),
        }""")
        self.assertEqual(out["ago"], ["heute", "gestern", "vor 5 Tagen", "vor 13 Tagen", "vor 2 Wochen", "vor 8 Wochen", "vor 2 Monaten",
                                      "vor 12 Monaten", "vor einem Jahr", "vor einem Jahr", "vor 2 Jahren", "vor 3 Jahren"])
        self.assertTrue(out["same"])
        self.assertEqual(out["long"], "3. März 2025")
        self.assertEqual(out["moment"], ["heute, 20:05 Uhr", "gestern, 7:30 Uhr", "morgen, 0:00 Uhr", "Sonntag, 13. Januar, 20:00 Uhr", ""])
        self.assertEqual(out["lasting"], ["1 Sekunde", "89 Sekunden", "2 Minuten", "60 Minuten"])
        self.assertEqual(out["plural"], ["1 Seite", "1.234 Seiten"])
        self.assertEqual(out["listed"], ["", "a", "a, b und c"])
        self.assertEqual(out["bytes"], ["999 Byte", "1,5 KB", "25 MB", "3,4 GB"])

    def test_find_in_page_takes_the_phrase_then_the_words(self):
        out = self.run_js("finden.js", "patterns", """['Strom', '  vom  Dach ', 'a.b (c)', '  ', 'ÖL'].map((words) =>
          patterns(words).map((p) => [...'Der Strom vom\\nDach. axb a.b (c) öl vom Fass'.matchAll(p)].map((m) => m[0])))""")
        self.assertEqual(out[0], [["Strom"]])
        self.assertEqual(out[1], [["vom\nDach"], ["vom", "Dach", "vom"]])
        self.assertEqual(out[2], [["a.b (c)"], ["a.b", "(c)"]])
        self.assertEqual(out[3], [])
        self.assertEqual(out[4], [["öl"]])

    def test_help_search(self):
        """Titel zuerst, dann der Text mit seiner Umgebung. Alle Wörter müssen vorkommen."""
        out = self.run_js("hilfe.js", "found", """['', 'wochenlauf', 'uhr  TAG', 'tag und', 'Rakete'].map((words) => found([
          { name: 'gehirn', title: 'Das Gehirn', line: 'Farben', text: 'Ziehen dreht. Die Uhr springt an einen Tag.' },
          { name: 'pflege', title: 'Der Wochenlauf', line: 'Einmal pro Woche', text: 'Stell Tag und Uhrzeit ein.' },
          { name: 'sicher', title: 'Sicherungen', line: 'Zurück', text: `${'vorne '.repeat(30)}vor dem Wochenlauf wird kopiert${' hinten'.repeat(30)}` },
        ], words).map(({ chapter, extract }) => [chapter.name, extract]))""")
        self.assertEqual(out[0], [["gehirn", None], ["pflege", None], ["sicher", None]])
        self.assertEqual([name for name, _ in out[1]], ["pflege", "sicher"])
        self.assertIsNone(out[1][0][1], "steht schon im Titel")
        before, hit, after = out[1][1][1]
        self.assertEqual(hit, "Wochenlauf")
        self.assertRegex(before, r"^… (vorne )+vor dem $")
        self.assertRegex(after, r"^ wird kopiert( hinten)+ …$")
        self.assertLess(len(before + hit + after), 170)
        self.assertEqual(out[2], [["gehirn", ["Ziehen dreht. Die ", "Uhr", " springt an einen Tag."]], ["pflege", ["Stell Tag und ", "Uhr", "zeit ein."]]])
        self.assertEqual(out[3], [["pflege", ["Stell ", "Tag und", " Uhrzeit ein."]]])
        self.assertEqual(out[4], [])

    def test_a_page_with_many_links_does_not_outshine_the_others(self):
        """Hundert Fasern liegen am Anfang übereinander. Zusammen dürfen sie nur so kräftig sein wie ein gutes Dutzend."""
        out = self.run_js("raum.js", "arrange", """(() => {
          const place = { p: [1, 0, 0], n: [1, 0, 0] }, model = { seats: Array(3700).fill(place) };
          const row = (name, i) => [name, name, 0, i, 1, 1, 1], pages = Array.from({ length: 103 }, (_, i) => row(`s${i}`, i));
          const links = [101, 102, 103, 1]; // zwei gewöhnliche, eine davon zum Kern
          for (let i = 1; i <= 100; i++) links.push(0, i);
          const view = { region: 'A'.repeat(200), areas: [{}], pages, core: [row('start', 0)], sources: [], originals: [], links, roots: [] };
          return arrange(model, view).links.map((link) => link.share);
        })()""")
        self.assertEqual(out[0], 1)
        self.assertLess(out[1], 1, "zum Kern blasser")
        self.assertEqual(len(set(out[2:])), 1)
        self.assertTrue(8 < sum(out[2:]) < 20, sum(out[2:]))


if __name__ == "__main__":
    unittest.main()
