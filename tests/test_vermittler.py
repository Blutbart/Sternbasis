"""Mac und NAS im Zusammenspiel: verschlüsselter Anschluss, koppeln, weiterreichen, Dateien am Mac öffnen, NAS weg, zurück."""
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.helpers import make_vault, on_nas
from tests.test_api import offline
from tests.test_oberflaeche import WindowBase
from tests.test_server import TOKEN, Client, ServerBase
from thebrain import anschluss, api, config, einarbeiten, einlesen, geraete, leitung, pflege, runs, server, store, vermittler

NOW = datetime(2030, 1, 6, 9, 0, 0)


@unittest.skipUnless(shutil.which("openssl"), "ohne openssl")
class RelayBase(ServerBase):
    """self.home und self.root sind die der NAS. self.c fragt den Kern am Mac, der weiterreicht."""

    def setUp(self):
        super().setUp()
        self.nas_server = server.make_nas_server(self.home, self.services, 0, "127.0.0.1")
        self.nas_port = self.open(self.nas_server)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mac = Path(tmp.name) / "mac"
        self.token = anschluss.pair(self.home, *self.code(), NOW)
        self.link = {"host": "127.0.0.1", "port": self.nas_port, "fingerabdruck": anschluss.fingerprint(self.home),
                     "schluessel": self.token, "an": True}
        self.nas = leitung.Nas(self.link)
        self.opened = []
        self.mac_services = api.Services(clock=self.clock, update_fetch=offline, opener=lambda p: self.opened.append(("auf", p)),
                                         revealer=lambda p: self.opened.append(("zeigen", p)))
        self.c = Client(self.open(vermittler.make_server(self.mac, TOKEN, self.nas, services=self.mac_services)))

    def code(self):
        return anschluss.read_line(anschluss.new_line(self.home, NOW, "127.0.0.1", self.nas_port))["code"], "MacBook"

    def same_folder(self):
        """Der Mac kennt denselben Ordner unter derselben Kennung."""
        config.adopt_vault(self.mac, "ablage", "Ablage", self.root)

    def direct(self, method, path, **headers):
        """Ohne den Mac, so wie irgendwer im Heimnetz."""
        line = http.client.HTTPSConnection("127.0.0.1", self.nas_port, timeout=10, context=ssl._create_unverified_context())
        line.request(method, path, headers=headers)
        r = line.getresponse()
        data = r.read()
        line.close()
        return r.status, data


class PairingTests(RelayBase):
    def test_line_survives_copying(self):
        line = anschluss.new_line(self.home, NOW, "192.168.1.5")
        self.assertLess(len(line), 100)
        got = anschluss.read_line(f"  {line[:40]}\n{line[40:]} ")
        self.assertEqual((got["host"], got["port"], got["fingerabdruck"]), ("192.168.1.5", 27247, anschluss.fingerprint(self.home)))
        for bad in ("", None, line[:-1], line.replace("brain-nas", "x"), line.replace(":27247:", ":99999:")):
            with self.assertRaisesRegex(ValueError, "nicht die ganze Zeile"):
                anschluss.read_line(bad)
        with self.assertRaisesRegex(ValueError, "THEBRAIN_ADRESSE"):
            anschluss.new_line(self.home, NOW, "")

    def test_code_works_once_and_ten_minutes(self):
        code, name = self.code()
        self.assertTrue(anschluss.known(self.home, anschluss.pair(self.home, code, name, NOW + timedelta(minutes=10))))
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            anschluss.pair(self.home, code, name, NOW)
        code, _ = self.code()
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            anschluss.pair(self.home, code, name, NOW + timedelta(minutes=10, seconds=1))

    def test_guessing_ends_after_five_tries(self):
        code, _ = self.code()
        for _ in range(anschluss.TRIES):
            with self.assertRaisesRegex(geraete.PairingError, "stimmt nicht"):
                anschluss.pair(self.home, "A" * 12, "x", NOW)
        with self.assertRaisesRegex(geraete.PairingError, "abgelaufen"):
            anschluss.pair(self.home, code, "x", NOW)

    def test_secrets_stay_secret(self):
        folder = self.home / "anschluss"
        text = "".join(p.read_text() for p in folder.iterdir() if p.suffix == ".json")
        self.assertNotIn(self.token, text)
        self.assertEqual((folder.stat().st_mode & 0o777, (folder / "geheim.pem").stat().st_mode & 0o777,
                          (folder / "macs.json").stat().st_mode & 0o777), (0o700, 0o600, 0o600))
        leitung.save(self.mac, self.link)
        self.assertEqual((self.mac / "nas.json").stat().st_mode & 0o777, 0o600)

    def test_certificate_stays_the_same(self):
        self.assertEqual(anschluss.fingerprint(self.home), self.link["fingerabdruck"])

    def test_whole_way_from_the_window(self):
        mac = Path(self.mac.parent) / "neu"
        here = Client(self.open(server.make_server(mac, TOKEN, services=api.Services(clock=self.clock))))
        self.assertEqual(here.json("GET", "/api/nas")[1]["gekoppelt"], False)
        line = anschluss.new_line(self.home, self.clock(), "127.0.0.1", self.nas_port)
        on_nas(self)
        self.assertEqual(here.json("POST", "/api/nas/pair", {"zeile": line}), (200, {"an": True, "nas_ruht": False}))
        self.assertTrue(leitung.load(mac)["an"])
        status, got = here.json("POST", "/api/nas/pair", {"zeile": line})
        self.assertEqual((status, "gilt nur einmal" in got["error"] or "abgelaufen" in got["error"]), (403, True))

    def test_waits_with_switching_until_the_folders_are_there(self):
        config.remove_vault(self.home, "ablage")
        line = anschluss.new_line(self.home, self.clock(), "127.0.0.1", self.nas_port)
        self.assertEqual(leitung.pair(self.mac, line, NOW)["an"], False)
        self.assertFalse(leitung.load(self.mac)["an"])

    def test_damaged_link_counts_as_none(self):
        for text in ("", "[]", "{}", json.dumps({**self.link, "port": "1"}), json.dumps({**self.link, "an": 1})):
            (self.mac).mkdir(exist_ok=True)
            (self.mac / "nas.json").write_text(text)
            self.assertIsNone(leitung.load(self.mac), text)


