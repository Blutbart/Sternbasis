"""Die Leitung vom Mac zur NAS: Zugangsdaten, Verbindung, koppeln, umschalten, und welcher Ordner hier welcher dort ist.

Die Zugangsdaten stehen in nas.json in den App-Daten, nur für den eigenen Benutzer lesbar.
"""
import hmac
import http.client
import json
import logging
import posixpath
import socket
import ssl
import threading
import time
import unicodedata
from pathlib import Path, PurePosixPath

from . import __version__, anschluss, config, einarbeiten, pflege, runs, update
from .api import ApiError

log = logging.getLogger("thebrain")
CONNECT = 5         # Sekunden bis zur Verbindung
ANSWER = 200        # Sekunden bis zur Antwort. Eine Prüffrage an die KI dauert.
SETTLE = 60         # Sekunden zwischen zwei Versuchen, der NAS die Ruhe nachzureichen
PAUSE = 10          # Sekunden bis zum nächsten Versuch, wenn die NAS nicht antwortet
USUAL = ("/Volumes", "/brains")      # so sieht es die Vorlage compose.yml vor
_KEYS = {"host": str, "port": int, "fingerabdruck": str, "schluessel": str, "an": bool}


_switching = threading.Lock()


class Unreachable(Exception):
    """Mit der NAS geht gerade nichts. Steht ein Satz dabei, antwortet sie zwar, aber nicht diesem Mac."""


STRANGER = ("Unter dieser Adresse antwortet nicht deine NAS, sondern etwas anderes. Es wurde nichts gesendet. "
            "Wurde die NAS neu eingerichtet, kopple den Mac neu.")
SIGNED_OUT = "Die NAS kennt diesen Mac nicht mehr. Kopple ihn unter Einstellungen → NAS neu."


# --- Zugangsdaten -------------------------------------------------------------------------------------------------------------
def load(home) -> "dict | None":
    try:
        found = json.loads((Path(home) / "nas.json").read_text(encoding="utf-8"))
        return {k: found[k] for k in _KEYS} if all(type(found[k]) is kind for k, kind in _KEYS.items()) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(home, data: dict) -> None:
    config.write_json(Path(home) / "nas.json", data, private=True)


# --- Verbindung ---------------------------------------------------------------------------------------------------------------
class Nas:
    """Das Gegenüber. Genau dieses Zertifikat, sonst keines."""

    def __init__(self, data: dict, clock=time.monotonic):
        self.data, self.clock, self.retry_at = data, clock, 0.0
        self.refused = ""       # Satz, wenn sie zuletzt antwortete, aber nicht diesem Mac

    def connect(self) -> http.client.HTTPSConnection:
        if self.clock() < self.retry_at:
            raise Unreachable()
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.minimum_version = ssl.TLSVersion.TLSv1_3
        tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE      # geprüft wird gleich der Fingerabdruck, das ist strenger
        line = http.client.HTTPSConnection(self.data["host"], self.data["port"], context=tls, timeout=CONNECT)
        try:
            line.connect()
        except OSError as e:
            line.close()
            log.info("NAS nicht erreichbar: %s", e)
            self.retry_at, self.refused = self.clock() + PAUSE, ""
            raise Unreachable() from None
        if not hmac.compare_digest(anschluss.mark(line.sock.getpeercert(True)), self.data["fingerabdruck"]):
            line.close()
            raise self.no_entry(STRANGER)
        line.auto_open = 0      # Von selbst neu verbinden hieße: ohne diese Prüfung.
        line.sock.settimeout(ANSWER)
        return line

    def no_entry(self, sentence: str) -> Unreachable:
        self.refused = sentence
        return Unreachable(sentence)

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.data['schluessel']}"}

    def ask(self, method: str, path: str, body=None) -> dict:
        """Kleine eigene Frage an die NAS, eigene Verbindung."""
        line = self.connect()
        try:
            line.request(method, path, None if body is None else json.dumps(body).encode("utf-8"),
                         {"X-TheBrain": "1", **(self.headers() if self.data.get("schluessel") else {})})
            answer = line.getresponse()
            data = json.loads(answer.read() or b"null")
        except (OSError, http.client.HTTPException, ValueError):
            raise Unreachable() from None
        finally:
            line.close()
        if answer.status == 401 and self.data.get("schluessel"):
            raise self.no_entry(SIGNED_OUT)
        self.refused = ""
        if answer.status != 200:
            raise ApiError(answer.status, data.get("error", "") if isinstance(data, dict) else "")
        return data


