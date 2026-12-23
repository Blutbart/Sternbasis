"""iPhone und iPad: einschalten, koppeln, prüfen, sperren und die Adressen im Heimnetz.

Ab Werk aus. Eingeschaltet öffnet die App einen zweiten Webserver (server.py), der nur Wege mit device=True kennt:
ansehen, lesen, suchen, fragen. Jedes Gerät bekommt beim Koppeln einen eigenen Schlüssel. In geraete.json steht nur
dessen Prüfsumme, und jedes Gerät lässt sich einzeln sperren. Beim Koppeln steht schon fest, welche Brains es sieht
(„brains“: [[Ordner, Brain], …]). Daran hält sich api.Call. Die Verbindung ist nicht verschlüsselt (http). Deshalb
gilt sie nur im eigenen Netz, unterwegs über ein VPN.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import socket
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import config, ort, qr

log = logging.getLogger("thebrain")
PORT = 27246                    # „BRAIN“ auf der Telefontastatur
CODE_FOR = timedelta(minutes=10)
TRIES = 5
GONE = "Dieses Gerät ist nicht (mehr) gekoppelt."
SEEN_EVERY = timedelta(minutes=10)
DEVICES_MAX = 20
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"    # ohne I, L, O, 0 und 1
_SHARED = ipaddress.ip_network("100.64.0.0/10")  # so vergibt z. B. Tailscale Adressen


class PairingError(Exception):
    """Koppeln hat nicht geklappt, mit Satz für den Bildschirm des Geräts."""


# --- Netz ----------------------------------------------------------------------------------------------------------
def is_near(address: str) -> bool:
    """Kommt die Anfrage aus dem eigenen Netz oder VPN?"""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return ip.is_private or ip in _SHARED


def host_ok(host: str, port: int) -> bool:
    """Nur der eigene Rechnername oder eine Adresse im eigenen Netz. So kann keine fremde Webseite die App ansprechen."""
    name, sep, given = host.rpartition(":")
    return bool(sep) and given == str(port) and (is_near(name) or name.lower() in ort.names()
                                                or bool(re.fullmatch(r"[a-z0-9-]+\.local", name.lower())))


def _ask(args) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def local_name(ask=_ask) -> str:
    """Name, unter dem dieser Mac im Heimnetz zu finden ist (Systemeinstellungen → Allgemein → Teilen). Auf der NAS steht er
    in der Einrichtung, "" = keiner."""
    if ort.on_nas():
        return next(iter(ort.names()), "")
    for name in (ask(["scutil", "--get", "LocalHostName"]).strip(), socket.gethostname().split(".")[0], "mac"):
        if re.fullmatch(r"[A-Za-z0-9-]{1,63}", name):
            break
    return f"{name}.local"


def local_address() -> str:
    """Adresse dieses Macs im Heimnetz oder "". Es wird nichts gesendet, nur nachgesehen, welcher Anschluss dran wäre."""
    if ort.on_nas():
        return ort.address() if is_near(ort.address()) else ""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            found = s.getsockname()[0]
        except OSError:
            return ""
    return found if is_near(found) and not found.startswith("127.") else ""


# --- Geräte -----------------------------------------------------------------------------------------------------------
def _sum(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _port(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1024 <= value <= 49151:
        raise ValueError("Der Anschluss muss eine Zahl von 1024 bis 49151 sein.")
    return value


def _chosen(value) -> list:
    """[[Ordner, Brain], …] aus der Datei. Was keinen Sinn ergibt, gilt als nicht ausgewählt."""
    rows = value if isinstance(value, list) else []
    return [list(p) for p in rows if isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)]


class Devices:
    """open_server(Port) öffnet den Webserver für Geräte und liefert eine Funktion, die ihn wieder schließt."""

    def __init__(self, home, clock, open_server, names=lambda: (local_name(), local_address())):
        self.home, self.clock, self.open_server, self.names = Path(home), clock, open_server, names
        self.lock = threading.RLock()
        self.close, self.error, self.code = None, "", None
        self.data = self._load()

    def _load(self) -> dict:
        try:
            raw = json.loads((self.home / "geraete.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        raw = raw if isinstance(raw, dict) else {}
        keys = ("id", "name", "seit", "zuletzt", "pruefsumme")
        rows = raw.get("geraete") if isinstance(raw.get("geraete"), list) else []
        try:
            port = _port(raw.get("port"))
        except ValueError:
            port = PORT
        # Bis Version 1.0 gab es keine Auswahl: Diese Geräte sehen weiter alles (None), bis jemand auswählt.
        return {"an": raw.get("an") is True, "port": port,
                "geraete": [{**{k: d[k] for k in keys}, "brains": None if d.get("brains") is None else _chosen(d["brains"])}
                            for d in rows if isinstance(d, dict) and all(isinstance(d.get(k), str) for k in keys)]}

    def _save(self) -> None:
        config.write_json(self.home / "geraete.json", self.data, private=True)

    # --- An und aus
    def start(self) -> None:
        """Öffnet den Zugang, wenn er eingeschaltet ist."""
        with self.lock:
            if not self.data["an"] or self.close:
                return
            try:
                self.close, self.error = self.open_server(self.data["port"]), ""
            except OSError as e:
                log.error("Zugang für iPhone und iPad: %s", e)
                self.error = (f"Der Anschluss {self.data['port']} ist gerade belegt. Wähl einen anderen oder "
                              + ort.wording("starte den Mac neu.", "starte den Container neu."))

    def stop(self) -> None:
        with self.lock:
            close, self.close, self.code = self.close, None, None
        if close:
            close()

    def switch(self, on: bool, port=None) -> dict:
        port = self.data["port"] if port is None else _port(port)
        if not on or port != self.data["port"]:
            self.stop()
        with self.lock:
            self.data.update(an=bool(on), port=port)
            self.error = ""
            self._save()
        self.start()
        return self.status()

    def status(self) -> dict:
        name, address = self.names() if self.data["an"] else ("", "")
        with self.lock:
            return {"an": self.data["an"], "laeuft": self.close is not None, "port": self.data["port"], "fehler": self.error,
                    "name": name, "adresse": address,
                    "geraete": [{k: d[k] for k in ("id", "name", "seit", "zuletzt", "brains")} for d in self.data["geraete"]]}

    # --- Koppeln
    def new_code(self, chosen) -> dict:
        """Einmal-Code für ein Gerät, das diese Brains sehen darf ([[Ordner, Brain], …]), dazu der QR-Code. Er steht hinter dem #, so wird er beim Öffnen nicht mitgesendet."""
        if not self.close:
            raise ValueError("Bitte zuerst den Zugang für iPhone und iPad einschalten.")
        if not chosen:
            raise ValueError("Wähl zuerst aus, welche Brains das Gerät sehen darf.")
        text = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
        name, address = self.names()
        with self.lock:
            self.code = {"code": text, "bis": self.clock() + CODE_FOR, "versuche": 0, "brains": chosen}
        shown = f"{text[:4]}-{text[4:]}"
        url = lambda host: f"http://{host}:{self.data['port']}/#koppeln={shown}" if host else ""
        if not name:        # auf der NAS steht vielleicht nur die Adresse fest
            name, address = address, ""
        if not name:
            raise ValueError("In der Einrichtung der NAS fehlt THEBRAIN_ADRESSE. Trag sie in der Datei .env ein.")
        return {"code": shown, "bis": self.code["bis"].isoformat(timespec="seconds"), "url": url(name), "url_ip": url(address),
                "rows": qr.rows(url(name)), "rows_ip": qr.rows(url(address)) if address else []}

    def pair(self, code, name) -> str:
        """Koppelt ein Gerät und liefert seinen Schlüssel. Der Code gilt einmal."""
        given = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
        with self.lock:
            now = self.clock()
            if self.code is None or now > self.code["bis"] or self.code["versuche"] >= TRIES:
                self.code = None
                raise PairingError("Der Code ist abgelaufen. Zeig am Mac einen neuen an.")
            if not hmac.compare_digest(given, self.code["code"]):
                self.code["versuche"] += 1
                raise PairingError("Der Code stimmt nicht.")
            if len(self.data["geraete"]) >= DEVICES_MAX:
                raise PairingError("Es sind schon zu viele Geräte gekoppelt. Entferne am Mac eines.")
            chosen, self.code, token = self.code["brains"], None, secrets.token_urlsafe(32)
            stamp = now.isoformat(timespec="seconds")
            label = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(name or "")).split())[:40] or "iPhone"
            self.data["geraete"].append({"id": secrets.token_hex(6), "name": label, "seit": stamp, "zuletzt": stamp,
                                         "pruefsumme": _sum(token), "brains": chosen})
            self._save()
        return token

    def check(self, token) -> str:
        """Kennung des Geräts zu einem Schlüssel oder ""."""
        if not self.data["an"] or not isinstance(token, str) or not token:
            return ""
        wanted, now = _sum(token), self.clock()
        with self.lock:
            for d in self.data["geraete"]:
                if hmac.compare_digest(d["pruefsumme"], wanted):
                    if now - datetime.fromisoformat(d["zuletzt"]) >= SEEN_EVERY:
                        d["zuletzt"] = now.isoformat(timespec="seconds")
                        self._save()
                    return d["id"]
        return ""

    # --- Auswahl der Brains
    def brains(self, device_id: str):
        """[[Ordner, Brain], …], die das Gerät sehen darf, oder None für alle."""
        with self.lock:
            return next((d["brains"] for d in self.data["geraete"] if d["id"] == device_id), [])

    def choose(self, device_id: str, chosen: list) -> None:
        with self.lock:
            row = next((d for d in self.data["geraete"] if d["id"] == device_id), None)
            if row is None:
                raise LookupError(GONE)
            row["brains"] = chosen
            self._save()

    def forget(self, vid: str) -> None:
        """Der Ordner ist nicht mehr eingebunden. Ein späterer mit derselben Kennung ist ein anderer."""
        with self.lock:
            if self.code:
                self.code["brains"] = [p for p in self.code["brains"] if p[0] != vid]
            if any(p[0] == vid for d in self.data["geraete"] for p in d["brains"] or ()):
                for d in self.data["geraete"]:
                    d["brains"] = d["brains"] and [p for p in d["brains"] if p[0] != vid]
                self._save()

    def remove(self, device_id: str) -> None:
        with self.lock:
            left = [d for d in self.data["geraete"] if d["id"] != device_id]
            if len(left) == len(self.data["geraete"]):
                raise LookupError(GONE)
            self.data["geraete"] = left
            self._save()
