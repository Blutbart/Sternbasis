"""Bedient die ganze Oberfläche in einem Fenster ohne Browser (fenster.mjs), dahinter ein echter Kern und das Ersatz-Claude.

Hier steht, was beim Bedienen schiefgehen kann: verlorene Eingaben, Klicks ins Leere, Fokus, der weg ist.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import gehirnform, test_codex
from tests.helpers import make_vault
from tests.test_arbeit import answer
from tests.test_claude_code import FakeEnv
from tests.test_server import TOKEN, ServerBase
from thebrain import api, codex, config, einlesen, geraete, laden, runs, settings, state

REPO = Path(__file__).resolve().parent.parent
WEB = REPO / "thebrain" / "web"
WINDOW = REPO / "tests" / "fenster.mjs"


class WindowBase(ServerBase):
    def setUp(self):
        super().setUp()
        self.write("Garten/AGENTS.md", "# Garten: Regeln für die KI\n")
        einlesen.reindex(self.home, "ablage")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.web = Path(tmp.name)
        (cls.web / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        for file in [*WEB.glob("*.js"), WEB / "index.html", WINDOW]:
            (cls.web / file.name).write_bytes(file.read_bytes())

    def window(self, code: str, hash: str = "", mac: bool = False, before: str = "", stage: bool = False,
               device: bool = False, touch: bool = False):
        """Startet die App bei hash und führt code darin aus. Liefert, was code zurückgibt. mac: im Fenster der Mac-App,
        before: läuft, sobald die Bausteine geladen sind, noch vor der ersten Antwort des Kerns. stage: mit Station statt Liste,
        device: als wäre es ein gekoppeltes iPhone, touch: mit dem Finger bedient."""
        start = {"port": self.c.port, "cookie": f"tb_{self.c.port}={TOKEN}", "hash": hash, "stage": stage, "device": device, "touch": touch}
        script = self.web / "ablauf.mjs"
        script.write_text(f"""import {{ $, $$, beat, goTo, hold, key, press, quiet, start, text, type, until }} from './fenster.mjs';
const told = [];
await start({{ ...{json.dumps(start)}, shell: {'told' if mac else 'null'}, before: () => {{ {before} }} }});
const answer = await (async () => {{ {code} }})();
process.stdout.write(JSON.stringify(answer ?? null), () => process.exit(0));
""", encoding="utf-8")
        done = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)


# Was 0.10.1 im gemeinsamen Datenordner hinterlässt, so wie jene Version es schreibt
OLD_ID = "20291231-080000-abcdef"
OLD_RUN = {"id": OLD_ID, "vault": "ablage", "folder": "/x/Ablage", "folder_rel": "", "title": "Brain pflegen", "level": "bearbeiten",
           "level_label": "Notizen bearbeiten", "started": "2029-12-31T08:00:00", "ended": "2029-12-31T08:04:00", "duration_s": 240,
           "status": "done", "session": "s1", "backup": "", "changed": ["Haus/wiki/dach.md"], "denials": [{"tool": "Bash", "target": "ls"}],
           "result": "Fertig.", "cost": 0.01, "error": "", "resume_of": "", "meta": {"kind": "care"}}
OLD_DATA = {
    f"laeufe/{OLD_ID}.json": OLD_RUN,
    f"laeufe/{OLD_ID}.jsonl": {"kind": "tool", "name": "Read", "target": "Haus/wiki/dach.md", "n": 0},
    "laeufe/20291230-080000-abcdef.json": {**OLD_RUN, "id": "20291230-080000-abcdef", "status": "running", "ended": ""},
    "ui-state.json": {
        "active_vault": "ablage", "overview_mode": "layers", "profile": {"avatar": True, "name": "Muster"}, "open_folders": {"ablage": ["Haus"]},
        "appearance": {"theme": "dark", "figure": "ship", "glow": "blue", "style": "nebula", "shape": "ring", "stars": "normal", "reading": "large",
                       "motion": True, "counts": True, "random": False, "satellites": True, "shooting": True, "today": True, "hidden": ["daily"]},
        "recent": {"ablage": ["Haus/wiki/dach", "gibt/es/nicht"]}, "favorites": {"ablage": ["Haus/wiki/dach"]},
        "trash_marks": {"ablage": ["Haus/wiki/dach.md"]}, "care_hidden": {"ablage": ["broken|Haus/wiki/dach→X", "orphans|Haus/wiki/dach"]}},
    "settings.json": {"calendar_ids": [], "calendar_on": False, "claude_found": "", "claude_path": "", "entry_engine": "claude_code", "entry_time": None,
                      "handoff_level": "bearbeiten", "handoff_mode": "background", "notify": False, "run_minutes": 45},
}


def put_old_data(home):
    for name, data in OLD_DATA.items():
        file = home / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")


class StartTests(WindowBase):
    def every_place(self):
        out = self.window("""const seen = {};
          for (const place of ['alle', 'quellen', 'originale', 'archiv', 'seite/Haus/wiki/dach', 'suche', 'fragen', 'regeln', 'pflege', 'eingang', 'neu',
            'einstellungen', 'hilfe']) {
            await goTo(`#/${place}`);
            seen[place] = text('#tafel h1');
          }
          return seen;""")
        self.assertNotIn("Das ging nicht", out.values(), out)
        self.assertEqual([place for place, title in out.items() if not title], ["suche"], "nur die Suche hat keine Überschrift")
        self.assertEqual(out["seite/Haus/wiki/dach"], "Das Dach")
        self.assertEqual((out["pflege"], out["eingang"]), ("Pflege", "Neues hineingeben"))

    def test_the_app_starts_and_every_place_opens(self):
        self.every_place()

    def test_every_place_opens_with_the_data_of_the_older_version(self):
        put_old_data(self.home)
        self.every_place()
        self.assertEqual(json.loads((self.home / f"laeufe/{OLD_ID}.json").read_text(encoding="utf-8")), OLD_RUN)


class SmallWindowTests(WindowBase):
    """Das kleine Fenster für Notizen (⌥⌘J). Die Mac-App lädt es nur einmal und zeigt es dann immer wieder."""
    def test_escape_closes_it_and_the_note_is_still_there(self):
        out = self.window("""type('#tafel textarea', 'Der Klempner kommt am Dienstag.');
          key('Escape');
          await quiet();
          const closed = told.map((m) => m.cmd).includes('closeCapture');
          TheBrain.focusCapture();
          await quiet();
          return [closed, $('#tafel textarea')?.value, document.activeElement === $('#tafel textarea')];""", "#/eingang?klein", mac=True)
        self.assertEqual(out, [True, "Der Klempner kommt am Dienstag.", True])

    def test_nothing_in_it_leads_elsewhere(self):
        out = self.window("""type('#tafel textarea', 'Der Klempner kommt am Dienstag.');
          press('Nur ablegen');
          await until(() => $('#tafel .liste li'));
          await quiet();
          const links = $$('#tafel .liste a').length;
          location.hash = '#/suche'; // ⌘K
          await quiet();
          TheBrain.focusCapture();
          await quiet();
          return [links, $$('#tafel textarea').length];""", "#/eingang?klein", mac=True)
        self.assertEqual(out, [0, 1])


class DraftTests(WindowBase):
    """Was getippt ist, bleibt stehen, bis es abgeschickt ist: auch wenn man zwischendurch eine Seite nachschlägt."""
    def test_question(self):
        out = self.window("""await goTo('#/fragen');
          type('.fragefeld', 'Eine lange Frage');
          key('Escape');
          await quiet();
          const left = location.hash;
          await goTo('#/fragen');
          return [left, $('.fragefeld').value];""")
        self.assertEqual(out, ["#/", "Eine lange Frage"])

    def test_note(self):
        out = self.window("""await goTo('#/eingang');
          type('#tafel input[type=text]', 'Heizung');
          type('#tafel textarea', 'Der Klempner kommt.');
          await goTo('#/seite/Haus/wiki/dach');
          await goTo('#/eingang');
          const kept = [$('#tafel input[type=text]').value, $('#tafel textarea').value];
          press('Nur ablegen');
          await quiet();
          await goTo('#/');
          await goTo('#/eingang');
          return [...kept, $('#tafel textarea').value];""")
        self.assertEqual(out, ["Heizung", "Der Klempner kommt.", ""])

    def test_rule(self):
        out = self.window("""await goTo('#/regeln');
          press('Neue Regel');
          type('.regeln textarea', 'Rechnungen immer mit Betrag.');
          await goTo('#/seite/Haus/wiki/dach');
          await goTo('#/regeln');
          const kept = $('.regeln textarea')?.value;
          press('Abbrechen');
          await goTo('#/');
          await goTo('#/regeln');
          return [kept, $$('.regeln textarea').length];""")
        self.assertEqual(out, ["Rechnungen immer mit Betrag.", 0])

    def test_correction(self):
        out = self.window("""await goTo('#/seite/Haus/wiki/dach');
          press('Korrektur melden');
          type('.korrektur textarea', 'Die Ziegel sind alt.');
          await goTo('#/seite/Haus/wiki/ofen');
          const other = $$('.korrektur textarea').length;
          await goTo('#/seite/Haus/wiki/dach');
          const kept = $('.korrektur textarea')?.value;
          press('Für den Wochenlauf merken');
          await quiet();
          await goTo('#/');
          await goTo('#/seite/Haus/wiki/dach');
          return [other, kept, $$('.korrektur textarea').length, text('.korrektur .eintrag p')];""")
        self.assertEqual(out, [0, "Die Ziegel sind alt.", 0, "Die Ziegel sind alt."])


AGAIN = """const again = async () => { // jemand ändert eine Datei, der Kern liest neu ein, die Oberfläche merkt es
  await fetch('/api/v/ablage/index', { method: 'POST', headers: { 'X-TheBrain': '1' }, body: '{}' });
  asked.length = 0;
  await beat();
  await beat();
  if (!asked.some((path) => path.includes('/brain?'))) throw new Error('Die Oberfläche hat nichts gemerkt.');
};
"""


class BackgroundTests(WindowBase):
    """Im Hintergrund ändert sich etwas, während jemand tippt oder mit der Tastatur unterwegs ist."""
    def question(self):
        self.script(answer(antwort="Neu [[dach]].", seiten=["wiki/dach"]))
        asked = self.post("/api/v/ablage/questions", {"brain": "Haus", "question": "Wie ist das Dach?"})["id"]
        runs.wait(asked, 10)
        return asked

    def test_follow_up_question(self):
        out = self.window(AGAIN + """const field = type('.fragefeld', 'Und die Rinne?');
          await again();
          const during = [$('.fragefeld') === field, document.activeElement === field];
          field.blur();
          await again();
          return [...during, $('.fragefeld').value];""", f"#/frage/{self.question()}")
        self.assertEqual(out, [True, True, "Und die Rinne?"])

    def test_empty_question_field_keeps_the_cursor(self):
        out = self.window(AGAIN + """await again();
          return document.activeElement === $('.fragefeld');""", "#/fragen")
        self.assertTrue(out)

    def test_answer_to_a_question(self):
        self.write("Haus/wiki/start.md", "# Start\n\n## Offene Fragen\n\n- Gilt der Vertrag noch?\n")
        einlesen.reindex(self.home, "ablage")
        out = self.window(AGAIN + """const field = type('.frage input', 'Ja, bis');
          await again();
          return [$('.frage input') === field, document.activeElement === field];""", "#/pflege")
        self.assertEqual(out, [True, True])

    def test_keyboard_in_the_status_line(self):
        out = self.window("""const link = $('#lage a');
          link.focus();
          await beat();
          return [link.textContent !== '', $('#lage a') === link, document.activeElement === link];""")
        self.assertEqual(out, [True, True, True])

    def test_keyboard_on_a_button_that_is_drawn_again(self):
        out = self.window(AGAIN + """const find = () => $$('#tafel button').find((b) => b.textContent === 'Löschen');
          find().focus();
          await again();
          return document.activeElement === find();""", f"#/frage/{self.question()}")
        self.assertTrue(out)

    def test_the_last_chosen_brain_wins(self):
        out = self.window("""const slow = hold(/brain\\?b=Haus/), choose = (name) => { $('#wahl').click(); press(name, $('#menue')); };
          const row = (name) => $$('#menue button').find((b) => b.textContent.startsWith(name)).textContent;
          $('#wahl').click();
          const [house, garden] = [row('Haus'), row('Garten')];
          $('#wahl').click();
          choose(house);
          choose(garden);
          await until(() => text('#leisten').length || slow.seen);
          await quiet();
          slow.release();
          await quiet();
          return [text('#wahl'), $$('#liste a').map((a) => a.textContent).includes('Das Dach')];""")
        self.assertEqual(out, ["Garten", False])

    def test_the_window_comes_forward_before_the_app_has_started(self):
        self.assertEqual(self.window("return $$('#liste a').length > 0;", before="TheBrain.windowFocused();"), True)


class InboxTests(WindowBase):
    DROP = """const drop = (files, types = ['Files']) => dispatchEvent(new Event('drop', { dataTransfer: { types, files, items: files.map(() => ({})) } }));