class DoorTests(RelayBase):
    def test_nothing_without_the_key(self):
        for headers in ({}, {"Authorization": "Bearer falsch"}, {"Authorization": f"Basic {self.token}"}, {"Authorization": "Bearer "},
                        {"Cookie": f"tb_{self.nas_port}={self.token}"}):
            for path in ("/", "/static/app.js", "/api/app", "/api/pulse"):
                self.assertEqual(self.direct("GET", path, **headers)[0], 401, (headers, path))
        self.assertEqual(self.direct("GET", "/api/app", Authorization=f"Bearer {self.token}")[0], 200)

    def test_a_web_page_cannot_write(self):
        self.assertEqual(self.direct("POST", "/api/v/ablage/index", Authorization=f"Bearer {self.token}")[0], 403)

    def test_sign_of_life_tells_nothing(self):
        self.assertEqual(self.direct("GET", server.ALIVE), (200, b"ja"))

    def test_disconnected_mac(self):
        self.assertEqual(anschluss.forget_all(self.home), 1)
        status, got = self.c.json("PUT", "/api/settings", {})
        self.assertEqual((status, got["error"]), (503, leitung.SIGNED_OUT))

    def test_plain_http_and_silence_do_not_block(self):
        silent = socket.create_connection(("127.0.0.1", self.nas_port), timeout=5)
        self.addCleanup(silent.close)
        with socket.create_connection(("127.0.0.1", self.nas_port), timeout=5) as plain:
            plain.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            try:
                self.assertNotIn(b"HTTP/1.1 200", plain.recv(1000))
            except ConnectionResetError:    # auch gut
                pass
        self.assertEqual(self.c.status("GET", "/api/app"), 200)

    def gone(self):
        """Wartet, bis am Anschluss der NAS keine Verbindung mehr offen ist."""
        for _ in range(500):
            if not self.nas_server.open:
                return
            time.sleep(0.01)
        self.fail("Eine Verbindung bleibt offen.")

    def test_the_sign_of_life_leaves_no_trace_in_the_log(self):
        """Docker fragt jede Minute."""
        asks = (Path(server.__file__).parents[1] / "nas/lebt.py").read_text("utf-8").replace("27247", str(self.nas_port))
        with self.assertNoLogs("thebrain"):
            for _ in range(3):
                self.assertEqual(subprocess.run([sys.executable, "-I", "-c", asks], timeout=20).returncode, 0)
            self.gone()

    def test_who_hangs_up_is_one_line_in_the_log(self):
        """Unmittelbar geprüft: Ob ein Abbruch als Fehler oder als Ende ankommt, hängt vom Augenblick ab."""
        for error, lines in ((ConnectionResetError(104, "weg"), 1), (TimeoutError("still"), 1), (KeyError("Fehler im Kern"), 5)):
            with self.assertLogs("thebrain", "INFO") as seen:
                try:
                    raise error
                except Exception:
                    self.nas_server.handle_error(None, ("127.0.0.1", 1))
            said = seen.records[0].getMessage().strip().splitlines()
            self.assertTrue(len(said) == 1 if lines == 1 else len(said) >= lines, said)

    def test_someone_else_answers(self):
        """Ein anderes Gerät hat jetzt die Adresse der NAS. Es bekommt den Schlüssel nie zu sehen."""
        seen = []

        class Thief(server.NasHandler):
            def admit(self, path, query):
                seen.append(self.headers.get("Authorization"))
                return super().admit(path, query)
        other = self.home.parent / "andere"
        port = self.open(server._TlsServer(("127.0.0.1", 0), Thief, other, self.services))
        self.nas.data = {**self.link, "port": port}
        status, got = self.c.json("PUT", "/api/settings", {})
        self.assertEqual((status, seen), (503, []))
        self.assertIn("nicht deine NAS", got["error"])

    def test_who_does_not_identify_himself_is_cut_off(self):
        """Tröpfchenweise weiterreden hilft nicht. Ein gekoppelter Mac behält seine Leitung."""
        with mock.patch.object(server, "PROVE", 0.4):
            loose = ssl._create_unverified_context().wrap_socket(socket.create_connection(("127.0.0.1", self.nas_port), timeout=10))
            self.addCleanup(loose.close)
            mine = self.nas.connect()
            self.addCleanup(mine.close)
            for _ in range(2):
                mine.request("GET", "/api/pulse", headers=self.nas.headers())
                self.assertEqual(mine.getresponse().read()[:1], b"{")
            ended = []

            def drip():     # eigener Faden: OpenSSL merkt sich einen Fehler je Faden und meldete ihn sonst bei der anderen Leitung
                try:
                    for _ in range(200):
                        loose.sendall(b"x")
                        time.sleep(0.02)
                except OSError:
                    ended.append(True)
            t = threading.Thread(target=drip)
            t.start()
            t.join(20)
            self.assertEqual(ended, [True])
            mine.request("GET", "/api/pulse", headers=self.nas.headers())
            self.assertEqual(mine.getresponse().status, 200)

    def test_one_address_cannot_take_every_place(self):
        with mock.patch.object(server, "DEVICE_CONNECTIONS", 4):
            srv = server.make_nas_server(self.home, self.services, 0, "127.0.0.1")
        self.addCleanup(srv.server_close)
        with mock.patch.object(server.ThreadingHTTPServer, "process_request") as let_in, mock.patch.object(srv, "shutdown_request") as sent_away:
            for host in ("192.168.1.9",) * 3 + ("192.168.1.7",) * 2 + ("192.168.1.8", "127.0.0.1"):
                srv.process_request(None, (host, 1))
            self.assertEqual((let_in.call_count, sent_away.call_count), (5, 2))
            with mock.patch.object(server.ThreadingHTTPServer, "process_request_thread"):
                srv.process_request_thread(None, ("192.168.1.9", 1))
            srv.process_request(None, ("192.168.1.8", 1))
            self.assertEqual(let_in.call_count, 5, "vier sind noch da: zwei andere, einer von .9 und der Container selbst")


