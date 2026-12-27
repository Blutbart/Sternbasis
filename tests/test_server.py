"""Webserver: Schutz, Ausliefern, Rumpf lesen, Zugang für iPhone und iPad, Hintergrundfaden, Start als Programm."""
import errno
import gzip
import http.client
import json
import os
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from tests.helpers import make_vault
from tests.test_api import ApiBase
from thebrain import api, config, einarbeiten, einlesen, geraete, pflege, runs, server

REPO = Path(__file__).resolve().parent.parent
TOKEN = "testtoken-" + "x" * 30
SVG = '<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>'


class Client:
    """Fragt einen Server auf diesem Rechner. secret: Inhalt des Cookies."""

    def __init__(self, port, secret=TOKEN, host=None):
        self.port, self.secret, self.host = port, secret, host or f"127.0.0.1:{port}"

    def ask(self, method, path, body=None, raw=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": self.host}
        if self.secret:
            h["Cookie"] = f"tb_{self.port}={self.secret}"
        if method not in ("GET", "HEAD"):
            h["X-TheBrain"] = "1"
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        c.request(method, path, raw if raw is not None else json.dumps(body).encode() if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def json(self, method, path, body=None, **kw):
        r, data = self.ask(method, path, body, **kw)
        return r.status, json.loads(data)

    def status(self, *args, **kw):
        return self.ask(*args, **kw)[0].status


class ServerBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.c = Client(self.open(server.make_server(self.home, TOKEN, services=self.services)))

    def open(self, srv):
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]


class GuardTests(ServerBase):
    def test_only_with_the_token(self):
        port = self.c.port
        for secret in ("", "falsch"):
            r, data = Client(port, secret).ask("GET", "/api/app")
            self.assertEqual((r.status, data.decode()), (401, "Bitte über die App öffnen."))
            self.assertEqual(Client(port, secret).status("GET", "/"), 401)
            self.assertEqual(Client(port, secret).status("GET", "/static/app.js"), 401)
        for cookie in (f"tb_{port + 1}={TOKEN}", f"tb={TOKEN}", "\x7f;;"):
            self.assertEqual(Client(port, "").status("GET", "/api/app", Cookie=cookie), 401, cookie)

    def test_start_address_sets_the_cookie(self):
        r, _ = Client(self.c.port, "").ask("GET", f"/?t={TOKEN}")
        self.assertEqual((r.status, r.getheader("Location")), (303, "/"))
        self.assertEqual(r.getheader("Set-Cookie"), f"tb_{self.c.port}={TOKEN}; HttpOnly; SameSite=Strict; Path=/")
        self.assertEqual(Client(self.c.port, "").status("GET", "/?t=falsch"), 401)
        self.assertEqual(Client(self.c.port, "", "boese.example").status("GET", f"/?t={TOKEN}"), 403)

    def test_start_place_only_from_the_list(self):
        for place, target in (("eingang", "/#/eingang?klein"), ("//boese.example", "/"), ("", "/")):
            r, _ = Client(self.c.port, "").ask("GET", f"/?t={TOKEN}&h={quote(place)}")
            self.assertEqual(r.getheader("Location"), target)

    def test_foreign_host(self):
        for host in ("evil.example", f"evil.example:{self.c.port}", "127.0.0.1:1", f"127.0.0.1.evil:{self.c.port}"):
            self.assertEqual(Client(self.c.port, host=host).status("GET", "/api/app"), 403, host)
        self.assertEqual(Client(self.c.port, host=f"localhost:{self.c.port}").status("GET", "/api/app"), 200)

    def test_writing_needs_the_header(self):
        self.assertEqual(self.c.status("PUT", "/api/state", {"view": "liste"}, X_TheBrain=""), 403)
        self.assertEqual(self.c.json("PUT", "/api/state", {"view": "liste"})[1]["view"], "liste")

    def test_headers(self):
        for path in ("/", "/api/app", "/gibtsnicht"):
            r, _ = self.c.ask("GET", path)
            csp = r.getheader("Content-Security-Policy")
            for rule in ("default-src 'self'", "script-src 'self'", "frame-ancestors 'none'"):
                self.assertIn(rule, csp, path)
            self.assertEqual((r.getheader("X-Content-Type-Options"), r.getheader("Referrer-Policy")), ("nosniff", "no-referrer"))
        self.assertEqual(self.c.ask("GET", "/api/app")[0].getheader("Cache-Control"), "no-store")


class StartTests(ApiBase):
    def test_does_not_look_up_the_name_of_the_computer(self):
        """Auf manchen Macs dauert diese Frage 35 Sekunden, so lange bliebe das Fenster leer."""
        with mock.patch("socket.getfqdn", side_effect=AssertionError("fragt nach dem Rechnernamen")):
            server.make_server(self.home, TOKEN, services=self.services).server_close()
            server.make_device_server(self.home, self.services, 0, "127.0.0.1").server_close()

    def test_many_requests_at_once_have_to_wait_not_go_away(self):
        """Die Station holt viele Dateien zugleich. Mit der Vorgabe von Python (5) wies macOS die übrigen ab, und statt der Station stand da die Liste."""
        for srv in (server.make_server(self.home, TOKEN, services=self.services), server.make_device_server(self.home, self.services, 0, "127.0.0.1")):
            self.addCleanup(srv.server_close)   # Er lauscht schon, nimmt aber noch nichts an: Alle müssen warten können.
            for _ in range(40):
                self.addCleanup(socket.create_connection(srv.server_address[:2], timeout=2).close)


class NonsenseTests(ServerBase):
    def test_a_request_nobody_can_read(self):
        """Suchprogramme im Heimnetz schicken allerlei. Das gibt eine Zeile im Protokoll und keinen Absturz im Faden."""
        port = self.open(server.make_device_server(self.home, self.services, 0, "127.0.0.1"))
        with mock.patch.object(threading, "excepthook") as crashed, mock.patch.object(socketserver.BaseServer, "handle_error") as failed:
            for raw in (b"QUATSCH\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"\x16\x03\x01\x02\r\n\r\n", b"GET " + b"/" * 70_000 + b"\r\n\r\n"):
                with self.assertLogs("thebrain", "INFO") as said, socket.create_connection(("127.0.0.1", port), timeout=5) as c:
                    c.sendall(raw)
                    self.assertTrue(c.recv(100))
                    while c.recv(4096):
                        pass
                self.assertRegex(said.output[0], "INFO:thebrain:[45]\\d\\d ")
        self.assertFalse(crashed.called or failed.called)


class AnswerTests(ServerBase):
    def test_page_and_head(self):
        r, data = self.c.ask("GET", "/")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"<html", data)
        r, nothing = self.c.ask("HEAD", "/")
        self.assertEqual((r.getheader("Content-Length"), nothing), (str(len(data)), b""))

    def test_unchanged_files_are_not_sent_again(self):
        r, data = self.c.ask("GET", "/static/sternenbasis/station.json")
        self.assertEqual((r.getheader("Content-Type"), r.getheader("Cache-Control")), ("application/json; charset=utf-8", "no-cache"))
        again, nothing = self.c.ask("GET", "/static/sternenbasis/station.json", If_None_Match=r.getheader("ETag"))
        self.assertEqual((again.status, nothing), (304, b""))
        self.assertEqual(self.c.status("GET", "/static/sternenbasis/station.json", If_None_Match='"alt"'), 200)

    def test_model_comes_packed(self):
        r, data = self.c.ask("GET", "/static/sternenbasis/mond.webp")
        self.assertEqual((r.status, r.getheader("Content-Type"), data[8:12]), (200, "image/webp", b"WEBP"))
        r, data = self.c.ask("GET", f"/static/stimme/{next((server.WEB_DIR / 'stimme').glob('*.mp3')).name}")
        self.assertEqual((r.status, r.getheader("Content-Type"), r.getheader("Content-Length")), (200, "audio/mpeg", str(len(data))))
        r, data = self.c.ask("GET", "/static/sternenbasis/station.bin.gz")
        self.assertEqual((r.getheader("Content-Encoding"), r.getheader("Content-Type")), ("gzip", "application/octet-stream"))
        self.assertGreater(len(gzip.decompress(data)), len(data))

    def test_nothing_outside_the_web_folder(self):
        for path in ("/static/../server.py", "/static/%2e%2e%2fserver.py", "/static/", "/static/sternenbasis", "/static/sternenbasis/../../api.py"):
            self.assertEqual(self.c.status("GET", path), 404, path)

    def test_files_of_the_folder(self):
        make_vault(self.root, {"Haus/raw/plan.svg": SVG, "Haus/raw/seite.html": "<script>1</script>", "geheim.txt": "x"})
        einlesen.reindex(self.home, "ablage")
        f = lambda rel: self.c.ask("GET", "/api/v/ablage/file/" + quote(rel))
        r, data = f("Haus/raw/rechnung.pdf")
        self.assertEqual((r.status, data, r.getheader("Content-Type")), (200, b"%PDF-1", "application/pdf"))
        r, _ = f("Haus/raw/plan.svg")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "image/svg+xml"))
        self.assertIn("sandbox", r.getheader("Content-Security-Policy"))
        for rel in ("Haus/raw/seite.html", "Haus/raw/Ein Beleg.docx", "Haus/raw/start.sh"):
            r, _ = f(rel)
            self.assertEqual((r.status, r.getheader("Content-Type")), (200, "application/octet-stream"), rel)
            self.assertIn("attachment", r.getheader("Content-Disposition"))
            self.assertIn("sandbox", r.getheader("Content-Security-Policy"))
        for rel in ("../geheim.txt", "%2e%2e/home/vaults.json", "geheim.txt"):
            self.assertEqual(f(rel)[0].status, 404, rel)

    def test_drive_goes_away_in_the_middle_of_a_file(self):
        """Der Browser erfährt es sofort, statt auf den Rest zu warten."""
        real = open

        def broken(path, *args, **kw):
            f = real(path, *args, **kw)
            if str(path).endswith("rechnung.pdf"):
                f = mock.Mock(wraps=f, read=mock.Mock(side_effect=OSError(errno.EIO, "weg")))
                f.__enter__, f.__exit__ = (lambda s: s), (lambda s, *a: False)
            return f
        with mock.patch.object(server, "open", broken, create=True), self.assertRaises(http.client.IncompleteRead):
            self.c.ask("GET", "/api/v/ablage/file/Haus/raw/rechnung.pdf")

    def test_body(self):
        self.assertEqual(self.c.json("POST", "/api/vaults", raw=b"{kaputt")[0], 400)
        self.assertEqual(self.c.json("PUT", "/api/state", raw=b"[1]")[0], 400)
        self.assertEqual(self.c.json("PUT", "/api/state", raw=b"")[0], 200)
        self.assertEqual(self.c.json("PUT", "/api/state", {}, Content_Length="viel")[0], 400)

    def test_too_big(self):
        status, got = self.c.json("PUT", "/api/state", raw=b"x" * (server.JSON_MAX + 1))
        self.assertEqual((status, got["error"]), (413, "Das ist zu groß."))
        self.assertEqual(self.c.status("GET", "/api/app"), 200)

    def test_file_goes_into_raw_unchanged(self):
        data = b"\x00\xff{" * 1000
        status, got = self.c.json("PUT", "/api/v/ablage/inbox?b=Haus&name=" + quote("Prüfbericht 1.pdf"), raw=data)
        self.assertEqual((status, got["known"]), (200, False))
        self.assertEqual((self.root / got["path"]).read_bytes(), data)

    def test_one_connection_for_several_calls(self):
        c = http.client.HTTPConnection("127.0.0.1", self.c.port, timeout=10)
        self.addCleanup(c.close)
        h = {"Cookie": f"tb_{self.c.port}={TOKEN}", "X-TheBrain": "1"}
        for method, path, body, status in (("PUT", "/api/gibtsnicht", b'{"a": 1}', 404), ("PUT", "/api/state", b"{}", 200),
                                           ("GET", "/api/app", None, 200)):
            c.request(method, path, body, h)
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, status, path)

    def test_bugs_stay_in_the_log(self):
        def boom(call):
            raise KeyError("vault")
        old = list(api.ROUTES)
        self.addCleanup(api.ROUTES.__setitem__, slice(None), old)
        api.route("GET", "/api/kaputt")(boom)
        with self.assertLogs("thebrain", "ERROR") as log:
            status, got = self.c.json("GET", "/api/kaputt")
        self.assertEqual((status, got["error"]), (500, "Interner Fehler. Einzelheiten stehen im Protokoll."))
        self.assertIn("KeyError", log.output[0])