const paste = (files, types, target = $('#tafel textarea')) => { const e = new Event('paste', { clipboardData: { files, types } }); target.dispatchEvent(e); return e.defaultPrevented; };
"""

    def test_work_waits_for_files_that_are_still_coming(self):
        self.script(answer())
        out = self.window(self.DROP + """const slow = hold(/^PUT .*name=zwei/);
          drop([new File(['eins'], 'eins.txt'), new File(['zwei'], 'zwei.txt')]);
          await until(() => slow.seen);
          press('Einarbeiten');
          await quiet();
          const early = asked.some((path) => path.includes('inbox/work'));
          slow.release();
          await until(() => location.hash.startsWith('#/lauf/'));
          return early;""", "#/eingang")
        self.assertFalse(out)
        runs.wait(next(iter(runs._runs)), 10)
        told = self.log.read_text(encoding="utf-8")
        self.assertIn("raw/eins.txt", told)
        self.assertIn("raw/zwei.txt", told)

    def test_files_stay_in_the_brain_they_were_dropped_on(self):
        self.window(self.DROP + """const slow = hold(/^PUT .*name=eins/);
          drop([new File(['eins'], 'eins.txt'), new File(['zwei'], 'zwei.txt')]);
          await until(() => slow.seen);
          $('#wahl').click();
          $$('#menue button').find((b) => b.textContent.startsWith('Garten')).click();
          await quiet();
          slow.release();
          await until(() => asked.some((path) => path.includes('name=zwei')));
          await quiet();""", "#/eingang")
        self.assertTrue((self.root / "Haus/raw/zwei.txt").is_file())
        self.assertFalse((self.root / "Garten/raw/zwei.txt").exists())

    def test_pictures_from_the_clipboard(self):
        out = self.window(self.DROP + """const picture = new File(['bild'], 'image.png', { type: 'image/png' });
          const taken = [paste([picture], ['Files']), paste([picture], ['text/plain', 'text/html', 'Files']), paste([], ['text/plain'])];
          await until(() => text('#tafel .liste')?.includes('liegt in raw'));
          await goTo('#/fragen');
          return [taken, paste([picture], ['Files'], $('.fragefeld')), asked.filter((path) => path.startsWith('PUT') && path.includes('inbox')).length];""", "#/eingang")
        self.assertEqual(out, [[True, False, False], False, 1], "Text aus Word bringt ein Bild von sich mit, das zählt nicht")
        self.assertEqual(len(list((self.root / "Haus/raw").glob("Eingefügtes Bild *.png"))), 1)


class NewBrainTests(WindowBase):
    def test_first_click_shows_the_plan(self):
        out = self.window("""type('#tafel .feld input', 'Werkstatt');
          const areas = $$('#tafel .feld input').find((x) => x.getAttribute('aria-label') === 'Bereich hinzufügen');
          type(areas, 'Holz');
          press('Zeigen, was angelegt wird');
          await quiet();
          return [text('.anlegen h2'), $$('#tafel .faden button').map((b) => b.textContent)];""", "#/neu")
        self.assertEqual(out, ["Das wird angelegt", ["Holz"]])

    def test_one_bad_area_name_does_not_cost_the_others(self):
        out = self.window("""const areas = $$('#tafel .feld input').find((x) => x.getAttribute('aria-label') === 'Bereich hinzufügen');
          type(areas, 'Haus');
          key('Enter');
          await quiet();
          type(areas, '???, Garten,');
          await quiet();
          return [$$('#tafel .faden button').map((b) => b.textContent), areas.value, text('#meldung')];""", "#/neu")
        self.assertEqual(out[:2], [["Haus"], "???, Garten"])
        self.assertTrue(out[2])

    def test_the_form_survives_a_look_elsewhere(self):
        out = self.window("""type('#tafel .feld input', 'Werkstatt');
          await goTo('#/hilfe');
          await goTo('#/neu');
          return $('#tafel .feld input').value;""", "#/neu")
        self.assertEqual(out, "Werkstatt")


class StageTests(WindowBase):
    """Die Station mit einer Grafikkarte, die nur mitzählt."""
    REST = """let time = 0;
performance.now = () => time;
const card = $('#buehne').card;
let next = null;
requestAnimationFrame = (run) => { next = run; return 1; };
const film = (seconds) => { for (let i = 0; i < seconds * 60 && next; i++) { const run = next; next = null; time += 1000 / 60; run(time); } return next === null; };
"""

    def test_nothing_is_drawn_once_it_rests(self):
        out = self.window(self.REST + """await quiet();
          TheBrain.go('#/alle');
          await quiet();
          TheBrain.go('#/');
          await quiet();
          const rests = film(120), before = card.pictures;
          await beat();
          await beat();
          film(120);
          return [rests, before > 100, card.pictures - before];""", stage=True)
        self.assertEqual(out, [True, True, 0])


    def test_thirty_pictures_a_second_are_enough(self):
        """Im Stromsparmodus zeichnet Safari höchstens so oft. Das Bild bleibt dabei scharf."""
        out = self.window(self.REST + """const slow = (each) => { for (let i = 0; i < 300 && next; i++) { const run = next; next = null; time += each; run(time); } return [$('#buehne').width, card.scene]; };
          TheBrain.go('#/alle');
          await quiet();
          return [slow(1000 / 30), slow(1000 / 12)];""", stage=True)
        self.assertEqual(out[0], [1300, 1300])
        self.assertEqual(out[1][0], 1300, "das fertige Bild behält seine Größe")
        self.assertLess(out[1][1], 1000, "ist der Rechner wirklich zu langsam, wird die Szene gröber gezeichnet")

    def test_only_the_left_button_chooses(self):
        out = self.window("""const canvas = $('#buehne');
          const click = async (more) => { for (const type of ['pointerdown', 'pointerup']) canvas.dispatchEvent(new Event(type, { pointerId: 1, pointerType: 'mouse', button: 0, clientX: 5, clientY: 400, ...more })); await quiet(); return location.hash; };
          return [await click({ button: 2 }), await click({ ctrlKey: true }), await click()];""", "#/alle", stage=True)
        self.assertEqual(out, ["#/alle", "#/alle", "#/"])

    def test_an_event_plays_stops_and_leaves_nothing_behind(self):
        """Das Würfelschiff: anhalten, weiterspringen, eine Regel ansehen, beenden."""
        out = self.window(self.REST + """TheBrain.go('#/ereignis/wuerfel');
          await until(() => $('#ereignis'));
          const said = () => text('#ereignis .sagt'), now = () => $('.kapitel[aria-current]').title, seen = [];
          film(2);
          seen.push(said(), now(), document.body.classList.contains('ereignis'));
          press('Anhalten');
          const rests = film(3), before = card.pictures;
          film(3);
          seen.push(rests, card.pictures - before);
          press('Weiter abspielen');
          key('ArrowRight');
          film(1);
          seen.push(now());
          [...$$('.kapitel')].at(-2).click();
          film(6);
          seen.push(said(), $('#ereignis .steuer .knopf').hidden, $('#ereignis .feld').hidden);
          const canvas = $('#buehne');
          for (const type of ['pointerdown', 'pointerup']) canvas.dispatchEvent(new Event(type, { pointerId: 1, pointerType: 'mouse', button: 0, clientX: 640, clientY: 380 }));
          film(1);
          seen.push(text('#ereignis .feld'), $('#ereignis .feld').hidden);
          key('Escape');
          film(0.1);
          seen.push($('#ereignis .feld').hidden, location.hash);
          press('Weiter');
          film(14);
          seen.push(now(), $('#ereignis .unten .reihe').hidden);
          key('Escape');
          await until(() => !$('#ereignis'));
          await quiet();
          return [...seen, location.hash, document.body.classList.contains('ereignis'), film(120)];""", stage=True)
        self.assertEqual(out[:3], ["Ruhiger Abend. Fast zu ruhig.", "Besuch", True])
        self.assertEqual(out[3:5], [True, 0], "angehalten zeichnet sie nichts mehr")
        self.assertEqual(out[5], "Das Schiff")
        self.assertIn("Klick ein Feld an", out[6])
        self.assertEqual(out[7:9], [False, True])
        self.assertTrue(out[9].startswith("Hier fehlt eine Regel"), "die Regeldatei dieses Brains ist leer")
        self.assertFalse(out[10])
        self.assertEqual(out[11:13], [True, "#/ereignis/wuerfel"], "Esc schließt erst die Karte")
        self.assertEqual(out[13:15], ["Abzug", False])
        self.assertEqual(out[15:], ["#/", False, True])

    def test_the_arrival_shows_own_pages_and_opens_them(self):
        """Das Wurmloch: Die Lichter am Ende sind echte Seiten, anklickbar als Knöpfe mit Namen."""
        out = self.window(self.REST + """TheBrain.go('#/ereignis/wurmloch');
          await until(() => $('#ereignis'));
          film(1);
          const seen = [text('#ereignis .sagt'), $$('.ring').length];
          $$('.kapitel')[5].click();
          film(6);
          const rings = [...$$('.ring')];
          rings[0].click();
          film(1);
          seen.push(rings.length, rings[0].getAttribute('aria-label'), text('#ereignis .feld'), $('#ereignis .feld a')?.getAttribute('href') ?? '');
          key('Escape');
          key('Escape');
          await until(() => !$('#ereignis'));
          return [...seen, location.hash];""", stage=True)
        self.assertEqual(out[1:4], [0, 2, "Das Dach"])
        self.assertIn("Stützt sich auf das Original „notiz.md“", out[4])
        self.assertEqual(out[5:], ["#/seite/Haus/wiki/dach", "#/"])

    def test_the_journey_goes_from_flight_to_flight(self):
        """Die Reise: Begrüßung, weiterspringen, das Zwischenstück geht von selbst in den Flug über, zum Schluss die Knöpfe."""
        out = self.window(self.REST + """TheBrain.go('#/ereignis/reise');
          await until(() => $('#ereignis'));
          const flight = () => text('#ereignis .flug'), dots = () => $$('.kapitel').length, seen = [flight()];
          film(7);
          seen.push(text('#ereignis .sagt'));
          press('Zum nächsten Flug');
          await until(() => flight().startsWith('Flug 1'));
          film(2);
          seen.push(flight(), text('#ereignis .sagt'), dots());
          film(9);
          await until(() => dots() > 1);
          seen.push(flight());
          key('ArrowLeft');
          await until(() => dots() === 1);
          for (let i = 2; i < 7; i++) { press('Zum nächsten Flug'); await until(() => flight().startsWith('Flug ' + i)); }
          seen.push(flight());
          press('Zum nächsten Flug');
          await until(() => flight() === 'Abschied');
          film(31);
          seen.push($('#ereignis .unten .reihe').hidden);
          key('Escape');
          await until(() => !$('#ereignis'));
          return [...seen, location.hash];""", stage=True)
        self.assertEqual(out, ["Begrüßung", "Da bist du ja. Ich wusste, dass du kommst.", "Flug 1 von 6: Das Wurmloch",
                               "Fangen wir vorne an. Irgendwo muss dein Wissen ja herkommen.", 1, "Flug 1 von 6: Das Wurmloch",
                               "Flug 6 von 6: Die Fachleute", False, "#/"])

    def test_a_changed_rule_shows_a_short_scene(self):
        """Ändert sich eine Regel, wird ihr Feld geschmiedet. Nichts ist versperrt, danach ruht das Bild, und ausgeschaltet kommt nichts."""
        rules = "# Haus\n\n## Regeln\n\n1. **Erst lesen, dann antworten.** So.\n2. **Neues sofort eintragen.** {}\n"
        self.write("Haus/AGENTS.md", rules.format("Gleich."))
        einlesen.reindex(self.home, "ablage")
        change = json.dumps(rules.format("Noch am selben Tag."))
        code = self.REST + f"""const {{ writeFileSync }} = await import('node:fs');
          await quiet();
          film(40);
          writeFileSync({json.dumps(str(self.root / "Haus/AGENTS.md"))}, {change});
          TheBrain.reindex();
          for (let i = 0; i < 40 && !$('#szene'); i++) {{ await beat(); await quiet(); }}
          const seen = [text('#szene span'), $('#szene a')?.getAttribute('href') ?? '', document.body.classList.contains('offen')];
          film(12);
          return [...seen, Boolean($('#szene')), film(60)];"""
        self.assertEqual(self.window(code, stage=True), ["„Neues sofort eintragen“ ist neu geschmiedet.", "#/ereignis/wuerfel", False, False, True])
        state.save(self.home, {"appearance": {"scenes": False}})
        self.write("Haus/AGENTS.md", rules.format("Gleich."))
        einlesen.reindex(self.home, "ablage")
        self.assertEqual(self.window(code, stage=True), [None, "", False, False, True])

    def test_the_first_start_offers_the_journey(self):
        """Ohne Ordner grüßt die Station. Von dort geht es auf die Reise oder gleich zum neuen Brain, und die Reise endet auch dort."""
        config.remove_vault(self.home, "ablage")
        out = self.window(self.REST + """const links = (where) => $$(`${where} a`).map((a) => a.getAttribute('href')), seen = [text('#gruss h1'), links('#gruss')];
          TheBrain.go('#/ereignis/reise');
          await until(() => $('#ereignis'));
          seen.push(Boolean($('#gruss')), links('#ereignis .unten .reihe'));
          TheBrain.go('#/');
          await until(() => !$('#ereignis'));
          seen.push(Boolean($('#gruss')));
          await goTo('#/neu');
          return [...seen, Boolean($('#gruss')), text('#tafel h1')];""", stage=True)
        self.assertEqual(out, ["Willkommen an Bord", ["#/ereignis/reise", "#/neu"], False, ["#/neu", "#/"], True, False, "Dein erstes Brain"])

    def test_an_event_needs_the_picture_of_the_station(self):
        out = self.window("""TheBrain.go('#/ereignis/wuerfel');
          await until(() => text('#meldung'));
          return [text('#meldung'), Boolean($('#ereignis'))];""")
        self.assertIn("brauchen das Bild der Station", out[0])
        self.assertFalse(out[1])

    LOADED = "const loaded = (name) => asked.filter((a) => a.endsWith(`${name}.webp`)).length;\n"

    def test_light_and_dark_have_their_own_pictures(self):
        """Geladen wird nur, was gerade zu sehen ist, und jedes Bild nur einmal."""
        out = self.window(self.LOADED + """const seen = [loaded('planet-tag'), loaded('planet-nacht'), $$('#namen .bereich').length > 0];
          for (const planet of ['planet-nacht', 'planet-tag']) {
            press('Hell oder dunkel');
            await until(() => loaded(planet) === 1);
            await quiet();
          }
          return [...seen, loaded('planet-nacht'), loaded('planet-tag'), loaded('mond'), location.hash, text('#meldung')];""", stage=True)
        self.assertEqual(out[:-1], [1, 0, True, 1, 1, 1, ""])
        self.assertFalse(out[-1])

    BROKEN = "window.createImageBitmap = async () => { throw new Error('kaputt'); };"

    def test_without_its_pictures_there_is_the_list(self):
        out = self.window("""await until(() => text('#meldung'));
          return [text('#meldung'), document.body.classList.contains('alsliste')];""", before=self.BROKEN, stage=True)
        self.assertIn("als Liste", out[0])
        self.assertTrue(out[1])

    def test_when_the_other_pictures_are_missing_the_station_stays(self):
        out = self.window(self.BROKEN + """press('Hell oder dunkel');
          await until(() => text('#meldung'));
          return [text('#meldung'), document.body.classList.contains('alsliste')];""", stage=True)
        self.assertNotIn("Liste", out[0])
        self.assertFalse(out[1])

    def test_the_graphics_card_may_come_back_later(self):
        out = self.window("""const card = $('#buehne').card, list = () => document.body.classList.contains('alsliste');
          const seen = [list()];
          card.gone = true;
          for (const back of [false, true]) {
            await TheBrain.setView('liste');
            card.gone = !back;
            await TheBrain.setView('station');
            await quiet();
            seen.push(list());
          }
          return seen;""", stage=True)
        self.assertEqual(out, [False, True, False])

    JAM = REST + """const list = () => document.body.classList.contains('alsliste');
