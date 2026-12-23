"""Der Kern in der Mac-App, wenn Sternbasis auf der NAS läuft: Er reicht jede Frage des Fensters verschlüsselt an die NAS weiter.

Für das Fenster ändert sich nichts, es spricht weiter nur mit 127.0.0.1. Am Mac bleibt, was nur dort geht: Dateien öffnen
und im Finder zeigen, die Liste der Skills, der Hinweis auf eine neue Mac-App und der Schalter für die NAS selbst.
Ist die NAS nicht zu erreichen, zeigt der Mac seinen eigenen letzten Stand. Lesen und suchen geht dann, ändern nicht.
"""
import http.client
import json
import logging
import select
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote

from . import api, config, einlesen, server
from .leitung import ANSWER, SIGNED_OUT, Nas, Unreachable, adopt, translate

log = logging.getLogger("thebrain")
IDLE = 40           # So viele Sekunden unbenutzt, dann lieber eine neue Verbindung. Die NAS schließt nach 75.
QUICK = 10          # Sekunden, bis der Puls als verloren gilt. Er kommt alle paar Sekunden und braucht auf der NAS fast nichts.
READ = 30           # Sekunden für alles, was nur liest. So viel Zeit braucht eine Festplatte, die erst anlaufen muss.
REFRESH = 24 * 3600     # so oft liest der Mac für den Fall mit, dass die NAS ausfällt
PIECE = 256 * 1024
GONE = "Die NAS ist gerade nicht erreichbar. Lesen und suchen geht, ändern erst wieder, wenn sie da ist."
PASS_ON = ("content-type", "if-none-match", "x-thebrain")      # Köpfe des Fensters, die die NAS sehen darf
KEEP_BACK = ("connection", "keep-alive", "server", "date", "transfer-encoding", "set-cookie", "content-length")