# --- Ordner: derselbe hier und dort --------------------------------------------------------------------------------------------
def pairs(mine: list, theirs: list) -> list:
    """[(Anfang am Mac, Anfang auf der NAS)] aus Ordnern mit derselben Kennung. Gleiche Enden fallen weg: Aus /Volumes/AI_OS/Haus und
    /brains/AI_OS/Haus wird (/Volumes, /brains). Längere Anfänge stehen vorn. Ohne besseres Wissen gilt, was compose.yml vorgibt."""
    known, out = {v["id"]: v["path"] for v in theirs}, set()
    for v in mine:
        if v.id not in known:
            continue
        here, there = PurePosixPath(v.path).parts, PurePosixPath(known[v.id]).parts
        while len(here) > 2 and len(there) > 2 and _nfc(here[-1]) == _nfc(there[-1]):
            here, there = here[:-1], there[:-1]
        out.add((str(PurePosixPath(*here)), str(PurePosixPath(*there))))
        out.add((v.path, known[v.id]))
    if not any(here == USUAL[0] for here, _ in out):
        out.add(USUAL)
    return sorted(out, key=lambda p: (-len(p[0]), p))


def _nfc(text: str) -> str:
    """Ein ä ist mal ein Zeichen, mal a und zwei Punkte. Verglichen wird immer das eine."""
    return unicodedata.normalize("NFC", text)


def translate(path: str, table: list) -> str:
    """Pfad auf der anderen Seite oder "". table: [(Anfang hier, Anfang dort)]"""
    path = _nfc(posixpath.normpath(path))
    for here, there in sorted(((_nfc(here), there) for here, there in table), key=lambda p: -len(p[0])):
        if path == here or path.startswith(here.rstrip("/") + "/"):
            return posixpath.normpath(posixpath.join(there, path[len(here):].lstrip("/")))
    return ""


def adopt(home, nas: Nas) -> list:
    """Trägt Ordner, die die NAS kennt und dieser Mac noch nicht, auch hier ein: mit derselben Kennung. Was dort nicht eingelesen
    wird, liest auch der Mac nicht ein. Liefert die Tabelle der Pfade."""
    theirs = nas.ask("GET", "/api/app")["vaults"]
    mine = config.load_registry(home)
    table = pairs(mine, theirs)
    back = [(there, here) for here, there in table]
    for v in theirs:
        place = translate(v["path"], back)
        if v["id"] not in {m.id for m in mine} and place and Path(place).is_dir():
            config.adopt_vault(home, v["id"], v["name"], Path(place))
    here = {v.id: v for v in config.load_registry(home)}
    for v in theirs:
        given = {k: v.get("settings", {}).get(k) for k in ("exclude", "comment_dir")}
        if v["id"] in here and None not in given.values() and any(getattr(here[v["id"]], k) != x for k, x in given.items()):
            config.update_vault(home, v["id"], given)
    return table


# --- Der Schalter ---------------------------------------------------------------------------------------------------------------
def state(home, nas: "Nas | None") -> dict:
    """Für die Oberfläche. nas: die Verbindung, wenn dieser Kern gerade weiterreicht."""
    data = nas.data if nas else load(home)
    out = {"gekoppelt": data is not None, "an": nas is not None, "host": data["host"] if data else "", "version": __version__,
           "erreichbar": False, "nas_version": "", "nas_alt": False, "ruht": False, "grund": ""}
    if nas is not None:
        try:
            there = nas.ask("GET", "/api/app")
            out.update(nas_version=str(there["version"]), erreichbar=True, ruht=there.get("ruht") is True,
                       nas_alt=(update.parse_version(there["version"]) or ()) < (update.parse_version(__version__) or ()))
        except Unreachable as e:
            out["grund"] = str(e)
    return out