class RelayTests(RelayBase):
    def test_reads_and_writes_on_the_nas(self):
        self.assertEqual(self.c.json("GET", "/api/v/ablage/note?id=Haus/wiki/dach")[1]["title"], "Das Dach")
        self.assertEqual(self.c.json("PUT", "/api/settings", {"run_minutes": 33})[0], 200)
        self.assertEqual(json.loads((self.home / "settings.json").read_text())["run_minutes"], 33)
        self.assertFalse((self.mac / "settings.json").exists())

    def test_big_file_arrives_unchanged(self):
        data = os.urandom(3_000_000)
        status, got = self.c.json("PUT", "/api/v/ablage/inbox?b=Haus&name=gross.pdf", raw=data)
        self.assertEqual(status, 200, got)
        kept = [p for p in self.root.rglob("*gross*.pdf")]
        self.assertEqual([p.read_bytes() == data for p in kept], [True])

    def test_too_big_is_refused_with_the_reason(self):
        with mock.patch.object(server, "JSON_MAX", 1000):
            status, got = self.c.json("PUT", "/api/settings", raw=b"x" * 5_000_000)
        self.assertEqual((status, got["error"]), (413, "Das ist zu groß."))
        self.assertEqual(self.c.status("GET", "/api/app"), 200)

    def test_window_keeps_one_connection(self):
        line = http.client.HTTPConnection("127.0.0.1", self.c.port, timeout=10)
        head = {"Cookie": f"tb_{self.c.port}={TOKEN}"}
        with mock.patch.object(self.nas, "connect", wraps=self.nas.connect) as connect:
            for path in ("/", "/static/app.js", "/api/app", "/api/pulse"):
                line.request("GET", path, headers=head)
                r = line.getresponse()
                self.assertEqual((r.status, bool(r.read())), (200, True))
            line.request("HEAD", "/static/app.js", headers=head)
            r = line.getresponse()
            self.assertEqual((r.status, r.read(), int(r.getheader("Content-Length")) > 0), (200, b"", True))
            line.request("GET", "/static/app.js", headers={**head, "If-None-Match": r.getheader("ETag")})
            r = line.getresponse()
            self.assertEqual((r.status, r.read()), (304, b""))
        self.assertEqual(connect.call_count, 1)
        line.close()

    def test_nas_hung_up_meanwhile(self):
        """Nach einem Neustart des Containers ist die alte Leitung tot. Das darf auch beim Schreiben niemand merken."""
        line = http.client.HTTPConnection("127.0.0.1", self.c.port, timeout=10)
        head = {"Cookie": f"tb_{self.c.port}={TOKEN}", "X-TheBrain": "1"}
        with mock.patch.object(server.NasHandler, "timeout", 0.2):
            line.request("GET", "/api/pulse", headers=head)
            line.getresponse().read()
            threading.Event().wait(0.5)
            line.request("PUT", "/api/settings", b'{"run_minutes": 44}', head)
            self.assertEqual(line.getresponse().status, 200)
        line.close()

    def test_keys_stay_where_they_belong(self):
        r, data = self.c.ask("GET", "/api/app")
        self.assertNotIn(self.token, data.decode() + str(r.getheaders()))
        self.assertIsNone(r.getheader("Set-Cookie"))
        self.assertEqual(Client(self.c.port, "").status("GET", "/api/app"), 401, "das Fenster braucht seinen Schlüssel weiterhin")


