"""Schnittstelle: Einstellungen, Ordner, Sicherungen, Löschliste, Skills, Updates und Geräte. Feste Uhr, kein Netz."""
import os
import unittest

from tests import test_codex
from tests.helpers import make_vault
from tests.test_api import ApiBase
from tests.test_claude_code import FakeEnv
from thebrain import api_app, api_arbeit, backup, config, einarbeiten, einlesen, frage, geraete, ki, pflege, runs, state  # noqa: F401

V = "/api/v/ablage"


class SettingsTests(ApiBase):
    def test_change_and_refuse(self):
        self.assertEqual(self.call("PUT", "/api/settings", {"run_minutes": 45})["run_minutes"], 45)
        self.assertEqual(self.get("/api/app")["settings"]["run_minutes"], 45)
        self.assertIn("Höchstdauer", self.refused(400, "PUT", "/api/settings", {"run_minutes": 1}))
        self.refused(400, "PUT", "/api/settings", {"claude_found": "/x"})

    def test_claude_check(self):
        got = self.post("/api/ki/check")
        self.assertEqual((got["version"], got["angemeldet"], got["error"]), ("2.1.355", True, ""))
        self.assertTrue(got["path"].endswith("/claude"))
        self.assertNotIn("example.org", str(got), "nur ob, nicht wer")
        FakeEnv(self, FAKE_CLAUDE_LOGGED_IN="0")
        self.assertIs(self.post("/api/ki/check")["angemeldet"], False)

    def test_claude_is_missing(self):
        self.call("PUT", "/api/settings", {"claude_path": "/gibt/es/nicht"})
        got = self.post("/api/ki/check")
        self.assertEqual((got["path"], got["version"], got["angemeldet"]), ("", "", None))
        self.assertIn("nicht gefunden", got["error"])

    def test_a_window_with_the_pages_of_1_3_0(self):
        """Nach dem Update der NAS läuft am Mac noch das alte Fenster. Es fragt nach Claude, wie es das kennt."""
        self.assertEqual(self.post("/api/claude/check"), self.post("/api/ki/check"))
        self.assertEqual(self.get("/api/app")["claude"], self.post("/api/claude/check")["path"])
        self.assertEqual(self.post("/api/claude/try"), {"ok": True})
        self.assertNotIn("claude", self.get("/api/app", device="g1"))

    def test_going_back_to_claude_ends_the_sign_in(self):
        FakeEnv(self, THEBRAIN_CODEX=test_codex.make_fake(self.home.parent), FAKE_CODEX_CONFIRM=str(self.home / "nie"))
        self.addCleanup(ki.sign_in.stop)
        self.call("PUT", "/api/settings", {"ki": "chatgpt"})
        self.post("/api/ki/login", {"code": True})
        self.call("PUT", "/api/settings", {"run_minutes": 30})
        self.assertTrue(self.post("/api/ki/check")["anmelden"]["laeuft"], "andere Einstellungen stören sie nicht")
        self.call("PUT", "/api/settings", {"ki": "claude"})
        self.assertFalse(self.post("/api/ki/check")["anmelden"]["laeuft"])

    def test_both(self):
        """Eine KI für Fragen, eine für das Brain. Jede lässt sich für sich prüfen und anmelden."""
        FakeEnv(self, THEBRAIN_CODEX=test_codex.make_fake(self.home.parent), FAKE_CODEX_CONFIRM=str(self.home / "nie"))
        self.addCleanup(ki.sign_in.stop)
        self.assertEqual(self.post("/api/ki/check", {"ki": "chatgpt"})["id"], "chatgpt", "ansehen lässt sie sich auch vorher")
        self.assertIn("nur mit ChatGPT", self.refused(400, "POST", "/api/ki/login", {"code": True}))
        self.call("PUT", "/api/settings", {"ki_ask": "chatgpt"})
        about, pulse = self.get("/api/app")["ki"], self.get("/api/pulse")
        self.assertEqual((about["id"], about["fragen"]["id"], about["beide"]), ("claude", "chatgpt", True))
        self.assertEqual([pulse[k] for k in ("ki", "da", "fragen", "fragen_da")], ["claude", True, "chatgpt", True])
        pulse = self.get("/api/pulse", device="g1")
        self.assertEqual(("fragen" in pulse, "fragen_da" in pulse), (True, False))
        self.assertEqual([self.post("/api/ki/check", {"ki": who} if who else {})["id"] for who in ("claude", "chatgpt", "")], ["claude", "chatgpt", "claude"])
        self.refused(400, "POST", "/api/ki/check", {"ki": "gemini"})
        self.post("/api/ki/login", {"code": True})
        self.call("PUT", "/api/settings", {"ki": "chatgpt", "ki_ask": "claude"})
        self.assertTrue(self.post("/api/ki/check")["anmelden"]["laeuft"], "ChatGPT ist weiter eingerichtet")
        self.call("PUT", "/api/settings", {"ki": "claude", "ki_ask": ""})
        self.assertFalse(self.post("/api/ki/check")["anmelden"]["laeuft"])

    def test_skills(self):
        FakeEnv(self, HOME=self.tmp.name)
        make_vault(self.root, {".claude/skills/rechnen/SKILL.md": "---\nname: rechnen\ndescription: Rechnet nach.\n---\n",
                               "#recycle/Alt/.claude/skills/alt/SKILL.md": "---\nname: alt\n---\n",
                               ".mcp.json": '{"mcpServers": {"wetter": {"command": "geheim"}}}'})
        got = self.get("/api/skills?v=ablage")
        self.assertEqual([(s["kind"], s["name"]) for s in got], [("skill", "rechnen"), ("mcp", "wetter")])
        self.assertNotIn("geheim", str(got))

    def test_updates(self):
        asked = []

        def fetch(url):
            asked.append(url)
            return {"tag_name": "v99.0.0", "html_url": "https://github.com/Blutbart/Sternbasis/releases/tag/v99.0.0"}
        self.services.update_fetch = fetch
        self.assertEqual(self.get("/api/update")["version"], "99.0.0")
        self.get("/api/update")
        self.assertEqual(len(asked), 1, "höchstens einmal am Tag")
        self.assertFalse(self.call("PUT", "/api/update", {"enabled": False})["available"])
        self.refused(400, "PUT", "/api/update", {"enabled": "ja"})