class DeviceServerTests(ServerBase):
    def setUp(self):
        super().setUp()
        self.ports = []

        def open_server(port):
            srv = server.make_device_server(self.home, self.services, 0, "127.0.0.1")
            self.ports.append(self.open(srv))
            return lambda: None
        self.services.devices = geraete.Devices(self.home, self.clock, open_server, names=lambda: ("mein-mac.local", ""))
        self.c.json("PUT", "/api/devices", {"an": True})
        self.host = f"mein-mac.local:{self.ports[0]}"
        self.guest = Client(self.ports[0], "", self.host)

    def pair(self):
        code = self.services.devices.new_code([["ablage", "*"]])["code"]
        status, got = self.guest.json("POST", "/koppeln", {"code": code, "name": "iPhone"})
        self.assertEqual(status, 200)
        return Client(self.ports[0], got["token"], self.host)

    def test_page_is_open_but_nothing_else(self):
        self.assertEqual(self.guest.status("GET", "/"), 200)
        self.assertEqual(self.guest.status("GET", "/static/sternenbasis/station.json"), 200)
        status, got = self.guest.json("GET", "/api/app")
        self.assertEqual((status, got["error"]), (401, "Dieses Gerät ist nicht gekoppelt."))
        self.assertEqual(Client(self.ports[0], TOKEN, self.host).status("GET", "/api/app"), 401, "der Schlüssel des Macs gilt hier nicht")

    def test_wrong_code(self):
        self.services.devices.new_code([["ablage", "*"]])
        status, got = self.guest.json("POST", "/koppeln", {"code": "AAAA-AAAA", "name": "x"})
        self.assertEqual((status, got["error"]), (403, "Der Code stimmt nicht."))
        self.assertEqual(self.guest.status("POST", "/koppeln", {"code": "x"}, X_TheBrain=""), 403)

    def test_reads_and_asks_but_never_changes(self):
        phone = self.pair()
        status, app = phone.json("GET", "/api/app")
        self.assertEqual((status, bool(app["device"])), (200, True))
        self.assertNotIn(str(self.root), json.dumps(app), "der Pfad am Mac geht das Gerät nichts an")
        self.assertEqual(phone.json("GET", "/api/v/ablage/note?id=Haus/wiki/dach")[1]["title"], "Das Dach")
        self.script({"say": "Ja."})
        status, got = phone.json("POST", "/api/v/ablage/questions", {"brain": "Haus", "question": "Dicht?"})
        self.assertEqual(status, 200)
        runs.wait(got["id"], 10)
        status, got = phone.json("PUT", "/api/v/ablage/inbox?b=Haus&name=x.pdf", raw=b"x" * 100)
        self.assertEqual((status, got["error"]), (403, "Das geht nur am Mac."))
        self.assertEqual(phone.status("PUT", "/api/state", {}), 403)

    def test_start_address_for_the_home_screen(self):
        token = self.pair().secret
        r, data = self.guest.ask("GET", f"/?k={token}")
        self.assertEqual(r.status, 200)
        self.assertIn(b"<html", data)
        self.assertEqual(r.getheader("Set-Cookie"),
                         f"tb_{self.ports[0]}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000")
        r, _ = self.guest.ask("GET", "/?k=falsch")
        self.assertEqual((r.status, r.getheader("Set-Cookie")), (200, None))

    def test_blocked_device(self):
        phone = self.pair()
        self.c.json("DELETE", "/api/devices/" + self.services.devices.status()["geraete"][0]["id"])
        self.assertEqual(phone.status("GET", "/api/app"), 401)

    def test_foreign_host_and_foreign_net(self):
        self.assertEqual(Client(self.ports[0], "", f"boese.example:{self.ports[0]}").status("GET", "/"), 403)
        srv = server.make_device_server(self.home, self.services, 0, "127.0.0.1")
        self.addCleanup(srv.server_close)
        self.assertTrue(srv.verify_request(None, ("192.168.1.7", 5000)))
        self.assertFalse(srv.verify_request(None, ("8.8.8.8", 5000)))

    def test_silent_connections_do_not_pile_up(self):
        """Jemand im Netz öffnet Verbindungen und sagt nichts. Die App am Mac darf davon nichts merken."""
        with mock.patch.object(server, "DEVICE_CONNECTIONS", 6):
            port = self.open(server.make_device_server(self.home, self.services, 0, "127.0.0.1"))
        guest = Client(port, "", f"mein-mac.local:{port}")
        silent = [socket.create_connection(("127.0.0.1", port), timeout=5) for _ in range(3)]
        with self.assertRaises(OSError):        # die Hälfte der Plätze ist die Grenze für eine Adresse
            guest.ask("GET", "/")
        silent.pop().close()
        deadline = time.monotonic() + 10
        while True:     # der Platz wird gleich wieder frei
            try:
                self.assertEqual(guest.status("GET", "/"), 200)
                break
            except OSError:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.02)
        for s in silent:
            s.close()

    def test_open_and_close(self):
        close = server.device_opener(self.home, self.services)(0)
        close()
        self.assertEqual([t.name for t in threading.enumerate() if t.name == server.DEVICE_THREAD], [])