class AtTheMacTests(RelayBase):
    def test_opens_files_from_its_own_drive(self):
        self.same_folder()
        self.assertEqual(self.c.json("POST", "/api/v/ablage/open", {"id": "Haus/wiki/dach"}), (200, {"opened": True}))
        self.assertEqual(self.c.json("POST", "/api/v/ablage/reveal", {"id": "Haus/wiki/dach"}), (200, {"ok": True}))
        self.assertEqual(self.c.json("POST", "/api/v/ablage/reveal", {"brain": "Haus"}), (200, {"ok": True}))
        page = str(self.root / "Haus/wiki/dach.md")
        self.assertEqual(self.opened, [("auf", page), ("zeigen", page), ("zeigen", str(self.root / "Haus"))])
        self.assertEqual(self.c.status("POST", "/api/v/ablage/open", {"id": "gibt/es/nicht"}), 404)

    def test_the_nas_cannot_point_outside_the_folder(self):
        self.same_folder()
        secret = self.root.parent / "geheim.txt"
        secret.write_text("x")
        os.symlink(self.root.parent, self.root / "hinaus")
        for rel in ("../geheim.txt", str(secret), "hinaus/geheim.txt", "..", "hinaus"):
            with mock.patch.object(self.nas, "ask", return_value={"rel": rel, "document": True}):
                self.assertEqual(self.c.status("POST", "/api/v/ablage/open", {"id": "x"}), 404, rel)
        self.assertEqual(self.opened, [])

    def test_the_mac_decides_what_may_be_started(self):
        self.same_folder()
        make_vault(self.root, {"boese.command": "x"})
        with mock.patch.object(self.nas, "ask", return_value={"rel": "boese.command", "document": True}):
            self.c.json("POST", "/api/v/ablage/open", {"path": "x"})
        self.assertEqual([how for how, _ in self.opened], ["zeigen"])

    def test_folder_the_mac_does_not_have(self):
        status, got = self.c.json("POST", "/api/v/ablage/open", {"id": "Haus/wiki/dach"})
        self.assertEqual((status, "Laufwerk" in got["error"]), (409, True))

    def test_new_folder_means_the_same_one_on_the_nas(self):
        self.same_folder()
        make_vault(self.root.parent / "Neu", {"a.md": "# A\n"})
        status, got = self.c.json("POST", "/api/vaults", {"path": str(self.root.parent / "Neu"), "name": "Neu"})
        self.assertEqual(status, 200, got)
        self.assertEqual(config.get_vault(self.home, got["id"]).path, str((self.root.parent / "Neu").resolve()))
        einlesen.reindex(self.home, got["id"])
        self.assertEqual(self.c.status("POST", f"/api/v/{got['id']}/reveal", {"id": "a"}), 200)
        self.assertIn(got["id"], [v.id for v in config.load_registry(self.mac)])
        status, got = self.c.json("POST", "/api/vaults", {"path": "/ganz/woanders"})
        self.assertEqual((status, "compose.yml" in got["error"]), (400, True))

    def test_first_folder_on_an_empty_nas(self):
        """Ohne Umzug kennt noch niemand einen Ordner. Dann gilt, was compose.yml vorgibt."""
        for home in (self.home, self.mac):
            for v in config.load_registry(home):
                config.remove_vault(home, v.id)
        for typed in ("/Volumes/Notizen/Haus", "/brains/Notizen/Haus"):
            with mock.patch.object(config, "add_vault", side_effect=ValueError("nur ein Versuch")) as add:
                self.c.json("POST", "/api/vaults", {"path": typed})
            self.assertEqual(add.call_args.args[1], Path("/brains/Notizen/Haus"))

    def test_state_and_skills_come_from_the_mac(self):
        status, got = self.c.json("GET", "/api/nas")
        self.assertEqual((status, got["an"], got["erreichbar"], got["host"]), (200, True, True, "127.0.0.1"))
        self.assertNotIn(self.token, json.dumps(got))
        self.same_folder()
        self.assertEqual(self.c.status("GET", "/api/skills?v=ablage"), 200)


