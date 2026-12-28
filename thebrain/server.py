"""Webserver: liefert die Oberfläche und die Schnittstelle (api.py). Nur hier geht es um HTTP.

Am Mac hört er allein auf 127.0.0.1 und nur auf den Schlüssel, den die App beim Start vergibt. Für iPhone und iPad gibt
es einen zweiten im Heimnetz, ab Werk aus (geraete.py). Er kennt nur Wege, die lesen oder eine Frage stellen. Auf der NAS
tritt an die Stelle des ersten ein verschlüsselter Anschluss für die Mac-App (anschluss.py).
"""
import hmac
import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from datetime import timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, quote, unquote

# api_app und api_arbeit melden ihre Adressen beim Laden an.
from . import __version__, anschluss, api, api_app, api_arbeit, arbeit, codex, config, einarbeiten, einlesen, geraete, ki, laden, leitung, pflege, runs, trash, watch

WEB_DIR = Path(__file__).resolve().parent / "web"
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
FILE_CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"   # Dateien aus dem Ordner führen nichts aus
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp",
                ".mp3": "audio/mpeg"}
CATCH_UP_EVERY = timedelta(minutes=1)
START_PLACES = {"eingang": "/#/eingang?klein"}   # wohin die App nach der Anmeldung springen darf
JSON_MAX = 1024 * 1024
SKIP_MAX = 400 * 1024 * 1024   # Ein zu großer Rumpf wird bis hierhin verworfen, damit die Meldung noch ankommt
DEVICE_THREAD = "thebrain-geraete"
DEVICE_CONNECTIONS = 60     # so viele Verbindungen hält ein Anschluss im Heimnetz höchstens offen, die Hälfte je Adresse
HANDSHAKE = 10      # Sekunden Stille, während die Verschlüsselung entsteht
PROVE = 20          # Sekunden, dann muss sich ein Mac ausgewiesen haben
ALIVE = "/lebt"     # fragt der Container selbst, um zu sehen, ob der Kern antwortet

log = logging.getLogger("thebrain")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    allow_reuse_port = False
    request_queue_size = 128    # Die Station holt viele Dateien zugleich. Python lässt nur 5 warten, macOS weist weitere sofort ab.

    def __init__(self, address, handler, home, services: api.Services, token: str = ""):
        super().__init__(address, handler)
        self.home, self.services, self.token = Path(home), services, token

    def server_bind(self):
        # HTTPServer fragt hier nach dem Namen des Rechners. Das hält manche Macs eine halbe Minute auf, und hier braucht ihn niemand.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def proven(self, client_address) -> None:
        """Diese Verbindung hat sich ausgewiesen."""

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionError, TimeoutError)):      # die Gegenseite ist weg, das kommt jeden Tag vor
            return log.info("Verbindung abgebrochen: %s", error)
        log.info("Verbindung abgebrochen\n%s", traceback.format_exc())