class BackgroundTests(ApiBase):
    """Was der Hintergrundfaden alle paar Sekunden tut."""

    def test_starts_the_weekly_run(self):
        pflege.save_plan(self.home, "ablage", "Haus", {"an": True, "tag": 6, "zeit": "20:30"}, self.clock())
        self.script({"answer": {"zusammenfassung": "Gut.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": []}})
        background = server.Background(self.home, self.services)
        background.tick()
        self.assertEqual(runs.list_runs(self.home), [], "noch nicht dran")
        self.clock.forward(minutes=31)
        background.tick()
        self.assertEqual([r["kind"] for r in runs.list_runs(self.home)], ["pflege"])
        runs.wait(runs.list_runs(self.home)[0]["id"], 10)

    def test_works_in_what_was_waiting(self):
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        self.script({"answer": {"zusammenfassung": "Gut.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": []}})
        server.Background(self.home, self.services).tick()
        self.assertEqual([r["kind"] for r in runs.list_runs(self.home)], ["eingang"])
        self.assertEqual(einarbeiten.waiting(self.home), [])
        runs.wait(runs.list_runs(self.home)[0]["id"], 10)

    def test_waits_for_the_drive(self):
        pflege.save_plan(self.home, "ablage", "Haus", {"an": True, "tag": 6, "zeit": "20:30"}, self.clock())
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        background = server.Background(self.home, self.services)
        self.unplug()
        self.clock.forward(minutes=31)
        background.tick()
        self.assertEqual(runs.list_runs(self.home), [])
        self.assertIn("erreichbar", pflege.plan(self.home, "ablage", "Haus", self.clock())["warten"])
        self.assertIn("erreichbar", einarbeiten.waiting(self.home)[0]["grund"])

    def test_catches_up_on_checks(self):
        """Gleich beim ersten Mal und dann jede Minute: Ein Laufwerk kommt irgendwann wieder."""
        background = server.Background(self.home, self.services)
        with mock.patch.object(server.arbeit, "catch_up") as late:
            background.tick()
            background.tick()
            self.assertEqual(late.call_count, 1)
            self.clock.forward(minutes=1)
            background.tick()
            self.assertEqual(late.call_count, 2)

    def test_one_failure_does_not_stop_the_rest(self):
        (self.home / "vaults.json").write_text("{", encoding="utf-8")
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        server.Background(self.home, self.services).tick()