class PathTests(unittest.TestCase):
    V = staticmethod(lambda i, p: config.VaultConfig(id=i, name=i, path=p))

    def test_same_end_falls_away(self):
        table = leitung.pairs([self.V("a", "/Volumes/AI_OS/Haus"), self.V("b", "/Users/ich/Notizen")],
                              [{"id": "a", "path": "/brains/AI_OS/Haus"}, {"id": "b", "path": "/brains/andere"}, {"id": "c", "path": "/x"}])
        for here, there in (("/Volumes/AI_OS/Neu", "/brains/AI_OS/Neu"), ("/Volumes/AI_OS/Haus/wiki", "/brains/AI_OS/Haus/wiki"),
                            ("/Users/ich/Notizen/x", "/brains/andere/x"), ("/Volumes/AI_OS/Haus", "/brains/AI_OS/Haus"),
                            ("/Users/ich/Anderes", ""), ("/VolumesX/a", ""), ("/Volumes/../etc", "")):
            self.assertEqual(leitung.translate(here, table), there, here)

    def test_umlauts_however_they_are_put_together(self):
        one, two = (unicodedata.normalize(form, "Büro") for form in ("NFC", "NFD"))
        self.assertEqual(leitung.translate(f"/Volumes/{two}/a", [(f"/Volumes/{one}", "/brains/x")]), "/brains/x/a")
        self.assertEqual(leitung.translate(f"/Volumes/{two}", [("/Volumes", "/brains")]), f"/brains/{one}")

    def test_whole_drive(self):
        table = leitung.pairs([self.V("a", "/Volumes/AI_OS")], [{"id": "a", "path": "/brains/AI_OS"}])
        self.assertEqual(leitung.translate("/Volumes/AI_OS/Neu", table), "/brains/AI_OS/Neu")


class GoneTests(RelayBase):
    """Die NAS ist aus. Der Mac hat gestern mitgelesen."""

    def setUp(self):
        super().setUp()
        self.same_folder()
        einlesen.reindex(self.mac, "ablage")
        self.nas.data = {**self.link, "port": 1}
        self.now = 0.0
        self.nas.clock = lambda: self.now

    def test_reading_goes_on(self):
        app = self.c.json("GET", "/api/app")[1]
        self.assertRegex(app["notstand"], r"^\d{4}-\d\d-\d\dT")
        self.assertTrue(self.c.json("GET", "/api/pulse")[1]["notstand"])
        self.assertEqual(self.c.json("GET", "/api/v/ablage/note?id=Haus/wiki/dach")[1]["title"], "Das Dach")
        self.assertTrue(self.c.json("GET", "/api/v/ablage/search?q=Dach")[1])
        self.assertEqual((self.c.status("GET", "/"), self.c.status("PUT", "/api/state", {})), (200, 200))

    def test_changing_waits(self):
        for method, path, body in (("PUT", "/api/settings", {}), ("POST", "/api/v/ablage/index", {}), ("GET", "/api/v/ablage/care", None),
                                   ("POST", "/api/v/ablage/questions", {"question": "x"}), ("POST", "/api/v/ablage/open", {"id": "x"}),
                                   ("PUT", "/api/v/ablage/inbox?b=Haus&name=a.pdf", {"x": "y" * 100000})):
            status, got = self.c.json(method, path, body)
            self.assertEqual((status, got["error"]), (503, vermittler.GONE), path)

    def test_does_not_wait_for_every_single_question(self):
        with mock.patch("http.client.HTTPSConnection.connect", side_effect=TimeoutError) as connect:
            for _ in range(5):
                self.c.status("GET", "/api/pulse")
            self.assertEqual(connect.call_count, 1)
            self.now = 11.0
            self.c.status("GET", "/api/pulse")
            self.assertEqual(connect.call_count, 2)

    def test_comes_back_by_itself(self):
        self.c.status("GET", "/api/app")
        self.nas.data, self.now = self.link, 11.0
        self.assertNotIn("notstand", self.c.json("GET", "/api/app")[1])

    def test_state_says_so(self):
        got = self.c.json("GET", "/api/nas")[1]
        self.assertEqual((got["an"], got["erreichbar"]), (True, False))


class RefusedTests(RelayBase):
    """Die NAS antwortet, lässt diesen Mac aber nicht mehr herein. Der Weg zum Koppeln muss offen bleiben."""

    def setUp(self):
        super().setUp()
        self.same_folder()
        einlesen.reindex(self.mac, "ablage")
        leitung.save(self.mac, self.link)

    def check(self, sentence):
        self.assertEqual((self.c.status("GET", "/"), self.c.status("GET", "/static/app.js")), (200, 200))
        app = self.c.json("GET", "/api/app")[1]
        self.assertEqual(app["nas_grund"], sentence)
        self.assertIn("notstand", app)
        got = self.c.json("GET", "/api/nas")[1]
        self.assertEqual((got["erreichbar"], got["grund"]), (False, sentence))
        self.assertEqual(self.c.json("PUT", "/api/settings", {}), (503, {"error": sentence}))
        with self.assertRaisesRegex(api.ApiError, sentence[:20]):
            leitung.switch(self.mac, True, NOW)
        self.assertEqual(self.c.json("PUT", "/api/nas", {"an": False}), (200, {"an": False, "nas_ruht": False}))

    def test_signed_out(self):
        self.assertNotIn("notstand", self.c.json("GET", "/api/app")[1])
        anschluss.forget_all(self.home)
        self.check(leitung.SIGNED_OUT)

    def test_new_certificate(self):
        self.nas.data = {**self.link, "fingerabdruck": "x" * 43}
        leitung.save(self.mac, self.nas.data)
        self.check(leitung.STRANGER)

    def test_comes_back_after_pairing_again(self):
        anschluss.forget_all(self.home)
        self.c.status("GET", "/api/app")
        self.nas.data = {**self.link, "schluessel": anschluss.pair(self.home, *self.code(), NOW)}
        self.assertNotIn("notstand", self.c.json("GET", "/api/app")[1])
        self.assertEqual(self.nas.refused, "")