class _DeviceServer(_Server):
    always = ""                  # diese Adresse kommt immer durch
    allow_reuse_address = True   # sonst ist der feste Anschluss nach einem Neustart kurz belegt

    def __init__(self, *args):
        super().__init__(*args)
        self.room = DEVICE_CONNECTIONS
        self.counting, self.open = threading.Lock(), Counter()      # Adresse → offene Verbindungen

    def verify_request(self, request, client_address):
        return geraete.is_near(client_address[0])

    def process_request(self, request, client_address):
        host = client_address[0]
        with self.counting:     # sonst gehen die offenen Dateien aus
            free = host == self.always or (self.open.total() < self.room and self.open[host] < self.room // 2)
            self.open[host] += free
        return super().process_request(request, client_address) if free else self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.counting:
                self.open[client_address[0]] -= 1
                self.open += Counter()      # vergisst Adressen ohne Verbindung


class _TlsServer(_DeviceServer):
    """Auf der NAS, für die Mac-App. Der Container selbst fragt von innen, ob der Kern lebt (lebt.py)."""
    always = "127.0.0.1"

    def __init__(self, address, handler, home, services: api.Services):
        self.tls, self.limits = anschluss.context(home), {}     # Adresse und Port → Uhr, die eine Verbindung ohne Ausweis trennt
        super().__init__(address, handler, home, services)

    def finish_request(self, request, client_address):
        """Läuft im Faden dieser Verbindung. Wer nur dasteht und schweigt, hält also niemanden auf. Wer sich in PROVE Sekunden
        nicht ausweist, wird getrennt, auch wenn er tröpfchenweise weiterredet."""
        request.settimeout(HANDSHAKE)
        line = socket.socket(fileno=os.dup(request.fileno()))       # wrap_socket nimmt request die Leitung weg
        limit = self.limits[client_address] = threading.Timer(PROVE, _cut, (line,))
        limit.daemon = True
        limit.start()
        try:
            try:
                safe = self.tls.wrap_socket(request, server_side=True)
            except (OSError, ValueError) as e:
                return log.info("Verbindung ohne passende Verschlüsselung: %s", e)
            with safe:      # sonst bliebe die Leitung offen, wenn eine Datei mittendrin abbricht, und der Mac wartet ewig
                super().finish_request(safe, client_address)
        finally:
            self.proven(client_address)
            line.close()

    def proven(self, client_address) -> None:
        limit = self.limits.pop(client_address, None)
        if limit:
            limit.cancel()


def _cut(line: socket.socket) -> None:
    try:
        line.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Handler(BaseHTTPRequestHandler):
    """Gemeinsames: Zugang prüfen (admit), Rumpf lesen, Weg suchen, antworten."""
    server_version, sys_version, protocol_version = "TheBrain", "", "HTTP/1.1"
    timeout = 75       # Sekunden Stille, dann endet eine Verbindung
    device = ""        # Kennung des Geräts, leer am Mac
    trusted = False    # Zugang geprüft
    unread = 0         # Bytes des Rumpfs, die noch in der Leitung stehen

    def log_message(self, fmt, *args):
        pass

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400:   # ohne das hinter dem „?“, dort kann ein Schlüssel stehen
            # Eine unlesbare Anfrage hat noch keinen Weg.
            log.info("%s %s %s", code, getattr(self, "command", None) or "-", getattr(self, "path", "").partition("?")[0][:200])

    # --- Ausgabe
    def _head(self, status: int, ctype: str = "", length=None, extra=None, csp: str = CSP) -> None:
        self.send_response(status)
        if ctype:
            self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _send(self, status: int, body: bytes, ctype: str, extra=None) -> None:
        self._head(status, ctype, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def _static(self, name: str, extra=None) -> None:
        """Eine Datei der Oberfläche. Was der Browser schon hat, kommt nicht noch einmal."""
        p = next((f for f in WEB_DIR.rglob("*") if f.is_file() and f.relative_to(WEB_DIR).as_posix() == name), None)
        if p is None:
            raise api.ApiError(404, "Nicht gefunden.")
        st = p.stat()
        headers = {"Cache-Control": "no-cache", "ETag": f'"{__version__}-{st.st_size}-{st.st_mtime_ns}"', **(extra or {})}
        if self.headers.get("If-None-Match") == headers["ETag"]:
            return self._head(304, extra=headers)
        if p.suffix == ".gz":
            headers["Content-Encoding"] = "gzip"
        return self._send(200, p.read_bytes(), STATIC_TYPES.get(p.suffix, api.DOWNLOAD), headers)

    def _file(self, f: api.File) -> None:
        """Eine Datei aus dem Ordner. Was der Browser nicht gefahrlos zeigen kann, lädt er nur herunter."""
        extra = {"Cache-Control": "no-cache"}
        if f.ctype == api.DOWNLOAD:
            extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(f.path.name, safe='')}"
        with open(f.path, "rb") as source:
            left = os.fstat(source.fileno()).st_size
            self._head(200, f.ctype, left, extra, CSP if f.ctype == "application/pdf" else FILE_CSP)
            while left and self.command != "HEAD":
                try:
                    chunk = source.read(min(left, 256 * 1024))
                except OSError:
                    chunk = b""
                if not chunk:   # kürzer geworden, oder das Laufwerk ist weg
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # --- Rumpf
    def _measure(self) -> None:
        length = self.headers.get("Content-Length", "0")
        if not (length.isascii() and length.isdigit()) or "Transfer-Encoding" in self.headers:
            self.close_connection = True
            raise api.ApiError(400, "Ungültige Anfrage.")
        self.unread = int(length)

    def _read(self, limit: int) -> bytes:
        if self.unread > limit:
            raise api.ApiError(413, "Das ist zu groß.")
        data = self.rfile.read(self.unread)
        if len(data) < self.unread:
            raise ConnectionError("Der Rumpf ist unvollständig.")
        self.unread = 0
        return data

    def _skip(self) -> None:
        """Verwirft, was vom Rumpf noch kommt. Danach geht die Verbindung sauber weiter."""
        if self.unread > (SKIP_MAX if self.trusted else JSON_MAX):
            self.close_connection = True
            return
        while self.unread:
            chunk = self.rfile.read(min(self.unread, 256 * 1024))
            if not chunk:
                self.close_connection = True
                return
            self.unread -= len(chunk)

    # --- Zugang
    def _pair(self, pair) -> None:
        """Tauscht einen Einmal-Code gegen einen Schlüssel: pair(Code, Name)."""
        try:
            given = json.loads(self._read(JSON_MAX) or b"{}")
            token = pair(given.get("code"), given.get("name"))
        except geraete.PairingError as e:
            raise api.ApiError(403, str(e)) from None
        except (ValueError, AttributeError):
            raise api.ApiError(400, "Ungültige Anfrage.") from None
        self._json(200, {"token": token})

    def cookie_name(self) -> str:
        # Mit dem Anschluss im Namen überschreiben sich zwei laufende Kerne nicht gegenseitig.
        return f"tb_{self.server.server_address[1]}"

    def cookie(self) -> str:
        try:
            found = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name())
        except CookieError:
            return ""
        return found.value if found is not None else ""

    def page(self, path: str) -> bool:
        return self.command in ("GET", "HEAD") and (path == "/" or path.startswith("/static/"))

    def check_header(self) -> None:
        """Eine fremde Webseite kann diesen Kopf nicht mitschicken."""
        if self.command not in ("GET", "HEAD") and self.headers.get("X-TheBrain") != "1":
            raise api.ApiError(403, "Zugriff verweigert.")

    def admit(self, path: str, query: dict) -> bool:
        """True: weiter mit dem Weg. False: Die Antwort ist schon gesendet."""
        raise NotImplementedError

    # --- Verteilen
    def _answer(self) -> None:
        self.device, self.trusted, self.unread = "", False, 0
        try:
            self._measure()
            path, _, query = self.path.partition("?")
            query = parse_qs(query)
            if self.admit(path, query):
                self.trusted = True
                self.server.proven(self.client_address)
                self._route(path, query)
        except api.ApiError as e:
            self._json(e.status, {**e.more, "error": e.message})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return
        except Exception:  # noqa: BLE001 – ein Fehler betrifft nur diese eine Anfrage
            log.error("Fehler bei %s %s\n%s", self.command, self.path.partition("?")[0][:200], traceback.format_exc())
            self._json(500, {"error": "Interner Fehler. Einzelheiten stehen im Protokoll."})
        self._skip()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _answer

    def _route(self, path: str, query: dict) -> None:
        if self.page(path):
            return self._static("index.html" if path == "/" else unquote(path[len("/static/"):]))
        method, body, raw = "GET" if self.command == "HEAD" else self.command, None, b""
        way, _ = api.find(method, path, self.device)
        if method != "GET":
            data = self._read(way.raw or JSON_MAX)
            if way.raw:
                raw = data
            elif data:
                try:
                    body = json.loads(data)
                except ValueError:
                    raise api.ApiError(400, "Ungültige Anfrage.") from None
        found = api.handle(self.server.home, self.server.services, method, path, query, body, raw, self.device)
        return self._file(found) if isinstance(found, api.File) else self._json(200, found)


