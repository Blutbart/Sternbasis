"""Umzug auf die NAS und zurück mit einem ganzen Datenordner: Das Original bleibt Byte für Byte gleich."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import make_vault, pdf_helper
from tests.test_arbeit import answer
from tests.test_oberflaeche import OLD_ID, WindowBase, put_old_data
from tests.test_ort import KEY, on_nas
from tests.test_server import TOKEN, Client, ServerBase
from thebrain import __main__, anschluss, api, config, einlesen, geraete, leitung, pdftext, pflege, runs, server, settings, state, umzug, vermittler

SCAN = "Haus/raw/scan.pdf"


def picture(folder) -> dict:
    """Inhalt und Änderungszeit jeder Datei."""
    return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(Path(folder).rglob("*")) if p.is_file()}


class MoveBase(ServerBase):
    """self.home sind die App-Daten am Mac, self.there die auf der NAS. Dieselben Seiten liegen dort unter anderem Pfad."""

    def setUp(self):
        super().setUp()
        self.base = self.home.parent
        make_vault(self.root, {SCAN: b"%PDF scan"})
        einlesen.reindex(self.home, "ablage")
        pdftext.update(self.home, "ablage", self.root, [SCAN], pdf_helper("Der Mietvertrag"))
        self.claude = settings.load(self.home)["claude_path"]
        self.run = self.run_steps({"write": ["wiki/ofen.md", "# Ofen\n\nNeu.\n"]}, answer())["id"]
        self.script({"say": "Ja, siehe [[dach]]."})
        self.question = self.post("/api/v/ablage/questions", {"brain": "Haus", "question": "Dicht?"})["id"]
        runs.wait(self.question, 10)
        pflege.save_plan(self.home, "ablage", "Haus", {"an": True, "tag": 6, "zeit": "03:00"}, self.clock())
        self.services.devices = geraete.Devices(self.home, self.clock, lambda port: lambda: None, names=lambda: ("mac.local", ""))
        self.services.devices.switch(True)
        self.services.devices.pair(self.services.devices.new_code([["ablage", "Haus"]])["code"], "iPhone")
        put_old_data(self.home)
        settings.save(self.home, {"claude_path": self.claude})
        (self.home / "nas.json").write_text('{"schluessel": "geheim"}')
        (self.home / "kalender.json").write_text("{}")
        runs._runs.clear()
        self.brains, self.there = self.base / "brains", self.base / "nas" / "daten"
        self.rules = [f"{self.base}={self.brains}"]

    def move(self):
        done = umzug.move(self.home, self.there, self.rules)
        if not self.brains.exists():
            shutil.copytree(self.root, self.brains / self.root.name)     # dieselben Dateien, so wie der Container sie sieht
        return done

    def arrive(self):
        """Ab hier ist es der Kern auf der NAS."""
        self.move()
        self.mac, self.home, self.root = self.home, self.there, self.brains / self.root.name
        on_nas(self, THEBRAIN_CLAUDE=self.claude, CLAUDE_CODE_OAUTH_TOKEN=KEY)
        self.services.devices = geraete.Devices(self.home, self.clock, lambda port: lambda: None)
        einlesen.reindex(self.home, "ablage")
        self.c = Client(self.open(server.make_server(self.home, TOKEN, services=self.services)))


class CopyTests(MoveBase):
    def test_the_original_is_only_read(self):
        before = picture(self.home)
        done = self.move()
        self.assertEqual(picture(self.home), before)
        self.assertEqual(done["ordner"], [("Ablage", f"{self.brains}/Ablage")])
        self.assertEqual(done["hier"], ["geraete.json", "kalender.json", "nas.json"])
        self.assertEqual(done["dateien"] + 1, len(picture(self.there)), "dazu kommt nur die Marke „ruht“")

    def test_only_paths_and_sessions_differ(self):
        self.move()
        old, new = picture(self.home), picture(self.there)
        changed = {name for name in old if name in new and old[name] != new[name]}
        self.assertEqual(changed - {f for f in changed if f.endswith(".sqlite")}, {"vaults.json", "settings.json", "fragen.json"})
        self.assertEqual(set(new) - set(old), {"ruht"})
        self.assertEqual({n for n in set(old) - set(new) if not n.startswith("logs/")},
                         {"geraete.json", "nas.json", "kalender.json", "vaults/ablage/index.sqlite", "vaults/ablage/report.json"} & set(old))
        read = lambda home, name: json.loads((home / name).read_text(encoding="utf-8"))
        mine, theirs = read(self.home, "vaults.json")["vaults"][0], read(self.there, "vaults.json")["vaults"][0]
        self.assertEqual({k for k in mine if mine[k] != theirs[k]}, {"path"})
        self.assertEqual({e["session"] for e in read(self.there, "fragen.json")["fragen"]}, {""})
        self.assertNotIn("claude_path", read(self.there, "settings.json"))
        self.assertIn("entry_engine", read(self.there, "settings.json"), "Einträge älterer Versionen kommen unverändert mit")

    def test_old_backups_can_stay_here(self):
        """In alten Ständen steckt womöglich, was längst aus dem Ordner heraus ist."""
        done = umzug.move(self.home, self.there, self.rules, backups=False)
        self.assertTrue((self.home / "sicherungen").is_dir())
        self.assertFalse((self.there / "sicherungen").exists())
        self.assertIn("sicherungen", done["hier"])
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"THEBRAIN_HOME": str(self.home)}), contextlib.redirect_stdout(out):
            self.assertEqual(__main__.main(["umzug", str(self.base / "zwei"), "--ordner", self.rules[0], "--ohne-sicherungen"]), 0)
        self.assertRegex(out.getvalue(), "Nicht mitgenommen: .*sicherungen")

    def test_nothing_starts_by_itself_until_a_mac_switches_over(self):
        self.move()
        self.assertTrue(pflege.resting(self.there))
        self.assertTrue(pflege.plan(self.there, "ablage", "Haus", self.clock())["an"])

    def test_refuses(self):
        full = self.base / "voll"
        make_vault(full, {"x": "x"})
        for goal, rules, text in ((full, self.rules, "gibt es schon"), (self.home / "nas", self.rules, "App-Daten selbst"),
                                  (self.root / "nas", self.rules, "eingebundenen Ordner"), (self.there, ["/Volumes=/brains"], "fehlt der Platz im Container"),
                                  (self.there, ["Notizen"], "verstehe ich nicht"), (self.there, ["a=b"], "verstehe ich nicht")):
            with self.assertRaisesRegex(umzug.MoveError, text):
                umzug.move(self.home, goal, rules)
        with self.assertRaisesRegex(umzug.MoveError, "nichts umzuziehen"):
            umzug.move(self.base / "leer", self.there)
        self.assertFalse(self.there.exists())

    def test_breaking_off_leaves_nothing_behind(self):
        with mock.patch.object(shutil, "copyfile", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            umzug.move(self.home, self.there, self.rules)
        self.assertEqual(list(self.there.parent.iterdir()), [])

    def test_command(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"THEBRAIN_HOME": str(self.home)}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(__main__.main(["umzug", str(self.there), "--ordner", self.rules[0]]), 0)
            self.assertEqual(__main__.main(["umzug", str(self.there), "--ordner", self.rules[0]]), 1)
        self.assertIn(f"Im Container: Ablage unter {self.brains}/Ablage", out.getvalue())
        self.assertIn("Nicht mitgenommen: geraete.json", out.getvalue())
        self.assertIn("gibt es schon", err.getvalue())


class ArrivedTests(MoveBase):
    def setUp(self):
        super().setUp()
        self.arrive()

    def test_everything_is_there(self):
        self.assertEqual(self.get("/api/v/ablage/note?id=Haus/wiki/dach")["title"], "Das Dach")
        self.assertEqual([q["frage"] for q in self.get("/api/v/ablage/questions?b=Haus")], ["Dicht?"])
        self.assertEqual(runs.list_runs(self.home), runs.list_runs(self.mac))
        self.assertIn(self.run, [r["id"] for r in runs.list_runs(self.home)])
        self.assertTrue((self.home / "laeufe" / f"{OLD_ID}.json").is_file())
        self.assertTrue(self.get("/api/v/ablage/backups"))
        self.assertEqual(state.load(self.home)["favorites"], {"ablage": ["Haus/wiki/dach"]})
        self.assertEqual([h["path"] for h in self.get("/api/v/ablage/search?b=Haus&q=mietvertrag") if h["kind"] == "pdf"], [SCAN])

    def test_a_run_of_the_mac_can_be_undone(self):
        self.assertIn("Neu.", self.text("Haus/wiki/ofen.md"))
        self.services.trash = self.helper
        got = self.post(f"/api/runs/{self.run}/undo")
        self.assertEqual((len(got["zurueck"]), got["geblieben"]), (1, []))

    def test_follow_up_without_the_session_of_the_mac(self):
        self.script({"say": "Seit 2029."})
        run = self.post("/api/v/ablage/questions", {"brain": "Haus", "question": "Seit wann?", "previous": self.question})
        runs.wait(run["id"], 10)
        done = runs.status(self.home, run["id"])
        self.assertEqual((done["status"], done["resume_of"]), ("done", ""))

    def test_known_texts_are_not_read_again(self):
        """Der Mac sah die Änderungszeit über das Netzlaufwerk gerundet."""
        file, calls = self.root / SCAN, []
        os.utime(file, ns=(1893456000_123456789, 1893456000_123456789))
        con = sqlite3.connect(pdftext.db_path(self.home, "ablage"))
        con.execute("UPDATE pdfs SET mtime = ?", (1893456000.1235,))
        con.commit()
        con.close()
        look = lambda: pdftext.update(self.home, "ablage", self.root, [SCAN], pdf_helper("Neu", calls=calls))
        look()
        self.assertEqual(calls, [])
        os.utime(file, ns=(1893456000_223456789, 1893456000_223456789))
        look()
        self.assertEqual(len(calls), 1, "eine echte Änderung zählt weiter")


class ArrivedWindowTests(MoveBase, WindowBase):
    def test_every_place_opens(self):
        self.arrive()
        out = self.window("""const seen = {};
          for (const place of ['alle', 'seite/Haus/wiki/dach', 'fragen', 'regeln', 'pflege', 'einstellungen/sicherungen', 'einstellungen/geraete']) {
            await goTo(`#/${place}`);
            seen[place] = text('#tafel h1');
          }
          return [seen, text('#tafel')];""")
        self.assertEqual(out[0]["seite/Haus/wiki/dach"], "Das Dach")
        self.assertNotIn("Das ging nicht", out[0].values(), out)
        self.assertNotIn("iPhone, sieht", out[1], "gekoppelte Geräte ziehen nicht mit um")


@unittest.skipUnless(shutil.which("openssl"), "ohne openssl")
class ThereAndBackTests(MoveBase):
    def test_there_and_back(self):
        self.arrive()
        port = self.open(server.make_nas_server(self.home, self.services, 0, "127.0.0.1"))
        (self.mac / "nas.json").unlink()
        pages, line = picture(self.root), anschluss.new_line(self.home, self.clock(), "127.0.0.1", port)
        self.assertEqual(leitung.pair(self.mac, line, self.clock()), {"an": True, "nas_ruht": False})
        self.assertFalse(pflege.resting(self.home), "ab jetzt pflegt die NAS")

        opened, nas = [], leitung.Nas(leitung.load(self.mac))
        here = Client(self.open(vermittler.make_server(self.mac, TOKEN, nas, services=api.Services(clock=self.clock, opener=opened.append))))
        self.assertEqual(here.json("GET", "/api/v/ablage/note?id=Haus/wiki/dach")[1]["title"], "Das Dach")
        self.assertEqual(here.status("POST", "/api/v/ablage/open", {"path": SCAN}), 200)
        self.assertEqual(opened, [str(self.root.parent.parent / "Ablage" / SCAN)], "am Mac öffnet sich die Datei auf dem Laufwerk des Macs")

        self.clock.forward(days=8)
        self.assertEqual(leitung.switch(self.mac, False, self.clock()), {"an": False, "nas_ruht": True})
        self.assertTrue(pflege.resting(self.home))
        plan = pflege.plan(self.mac, "ablage", "Haus", self.clock())
        self.assertEqual((plan["an"], plan["seit"]), (True, self.clock().isoformat()), "holt nichts nach, was auf der NAS schon lief")
        self.assertEqual(config.get_vault(self.mac, "ablage").path, str(self.base / "Ablage"))
        self.assertEqual(picture(self.root), pages)


if __name__ == "__main__":
    unittest.main()
