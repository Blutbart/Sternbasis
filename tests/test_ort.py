"""Der Kern auf der NAS: Namen und Adressen, Abstand zwischen zwei Blicken, Sätze, Claude Code und das Alter des Schlüssels."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from tests.helpers import Clock
from tests.test_api import ApiBase
from tests.test_oberflaeche import WindowBase
from thebrain import claude_code, geraete, ort, schluessel, watch  # noqa: F401

NAS = {"THEBRAIN_ORT": "nas", "THEBRAIN_NAMEN": "nas.fritz.box, NAS", "THEBRAIN_ADRESSE": "192.168.1.5", "THEBRAIN_ABSTAND": "60"}
KEY = "sk-ant-oat01-erfunden"


def on_nas(test, **more):
    """Bis zum Ende des Tests läuft der Kern „auf der NAS“."""
    patch = mock.patch.dict("os.environ", {**NAS, **more})
    patch.start()
    test.addCleanup(patch.stop)


class PlaceTests(unittest.TestCase):
    def test_at_the_mac_nothing_is_different(self):
        self.assertEqual((ort.on_nas(), ort.names(), ort.address(), ort.interval(4.0)), (False, [], "", 4.0))
        self.assertEqual(ort.wording("Mac", "NAS"), "Mac")
        self.assertFalse(geraete.host_ok("nas.fritz.box:27246", 27246))

    def test_names_of_the_nas_open_the_door_but_no_others(self):
        on_nas(self)
        for host in ("nas.fritz.box:27246", "NAS.fritz.box:27246", "nas:27246", "192.168.1.5:27246"):
            self.assertTrue(geraete.host_ok(host, 27246), host)
        for host in ("nas.fritz.box:80", "nas.fritz.box", "boese.example:27246", "nas.fritz.box.boese.example:27246", ":27246", ""):
            self.assertFalse(geraete.host_ok(host, 27246), host)

    def test_strange_values_do_not_count(self):
        on_nas(self, THEBRAIN_NAMEN=" ,*,a b,nas/x,.,nas", THEBRAIN_ADRESSE="8.8.8.8", THEBRAIN_ABSTAND="oft")
        self.assertEqual((ort.names(), geraete.local_address(), ort.interval(4.0)), (["nas"], "", 4.0))

    def test_looks_less_often_so_the_disks_can_sleep(self):
        on_nas(self)
        self.assertEqual([watch.pause(s) for s in (0.05, 7.0, 60.0)], [60.0, 70.0, watch.PAUSE_MAX])
        on_nas(self, THEBRAIN_ABSTAND="300")
        self.assertEqual(watch.pause(60.0), 300.0)
        on_nas(self, THEBRAIN_ABSTAND="9999")
        self.assertEqual(watch.pause(0.1), 600.0)


class CodeTests(unittest.TestCase):
    def code(self, **env):
        on_nas(self, **env)
        with tempfile.TemporaryDirectory() as home:
            devices = geraete.Devices(home, Clock(), lambda port: lambda: None)
            devices.switch(True)
            return devices.new_code([["ablage", "Haus"]])

    def test_code_names_the_nas_and_not_the_container(self):
        got = self.code()
        self.assertTrue(got["url"].startswith("http://nas.fritz.box:27246/#"))
        self.assertTrue(got["url_ip"].startswith("http://192.168.1.5:27246/#"))

    def test_only_the_address_is_known(self):
        got = self.code(THEBRAIN_NAMEN="")
        self.assertTrue(got["url"].startswith("http://192.168.1.5:27246/#"))
        self.assertEqual((got["url_ip"], got["rows_ip"]), ("", []))

    def test_neither_name_nor_address(self):
        with self.assertRaisesRegex(ValueError, "THEBRAIN_ADRESSE"):
            self.code(THEBRAIN_NAMEN="", THEBRAIN_ADRESSE="")


class ClaudeTests(unittest.TestCase):
    def test_the_container_says_where_claude_is(self):
        there = lambda *places: lambda p: p in places
        on_nas(self, THEBRAIN_CLAUDE="/daten/claude/2/claude")
        old = {"claude_found": "/daten/claude/1/claude"}
        self.assertEqual(claude_code.find_claude(old, there("/daten/claude/1/claude", "/daten/claude/2/claude")), "/daten/claude/2/claude")
        self.assertEqual(claude_code.find_claude(old, there("/daten/claude/1/claude")), "/daten/claude/1/claude")

    def test_messages_fit_the_nas(self):
        on_nas(self)
        reason, text = claude_code.explain("Not logged in · Please run /login")
        self.assertEqual(reason, "login")
        self.assertIn("auf der NAS", text)
        self.assertNotIn("Terminal", text)
        self.assertIn("NAS online", claude_code.explain("Connection error.")[1])


class KeyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def status(self, day, key=KEY):
        return schluessel.status(self.home, date.fromisoformat(day), {schluessel.VARIABLE: key})

    def test_reminds_after_eleven_months(self):
        self.assertEqual(self.status("2030-01-06"), {"da": True, "seit": "2030-01-06", "bis": "2031-01-06", "bald": False})
        self.assertFalse(self.status("2030-12-06")["bald"])
        self.assertTrue(self.status("2030-12-07")["bald"])
        self.assertTrue(self.status("2031-05-01")["bald"])

    def test_a_new_key_starts_over(self):
        self.status("2030-01-06")
        self.assertEqual(self.status("2030-12-20", KEY + "2")["seit"], "2030-12-20")

    def test_the_key_itself_is_never_written_down(self):
        self.status("2030-01-06")
        file = self.home / "schluessel.json"
        self.assertNotIn(KEY, file.read_text(encoding="utf-8"))
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_no_key_and_damaged_notes(self):
        self.assertEqual(self.status("2030-01-06", " "), {"da": False, "seit": "", "bis": "", "bald": False})
        self.assertFalse((self.home / "schluessel.json").exists())
        for text in ("{", "[]", '{"pruefsumme": 1}', '{"seit": 5, "pruefsumme": "x"}'):
            (self.home / "schluessel.json").write_text(text, encoding="utf-8")
            self.assertEqual(self.status("2030-01-06")["seit"], "2030-01-06", text)


class RouteTests(ApiBase):
    def test_app_says_where_it_runs(self):
        got = self.get("/api/app")
        self.assertEqual((got["ort"], "schluessel" in got), ("mac", False))
        on_nas(self, THEBRAIN_CLAUDE="/daten/claude", CLAUDE_CODE_OAUTH_TOKEN=KEY)
        self.call("PUT", "/api/settings", {"claude_path": ""})
        got = self.get("/api/app")
        self.assertEqual((got["ort"], got["claude"], got["schluessel"]["da"]), ("nas", "/daten/claude", True))
        self.assertNotIn(KEY, json.dumps(got))
        self.assertNotIn("schluessel", self.get("/api/app", device="d1"))

    def test_check_does_not_trust_what_claude_says_about_the_key(self):
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN=KEY)
        got = self.post("/api/claude/check")
        self.assertEqual((got["version"], got["angemeldet"], got["schluessel"]["da"]), ("2.1.355", None, True))
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN="")
        self.assertIs(self.post("/api/claude/check")["angemeldet"], False)

    def test_a_real_question_shows_whether_the_key_works(self):
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN=KEY, FAKE_CLAUDE_MODE="json", FAKE_CLAUDE_OUTPUT='{"ok": true}')
        self.assertEqual(self.post("/api/claude/try"), {"ok": True})
        on_nas(self, FAKE_CLAUDE_MODE="error")
        self.refused(502, "POST", "/api/claude/try", {})
        self.refused(403, "POST", "/api/claude/try", {}, device="d1")


class NasWindowTests(WindowBase):
    def setUp(self):
        super().setUp()
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN=KEY)
        self.services.devices = geraete.Devices(self.home, Clock(), lambda port: lambda: None)

    def test_settings_speak_of_the_nas(self):
        out = self.window("""const seen = {};
          for (const part of ['ordner', 'claude', 'sicherungen', 'geraete', 'app']) {
            await goTo(`#/einstellungen/${part}`);
            seen[part] = text('#tafel');
          }
          return seen;""")
        self.assertIn("deine NAS selbst", out["ordner"])
        self.assertIn("Schlüssel ist eingetragen", out["claude"])
        self.assertIn("auf der NAS", out["sicherungen"])
        self.assertNotIn("Finder", out["sicherungen"])
        self.assertIn("Dein Mac darf dabei aus sein", out["geraete"])

    def test_a_new_version_comes_with_the_commands_for_the_nas(self):
        self.services.update_fetch = lambda url: {"tag_name": "v9.8.7"}
        code = "await until(() => text('#tafel').includes('9.8.7')); return text('#tafel');"
        self.assertIn("VERSION=9.8.7/' .env\ndocker compose pull && docker compose up -d", self.window(code, "#/einstellungen/app"))
        on_nas(self, THEBRAIN_ORT="")
        self.assertNotIn("docker", self.window(code, "#/einstellungen/app"))

    def test_says_at_the_start_that_the_key_is_missing(self):
        self.assertNotIn("Schlüssel", self.window("return text('#meldung');"))
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN="")
        self.assertIn("Der Schlüssel für Claude fehlt", self.window("return text('#meldung');"))


if __name__ == "__main__":
    unittest.main()