class FolderTests(ApiBase):
    def test_add_and_change(self):
        other = make_vault(self.root.parent / "Zweiter", {"wiki/start.md": "# Start\n"})
        got = self.post("/api/vaults", {"path": str(other), "name": "Mein Zweiter"})
        self.assertEqual(got, {"id": "mein-zweiter"})
        v = self.get("/api/app")["vaults"][1]
        self.assertEqual((v["name"], v["indexed"], v["settings"]["catalog"]), ("Mein Zweiter", True, False))
        self.assertIn("schon eingebunden", self.refused(400, "POST", "/api/vaults", {"path": str(other)}))
        self.refused(400, "POST", "/api/vaults", {"path": str(other / "weg")})
        self.refused(400, "POST", "/api/vaults", {})

    def test_settings_of_a_folder(self):
        got = self.call("PATCH", V, {"name": "Umbenannt", "exclude": ["Garten/"], "backup_keep": 5})
        self.assertEqual((got["name"], got["settings"]["backup_keep"]), ("Umbenannt", 5))
        self.assertNotIn("Garten", [b["name"] for b in got["brains"]], "neu eingelesen")
        self.assertIn("Sicherungen", self.refused(400, "PATCH", V, {"backup_keep": 1}))
        self.refused(404, "PATCH", "/api/v/weg", {"name": "x"})

    def test_read_in_again(self):
        self.write("Haus/wiki/neu.md", "# Neu\n")
        gen = self.get("/api/pulse")["vaults"]["ablage"]["gen"]
        self.assertEqual(self.post(V + "/index"), {"ok": True})
        self.assertNotEqual(self.get("/api/pulse")["vaults"]["ablage"]["gen"], gen)
        self.unplug()
        self.assertIn("nicht erreichbar", self.refused(503, "POST", V + "/index"))

    def test_remove_forgets_everything_but_the_files(self):
        pflege.save_plan(self.home, "ablage", "Haus", {"an": True}, self.clock())
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        self.script({"say": "Ja."})
        asked = self.post(V + "/questions", {"brain": "Haus", "question": "Dicht?"})
        runs.wait(asked["id"], 10)
        before = sorted(p.name for p in self.root.rglob("*"))
        self.assertEqual(self.call("DELETE", V), {"ok": True})
        self.assertEqual(self.get("/api/app")["vaults"], [])
        self.assertEqual(sorted(p.name for p in self.root.rglob("*")), before)
        self.assertEqual((einarbeiten.waiting(self.home), frage.load(self.home)), ([], []))
        self.assertFalse(pflege.plan(self.home, "ablage", "Haus", self.clock())["an"])
        self.assertFalse((self.home / "vaults" / "ablage").exists())

    def test_remove_waits_for_claude(self):
        run = self.start({"hang": 30})
        self.assertIn("Claude arbeitet", self.refused(409, "DELETE", V))
        runs.cancel(run["id"])