class SilenceTests(RelayBase):
    """Stromausfall auf der NAS: Die Leitung steht noch, aber es kommt nichts mehr."""

    def test_waits_only_as_long_as_it_makes_sense(self):
        seen = []

        def patience(method, path):
            handler = vermittler.RelayHandler.__new__(vermittler.RelayHandler)
            handler.command, handler.path = method, path
            return handler._patience()
        for method, path in (("GET", "/api/pulse"), ("GET", "/api/v/a/search?q=x"), ("GET", "/api/runs/x?wait=25"), ("GET", "/api/runs/x?wait=9999"),
                             ("GET", "/api/runs/x?wait=²"), ("POST", "/api/ki/try")):
            seen.append(patience(method, path))
        self.assertEqual(seen, [10, 30, 55, 90, 30, 200])

    def test_window_goes_on_with_its_own_copy(self):
        self.same_folder()
        einlesen.reindex(self.mac, "ablage")
        mute = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(mute.close)
        real, line = self.nas.connect, []

        def connect():      # erst steht die Leitung, dann ist die NAS stumm
            if line:
                raise leitung.Unreachable()
            line.append(real())
            line[0].sock = socket.create_connection(mute.getsockname(), timeout=5)
            return line[0]
        with mock.patch.object(self.nas, "connect", connect), mock.patch.object(vermittler, "QUICK", 0.2):
            self.assertTrue(self.c.json("GET", "/api/pulse")[1]["notstand"])


class FollowTests(RelayBase):
    def test_writes_nothing_into_the_folder(self):
        """INDEX.md schreibt nur die NAS. Was sie nicht einliest, taucht auch am Mac nicht auf."""
        make_vault(self.root, {"Haus/geheim/b.md": "# Tagebuch\n"})
        config.update_vault(self.home, "ablage", {"exclude": ["geheim/"], "comment_dir": "Korrekturen"})
        self.same_folder()
        self.assertIsNone(config.get_vault(self.mac, "ablage").catalog_path)
        config.update_vault(self.mac, "ablage", {"catalog": True})      # so kann es aus der Zeit vor dem Umzug noch stehen
        before = sorted(p.as_posix() for p in self.root.rglob("*"))
        stop = mock.Mock(wait=mock.Mock(side_effect=[False, True]), is_set=lambda: False)
        vermittler.follow(self.mac, self.nas, stop)
        self.assertEqual(sorted(p.as_posix() for p in self.root.rglob("*")), before)
        v = config.get_vault(self.mac, "ablage")
        self.assertEqual((v.exclude, v.comment_dir), (["geheim/"], "Korrekturen"))
        self.assertEqual(self.c.json("GET", "/api/app")[0], 200)
        self.assertNotIn("Tagebuch", str(store.list_notes(api.db_of(self.mac, "ablage"))))

    def test_reads_along_once_a_day(self):
        self.same_folder()
        waits = []

        class Stop:
            def wait(_, seconds):
                waits.append(seconds)
                return len(waits) > 2

            def is_set(_):
                return False
        with mock.patch.object(einlesen, "read_in") as read:
            vermittler.follow(self.mac, self.nas, Stop())
            self.assertEqual(read.call_args_list, [mock.call(self.mac, "ablage", write=False)] * 2)
            waits.clear()
            read.reset_mock()
            self.nas.data = {**self.link, "port": 1}
            vermittler.follow(self.mac, self.nas, Stop())
        self.assertEqual((waits, read.call_count), ([120.0, 3600, 3600], 0))