const slow = (each, count) => { for (let i = 0; i < count && next; i++) { const run = next; next = null; time += each; run(time); } };
TheBrain.go('#/alle');
await quiet();
"""

    def test_a_card_that_cannot_keep_up_leaves_the_list(self):
        """Ein Bild alle sieben Sekunden: Das Fenster stünde still. Die Liste geht immer."""
        out = self.window(self.JAM + """slow(7000, 6);
          await quiet();
          const shown = [list(), text('#meldung')], before = card.pictures;
          film(5);
          const behind = card.pictures - before;
          await TheBrain.setView('station');
          await quiet();
          film(1);
          return [...shown, behind, card.pictures > before, list()];""", stage=True)
        self.assertEqual(out[0], True)
        self.assertIn("kommt nicht nach", out[1])
        self.assertEqual(out[2], 0, "hinter der Liste wird nichts gezeichnet")
        self.assertEqual(out[3:], [True, False], "wer die Station wieder wählt, bekommt sie")

    def test_a_window_that_freezes_again_and_again_leaves_the_list(self):
        """Zwischen den Aussetzern läuft das Bild flüssig, im Mittel sieht alles gut aus. So war es in Safari auf einem Mac im CI."""
        out = self.window(self.JAM + """for (let i = 0; i < 3; i++) {
            film(1);
            slow(7000, 1);
          }
          await quiet();
          return list();""", stage=True)
        self.assertTrue(out)

    def test_old_jams_do_not_count(self):
        out = self.window(self.JAM + """for (let i = 0; i < 4; i++) {
            slow(7000, 1);
            TheBrain.go(i % 2 ? '#/alle' : '#/');
            await quiet();
            film(20);
            TheBrain.go(i % 2 ? '#/' : '#/alle');
            await quiet();
            film(20);
          }
          return list();""", stage=True)
        self.assertFalse(out, "höchstens zwei in einer Minute")

    def test_a_short_jam_keeps_the_brain(self):
        out = self.window(self.JAM + """film(1);
          slow(7000, 1);
          film(1);
          slow(500, 4);
          film(1);
          await quiet();
          return list();""", stage=True)
        self.assertFalse(out)

    def test_a_card_lost_twice_leaves_the_list_at_once(self):
        """Safari gibt die Karte nach jedem Aussetzer zurück. Ohne Ende hin und her bliebe das Fenster leer."""
        out = self.window(self.JAM + """const event = (name) => $('#buehne').dispatchEvent(new Event(name)), seen = [];
          for (let i = 0; i < 2; i++) {
            event('webglcontextlost');
            await beat();
            await quiet();
            seen.push(list());
            event('webglcontextrestored');
          }
          await quiet();
          const before = card.pictures;
          film(2);
          return [seen, list(), card.pictures - before];""", stage=True)
        self.assertEqual(out, [[False, True], True, 0])


class TwoWorldTests(WindowBase):
    """Station und Gehirn: hin und her, mit einer Grafikkarte je Welt, die nur mitzählt."""
    HERE = """const clock = performance.now.bind(performance);