class MacHandler(_Handler):
    def admit(self, path: str, query: dict) -> bool:
        port, same = self.server.server_address[1], lambda given: hmac.compare_digest(given.encode(), self.server.token.encode())
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise api.ApiError(403, "Zugriff verweigert.")
        if self.command == "GET" and path == "/" and "t" in query and same(query["t"][0]):
            self._send(303, b"", "text/plain", {
                "Location": START_PLACES.get(query.get("h", [""])[0], "/"), "Cache-Control": "no-store",
                "Set-Cookie": f"{self.cookie_name()}={self.server.token}; HttpOnly; SameSite=Strict; Path=/"})
            return False
        if not same(self.cookie()):
            self._send(401, "Bitte über die App öffnen.".encode("utf-8"), "text/plain; charset=utf-8", {"Cache-Control": "no-store"})
            return False
        self.check_header()
        return True


class DeviceHandler(_Handler):
    def admit(self, path: str, query: dict) -> bool:
        if not geraete.host_ok(self.headers.get("Host", ""), self.server.server_address[1]):
            raise api.ApiError(403, "Zugriff verweigert.")
        devices, key = self.server.services.devices, query.get("k", [""])[0]
        if self.command == "GET" and path == "/" and devices.check(key):
            # Ohne Weiterleitung: Der Home-Bildschirm merkt sich diese Adresse, denn sein Fenster hat eigene Cookies.
            self._static("index.html", {"Set-Cookie": f"{self.cookie_name()}={key}; HttpOnly; SameSite=Strict; Path=/; "
                                                      "Max-Age=31536000"})
            return False
        if self.page(path):
            return True   # Die Oberfläche selbst ist nicht geheim, erst die Schnittstelle liefert Inhalte.
        self.check_header()
        if (self.command, path) == ("POST", "/koppeln"):
            self._pair(devices.pair)
            return False
        self.device = devices.check(self.cookie())
        if not self.device:
            raise api.ApiError(401, "Dieses Gerät ist nicht gekoppelt.")
        return True


