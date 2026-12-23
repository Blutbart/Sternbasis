"""iPhone und iPad: einschalten, koppeln, prüfen, sperren. Feste Uhr, kein Netz."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import Clock
from thebrain import geraete, qr

ALL = [["ablage", "*"]]


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.clock = Clock()
        self.opened, self.problem = [], None
        self.devices = self.make()

    def make(self):
        return geraete.Devices(self.home, self.clock, self.open_server, names=lambda: ("mein-mac.local", "192.168.1.20"))

    def open_server(self, port):
        if self.problem:
            raise self.problem
        self.opened.append(port)
        return lambda: self.opened.remove(port)

    def pair(self, name="iPhone"):
        self.devices.switch(True)
        return self.devices.pair(self.devices.new_code(ALL)["code"], name)

    def test_off_until_switched_on(self):
        self.devices.start()
        self.assertEqual(self.opened, [])
        s = self.devices.status()
        self.assertEqual((s["an"], s["laeuft"], s["geraete"], s["port"]), (False, False, [], 27246))

    def test_switched_on_stays_on_after_a_restart(self):
        self.devices.switch(True)
        self.assertEqual((self.opened, self.devices.status()["laeuft"]), ([27246], True))
        self.devices.switch(True)
        self.assertEqual(self.opened, [27246], "nicht zweimal")
        self.devices.stop()
        self.assertEqual(self.opened, [])
        again = self.make()
        again.start()
        self.assertEqual(self.opened, [27246])
        again.switch(False)
        self.assertEqual((self.opened, self.make().status()["an"]), ([], False))

    def test_port_in_use(self):
        self.problem = OSError(48, "Address already in use")
        s = self.devices.switch(True)
        self.assertEqual((s["an"], s["laeuft"]), (True, False))
        self.assertIn("27246", s["fehler"])
        self.problem = None
        s = self.devices.switch(True, port=27300)
        self.assertEqual((s["laeuft"], s["port"], s["fehler"]), (True, 27300, ""))
        for bad in (80, 70000, "x", True):
            with self.assertRaises(ValueError):
                self.devices.switch(True, port=bad)

    def test_pairing_with_the_code(self):
        self.devices.switch(True)
        shown = self.devices.new_code(ALL)
        self.assertRegex(shown["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(shown["url"], f"http://mein-mac.local:27246/#koppeln={shown['code']}")
        self.assertEqual(shown["url_ip"], f"http://192.168.1.20:27246/#koppeln={shown['code']}")
        self.assertEqual(shown["rows"], qr.rows(shown["url"]))
        token = self.devices.pair(shown["code"].lower().replace("-", " "), "Svens\n iPad")
        got = self.devices.status()["geraete"]
        self.assertEqual([(d["name"], d["seit"]) for d in got], [("Svens iPad", "2030-01-06T09:00:00")])
        self.assertEqual(self.devices.check(token), got[0]["id"])
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            self.devices.pair(shown["code"], "noch eins")

    def test_code_ends_after_ten_minutes_or_five_wrong_tries(self):
        self.devices.switch(True)
        code = self.devices.new_code(ALL)["code"]
        self.clock.forward(minutes=10, seconds=1)
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            self.devices.pair(code, "iPhone")
        code = self.devices.new_code(ALL)["code"]
        for _ in range(5):
            with self.assertRaisesRegex(geraete.PairingError, "stimmt nicht"):
                self.devices.pair("AAAA-AAAA", "iPhone")
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            self.devices.pair(code, "iPhone")

    def test_nothing_is_chosen_in_advance(self):
        self.devices.switch(True)
        with self.assertRaisesRegex(ValueError, "welche Brains"):
            self.devices.new_code([])

    def test_choice_of_brains(self):
        self.devices.switch(True)
        token = self.devices.pair(self.devices.new_code([["ablage", "Haus"], ["zwei", ""]])["code"], "iPhone")
        device = self.devices.check(token)
        self.assertEqual(self.make().brains(device), [["ablage", "Haus"], ["zwei", ""]])
        self.devices.choose(device, [["ablage", "Haus"], ["ablage", "Garten"], ["zwei", ""]])
        self.devices.forget("ablage")
        self.assertEqual((self.devices.brains(device), self.make().brains(device)), ([["zwei", ""]], [["zwei", ""]]))
        self.assertEqual(self.devices.brains("fremd"), [])
        with self.assertRaises(LookupError):
            self.devices.choose("fremd", [])

    def test_choice_from_the_file(self):
        """Bis 1.0 gab es keine Auswahl, diese Geräte sehen weiter alles. Was unleserlich ist, öffnet nichts."""
        self.pair()
        f = self.home / "geraete.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        row, got = data["geraete"][0], []
        for value in ("fehlt", None, "alles", [["ablage"], ["ablage", "Haus"], 3, ["ablage", None]]):
            data["geraete"] = [{**{k: v for k, v in row.items() if k != "brains"}, **({} if value == "fehlt" else {"brains": value})}]
            f.write_text(json.dumps(data), encoding="utf-8")
            devices = self.make()
            devices.forget("anderer")
            got.append(devices.brains(row["id"]))
        self.assertEqual(got, [None, None, [], [["ablage", "Haus"]]])

    def test_no_code_while_off(self):
        with self.assertRaisesRegex(ValueError, "einschalten"):
            self.devices.new_code(ALL)

    def test_only_a_checksum_is_stored(self):
        token = self.pair()
        f = self.home / "geraete.json"
        self.assertNotIn(token, f.read_text(encoding="utf-8"))
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertGreaterEqual(len(token), 40)
        self.assertTrue(self.make().check(token), "auch nach einem Neustart")

    def test_blocked_device(self):
        one, two = self.pair("iPhone"), self.pair("iPad")
        self.devices.remove(self.devices.check(one))
        self.assertEqual((self.devices.check(one), bool(self.devices.check(two))), ("", True))
        self.assertEqual([d["name"] for d in self.devices.status()["geraete"]], ["iPad"])
        for wrong in ("", "x", None, two + "x"):
            self.assertEqual(self.devices.check(wrong), "")
        with self.assertRaises(LookupError):
            self.devices.remove("gibtsnicht")

    def test_nothing_gets_in_while_off(self):
        token = self.pair()
        self.devices.switch(False)
        self.assertEqual(self.devices.check(token), "")

    def test_last_seen_is_not_written_every_time(self):
        token = self.pair()
        f = self.home / "geraete.json"
        self.clock.forward(minutes=5)
        self.devices.check(token)
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["geraete"][0]["zuletzt"], "2030-01-06T09:00:00")
        self.clock.forward(minutes=6)
        self.devices.check(token)
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["geraete"][0]["zuletzt"], "2030-01-06T09:11:00")

    def test_broken_file_counts_as_off(self):
        self.home.mkdir(parents=True)
        for text in ("{", "[]", '{"an": "ja", "port": 1, "geraete": [1, {"id": 2}]}'):
            (self.home / "geraete.json").write_text(text, encoding="utf-8")
            s = self.make().status()
            self.assertEqual((s["an"], s["port"], s["geraete"]), (False, 27246, []))


class NetTests(unittest.TestCase):
    def test_only_own_networks(self):
        for ok in ("192.168.1.5", "10.0.0.3", "172.16.4.4", "127.0.0.1", "100.101.102.103", "169.254.1.1"):
            self.assertTrue(geraete.is_near(ok), ok)
        for bad in ("8.8.8.8", "172.32.0.1", "100.128.0.1", "2001:db8::1x", "", "mac.local"):
            self.assertFalse(geraete.is_near(bad), bad)

    def test_only_own_names(self):
        for ok in ("mein-mac.local:27246", "Mein-Mac.LOCAL:27246", "192.168.1.20:27246", "100.101.102.103:27246"):
            self.assertTrue(geraete.host_ok(ok, 27246), ok)
        for bad in ("boese.example:27246", "mein-mac.local", "mein-mac.local:80", "8.8.8.8:27246", "x.local.boese.example:27246", "", "[::1]:27246"):
            self.assertFalse(geraete.host_ok(bad, 27246), bad)

    def test_name_of_this_computer(self):
        run = lambda out: lambda args: out
        self.assertEqual(geraete.local_name(run("Mein-Mac\n")), "Mein-Mac.local")
        self.assertRegex(geraete.local_name(run("")), r"^[\w.-]+\.local$")
        self.assertRegex(geraete.local_name(run("mit leerzeichen; rm")), r"^[\w.-]+\.local$")


if __name__ == "__main__":
    unittest.main()