performance.now = () => 8 * clock(); // die Zeit läuft hier achtmal so schnell
const world = () => ['alsliste', 'imgehirn'].filter((name) => document.body.classList.contains(name)).join(), cards = [$('#buehne').card, $('#gehirn').card];
const landed = () => until(() => !$('#wechsel'), 'Der Wechsel ist zu Ende');
const turn = async () => { $('#weltknopf').click(); await quiet(); await landed(); await quiet(); };
const drawn = async () => { const before = cards.map((card) => card.pictures); await new Promise((done) => { setTimeout(done, 60); }); return cards.map((card, i) => card.pictures > before[i]); };
"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        gehirnform.write(cls.web / "gehirn", packed=False)

    def world(self, code, hash="", **more):
        return self.window(self.HERE + code, hash, stage=True, **more)

    def view(self):
        return state.load(self.home).get("view")

    def test_there_and_back_again(self):
        out = self.world("""const names = () => [$('#weltknopf').title, $('#orte a').textContent, $('#reglerlinks').textContent, $('#glas').getAttribute('aria-label')], seen = [world(), names(), asked.some((a) => a.includes('/gehirn/'))];
          await turn();
          seen.push(world(), names(), await drawn());
          await turn();
          return [...seen, world(), names(), await drawn(), asked.filter((a) => a.includes('/gehirn/')).length, text('#meldung')];""")
        station = ["Zum Gehirn wechseln", "Station", "Hülle", "Von der Hülle zu den Leitungen überblenden"]
        self.assertEqual(out[:3], ["", station, False], "geladen wird das Gehirn erst, wenn es jemand sehen will")
        self.assertEqual(out[3:6], ["imgehirn", ["Zur Station wechseln", "Gehirn", "Gehirn", "Vom ganzen Gehirn bis auf die Straße heranfahren"], [False, True]], "gezeichnet wird nur, was zu sehen ist")
        self.assertEqual(out[6:], ["", station, [True, False], 2, ""])
        self.assertEqual(self.view(), "station")

    def test_the_choice_is_kept(self):
        self.world("await turn();")
        self.assertEqual(self.view(), "gehirn")
        self.assertEqual(self.world("return [world(), asked.some((a) => a.includes('station-'))];")[0], "imgehirn")
        self.assertEqual(self.world("return world();", device=True), "", "iPhone und iPad beginnen mit der Station")

    def test_every_place_works_in_the_brain(self):
        out = self.world("""const seen = {};
          await turn();
          for (const place of ['alle', 'bereich/haus', 'quellen', 'originale', 'archiv', 'seite/Haus/wiki/dach', 'suche/dach', 'fragen', 'regeln', 'pflege', 'eingang', 'neu', 'einstellungen', 'hilfe', '']) {
            await goTo(`#/${place}`);
            seen[place] = [world(), text('#meldung')];
          }
          return seen;""")
        self.assertEqual({place: said for place, said in out.items() if said != ["imgehirn", ""]}, {})

    def test_quick_changes_end_with_the_last_one(self):
        out = self.world("""for (const view of ['gehirn', 'station', 'gehirn', 'liste', 'station', 'gehirn']) TheBrain.setView(view);
          await quiet();
          await landed();
          await quiet();
          const seen = [world(), await drawn()];
          for (const view of ['liste', 'gehirn', 'station']) { TheBrain.setView(view); await new Promise((done) => { setTimeout(done, 40); }); }
          await quiet();
          await landed();
          return [...seen, world(), await drawn(), text('#meldung'), $$('#wechsel').length];""")
        self.assertEqual(out, ["imgehirn", [False, True], "", [True, False], "", 0])
        self.assertEqual(self.view(), "station")

    def test_an_overtaken_world_does_not_come_back(self):
        """Das Gehirn lädt noch, da ist schon wieder die Station gewählt. Ist es endlich da, bleibt es verborgen und schläft."""
        out = self.world("""const gate = hold(/gehirn\\/form\\.bin/);
          TheBrain.setView('gehirn');
          await until(() => gate.seen);
          TheBrain.setView('station');
          await until(() => !cards[0].gone);
          gate.release();
          await quiet();
          await landed();
          await until(() => cards[1].gone, 'Das Gehirn schläft');
          return [world(), cards.map((card) => card.gone), $$('#wechsel').length, text('#meldung')];""", touch=True)
        self.assertEqual(out, ["", [False, True], 0, ""])
        self.assertEqual(self.view(), "station")

    def test_the_menu_may_answer_before_the_app_is_ready(self):
        """Das Menü der Mac-App geht schon, während die Oberfläche noch lädt."""
        out = self.world("""await until(() => world() === 'imgehirn');
          await landed();
          return [document.body.className.includes('offen'), text('#meldung')];""", before="setTimeout(() => TheBrain.setView('gehirn'));")
        self.assertEqual(out, [False, ""])
        self.assertEqual(self.view(), "gehirn")

    def test_a_station_never_drawn_can_be_left(self):
        """Das Fenster war beim Start verdeckt: Dann hat die Station noch nie ein Bild gezeichnet."""
        out = self.world("""document.hidden = false;
          await turn();
          return [world(), text('#meldung')];""", before="document.hidden = true;")
        self.assertEqual(out, ["imgehirn", ""])

    def test_the_lights_never_stay_on_top(self):
        """Der Flug der Lichter wartet auf die Bilder der Station. Wer in dieser Zeit weiterwechselt, wird sie trotzdem los."""
        state.save(self.home, {"view": "gehirn"})
        out = self.world("""const gate = hold(/sternenbasis/), seen = [];
          TheBrain.setView('station');
          await until(() => world() === '' && $('#wechsel'));
          for (const view of ['liste', 'gehirn']) {
            TheBrain.setView(view);
            await until(() => world() === { liste: 'alsliste', gehirn: 'imgehirn' }[view]);
            await landed();
            seen.push($$('#wechsel').length);
          }
          return [gate.seen > 0, seen];""")
        self.assertEqual(out, [True, [0, 0]])

    def test_switching_ends_the_time_travel(self):
        out = self.world("""const numbers = () => $$('#viertel .viertel span').map((node) => node.textContent), told = () => $$('#viertel .viertel').map((node) => node.getAttribute('aria-label')), seen = [];
          await turn();
          seen.push(numbers().some((text) => text.includes(' von ')));
          $('#zeitknopf').click();
          await until(() => numbers().some((text) => text.includes(' von ')));
          seen.push(told()[0].includes(' von '));
          await turn();
          seen.push(document.body.classList.contains('zeitreise'), $('#zeit').hidden);
          await turn();
          return [...seen, numbers().some((text) => text.includes(' von ')), told()[0].includes(' von ')];""")
        self.assertEqual(out, [False, True, False, True, False, False], "beide Welten zeigen danach heute")

    def test_the_other_world_shows_the_open_place(self):
        out = self.world("""const level = () => Number($('#glas').value), deep = () => until(() => level() > 40, 'vor dem Haus'), high = () => until(() => level() < 3, 'das ganze Gehirn');
          await turn();
          await goTo('#/seite/Haus/wiki/dach');
          await deep();
          await turn();
          await goTo('#/fragen');
          await turn();
          await high();
          await turn();
          await goTo('#/seite/Haus/wiki/dach');
          await turn();
          await deep();
          return [world(), text('#meldung')];""")
        self.assertEqual(out, ["imgehirn", ""])

    def test_the_draft_of_a_new_brain_stays_in_sight(self):
        """Im Formular für ein neues Brain steht kein Schild. Das bleibt so, wenn der Ordner neu eingelesen wird."""
        out = self.world("""const signs = () => $$('#viertel .viertel').length, views = () => asked.filter((a) => a.includes('/brain?')).length, seen = [];
          await turn();
          seen.push(signs() > 0);
          await goTo('#/neu');
          seen.push(signs());
          const before = views();
          await (await import('./app.js')).reload();
          await quiet();
          seen.push(views() > before, signs());
          await goTo('#/');
          return [...seen, signs() > 0];""")
        self.assertEqual(out, [True, 0, True, 0, True])

    def test_reading_the_folder_again_leaves_the_camera_alone(self):
        """Wer von einer Seite wegfährt, bleibt dort, auch wenn sich im Ordner etwas ändert."""
        out = self.world("""const level = () => Number($('#glas').value), rest = async () => { let old = -1; await until(async () => { const now = level(); await new Promise((done) => { setTimeout(done, 80); }); const same = now === old && now === level(); old = now; return same; }); };
          await turn();
          await goTo('#/seite/Haus/wiki/dach');
          await until(() => level() > 40);
          await rest();
          const near = level();
          for (let i = 0; i < 8; i++) $('#gehirn').dispatchEvent(new Event('wheel', { deltaY: 60, deltaMode: 0, clientX: 300, clientY: 400, preventDefault() {} }));
          await until(() => level() < near - 8);
          await rest();
          const away = level();
          await (await import('./app.js')).reload();
          await quiet();
          await new Promise((done) => { setTimeout(done, 300); });
          await rest();
          return [near - away > 8, Math.abs(level() - away) < 2];""")
        self.assertEqual(out, [True, True])

    def test_choosing_the_brain_ends_an_event(self):
        out = self.world("""TheBrain.go('#/ereignis/wuerfel');
          await until(() => $('#ereignis'));
          TheBrain.setView('gehirn');
          await until(() => !$('#ereignis') && world() === 'imgehirn');
          await landed();
          await quiet();
          return [world(), location.hash, document.body.classList.contains('ereignis')];""")
        self.assertEqual(out, ["imgehirn", "#/", False])

    def test_leaving_an_event_while_the_station_still_loads(self):
        state.save(self.home, {"view": "gehirn"})
        out = self.world("""const gate = hold(/sternenbasis/);
          TheBrain.go('#/ereignis/wuerfel');
          await until(() => gate.seen);
          TheBrain.go('#/fragen');
          await until(() => location.hash === '#/fragen');
          gate.release();
          await quiet();
          await until(() => world() === 'imgehirn');
          await landed();
          await quiet();
          return [world(), $$('#ereignis').length];""")
        self.assertEqual(out, ["imgehirn", 0])

    def test_a_slow_card_still_wakes_up(self):
        """Meldet sich die Grafikkarte erst nach der Wartezeit zurück, gilt die Welt danach nicht mehr als schlafend."""
        out = self.world("""const { createNap } = await import('./wechsel.js'), real = setTimeout, seen = [], canvas = $('#gehirn'), nap = createNap(canvas), tool = canvas.card.gl.getExtension('WEBGL_lose_context'), wake = tool.restoreContext;
          nap.sleep(0);
          await until(() => canvas.card.gone);
          tool.restoreContext = () => null;
          globalThis.setTimeout = (run, wait) => real(run, wait === 4000 ? 30 : wait);
          seen.push(await nap.rouse());
          tool.restoreContext = wake;
          wake();
          await until(() => !canvas.card.gone);
          return [...seen, nap.asleep, await nap.rouse()];""")
        self.assertEqual(out, [False, False, True])

    def test_an_event_plays_at_the_station_and_returns(self):
        out = self.world("""await turn();
          TheBrain.go('#/ereignis/wuerfel');
          await until(() => $('#ereignis'));
          const seen = [world()];
          key('Escape');
          await until(() => !$('#ereignis') && world() === 'imgehirn');
          await landed();
          return [...seen, world(), location.hash, text('#meldung')];""")
        self.assertEqual(out, ["", "imgehirn", "#/", ""])
        self.assertEqual(self.view(), "gehirn", "gewählt bleibt das Gehirn")

    def test_choosing_the_station_during_an_event_counts(self):
        out = self.world("""await turn();
          TheBrain.go('#/ereignis/wuerfel');
          await until(() => $('#ereignis'));
          await TheBrain.setView('station');
          key('Escape');
          await until(() => !$('#ereignis'));
          await quiet();
          return world();""")
        self.assertEqual((out, self.view()), ("", "station"))

    def test_without_its_shape_the_station_stays(self):
        """Fehlen die Formdateien, sagt die App es, und nichts geht verloren. Beim Start steht dann die Station da."""
        folder, away = self.web / "gehirn", self.web / "weg"
        folder.rename(away)
        self.addCleanup(lambda: away.exists() and away.rename(folder))
        out = self.world("await turn(); return [world(), text('#meldung'), await drawn()];")
        self.assertEqual((out[0], out[2]), ("", [True, False]))
        self.assertIn("Das Gehirn lässt sich nicht zeigen. Die Form des Gehirns fehlt in dieser Fassung der App.", out[1])
        state.save(self.home, {"view": "gehirn"})
        out = self.world("await landed(); return [world(), text('#meldung')];")
        self.assertEqual(out[0], "")
        self.assertIn("Du siehst dein Brain als Station.", out[1])

    def test_on_a_phone_only_one_world_is_awake(self):
        out = self.world("""const gone = () => cards.map((card) => card.gone), seen = [];
          for (let i = 0; i < 3; i++) {
            await turn();
            await until(() => gone().filter(Boolean).length === 1, 'Eine Welt schläft');
            seen.push([world(), gone(), await drawn()]);
          }
          return [seen, cards.map((card) => card.naps), text('#meldung')];""", touch=True)
        brain, station = ["imgehirn", [True, False], [False, True]], ["", [False, True], [True, False]]
        self.assertEqual(out, [[brain, station, brain], [2, 1], ""])

    def test_a_lost_card_in_the_brain_leaves_the_list(self):
        out = self.world("""await turn();
          const event = (name) => $('#gehirn').dispatchEvent(new Event(name)), seen = [];
          for (let i = 0; i < 2; i++) {
            event('webglcontextlost');
            await beat();
            seen.push(world());
            event('webglcontextrestored');
          }
          await quiet();
          return [seen, text('#meldung')];""")
        self.assertEqual(out[0], ["imgehirn", "alsliste"])
        self.assertIn("steht jetzt als Liste da", out[1])

    def test_the_brain_rests_too(self):
        out = self.world(StageTests.REST.replace("const card = $('#buehne').card;", "const card = $('#gehirn').card;") + """TheBrain.setView('gehirn');
          await quiet();
          for (let i = 0; i < 40 && $('#wechsel'); i++) { film(0.2); await quiet(); }
          const rests = film(60), before = card.pictures;
          await beat();
          film(60);
          const still = card.pictures - before, look = async (type, more) => { $('#gehirn').dispatchEvent(new Event(type, { pointerId: 1, pointerType: 'mouse', button: 0, ...more })); await quiet(); };
          await look('wheel', { deltaY: -400, deltaMode: 0, clientX: 640, clientY: 400, preventDefault() {} });
          film(3);
          return [rests, still, card.pictures > before, Number($('#glas').value) > 3, location.hash];""")
        self.assertEqual(out, [True, 0, True, True, ""])

    def test_a_slow_card_gets_its_sharpness_back(self):
        """Nach langem Ruckeln wird das Bild wieder scharf, sobald es wieder läuft, nicht erst nach Stunden."""
        out = self.world(StageTests.REST.replace("const card = $('#buehne').card;", "const card = $('#gehirn').card;") + """TheBrain.setView('gehirn');
          await quiet();
          for (let i = 0; i < 40 && $('#wechsel'); i++) { film(0.2); await quiet(); }
          const canvas = $('#gehirn'), run = (seconds, each) => { for (let i = 0; i * each < seconds * 1000; i++) { if (!next) canvas.dispatchEvent(new Event('wheel', { deltaY: i % 2 ? 1 : -1, deltaMode: 0, clientX: 640, clientY: 400, preventDefault() {} })); const go = next; next = null; time += each; go?.(time); } return canvas.width; };
          const full = run(1, 16);
          return [run(14, 50) < full, run(400, 16) === full];""")
        self.assertEqual(out, [True, True])