class NasHandler(_Handler):
    """Alle Wege wie am Mac selbst. Statt eines Cookies weist sich der Mac mit seinem Schlüssel im Kopf aus. So kann keine
    Webseite, die in irgendeinem Browser offen ist, diesen Anschluss benutzen."""

    def admit(self, path: str, query: dict) -> bool:
        home = self.server.home
        if self.command == "GET" and path == ALIVE:
            self._send(200, b"ja", "text/plain; charset=utf-8")
            return False
        self.check_header()
        if (self.command, path) == ("POST", "/koppeln"):
            self._pair(lambda code, name: anschluss.pair(home, code, name, self.server.services.clock()))
            return False
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        if kind != "Bearer" or not anschluss.known(home, token):
            raise api.ApiError(401, "Dieser Mac ist nicht (mehr) mit der NAS gekoppelt.")
        return True


def make_server(home, token: str, port: int = 0, services=None) -> _Server:
    return _Server(("127.0.0.1", port), MacHandler, home, services or api.Services(), token)


def make_device_server(home, services: api.Services, port: int, address: str = "0.0.0.0") -> _DeviceServer:
    return _DeviceServer((address, port), DeviceHandler, home, services)


def make_nas_server(home, services: api.Services, port: int = anschluss.PORT, address: str = "0.0.0.0") -> _TlsServer:
    return _TlsServer((address, port), NasHandler, home, services)


def device_opener(home, services: api.Services):
    """Öffnet auf Wunsch den Webserver für iPhone und iPad. Geliefert wird die Funktion, die ihn wieder schließt."""
    def open_server(port: int):
        server = make_device_server(home, services, port)
        thread = threading.Thread(target=server.serve_forever, daemon=True, name=DEVICE_THREAD)
        thread.start()

        def close():
            server.shutdown()
            server.server_close()
            thread.join(5)
        return close
    return open_server


# --- Von allein ---------------------------------------------------------------------------------------------------
class Background:
    """Zeitgrenzen der Läufe, offene Prüfungen, der Wochenlauf und Dateien, die auf die KI warten."""

    def __init__(self, home, services: api.Services):
        self.home, self.clock, self.opened = Path(home), services.clock, services.clock()
        codex.end_old(home)
        self.late = self.opened     # ab dann wird wieder geschaut, ob etwas nachzuholen ist

    def _folder(self, vid: str) -> config.VaultConfig:
        v = config.get_vault(self.home, vid)
        if not einlesen.reachable(v.path):
            raise FileNotFoundError(api.NO_DRIVE)
        return v

    def _care(self, vid: str, brain: str) -> dict:
        return api_arbeit.start_care(self.home, self.clock, self._folder(vid), brain)

    def _inbox(self, vid: str, brain: str, paths: list):
        return einarbeiten.request(self.home, self.clock, self._folder(vid), brain, paths,
                                   reindex=lambda i: einlesen.reindex(self.home, i))["run"]

    def _catch_up(self) -> None:
        if self.clock() >= self.late:
            self.late = self.clock() + CATCH_UP_EVERY
            arbeit.catch_up(self.home, self.clock, lambda i: einlesen.reindex(self.home, i))

    def tick(self) -> None:
        alone = (lambda: einarbeiten.tick(self.home, self.clock, self._inbox),
                 lambda: pflege.tick(self.home, self.clock, self._care, self.opened))
        for job in (runs.tick, self._catch_up, *(() if pflege.resting(self.home) else alone)):
            try:
                job()
            except Exception:  # noqa: BLE001 – der Faden läuft weiter
                log.exception("Fehler im Hintergrund")

    def run(self, stop: threading.Event, every: float = 5.0) -> None:
        while not stop.wait(every):
            self.tick()