class ProgramTests(unittest.TestCase):
    def serve(self, folder, **env):
        p = subprocess.Popen([sys.executable, "-m", "thebrain", "serve", "--port", "0"], cwd=REPO, text=True, encoding="utf-8",
                             env=dict(os.environ, THEBRAIN_HOME=folder, THEBRAIN_TOKEN=TOKEN, **env),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def end():
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()
        self.addCleanup(end)
        line = p.stdout.readline().strip()
        self.assertRegex(line, r"^THEBRAIN_READY port=\d+$")
        return p, int(line.split("=")[1])

    def test_starts_reads_in_and_ends(self):
        with tempfile.TemporaryDirectory() as t:
            config.add_vault(t, make_vault(Path(t) / "Ablage", {"wiki/start.md": "# Start\n"}))
            p, port = self.serve(t)
            self.assertEqual(Client(port).status("GET", "/api/app"), 200)
            p.terminate()
            self.assertEqual(p.wait(timeout=20), 0)
            self.assertTrue((Path(t) / "logs" / "core.log").exists())

    def test_ends_when_the_app_is_gone(self):
        # THEBRAIN_PARENT_PID gehört nicht zum echten Elternprozess: wie nach einem harten Beenden der App
        with tempfile.TemporaryDirectory() as t:
            p, _ = self.serve(t, THEBRAIN_PARENT_PID=str(os.getpid() + 999999))
            self.assertEqual(p.wait(timeout=30), 0)

    def test_parent(self):
        seq, calls = iter([4711, 4711, 4711, 1]), []
        server.watch_parent(4711, lambda: calls.append("stop"), getppid=lambda: next(seq), sleep=calls.append)
        self.assertEqual(calls, [1.0, 1.0, 1.0, "stop"])
        self.assertEqual(server.parent_pid({"THEBRAIN_PARENT_PID": "123"}), 123)
        for bad in ("", "abc", "1", "-5"):
            self.assertIsNone(server.parent_pid({"THEBRAIN_PARENT_PID": bad}))
        self.assertIsNone(server.parent_pid({}))


class LogTests(unittest.TestCase):
    def test_log_does_not_grow_for_months(self):
        with tempfile.TemporaryDirectory() as t:
            before, level, passes_on = server.log.handlers[:], server.log.level, server.log.propagate
            server.setup_log(Path(t))
            for _ in range(3000):
                server.log.info("x" * 1000)
            server.log.handlers[0].close()
            server.log.handlers[:], server.log.propagate = before, passes_on
            server.log.setLevel(level)
            self.assertLess(sum(f.stat().st_size for f in (Path(t) / "logs").iterdir()), 2.1 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