class DeviceTests(WindowBase):
    """Auf dem iPhone fehlt, was dort nicht geht oder nicht hält."""
    def test_page(self):
        code = """const star = $$('#tafel .stern').length;
          press('Mehr zu dieser Seite');
          return [star, $$('#menue button').map((b) => b.textContent)];"""
        here = self.window(code, "#/seite/Haus/wiki/dach")
        there = self.window(code, "#/seite/Haus/wiki/dach", device=True)
        self.assertEqual((here[0], here[1][0]), (1, "Kurzverweis kopieren"))
        self.assertEqual(there, [0, ["Eigenschaften"]])


class AiTests(WindowBase):
    """Claude oder ChatGPT: umstellen, anmelden, und überall steht der richtige Name."""
    def setUp(self):
        super().setUp()
        self.confirm = self.home.parent / "bestaetigt"
        self.services.devices = geraete.Devices(self.home, self.clock, lambda port: lambda: None, names=lambda: ("mein-mac.local", ""))
        FakeEnv(self, THEBRAIN_CODEX=test_codex.make_fake(self.home.parent), FAKE_CODEX_CONFIRM=str(self.confirm), FAKE_CODEX_SCRIPT='[{"answer": {"ok": true}}]')

    def test_switch_and_sign_in(self):
        out = self.window(f"""const {{ writeFileSync }} = await import('node:fs');
          const radio = (words) => $$('fieldset label').find((l) => l.textContent === words).querySelector('input');
          const seen = [text('.teil').includes('Codex')];
          radio('ChatGPT').click();
          await until(() => text('.pruef')?.includes('Nicht angemeldet'));
          press('Mit einem Code anmelden');
          await until(() => $('.code'));
          const said = () => text('[role=status]'), at = () => document.activeElement.textContent;
          seen.push(text('.code'), $('.anleitung a').href, said(), at());
          press('Abbrechen');
          await until(() => text('.pruef')?.includes('Nicht angemeldet'));
          seen.push(!$('.code'), said(), at());
          press('Mit einem Code anmelden');
          await until(() => $('.code'));
          writeFileSync({json.dumps(str(self.confirm))}, '');
          await until(() => text('.pruef').includes('AngemeldetSternbasis'));
          seen.push(said(), at());
          press('Verbindung prüfen');
          await until(() => text('.teil').includes('ChatGPT hat geantwortet.'));
          seen.push($$('select option').map((o) => o.value).filter((v) => v.startsWith('gpt')).length, text('.teil').includes('Claude Code'));
          await goTo('#/fragen');
          seen.push(text('#tafel').includes('Claude'));
          await goTo('#/einstellungen/claude');
          await until(() => text('.pruef'));
          press('Verbindung prüfen');
          await until(() => text('.teil').includes('ChatGPT hat geantwortet.'));
          press('Abmelden');
          await until(() => text('.pruef')?.includes('Nicht angemeldet'));
          seen.push(text('.teil').includes('hat geantwortet'));
          radio('Claude').click();
          await until(() => text('.teil').includes('Claude Code'));
          return [...seen, text('.teil').includes('Codex')];""", "#/einstellungen/ki")
        self.assertEqual(out, [False, "ABCD-12345", "https://auth.openai.com/codex/device", "Der Code ist da.", "Abbrechen",
                               True, "", "Bei ChatGPT anmelden", "Du bist bei ChatGPT angemeldet.", "Abmelden", 6, False, False, False, False])
        self.assertEqual(settings.load(self.home)["ki"], "claude")

    def test_an_answer_belongs_to_who_was_asked(self):
        out = self.window("""await until(() => $$('button').some((b) => b.textContent === 'Verbindung prüfen'));
          press('Verbindung prüfen');
          const asked = text('[role=status]');
          $$('fieldset label').find((l) => l.textContent === 'ChatGPT').querySelector('input').click();
          await until(() => text('.pruef')?.includes('Nicht angemeldet'));
          await quiet();
          return [asked, text('[role=status]')];""", "#/einstellungen/ki")
        self.assertEqual(out, ["Claude bekommt eine winzige Frage.", ""])

    def test_what_still_runs_keeps_its_name(self):
        """Umgestellt während eines Laufs: Den bringt Claude noch zu Ende."""
        self.script({"hang": True})
        out = self.window("""const send = (method, path, body) => fetch(path, { method, headers: { 'X-TheBrain': '1' }, body: JSON.stringify(body) });
          await send('POST', '/api/v/ablage/care/start', { brain: 'Haus' });
          await send('PUT', '/api/settings', { ki: 'chatgpt' });
          const { reload } = await import('./app.js');
          await reload();
          await beat();
          press('Sternbasis neu starten');
          await quiet();
          return text('dialog');""", "#/einstellungen/app", mac=True)
        self.assertIn("Claude arbeitet gerade.", out)

    def test_the_program_arrives_while_a_page_is_open(self):
        """Nach einem Update lädt die App Codex im Hintergrund. Ist es da, verschwindet der Hinweis von selbst."""
        there = os.environ["THEBRAIN_CODEX"]
        os.environ["THEBRAIN_CODEX"] = ""
        settings.save(self.home, {"ki": "chatgpt"})
        loaded, ready = self.home.parent / "geladen", laden.Program.ready
        with mock.patch.object(laden.Program, "ready", lambda program, home: loaded.exists() or ready(program, home)), \
                mock.patch.object(laden.Program, "place", lambda program, home: Path(there)):
            out = self.window(f"""const {{ writeFileSync }} = await import('node:fs');
              const seen = [text('#tafel').includes('Codex fehlt'), Boolean($('.fragefeld'))];
              writeFileSync({json.dumps(str(loaded))}, '');
              await beat();
              await until(() => $('.fragefeld'));
              return [...seen, text('#tafel').includes('Codex fehlt')];""", "#/fragen")
        self.assertEqual(out, [True, False, False])

    def test_changed_in_another_window(self):
        """Am Mac umgestellt: Auch das iPhone nennt beim nächsten Puls die neue KI, selbst wenn dort gerade jemand tippt."""
        for device in (False, True):
            settings.save(self.home, {"ki": "claude"})
            out = self.window("""const said = () => text('#tafel p').split(' ')[0], seen = [said()];
              const field = type('.fragefeld', 'Wann war');
              await fetch('/api/settings', { method: 'PUT', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ ki: 'chatgpt' }) });
              await beat();
              await until(() => said() === 'ChatGPT');
              return [...seen, $('.fragefeld') === field, field.value];""", "#/fragen")
            self.assertEqual(out, ["Claude", True, "Wann war"], device)

    def test_a_lost_request_does_not_lose_the_code(self):
        settings.save(self.home, {"ki": "chatgpt"})
        out = self.window(f"""const {{ writeFileSync }} = await import('node:fs'), real = globalThis.fetch;
          let fail = 0;
          globalThis.fetch = async (path, ...rest) => {{
            if (path !== '/api/ki/check' || !fail) return real(path, ...rest);
            fail -= 1;
            throw new TypeError('Failed to fetch');
          }};
          await until(() => text('.pruef')?.includes('Nicht angemeldet'));
          press('Mit einem Code anmelden');
          await until(() => $('.code'));
          fail = 1;
          await until(() => !fail);
          await quiet();
          const seen = [text('.code')];
          writeFileSync({json.dumps(str(self.confirm))}, '');
          await until(() => text('.pruef')?.includes('AngemeldetSternbasis'));
          return seen;""", "#/einstellungen/ki")
        self.assertEqual(out, ["ABCD-12345"])

    def test_the_cursor_stays_where_someone_types(self):
        settings._store(self.home, {"claude_path": "/gibt/es/nicht/claude"})
        out = self.window("""const gate = hold(/POST .*ki.check/);
          press('Noch einmal suchen');
          await until(() => gate.seen);
          const field = type('.teil input[type=text]', '/Users/ich/.lo');
          gate.release();
          await quiet();
          return [document.activeElement === field, field.value];""", "#/einstellungen/ki")
        self.assertEqual(out, [True, "/Users/ich/.lo"])

    def test_the_hint_goes_when_the_program_is_there(self):
        """Auf „Neues hineingeben“ blieb „fehlt“ stehen, auch wenn das Programm längst geladen war."""
        out = self.window(VersionTests.ANSWER + """const has = () => text('#tafel').includes('fehlt auf diesem Mac'), seen = [];
          for (const da of [false, true]) {
            change = (info) => ({ ...info, ki: { ...info.ki, da } });
            await reload();
            if (!da) await goTo('#/');
            await goTo('#/eingang');
            await quiet();
            seen.push(has());
          }
          return seen;""", "#/eingang")
        self.assertEqual(out, [True, False])

    def test_every_ai_has_its_own_skills(self):
        """Nach dem Umstellen sind die Skills von ChatGPT nicht „neu“. Erst was danach dazukommt, zeigt die Station."""
        for folder, name in ((".claude/skills/rechnung", "rechnung"), (".agents/skills/steuer", "steuer")):
            (self.root / folder).mkdir(parents=True)
            self.write(folder + "/SKILL.md", f"---\nname: {name}\ndescription: x\n---\n")
        new = str(self.root / ".agents/skills/neu")
        out = self.window(f"""const {{ mkdirSync, writeFileSync }} = await import('node:fs'), {{ followTools }} = await import('./alltag.js');
          const {{ app }} = await import('./zustand.js'), {{ reload }} = await import('./app.js'), seen = [];
          let later = performance.now();
          const look = async () => {{
            await followTools(later += 400000);
            await quiet();
            seen.push(app.info.state.tools?.ablage?.[0], Boolean($('#szene')));
          }};
          await look();
          await fetch('/api/settings', {{ method: 'PUT', headers: {{ 'X-TheBrain': '1' }}, body: JSON.stringify({{ ki: 'chatgpt' }}) }});
          await reload();
          await look();
          mkdirSync({json.dumps(new)});
          writeFileSync({json.dumps(new + "/SKILL.md")}, '---\\nname: neu\\ndescription: x\\n---\\n');
          followTools(later += 400000);
          await until(() => $('#szene'));
          return [...seen, text('#szene').includes('neu')];""", stage=True)
        self.assertEqual(out, ["gesehen", False, "gesehen:chatgpt", False, True])

    def test_every_place_names_the_chosen_one(self):
        """Mit ChatGPT kommt Claude nur noch dort vor, wo es wirklich um Claude geht: in der Auswahl und in der Hilfe."""
        settings.save(self.home, {"ki": "chatgpt"})
        out = self.window("""const seen = {};
          for (const hash of ['', '#/seite/Haus/wiki/dach', '#/original/Haus/raw/notiz.md', '#/fragen', '#/neues', '#/regeln', '#/pflege', '#/pflege/aufraeumen', '#/neu',
            '#/einstellungen/ordner', '#/einstellungen/aussehen', '#/einstellungen/sicherungen', '#/einstellungen/geraete', '#/einstellungen/nas', '#/einstellungen/skills', '#/einstellungen/app']) {
            await goTo(hash);
            const found = document.body.textContent.match(/.{0,60}Claude.{0,40}/);
            if (found) seen[hash] = found[0];
          }
          return seen;""")
        self.assertEqual(out, {})

    def test_help_names_the_chosen_one(self):
        out = self.window("""const seen = [];
          const read = async () => {
            await goTo('#/hilfe');
            await until(() => $('.treffer'));
            seen.push(text('#tafel').includes('Claude oder ChatGPT'), text('#tafel').includes('Claude einarbeitet'), text('#tafel').includes('ChatGPT einarbeitet'));
            await goTo('#/hilfe/ki');
            await until(() => $('.lesen'));
            seen.push(text('.lesen').includes('Claude Code. Am Mac'), text('#m-chatgpt'), text('#m-claude'));
          };
          await read();
          await goTo('#/einstellungen/ki');
          $$('fieldset label').find((l) => l.textContent === 'ChatGPT').querySelector('input').click();
          await until(() => text('.pruef')?.includes('Codex'));
          await read();
          return seen;""")
        both = [True, "ChatGPT anmelden", "Claude anmelden"]
        self.assertEqual(out, [True, True, False, *both, True, False, True, *both])