# --- Weiterreichen ------------------------------------------------------------------------------------------------------------
class RelayHandler(server.MacHandler):
    """Prüft den Zugang des Fensters wie immer und reicht die Frage dann weiter."""
    line, used = None, 0.0

    def finish(self):
        self._hang_up()
        super().finish()

    def _hang_up(self) -> None:
        line, self.line = self.line, None
        if line:
            line.close()

    def _route(self, path: str, query: dict) -> None:
        method = "GET" if self.command == "HEAD" else self.command
        if path.startswith("/api/nas") or path in ("/api/update", "/api/skills"):
            if path == "/api/skills":
                self._know(query.get("v", [""])[0])
            return super()._route(path, query)
        parts = path.split("/")
        if method == "POST" and len(parts) == 5 and parts[2] == "v" and parts[4] in ("open", "reveal"):
            return self._open(unquote(parts[3]), parts[4])
        try:
            if method == "POST" and path in ("/api/vaults", "/api/brains/preview"):
                return self._forward(self._translated())
            return self._forward()
        except Unreachable:
            if self.page(path) or (method, path) == ("PUT", "/api/state") or (method == "GET" and api.find(method, path)[0].device):
                return super()._route(path, query)
            raise api.ApiError(503, self.server.nas.refused or GONE) from None

    # --- Der einfache Fall: alles durchreichen
    def _pieces(self):
        """Der Rumpf stückweise, damit eine große Datei nicht erst ganz im Speicher landet."""
        while self.unread:
            piece = self.rfile.read(min(self.unread, PIECE))
            if not piece:
                raise ConnectionResetError("Das Fenster hat mittendrin abgebrochen.")
            self.unread -= len(piece)
            yield piece

    def _patience(self) -> int:
        """Fällt die NAS mitten im Betrieb aus, kommt keine Absage, sondern Stille. Darauf soll das Fenster nicht lange warten."""
        if self.command not in ("GET", "HEAD"):
            return ANSWER
        path, _, query = self.path.partition("?")
        asked = parse_qs(query).get("wait", ["0"])[0]       # „antworte erst, wenn sich etwas tut“
        return QUICK if path == "/api/pulse" else READ + (min(int(asked), 60) if asked.isdecimal() else 0)

    def _send_on(self, body, length: int):
        """Schickt die Frage und wartet auf die Antwort. Eine zweite Chance gibt es nur, wo Wiederholen nichts anrichtet."""
        head = {k: v for k, v in self.headers.items() if k.lower() in PASS_ON} | self.server.nas.headers()
        if length or self.command not in ("GET", "HEAD"):
            head["Content-Length"] = str(length)
        if self.line and (not 0 <= time.time() - self.used <= IDLE or select.select([self.line.sock], [], [], 0)[0]):
            self._hang_up()     # Kommt etwas, obwohl niemand gefragt hat, hat die NAS aufgelegt.
        while True:
            fresh = self.line is None
            self.line = self.line or self.server.nas.connect()
            try:
                self.line.sock.settimeout(self._patience())
                self.line.request(self.command, self.path, body, head)
                return self.line.getresponse()
            except (OSError, http.client.HTTPException) as e:
                answer = self._last_words()
                if answer:
                    return answer
                self._hang_up()
                if fresh or self.command not in ("GET", "HEAD"):
                    log.info("NAS: Verbindung abgebrochen: %s", type(e).__name__)
                    raise Unreachable() from None

    def _last_words(self):
        """Lehnt die NAS eine Datei ab, bevor sie ganz da ist, steht der Grund oft noch in der Leitung."""
        if self.command in ("GET", "HEAD") or self.line is None or self.line.sock is None:
            return None
        try:
            self.line.sock.settimeout(2)
            return self.line.getresponse()
        except (OSError, http.client.HTTPException):
            return None

    def _forward(self, body: "bytes | None" = None) -> None:
        length = self.unread if body is None else len(body)
        answer = self._send_on(self._pieces() if body is None and length else body or None, length)
        if answer.status == 401:
            self._hang_up()
            raise self.server.nas.no_entry(SIGNED_OUT)
        self.server.nas.refused = ""
        given = answer.getheader("Content-Length")
        left = int(given) if given and given.isdigit() else 0
        self.send_response(answer.status)
        for name, value in answer.getheaders():
            if name.lower() not in KEEP_BACK:
                self.send_header(name, value)
        if given is not None:
            self.send_header("Content-Length", str(left))
        if answer.will_close:       # mitten im Rumpf abgelehnt
            self.close_connection = True
        self.end_headers()
        left = 0 if self.command == "HEAD" else left
        while left:
            try:
                piece = answer.read(min(left, PIECE))
            except (OSError, http.client.HTTPException):
                piece = b""
            if not piece:       # die NAS brach ab: Das Fenster soll das merken und nicht auf den Rest warten
                self.close_connection = True
                break
            self.wfile.write(piece)
            left -= len(piece)
        self.used = time.time()     # nicht monotonic: Das steht am Mac still, solange er schläft
        if not left:
            answer.read()       # erst danach nimmt die Leitung die nächste Frage an
        if left or answer.will_close or answer.status >= 400:
            self._hang_up()

    # --- Was der Mac dazutut
    def _json_body(self) -> dict:
        try:
            body = json.loads(self._read(server.JSON_MAX) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise api.ApiError(400, "Ungültige Anfrage.")
        return body

    def _translated(self) -> bytes:
        """Wer am Mac einen Ordner auswählt, meint denselben auf der NAS."""
        body = self._json_body()
        chosen = body.get("path")
        if isinstance(chosen, str) and chosen.strip():
            place, table = str(Path(chosen.strip()).expanduser()), adopt(self.server.home, self.server.nas)
            body["path"] = translate(place, table) or (place if place.startswith("/brains/") else "")
            if not body["path"]:
                raise api.ApiError(400, "Diesen Ordner kennt die NAS nicht. Trag ihn dort zuerst in der Datei compose.yml ein, "
                                        "die Anleitung steht in der Hilfe.")
        return json.dumps(body, ensure_ascii=False).encode("utf-8")

    def _know(self, vid: str) -> None:
        """Sorgt dafür, dass dieser Mac den Ordner auch kennt."""
        if vid not in {v.id for v in config.load_registry(self.server.home)}:
            try:
                adopt(self.server.home, self.server.nas)
            except Unreachable:
                pass

    def _open(self, vid: str, how: str) -> None:
        """Die NAS weiß, welche Datei gemeint ist. Geöffnet wird sie hier, über das Laufwerk des Macs."""
        body, services = self._json_body(), self.server.services
        try:
            found = self.server.nas.ask("POST", f"/api/v/{vid}/where", body)
        except Unreachable:
            raise api.ApiError(503, GONE) from None
        self._know(vid)
        try:
            root = Path(config.get_vault(self.server.home, vid).path)
        except KeyError:
            raise api.ApiError(409, "Diesen Ordner findet der Mac nicht. Ist das Laufwerk der NAS im Finder verbunden?") from None
        if not einlesen.reachable(str(root)):
            raise api.ApiError(503, api.NO_DRIVE)
        rel = found["rel"]
        place = root if rel == "." else api.safe_file(root, rel) or _folder(root, rel)
        if place is None:
            raise api.ApiError(404, "Datei nicht gefunden.")
        document = how == "open" and place.suffix.lower() in api.DOCUMENTS      # das entscheidet der Mac selbst
        api.hand_over(services.opener if document else services.revealer, place, "Der Mac konnte das nicht öffnen.")
        self._json(200, {"opened": document} if how == "open" else {"ok": True})


def _folder(root: Path, rel: str):
    """Ein Brain ist ein Ordner. Er muss wirklich in root liegen."""
    p = api.disk_path(root, rel)
    if p is None or not p.is_dir() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
        return None
    return p


def make_server(home, token: str, nas: Nas, port: int = 0, services=None) -> server._Server:
    made = server._Server(("127.0.0.1", port), RelayHandler, home, services or api.Services(), token)
    made.nas = made.services.nas = nas
    return made


# --- Mitlesen für den Notfall --------------------------------------------------------------------------------------------------
def follow(home, nas: Nas, stop: threading.Event, first: float = 120.0) -> None:
    """Liest einmal am Tag alles ein, solange die NAS da ist. Fällt sie aus, hat der Mac einen Stand zum Lesen."""
    wait = first
    while not stop.wait(wait):
        wait = REFRESH
        try:
            adopt(home, nas)
            for v in config.load_registry(home):
                if not stop.is_set():
                    einlesen.read_in(home, v.id, write=False)     # in die Ordner schreibt nur die NAS
        except Unreachable:
            wait = 3600
        except Exception:  # noqa: BLE001 – der Faden läuft weiter
            log.exception("Fehler beim Mitlesen")