class BackupTests(ApiBase):
    def test_create_compare_and_get_back(self):
        made = self.post(V + "/backups")
        self.assertEqual(self.get(V + "/backups"), {"keep": 10, "backups": [
            {"id": made["id"], "created": "2030-01-06T20:00:00", "reason": "von Hand", "folder": "", "single": False,
             "count": made["count"], "size": made["size"]}], "papierkorb": None})
        old = self.text("Haus/wiki/dach.md")
        self.write("Haus/wiki/dach.md", "# Dach\n\nKaputt.\n")
        one = f"{V}/backups/{made['id'].replace(' ', '%20')}"
        changed = self.get(one)["changed"]
        self.assertEqual([c["path"] for c in changed], ["Haus/wiki/dach.md"])
        lines = self.get(one + "/diff?path=Haus/wiki/dach.md")["lines"]
        self.assertIn("Kaputt.", [ln[1] for ln in lines if ln[0] == "+"])
        res = self.post(one + "/restore", {"files": {c["path"]: c["fp"] for c in changed}})
        self.assertEqual(res["results"], [{"path": "Haus/wiki/dach.md", "status": "ok"}])
        self.assertEqual(self.text("Haus/wiki/dach.md"), old)
        self.refused(400, "POST", one + "/restore", {"files": {}})
        self.refused(404, "GET", V + "/backups/2020-01-01%20000000")

    def test_big_folder_asks_first(self):
        limits, backup.LIMITS = backup.LIMITS, (10, 1)
        self.addCleanup(setattr, backup, "LIMITS", limits)
        got = self.post(V + "/backups")
        self.assertEqual(got["ask"], "too_large")
        self.assertGreater(got["count"], 1)
        self.assertEqual(self.get(V + "/backups")["backups"], [])
        self.assertIn("id", self.post(V + "/backups", {"force": True}))

    def test_show_the_folder(self):
        self.post(V + "/backups/folder")
        self.assertEqual(self.shown, [str(backup.base_dir(self.home, "ablage"))])
        self.assertEqual(os.stat(self.shown[0]).st_mode & 0o777, 0o700)


class TrashTests(ApiBase):
    def test_preview_remove_and_take_back(self):
        state.save(self.home, {"trash_marks": {"ablage": ["Haus/wiki/technik/boiler"]}})
        shown = self.post(V + "/trash/preview", {"ids": ["Haus/wiki/technik/boiler"]})
        self.assertTrue(shown["available"])
        page = shown["notes"][0]
        res = self.post(V + "/trash/remove", {"ids": [page["id"]], "expected": {page["path"]: page["fp"]}})
        self.assertEqual((res["deleted"], (self.root / page["path"]).exists()), (1, False))
        self.assertNotIn(page["id"], [p[0] for p in self.get(V + "/brain?b=Haus")["pages"]])
        self.assertEqual(self.post(V + "/trash/undo", {"token": res["undo"]})["restored"], 1)
        self.assertTrue((self.root / page["path"]).exists())
        self.refused(409, "POST", V + "/trash/undo", {"token": res["undo"]})

    def test_only_in_the_app(self):
        self.services.trash = None
        self.assertFalse(self.post(V + "/trash/preview", {"ids": []})["available"])
        self.assertIn("Mac-App", self.refused(409, "POST", V + "/trash/remove", {"ids": [], "expected": {}}))
        self.refused(400, "POST", V + "/trash/remove", {"ids": "alle"})


class DeviceTests(ApiBase):
    def setUp(self):
        super().setUp()
        self.services.devices = geraete.Devices(self.home, self.clock, lambda port: lambda: None,
                                                names=lambda: ("mein-mac.local", "192.168.1.20"))

    def test_switch_pair_and_block(self):
        self.assertFalse(self.get("/api/devices")["an"])
        chosen = {"brains": [["ablage", "Haus"], ["ablage", "Haus"]]}
        self.assertIn("einschalten", self.refused(400, "POST", "/api/devices/code", chosen))
        self.assertTrue(self.call("PUT", "/api/devices", {"an": True})["laeuft"])
        self.assertIn("welche Brains", self.refused(400, "POST", "/api/devices/code", {"brains": []}))
        self.refused(404, "POST", "/api/devices/code", {"brains": [["ablage", "Keller"]]})
        for wrong in (None, "Haus", [["ablage"]], [["ablage", 1]]):
            self.refused(400, "POST", "/api/devices/code", {"brains": wrong})
        code = self.post("/api/devices/code", chosen)["code"]
        self.services.devices.pair(code, "iPhone")
        got = self.get("/api/devices")["geraete"]
        self.assertEqual([(d["name"], d["brains"]) for d in got], [("iPhone", [["ablage", "Haus"]])])
        way = f"/api/devices/{got[0]['id']}"
        self.assertEqual(self.call("PUT", way, {"brains": [["ablage", "*"]]})["geraete"][0]["brains"], [["ablage", "*"]])
        self.assertEqual(self.call("PUT", way, {"brains": []})["geraete"][0]["brains"], [])
        self.assertEqual(self.call("DELETE", f"/api/devices/{got[0]['id']}")["geraete"], [])
        self.refused(404, "DELETE", f"/api/devices/{got[0]['id']}")
        self.assertIn("Anschluss", self.refused(400, "PUT", "/api/devices", {"an": True, "port": 80}))
        self.refused(400, "PUT", "/api/devices", {"an": "ja"})


if __name__ == "__main__":
    unittest.main()