class BothTests(WindowBase):
    """Beide Abos: eine KI für Fragen, eine für alles andere, und am Limit springt auf Wunsch die andere ein."""
    EMPTY = "You've hit your 5-hour limit · resets 3:01am (UTC)"      # so sagt es das echte Claude Code
    LIMIT = {"fail": ["success", EMPTY]}
    PICK = "const pick = (name, value) => { const one = $$(`input[name=${name}]`).find((i) => i.value === value); one.focus(); one.click(); return one; };"

    def setUp(self):
        super().setUp()
        FakeEnv(self, THEBRAIN_CODEX=test_codex.make_fake(self.home.parent), FAKE_CODEX_LOG=str(self.log))
        (codex.own_home(self.home) / "auth.json").write_text("{}", encoding="utf-8")

    def chatgpt(self, *steps):
        FakeEnv(self, FAKE_CODEX_SCRIPT=json.dumps(list(steps)))

    def test_share_the_work(self):
        """„Beide“ ändert erst einmal nichts. Danach nennt jede Stelle die KI, die dort arbeitet."""
        self.chatgpt({"answer": {"ok": True}})
        out = self.window("""const set = (name, value) => $$(`input[name=${name}]`).find((i) => i.value === value).click();
          const { app } = await import('./zustand.js'), now = () => [app.info.ki.id, app.info.ki.fragen.id, app.info.ki.beide], seen = [now()];
          $$('fieldset label').find((l) => l.textContent === 'Beide').querySelector('input').click();
          await until(() => $$('.pruef').length === 2);
          seen.push(now(), $$('.teil h2').map((x) => x.textContent), $$('select').length);
          set('ki-fragen', 'chatgpt');
          await until(() => app.info.ki.fragen.id === 'chatgpt');
          seen.push(now());
          $$('button').filter((b) => b.textContent === 'Verbindung prüfen')[1].click();
          await until(() => text('.teil').includes('ChatGPT hat geantwortet.'));
          for (const hash of ['#/fragen', '#/pflege', '#/neues', '#/einstellungen/skills']) {
            await goTo(hash);
            await until(() => $('#tafel h1, #tafel h2'));
            await quiet();
            seen.push(['Claude', 'ChatGPT'].filter((name) => text('#tafel').includes(name)).join(' '));
          }
          await goTo('#/hilfe/fragen');
          await until(() => $('.lesen'));
          seen.push(['ChatGPT liest dafür nur', 'Claude sucht den passenden Platz'].every((words) => text('.lesen').includes(words)));
          await goTo('#/einstellungen/ki');
          $$('fieldset label').find((l) => l.textContent === 'ChatGPT').querySelector('input').click();
          await until(() => $$('.pruef').length === 1);
          return [...seen, now(), $$('.teil h2').map((x) => x.textContent)];""", "#/einstellungen/ki")
        self.assertEqual(out[:4], [["claude", "claude", False], ["claude", "claude", True], ["Claude", "ChatGPT", "Läufe"], 4])
        self.assertEqual(out[4:10], [["claude", "chatgpt", True], "ChatGPT", "Claude", "Claude", "Claude ChatGPT", True])
        self.assertEqual(out[10:], [["chatgpt", "chatgpt", False], ["Modell", "Läufe"]])
        stored = settings.load(self.home)
        self.assertEqual((stored["ki"], stored["ki_ask"]), ("chatgpt", ""))

    def test_the_other_one_answers(self):
        """Erst der Klick gibt die Seiten weiter, auch am iPhone. Danach steht da, wer geantwortet hat. Wer weiter antwortet, wählt man neu."""
        settings.save(self.home, {"ki_ask": "claude"})
        for device in (False, True):
            self.script(self.LIMIT)
            self.chatgpt({"say": "Neu, siehe [[dach]]."})
            asked = self.post("/api/v/ablage/questions", {"brain": "Haus", "question": "Wie ist das Dach?"})["id"]
            runs.wait(asked, 10)
            out = self.window("""await until(() => $('.hinweis'));
              const seen = [text('.hinweis').includes('ChatGPT kann einspringen. Was ChatGPT dafür liest, geht dann auch an OpenAI.')], before = location.hash;
              press('ChatGPT fragen');
              await until(() => text('#tafel').includes('Weiterfragen'));
              seen.push(location.hash !== before, text('#tafel').includes('beantwortet von ChatGPT'), Boolean($('.hinweis')),
                text('#tafel').includes('ChatGPT ist nur eingesprungen. Fragst du dort weiter, geht auch das an OpenAI.'), $$('.frageform button').map((b) => b.textContent));
              for (const name of ['ChatGPT', 'Claude']) {
                const at = location.hash;
                type('.fragefeld', 'Und die Rinne?');
                press(`${name} fragen`, $('.frageform'));
                await until(() => location.hash !== at && !$('.arbeitet') && text('h1.frage') === 'Und die Rinne?');
                seen.push(text('#tafel').includes('beantwortet von ChatGPT'), Boolean($('.hinweis')));
                location.hash = at;
                await until(() => text('h1.frage') !== 'Und die Rinne?' || $$('.frageform button').length === 2);
              }
              return seen;""", f"#/frage/{asked}", device=device)
            self.assertEqual(out, [True, True, True, False, True, ["Claude fragen", "ChatGPT fragen"], True, False, False, True], device)

    def test_the_other_one_goes_on_with_the_weekly_run(self):
        settings.save(self.home, {"ki_ask": "chatgpt"})
        self.script(self.LIMIT)
        self.chatgpt(answer())
        runs.wait(self.post("/api/v/ablage/care/start", {"brain": "Haus"})["id"], 20)
        out = self.window("""await until(() => $('.lauf .hinweis'));
          const seen = [text('.lauf strong'), $$('.lauf button, .lauf a').map((x) => x.textContent)];
          press('Mit ChatGPT weitermachen');
          await until(() => location.hash.startsWith('#/lauf/') && text('#tafel').includes('eingesprungen'));
          seen.push(text('#tafel').includes('ChatGPT ist für Claude eingesprungen.'), $$('button').some((b) => b.textContent.includes('weitermachen')));
          return seen;""", "#/pflege")
        self.assertEqual(out, ["Nicht fertig geworden.", ["Mit ChatGPT weitermachen", "Ergebnis ansehen", "Jetzt aufräumen"], True, False])

    def test_what_was_left_undone_waits_under_care(self):
        settings.save(self.home, {"ki_ask": "claude"})
        self.script(self.LIMIT)
        self.chatgpt(answer())
        runs.wait(self.post("/api/v/ablage/inbox/work", {"brain": "Haus", "paths": ["Haus/raw/notiz.md"]})["run"]["id"], 20)
        out = self.window("""const seen = [text('#tafel').includes('Liegen geblieben'), text('.eintrag').includes('notiz.md'), text('#tafel').includes('ChatGPT kann einspringen.')];
          press('Mit ChatGPT weitermachen');
          await until(() => location.hash.startsWith('#/lauf/') && text('#tafel').includes('eingesprungen'));
          await goTo('#/pflege');
          return [...seen, text('#tafel').includes('Liegen geblieben')];""", "#/pflege")
        self.assertEqual(out, [True, True, True, False])

    def test_the_arrow_keys_pass_by(self):
        """Mit den Pfeiltasten kommt man an ChatGPT vorbei zu „Beide“. Dann bleibt alles bei Claude, auch wenn die NAS langsam antwortet.
        War die Arbeit schon aufgeteilt, bleibt sie es."""
        for stored, first in (({"ki": "claude", "ki_ask": ""}, "chatgpt"), ({"ki": "claude", "ki_ask": "chatgpt"}, "claude")):
            for slow in (False, True):
                settings.save(self.home, stored)
                out = self.window(self.PICK + f"""const slow = {json.dumps(slow)}, gate = slow && hold(/PUT .*settings/);
                  await until(() => $('.pruef'));
                  pick('ki', '{first}');
                  if (slow) await until(() => gate.seen);
                  else await quiet();
                  pick('ki', 'chatgpt');
                  const both = pick('ki', 'beide');
                  if (slow) gate.release();
                  await until(() => $$('.pruef').length === 2);
                  await quiet();
                  const {{ app }} = await import('./zustand.js');
                  return [app.info.ki.id, app.info.ki.fragen.id, app.info.ki.beide, both.checked];""", "#/einstellungen/ki")
                self.assertEqual(out, ["claude", stored["ki_ask"] or "claude", True, True], (stored, slow))

    def test_with_the_mouse_the_last_choice_counts(self):
        """Wer erst bewusst ChatGPT wählt und danach „Beide“, bei dem macht weiter ChatGPT alles."""
        out = self.window("""const click = (words) => { const one = $$('fieldset label').find((l) => l.textContent === words).querySelector('input'); one.dispatchEvent(new window.Event('pointerdown')); one.click(); };
          await until(() => $('.pruef'));
          click('ChatGPT');
          await until(() => text('.pruef')?.includes('Codex'));
          click('Beide');
          await until(() => $$('.pruef').length === 2);""", "#/einstellungen/ki")
        stored = settings.load(self.home)
        self.assertEqual((out, stored["ki"], stored["ki_ask"]), (None, "chatgpt", "chatgpt"))

    def test_the_settings_follow_what_really_counts(self):
        """Umgestellt ist umgestellt, auch wenn die Antwort danach verloren geht. Und was ein anderes Fenster umstellt, steht gleich da."""
        settings.save(self.home, {"ki_ask": "claude"})
        out = self.window(self.PICK + """const real = globalThis.fetch, seen = [];
          let fail = false;
          globalThis.fetch = async (path, ...rest) => {
            if (path !== '/api/app' || !fail) return real(path, ...rest);
            fail = false;
            throw new TypeError('Failed to fetch');
          };
          await until(() => $$('.pruef').length === 2);
          fail = true;
          const one = pick('ki', 'chatgpt');
          await until(() => !fail);
          await quiet();
          seen.push(one.checked);
          await beat();
          await until(() => $$('.pruef').length === 1);
          seen.push($$('input[name=ki]').find((i) => i.value === 'chatgpt').checked);
          await fetch('/api/settings', { method: 'PUT', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ ki: 'claude', ki_ask: 'claude' }) });
          await beat();
          await until(() => $$('.pruef').length === 2);
          return [...seen, $$('input[name=ki]').find((i) => i.value === 'beide').checked];""", "#/einstellungen/ki")
        self.assertEqual(out, [True, True, True])

    def test_saving_the_path_leaves_the_page_alone(self):
        """Der Pfad wird beim Verlassen des Felds gespeichert. Dann tippt man schon im nächsten."""
        out = self.window("""await until(() => $('.pruef'));
          const path = type($$('.teil input').find((i) => i.getAttribute('placeholder')?.startsWith('Leer lassen')), '/gibt/es/nicht/claude');
          const minutes = $$('.teil input').find((i) => i.type === 'number');
          path.dispatchEvent(new window.Event('change'));
          type(minutes, '45');
          await until(() => $('.teil .hinweis'));
          await quiet();
          return [document.activeElement === minutes, minutes.value, path.isConnected, text('.teil').includes('Noch einmal suchen')];""", "#/einstellungen/ki")
        self.assertEqual(out, [True, "45", True, True])

    def test_the_offer_for_a_correction_is_heard(self):
        """Der Hinweis wird vorgelesen. Die Tastatur steht danach über dem Angebot, nicht auf dem Knopf: Zugestimmt wird mit Absicht."""
        settings.save(self.home, {"ki_ask": "claude"})
        FakeEnv(self, FAKE_CLAUDE_MODE="error", FAKE_CLAUDE_ERROR=self.EMPTY)
        out = self.window("""press('Korrektur melden');
          type('.korrektur textarea', 'Es sind Schiefer.');
          press('Jetzt zeigen');
          await until(() => text('.korrektur')?.includes('Noch kein Vorschlag'));
          return [$('.korrektur .hinweis').getAttribute('role'), document.activeElement.textContent];""", "#/seite/Haus/wiki/dach")
        self.assertEqual(out, ["alert", "Noch kein Vorschlag"])

    def test_events_show_the_skills_of_both(self):
        for folder, name in ((".claude/skills/rechnung", "rechnung"), (".agents/skills/steuer", "steuer")):
            (self.root / folder).mkdir(parents=True)
            self.write(folder + "/SKILL.md", f"---\nname: {name}\ndescription: x\n---\n")
        settings.save(self.home, {"ki": "chatgpt", "ki_ask": "claude"})
        out = self.window("""const { loadTools } = await import('./zustand.js'), { followTools } = await import('./alltag.js'), { app } = await import('./zustand.js');
          await followTools(performance.now() + 400000);
          await quiet();
          return [(await loadTools()).filter((s) => s.kind === 'skill').map((s) => s.name).filter((name) => ['rechnung', 'steuer'].includes(name)).sort(), app.info.state.tools.ablage[0], Boolean($('#szene'))];""", stage=True)
        self.assertEqual(out, [["rechnung", "steuer"], "gesehen:claude+chatgpt", False])

    def test_the_other_one_proposes_a_correction(self):
        settings.save(self.home, {"ki_ask": "claude"})
        FakeEnv(self, FAKE_CLAUDE_MODE="error", FAKE_CLAUDE_ERROR=self.EMPTY)
        self.chatgpt({"answer": {"aenderungen": [], "erledigt": [], "nicht_umgesetzt": [], "hinweis": "Passt schon."}})
        out = self.window("""press('Korrektur melden');
          type('.korrektur textarea', 'Es sind Schiefer.');
          press('Jetzt zeigen');
          await until(() => text('.korrektur')?.includes('Noch kein Vorschlag'));
          const seen = [text('.korrektur').includes('ChatGPT kann einspringen.')];
          press('ChatGPT fragen');
          await until(() => text('.korrektur').includes('Passt schon.'));
          return [...seen, text('.korrektur h2')];""", "#/seite/Haus/wiki/dach")
        self.assertEqual(out, [True, "ChatGPT würde nichts ändern"])

    def test_changed_in_another_window(self):
        """Am Mac umgestellt, wer Fragen beantwortet: Das iPhone nennt beim nächsten Puls den richtigen Namen."""
        settings.save(self.home, {"ki_ask": "claude"})
        out = self.window("""const said = () => text('#tafel p').split(' ')[0], seen = [said()];
          await fetch('/api/settings', { method: 'PUT', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ ki_ask: 'chatgpt' }) });
          await beat();
          await until(() => said() === 'ChatGPT');
          return seen;""", "#/fragen", device=True)
        self.assertEqual(out, ["Claude"])

    def test_both_in_another_window(self):
        """Am Mac kommt nur die zweite KI dazu, sonst bleibt alles. Auch das erfährt das iPhone, denn dort steht, wer geantwortet hat."""
        out = self.window("""const { app } = await import('./zustand.js'), seen = [app.info.ki.beide];
          await fetch('/api/settings', { method: 'PUT', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ ki_ask: 'claude' }) });
          await beat();
          await until(() => app.info.ki.beide);
          return seen;""", "#/fragen", device=True)
        self.assertEqual(out, [False])

    def test_one_subscription_offers_nobody(self):
        self.script(self.LIMIT)
        asked = self.post("/api/v/ablage/questions", {"brain": "Haus", "question": "Wie ist das Dach?"})["id"]
        runs.wait(asked, 10)
        out = self.window("""await until(() => $('.hinweis'));
          return $$('.hinweis button').map((b) => b.textContent);""", f"#/frage/{asked}")
        self.assertEqual(out, ["Noch einmal fragen"])