def pair(home, line: str, now) -> dict:
    """Koppelt diesen Mac mit der NAS. Hat sie die Ordner schon, läuft ab dem nächsten Start alles über sie."""
    _no_run_here(home)
    given = anschluss.read_line(line)
    data = {k: given[k] for k in ("host", "port", "fingerabdruck")}
    try:
        token = Nas(data).ask("POST", "/koppeln", {"code": given["code"], "name": socket.gethostname().split(".")[0]})["token"]
    except Unreachable as e:
        raise ApiError(503, str(e) or f"Unter {data['host']} antwortet die NAS nicht. Läuft der Container, und bist du im Heimnetz?") from None
    save(home, {**data, "schluessel": token, "an": False})
    try:
        ready = bool(Nas({**data, "schluessel": token}).ask("GET", "/api/app")["vaults"])
    except Unreachable:
        ready = False
    return switch(home, True, now) if ready else {"an": False, "nas_ruht": False}


def switch(home, on: bool, now) -> dict:
    """Schaltet zwischen NAS und Mac um, gültig ab dem nächsten Start. Der Wochenlauf soll nie an beiden Orten laufen: Beim
    Weg zurück bekommt die NAS Ruhe verordnet. nas_ruht ist False, wenn sie dafür nicht zu erreichen war. Dann versucht es der
    Kern am Mac weiter (settle). Was am Mac noch aufs Einarbeiten wartete, steht nach dem Umschalten wieder unter „Neues“."""
    data = load(home)
    if data is None:
        raise ApiError(409, "Dieser Mac ist noch nicht mit der NAS gekoppelt.")
    if on:
        _no_run_here(home)
    with _switching:
        return _switch(home, on, now, data)


def _switch(home, on: bool, now, data: dict) -> dict:
    try:
        Nas(data).ask("PUT", "/api/care/rest", {"ruht": not on})
        rests = not on
    except Unreachable as e:
        if on:
            raise ApiError(503, str(e) or "Die NAS ist gerade nicht erreichbar. Läuft der Container, und bist du im Heimnetz?") from None
        rests = False
    if on:
        einarbeiten.forget_all(home)
    else:
        pflege.from_now(home, now)
    save(home, {**data, "an": on, **({} if on or rests else {"ruhe_offen": True})})
    return {"an": on, "nas_ruht": rests}


def settle(home, done: threading.Event) -> None:
    """Der Mac arbeitet wieder selbst, aber die NAS war beim Umschalten aus. Kommt sie wieder, bekommt sie die Ruhe nachgereicht,
    noch bevor sie den Wochenlauf nachholt: Damit wartet ein Kern nach dem Start zwei Minuten."""
    while True:
        try:
            with _switching:
                data = load(home)
                if data is None or data["an"] or not _open(home):
                    return
                Nas(data).ask("PUT", "/api/care/rest", {"ruht": True})
                log.info("Die NAS startet jetzt nichts mehr von allein.")
                return save(home, data)
        except Unreachable as e:
            if str(e):      # sie kennt diesen Mac nicht mehr, das ändert sich nicht von selbst
                return
        except ApiError as e:
            log.info("NAS: %s", e.message)
        if done.wait(SETTLE):
            return


def _open(home) -> bool:
    try:
        return json.loads((Path(home) / "nas.json").read_text(encoding="utf-8")).get("ruhe_offen") is True
    except (OSError, ValueError, AttributeError):
        return False


def _no_run_here(home) -> None:
    if runs.active():
        raise runs.RunBusy(f"{runs.worker(home)} arbeitet gerade. Bitte warten oder den Lauf abbrechen.")