class SwitchTests(RelayBase):
    def setUp(self):
        super().setUp()
        on_nas(self)
        leitung.save(self.mac, self.link)
        for home in (self.home, self.mac):
            pflege.save_plan(home, "ablage", "Haus", {"an": True, "tag": 6, "zeit": "20:30"}, NOW - timedelta(days=30))

    def due(self, home, now):
        started = []
        pflege.tick(home, lambda: now, lambda *a: started.append(a) or {"id": "x"}, NOW - timedelta(days=9))
        return started

    def test_way_back_leaves_only_one_weekly_run(self):
        now = NOW + timedelta(days=1)
        self.assertEqual(leitung.switch(self.mac, False, now), {"an": False, "nas_ruht": True})
        self.assertFalse(leitung.load(self.mac)["an"])
        self.assertTrue(pflege.resting(self.home))
        self.assertEqual(self.due(self.mac, now + timedelta(minutes=1)), [], "die NAS hat ihn gestern schon erledigt")
        self.assertEqual(self.due(self.mac, now + timedelta(days=7)), [("ablage", "Haus")])

    def test_resting_nas_starts_nothing(self):
        pflege.rest(self.home, True, NOW)
        with mock.patch.object(pflege, "tick") as weekly, mock.patch("thebrain.einarbeiten.tick") as waiting:
            background = server.Background(self.home, self.services)
            background.tick()
            self.assertEqual((weekly.call_count, waiting.call_count), (0, 0))
            leitung.switch(self.mac, True, NOW)
            background.tick()
            self.assertEqual((weekly.call_count, waiting.call_count), (1, 1))

    def test_way_back_works_without_the_nas(self):
        leitung.save(self.mac, {**self.link, "port": 1})
        self.assertEqual(leitung.switch(self.mac, False, NOW), {"an": False, "nas_ruht": False})
        with self.assertRaisesRegex(api.ApiError, "nicht erreichbar"):
            leitung.switch(self.mac, True, NOW)

    def test_rest_is_handed_in_later(self):
        """Beim Umschalten war die NAS aus. Startet sie wieder, soll sie den Wochenlauf nicht noch einmal machen."""
        leitung.save(self.mac, {**self.link, "port": 1})
        leitung.switch(self.mac, False, NOW)
        waits = []

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 2:     # sie ist wieder da
                kept = json.loads((self.mac / "nas.json").read_text())
                (self.mac / "nas.json").write_text(json.dumps({**kept, "port": self.nas_port}))
            return False
        leitung.settle(self.mac, mock.Mock(wait=wait))
        self.assertEqual((waits, pflege.resting(self.home)), ([60, 60], True))
        with mock.patch.object(leitung.Nas, "ask") as ask:
            leitung.settle(self.mac, mock.Mock(wait=wait))
            self.assertEqual(ask.call_count, 0, "einmal reicht")

    def test_rest_is_not_forced_on_a_stranger(self):
        for left in ({**self.link, "an": True}, {**self.link, "an": False}):
            leitung.save(self.mac, left)
            leitung.settle(self.mac, None)
        leitung.save(self.mac, {**self.link, "an": False, "schluessel": "alt", "ruhe_offen": True})
        leitung.settle(self.mac, None)
        self.assertFalse(pflege.resting(self.home))

    def test_waiting_files_are_not_worked_in_twice(self):
        for home in (self.home, self.mac):
            einarbeiten.remember(home, "ablage", "Haus", ["Haus/raw/a.pdf"])
        leitung.switch(self.mac, False, NOW)
        self.assertEqual((len(einarbeiten.waiting(self.home)), len(einarbeiten.waiting(self.mac))), (0, 1))
        leitung.switch(self.mac, True, NOW)
        self.assertEqual(einarbeiten.waiting(self.mac), [])

    def test_not_while_claude_works_here(self):
        with mock.patch.object(runs, "active", return_value=[mock.Mock(slot="arbeit", **{"ai.NAME": "Claude"})]), self.assertRaisesRegex(runs.RunBusy, "Claude arbeitet gerade"):
            leitung.switch(self.mac, True, NOW)

    def test_only_the_nas_can_be_put_to_rest(self):
        with mock.patch.dict("os.environ", {"THEBRAIN_ORT": ""}):
            self.assertEqual(self.c.status("PUT", "/api/care/rest", {"ruht": True}), 400)