class VersionTests(WindowBase):
    """Das Fenster am Mac zeigt die Seiten der NAS. Eine von beiden ist schon weiter."""
    ANSWER = """const { loadInfo } = await import('./zustand.js'), { reload } = await import('./app.js'), real = globalThis.fetch;
      let change = (info) => info, loads = 0;
      globalThis.fetch = async (path, ...rest) => {
        const answer = await real(path, ...rest);
        return path === '/api/app' ? new Response(JSON.stringify(change(await answer.json())), { headers: answer.headers }) : answer;
      };
      location.reload = () => { loads += 1; };
      const other = (info) => ({ ...info, version: '99.0.0' });"""

    def test_another_version_loads_its_own_pages(self):
        out = self.window(self.ANSWER + """await reload();
          const seen = [loads];
          change = other;
          reload();
          await until(() => loads);
          return [...seen, loads];""")
        self.assertEqual(out, [0, 1])

    def test_nothing_typed_gets_lost(self):
        out = self.window(self.ANSWER + """type('.fragefeld', 'Wann war das Dach dran?');
          change = other;
          await reload();
          return [loads, $('.fragefeld').value];""", "#/fragen")
        self.assertEqual(out, [0, "Wann war das Dach dran?"])

    def test_every_kind_of_work_is_kept(self):
        """Überschrift, Zweck, ein Feld der Einstellungen, Dateien unterwegs: Erst danach lädt sich die Seite neu."""
        many = "$$('#tafel input').find((field) => field.type === 'file')"
        drop = f"const pick = {many}; pick.files = [new File(['x'], 'r.pdf')];"
        for place, code, loads in (("#/eingang", "", 1), ("#/eingang", "type('#tafel input[type=text]', 'Heizung');", 0),
                                   ("#/neu", "type($$('#tafel .eingabe')[1], 'Alles zum Haus');", 0), ("#/neu", "", 1),
                                   ("#/einstellungen/ordner", "type('#tafel textarea', 'Privat/');", 0),
                                   ("#/eingang", f"const gate = hold(/PUT .*inbox/); {drop} pick.dispatchEvent(new window.Event('change')); await until(() => gate.seen);", 0),
                                   ("#/eingang", f"{drop} pick.dispatchEvent(new window.Event('change')); await until(() => text('#tafel').includes('liegt in raw'));", 1)):
            out = self.window(self.ANSWER + code + "change = other; reload(); await quiet(); await beat(); return loads > 0;", place)
            self.assertEqual(out, bool(loads), (place, code))

    def test_what_is_done_does_not_hold_it_back(self):
        out = self.window(self.ANSWER + """press('Neue Regel');
          type('.regeln textarea', 'Rechnungen bekommen immer Betrag und Datum.');
          press('Vorher und Nachher zeigen');
          await quiet();
          press('Übernehmen');
          await quiet();
          await goTo('#/');
          change = other;
          reload();
          await until(() => loads);
          return loads;""", "#/regeln")
        self.assertEqual(out, 1)

    def test_a_core_that_knows_only_one_ai_at_a_time(self):
        """Die NAS läuft noch mit 1.4.0: „Beide“ kennt sie nicht, umstellen kann man trotzdem."""
        out = self.window(self.ANSWER + """change = ({ settings: { ki_ask, ...settings }, ki: { fragen, beide, ...ki }, ...info }) => ({ ...info, settings, ki });
          await loadInfo();
          await goTo('#/einstellungen/ki');
          const labels = $$('fieldset label').map((l) => l.textContent), before = globalThis.fetch;
          let sent;
          globalThis.fetch = (path, options) => { if (path === '/api/settings') sent = JSON.parse(options.body); return before(path, options); };
          $$('input[name=ki]').find((i) => i.value === 'chatgpt').click();
          await until(() => sent);
          return [labels, sent];""")
        self.assertEqual(out, [["Claude", "ChatGPT"], {"ki": "chatgpt"}])

    def test_a_core_that_knows_only_claude(self):
        """Die NAS läuft noch mit 1.3.0: Sie nennt keine KI, nur den Pfad zu Claude Code."""
        out = self.window(self.ANSWER + """const seen = [];
          for (const claude of ['/usr/bin/claude', '']) {
            change = ({ ki, ...info }) => ({ ...info, claude });
            await loadInfo();
            await goTo('#/pflege');
            await goTo('#/fragen');
            seen.push(Boolean($('.fragefeld')), text('#tafel').includes('Claude Code fehlt'));
          }
          return seen;""")
        self.assertEqual(out, [True, False, False, True])