def _follow_files(home, stop: threading.Event) -> None:
    """Liest beim Start alles ein und danach, was sich ändert."""
    watch.follow(home, lambda vid: einlesen.read_in(home, vid), lambda vid: einlesen.known(home, vid), stop)


# --- Rund um das Programm --------------------------------------------------------------------------------------------
def _open(*args) -> None:
    if not os.path.isabs(args[-1]):   # sonst könnte „open“ den Pfad als Schalter lesen
        raise OSError("Pfad ist nicht absolut")
    subprocess.run(["open", *args], check=False, timeout=30, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def open_with_default_app(path: str) -> None:
    _open(path)


def reveal_in_finder(path: str) -> None:
    _open("-R", path)


def parent_pid(env) -> "int | None":
    """Kennung der App, die den Kern gestartet hat (THEBRAIN_PARENT_PID), sonst None."""
    try:
        pid = int(env.get("THEBRAIN_PARENT_PID", ""))
    except ValueError:
        return None
    return pid if pid > 1 else None


def watch_parent(pid: int, stop, getppid=os.getppid, sleep=time.sleep) -> None:
    """Beendet den Kern, sobald die App weg ist (hart beendet oder abgestürzt). Dann hängt der Kern an launchd
    und os.getppid() liefert eine andere Kennung."""
    while getppid() == pid:
        sleep(1.0)
    log.info("Die App (%s) ist beendet, der Kern beendet sich auch.", pid)
    stop()


def setup_log(home: Path) -> None:
    f = home / "logs" / "core.log"
    f.parent.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(f, maxBytes=1024 * 1024, backupCount=1, encoding="utf-8")     # Ein Kern auf der NAS läuft monatelang.
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.handlers[:] = [h]
    log.setLevel(logging.INFO)
    log.propagate = False


def run(home, server: _Server, services: api.Services, jobs: tuple) -> int:
    """Läuft, bis das Programm beendet wird. jobs: was nebenher geschieht, jeweils mit einem Ereignis fürs Ende."""
    done = threading.Event()

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    parent = parent_pid(os.environ)
    if parent:
        threading.Thread(target=watch_parent, args=(parent, stop), daemon=True).start()
    if services.devices:
        services.devices.start()
    for job in jobs:
        threading.Thread(target=job, args=(done,), daemon=True).start()
    try:
        server.serve_forever()
    finally:
        done.set()
        if services.devices:
            services.devices.stop()
        ki.sign_in.stop()
        runs.stop_all()
        server.server_close()
        log.info("Server beendet")
    return 0


def own_jobs(home, services: api.Services) -> tuple:
    """Was ein Kern nebenher tut, der selbst arbeitet: Dateien beobachten, Läufe starten, die Programme der KIs bereithalten."""
    return (lambda done: _follow_files(home, done), lambda done: Background(home, services).run(done),
            *(lambda done, own=own: laden.keep(home, done, lambda: own if own in ki.programs(home) else None)
              for own in (laden.CLAUDE, laden.CODEX)))


def serve(home, port: int = 0, token: "str | None" = None, open_browser: bool = False) -> int:
    """Der Kern am Mac. Läuft Sternbasis auf der NAS, vermittelt er nur."""
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    setup_log(home)
    given = token or os.environ.get("THEBRAIN_TOKEN") or ""
    token = given or secrets.token_urlsafe(32)
    services = api.Services(opener=open_with_default_app, revealer=reveal_in_finder, trash=trash.helper_runner())
    link = leitung.load(home)
    if link and link["an"]:
        from . import vermittler
        nas = leitung.Nas(link)
        server, jobs = vermittler.make_server(home, token, nas, port, services), (lambda done: vermittler.follow(home, nas, done),)
    else:
        services.devices = geraete.Devices(home, services.clock, device_opener(home, services))
        server = make_server(home, token, port, services)
        jobs = (*own_jobs(home, services), lambda done: leitung.settle(home, done))
    real_port = server.server_address[1]
    print(f"THEBRAIN_READY port={real_port}", flush=True)
    url = f"http://127.0.0.1:{real_port}/?t={token}"
    if not given:
        print(f"Im Browser öffnen: {url}", flush=True)
    log.info("Version %s, Server auf Anschluss %s%s", __version__, real_port, ", vermittelt zur NAS" if services.nas else "")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    return run(home, server, services, jobs)