# --- Was das Fenster davon zeigt -----------------------------------------------------------------------------------------------
class RelayWindowTests(RelayBase, WindowBase):
    PAGE = "#/einstellungen/nas"

    def test_shows_the_connection(self):
        text = self.window("return text('#tafel');", self.PAGE)
        self.assertIn("Sternbasis läuft auf der NAS", text)
        self.assertIn("Beide auf Version", text)
        with mock.patch.object(leitung, "__version__", "0.9"):
            self.assertIn("Auf dem Mac 0.9, auf der NAS", self.window("return text('#tafel');", self.PAGE))

    def test_older_nas_gets_its_commands(self):
        on_nas(self)
        with mock.patch.object(leitung, "__version__", "9.9.9"):
            text = self.window("return text('#tafel');", self.PAGE)
        self.assertIn("Erneuere jetzt die NAS", text)
        self.assertIn("VERSION=9.9.9", text)

    def test_another_mac_put_the_nas_to_rest(self):
        on_nas(self)
        leitung.save(self.mac, self.link)
        pflege.rest(self.home, True, NOW)
        pflege.save_plan(self.home, "ablage", "Haus", {"an": True, "tag": 6, "zeit": "20:30"}, NOW)
        self.assertIn("startet gerade nichts von allein", self.window("return text('#tafel');", "#/pflege"))
        out = self.window("""const before = text('#tafel');
          press('Wieder von allein arbeiten lassen');
          await quiet();
          await until(() => !text('#tafel').includes('nichts von allein'));
          return before;""", self.PAGE)
        self.assertIn("nichts von allein", out)
        self.assertFalse(pflege.resting(self.home))

    def test_signed_out_mac_finds_the_way_back(self):
        self.same_folder()
        einlesen.reindex(self.mac, "ablage")
        anschluss.forget_all(self.home)
        text = self.window("return [text('#tafel'), $('#tafel details').open];", self.PAGE)
        self.assertIn("lässt diesen Mac nicht herein", text[0])
        self.assertTrue(text[1])
        self.assertIn(leitung.SIGNED_OUT, self.window("return text('#lage');"))

    def test_back_to_the_mac(self):
        on_nas(self)
        leitung.save(self.mac, self.link)
        out = self.window("""press('Wieder auf diesem Mac arbeiten');
          await quiet();
          press('Umschalten', $('dialog'));
          await until(() => told.some((m) => m.cmd === 'restart'));
          return text('#tafel');""", self.PAGE, mac=True)
        self.assertIn("wieder auf diesem Mac", out)
        self.assertEqual((leitung.load(self.mac)["an"], pflege.resting(self.home)), (False, True))

    def test_restart_needs_no_question(self):
        """Claude arbeitet auf der NAS weiter, egal was der Mac tut."""
        on_nas(self)
        self.script({"hang": True})
        self.assertEqual(self.window("""await fetch('/api/v/ablage/care/start', { method: 'POST', headers: { 'X-TheBrain': '1' }, body: JSON.stringify({ brain: 'Haus' }) });
          await beat();
          press('Sternbasis neu starten');
          await quiet();
          return [Boolean($('dialog')), told.some((m) => m.cmd === 'restart')];""", "#/einstellungen/app", mac=True), [False, True])

    def test_nas_goes_away_while_the_window_is_open(self):
        self.same_folder()
        einlesen.reindex(self.mac, "ablage")
        self.nas.clock = lambda: 0.0
        switch = threading.Event()
        real = self.nas.connect

        def connect():
            if switch.is_set():
                raise leitung.Unreachable()
            return real()
        self.nas.connect = connect
        relay = vermittler.RelayHandler._route

        def route(handler, path, query):
            if path == "/api/aus":      # so zieht der Test im Fenster den Stecker
                switch.set()
                handler._hang_up()
                return handler._json(200, {})
            if switch.is_set():
                handler._hang_up()
            return relay(handler, path, query)
        with mock.patch.object(vermittler.RelayHandler, "_route", route):
            out = self.window("""const before = text('#lage');
              await fetch('/api/aus');
              await beat();
              await quiet();
              const seen = [before, text('#lage'), text('#meldung')];
              await goTo('#/seite/Haus/wiki/dach');
              return [...seen, text('#tafel h1')];""")
        self.assertNotIn("nicht erreichbar", out[0])
        self.assertIn("Die NAS ist gerade nicht erreichbar. Du siehst den Stand dieses Macs von", out[1])
        self.assertIn("Lesen und suchen geht weiter", out[2])
        self.assertEqual(out[3], "Das Dach")


@unittest.skipUnless(shutil.which("openssl"), "ohne openssl")
class PairingWindowTests(WindowBase):
    """Der Mac arbeitet noch selbst."""

    def pairing(self, line):
        return self.window(f"""type('#tafel textarea', {json.dumps(line)});
          press('Koppeln');
          await quiet();
          await until(() => told.some((m) => m.cmd === 'restart') || text('#meldung'));
          return [text('#meldung'), text('#tafel'), told.some((m) => m.cmd === 'restart')];""", "#/einstellungen/nas", mac=True)

    def test_says_where_it_works_and_how_to_pair(self):
        """Liegen die Ordner auf der NAS, sieht das leicht nach gekoppelt aus."""
        text, copied = self.window("""press('Befehl kopieren');
          await quiet();
          return [text('#tafel'), told.filter((m) => m.cmd === 'copy').map((m) => m.text)];""", "#/einstellungen/nas", mac=True)
        self.assertLess(text.index("Gerade arbeitet Sternbasis auf diesem Mac"), text.index("Diesen Mac koppeln"))
        self.assertIn("reicht dafür nicht", text)
        self.assertEqual(copied, ["docker exec the-brain python3 -m thebrain koppeln"])
        guide = (Path(__file__).parent.parent / "nas" / "README.md").read_text(encoding="utf-8")
        self.assertIn(copied[0], guide, "App und Anleitung nennen denselben Befehl")

    def test_half_a_line(self):
        self.assertIn("nicht die ganze Zeile", self.pairing("brain-nas:192.168.1.5")[0])

    def test_pairs_and_restarts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        nas = Path(tmp.name)
        config.adopt_vault(nas, "ablage", "Ablage", self.root)
        on_nas(self, CLAUDE_CODE_OAUTH_TOKEN="erfunden")
        services = api.Services(clock=self.clock)
        port = self.open(server.make_nas_server(nas, services, 0, "127.0.0.1"))
        out = self.pairing(anschluss.new_line(nas, self.clock(), "127.0.0.1", port))
        self.assertEqual(out[2], True, out)
        self.assertIn("arbeitet Sternbasis auf der NAS", out[1])
        self.assertTrue(leitung.load(self.home)["an"])


if __name__ == "__main__":
    unittest.main()