class ChoiceTests(WindowBase):
    """Am Mac wählen, was ein iPhone sehen darf."""
    TICKS = """const ticks = () => $$('.brainwahl label').map((l) => [l.textContent, l.querySelector('input').checked, l.querySelector('input').disabled]);
      const tick = (name) => $$('.brainwahl label').find((l) => l.textContent.startsWith(name)).querySelector('input').click();"""

    def setUp(self):
        super().setUp()
        self.services.devices = geraete.Devices(self.home, self.clock, lambda port: lambda: None, names=lambda: ("mein-mac.local", ""))
        self.services.devices.switch(True)

    def test_choose_first_then_the_code(self):
        out = self.window(self.TICKS + """press('Gerät koppeln');
          await beat();
          const before = [ticks().map((t) => t.slice(1)), $$('button').find((b) => b.textContent === 'Code zeigen').disabled];
          tick('Haus');
          await beat();
          press('Code zeigen');
          await until(() => $('.koppeln'));
          return [before, text('.koppeln')];""", "#/einstellungen/geraete")
        self.assertEqual(out[0], [[[False, False]] * len(out[0][0]), True], "vorausgewählt ist nichts")
        code = self.services.devices.code
        self.assertEqual(code["brains"], [["ablage", "Haus"]])
        self.assertIn(code["code"][:4], out[1])

    def test_change_later(self):
        self.services.devices.pair(self.services.devices.new_code([["ablage", "Haus"]])["code"], "iPad")
        out = self.window(self.TICKS + """const seen = [text('#tafel .funde')];
          press('Auswahl ändern');
          await beat();
          seen.push(ticks().find((t) => t[0] === 'Haus'));
          tick('Ganzer Ordner');
          await beat();
          seen.push(ticks().find((t) => t[0] === 'Haus'));
          press('Speichern');
          await until(() => !$$('.brainwahl').length);
          return [...seen, text('#tafel .funde')];""", "#/einstellungen/geraete")
        self.assertIn("sieht Haus, zuletzt da", out[0])
        self.assertEqual(out[1:3], [["Haus", True, False], ["Haus", True, True]], "der ganze Ordner umfasst das Brain")
        self.assertIn("Ganzer Ordner", out[3])
        self.assertEqual(self.services.devices.status()["geraete"][0]["brains"], [["ablage", "*"]])

    def test_nothing_chosen(self):
        with mock.patch.object(api.Call, "sees", lambda c, vid, path=None: False):
            self.assertIn("welche Brains dieses Gerät zeigt", self.window("return text('#lage');", device=True))


class RunPageTests(WindowBase):
    def test_what_somebody_else_did_meanwhile(self):
        run = self.run_steps({"write": ["wiki/ofen.md", "# Ofen\n\nNeu.\n"]}, answer())
        result = {**run["meta"]["ergebnis"], "andere": [{"seite": "Haus/wiki/dach.md", "neu": False, "von": ""}]}
        result["pruefung"] = {**result["pruefung"], "ok": False, "daneben": ["Haus/wiki/plan"], "fehlt": ["Haus/wiki/boiler.md"]}
        runs.set_meta(self.home, run["id"], ergebnis=result)
        out = self.window("return [text('#tafel'), $$('#tafel h2').map((x) => x.textContent)];", f"#/lauf/{run['id']}")
        self.assertIn("Eine andere Datei hat sich während des Laufs geändert: Haus/wiki/plan.", out[0])
        self.assertIn("Eine Seite fehlt nach dem Lauf: Haus/wiki/boiler.md. „Alles rückgängig“ holt sie zurück.", out[0])
        self.assertIn("Nicht von diesem Lauf", out[1])

    def test_not_checked_yet(self):
        run = self.run_steps(answer())
        runs.set_meta(self.home, run["id"], ergebnis=None, pruefen=True, hinweis="Die App prüft nach.")
        out = self.window("""const page = text('#tafel');
          await goTo('#/pflege');
          return [page, text('.lauf')];""", f"#/lauf/{run['id']}")
        self.assertIn("Die App prüft nach.", out[0])
        self.assertNotIn("Mit der Sicherung vergleichen", out[0])
        self.assertIn("Noch nicht geprüft.", out[1])
        self.assertIn("Die App prüft nach.", out[1])

    def test_results_of_older_versions(self):
        run = self.run_steps(answer())
        result = {k: v for k, v in run["meta"]["ergebnis"].items() if k != "andere"}
        result["pruefung"] = {k: v for k, v in result["pruefung"].items() if k != "daneben"}
        runs.set_meta(self.home, run["id"], ergebnis=result)
        self.assertIn("Geprüft: Keine Seite fehlt", self.window("return text('#tafel');", f"#/lauf/{run['id']}"))


MARKS = "const marks = () => $$('#tafel .funde a').filter((a) => a.closest('ul').nextElementSibling?.textContent === 'Löschen vorbereiten').map((a) => a.textContent);"
OTHER = """const elsewhere = async (name) => {
  $('#wahl').click();
  press($$('#menue button').map((b) => b.textContent).find((words) => words.startsWith(name)), $('#menue'));
  await quiet();
};
"""


class UndoTests(WindowBase):
    """Was die Oberfläche nach „Löschen“ und „Rückgängig“ sagt, stimmt mit dem überein, was der Kern getan hat."""
    REMOVE = MARKS + OTHER + """press('Löschen vorbereiten');
      await quiet();
      press('In den Papierkorb');
      await quiet();
      const first = [text('#meldung span'), marks()];
      """

    def setUp(self):
        super().setUp()
        self.page = self.root / "Haus/wiki/dach.md"
        state.save(self.home, {"trash_marks": {"ablage": ["Haus/wiki/dach"]}})

    def marked(self):
        return state.load(self.home)["trash_marks"].get("ablage", [])

    def test_removed_pages_are_no_longer_marked(self):
        out = self.window(self.REMOVE + "return first;", "#/pflege")
        self.assertEqual(out, ["Eine Datei liegt im Papierkorb.", []])
        self.assertEqual((self.page.exists(), self.marked()), (False, []))

    def test_and_back(self):
        out = self.window(self.REMOVE + """press('Rückgängig', $('#meldung'));
          await quiet();
          return [text('#meldung span'), marks()];""", "#/pflege")
        self.assertEqual(out, ["Alles ist wieder da.", ["Das Dach"]])
        self.assertEqual((self.page.exists(), self.marked()), (True, ["Haus/wiki/dach"]))

    def test_the_trash_refuses(self):
        self.services.trash = lambda path: (False, "Der Papierkorb ist nicht da.")
        out = self.window(self.REMOVE + "return first;", "#/pflege")
        self.assertIn("Der Papierkorb ist nicht da.", out[0])
        self.assertEqual(out[1], ["Das Dach"])
        self.assertTrue(self.page.exists())

    def test_the_place_is_taken_meanwhile(self):
        path = json.dumps(str(self.page))
        out = self.window(self.REMOVE + f"""(await import('node:fs')).writeFileSync({path}, '# Neu\\n');
          press('Rückgängig', $('#meldung'));
          await quiet();
          return text('#meldung span');""", "#/pflege")
        self.assertIn("Der Platz ist schon belegt", out)
        self.assertEqual(self.page.read_text(encoding="utf-8"), "# Neu\n")

    def test_back_after_choosing_another_folder(self):
        other = make_vault(self.root.with_name("Andere"), {"Werkstatt/AGENTS.md": "# Werkstatt\n", "Werkstatt/wiki/saege.md": "# Säge\n"})
        config.add_vault(self.home, other, name="Andere")
        einlesen.reindex(self.home, "andere")
        out = self.window(self.REMOVE + """await elsewhere('Werkstatt');
          press('Rückgängig', $('#meldung'));
          await quiet();
          return [text('#wahl'), text('#meldung span')];""", "#/pflege")
        self.assertEqual(out, ["Werkstatt", "Alles ist wieder da."])
        self.assertTrue(self.page.exists())

    def test_a_page_changed_since_stays(self):
        out = json.dumps({"aenderungen": [{"von_zeile": 10, "bis_zeile": 10, "text": "Der Schiefer ist neu."}], "erledigt": [],
                          "nicht_umgesetzt": [], "hinweis": ""})
        FakeEnv(self, FAKE_CLAUDE_MODE="json", FAKE_CLAUDE_OUTPUT=out)
        path = json.dumps(str(self.page))
        told = self.window(f"""press('Korrektur melden');
          type('.korrektur textarea', 'Es ist Schiefer.');
          press('Jetzt zeigen');
          await until(() => $$('.korrektur button').some((b) => b.textContent === 'Übernehmen'));
          press('Übernehmen');
          await until(() => text('#meldung span') === 'Übernommen.');
          await quiet();
          (await import('node:fs')).appendFileSync({path}, 'Noch etwas.\\n');
          press('Rückgängig', $('#meldung'));
          await quiet();
          return text('#meldung span');""", "#/seite/Haus/wiki/dach")
        self.assertIn("geändert", told)
        self.assertIn("Noch etwas.", self.page.read_text(encoding="utf-8"))


class SmallThingsTests(WindowBase):
    def test_the_question_field_grows_without_help_from_the_browser(self):
        out = self.window("""$('.fragefeld').scrollHeight = 96;
          return type('.fragefeld', 'Eine Frage über drei Zeilen').style.height;""", "#/fragen")
        self.assertEqual(out, "96px")

    def test_restarting_asks_while_claude_works(self):
        self.script({"hang": True})
        out = self.window("""const restarted = () => told.filter((m) => m.cmd === 'restart').length, seen = [];
          await fetch('/api/v/ablage/care/start', { method: 'POST', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ brain: 'Haus' }) });
          await beat();
          for (const answer of ['Abbrechen', 'Neu starten']) {
            press('Sternbasis neu starten');
            await quiet();
            seen.push(restarted());
            press(answer, $('dialog'));
            await quiet();
          }
          return [...seen, restarted()];""", "#/einstellungen/app", mac=True)
        self.assertEqual(out, [0, 0, 1])

    def test_the_weekly_time_is_saved_when_it_is_complete(self):
        out = self.window("""$$('#tafel .plan input')[0].click();
          await quiet();
          const saved = () => asked.filter((path) => path.startsWith('PUT') && path.includes('care/plan')).length, before = saved();
          for (const time of ['01:00', '18:00', '18:03', '18:30']) type('input[type=time]', time).dispatchEvent(new Event('change'));
          await quiet();
          const during = saved() - before;
          document.activeElement.blur();
          await quiet();
          return [during, saved() - before, $('input[type=time]').value];""", "#/pflege")
        self.assertEqual(out, [0, 1, "18:30"])

    def test_menu_closes_when_the_place_is_already_open(self):
        out = self.window("""$('#mehr').click();
          press('Hilfe', $('#menue'));
          await quiet();
          return $('#menue').hidden;""", "#/hilfe")
        self.assertTrue(out)

    def test_back_to_the_search_where_one_was(self):
        out = self.window("""await goTo('#/suche?q=dach');
          $('#tafel').scrollTop = 300;
          $('#tafel').dispatchEvent(new Event('scroll'));
          await goTo('#/seite/Haus/wiki/dach');
          let there = null;
          const box = $('#tafel');
          Object.defineProperty(box, 'scrollTop', { configurable: true, get: () => there, set: (y) => { there = box.querySelector('.liste') ? y : 0; } });
          history.back();
          await quiet();
          return there;""")
        self.assertEqual(out, 300, "erst wenn die Treffer da sind, lässt sich dorthin blättern")

    def test_a_hit_in_another_form_opens_at_its_place(self):
        out = self.window("""const all = [];
          for (const q of ['Ziegeln', 'Ziegel', 'Ziegel Fallrohr', 'Fallrohr']) {
            await goTo(`#/suche?q=${encodeURIComponent(q)}`);
            all.push([$('#tafel [role=status]').textContent, $('#tafel a.treffer')?.getAttribute('href') ?? '']);
          }
          return all;""")
        self.assertEqual([href for _, href in out], [
            "#/seite/Haus/wiki/dach?f=Ziegel", "#/seite/Haus/wiki/dach?f=Ziegel", "#/seite/Haus/wiki/dach?f=Ziegel", ""])
        self.assertRegex(out[1][0], r"^\d+ Treffer$")
        self.assertEqual(out[2][0], "Keine Seite enthält alle Wörter. Das kommt am nächsten:")
        self.assertEqual(out[3][0], "Nichts gefunden.")

    def test_the_time_travel_is_not_read_out_day_by_day(self):
        out = self.window("""$('#zeitknopf').click();
          const during = $('#zeit .tag').getAttribute('aria-live');
          press('Anhalten', $('#zeit'));
          return [during, $('#zeit .tag').getAttribute('aria-live')];""")
        self.assertEqual(out, ["off", "polite"])


if __name__ == "__main__":
    unittest.main()
