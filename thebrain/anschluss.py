"""Der Anschluss der NAS für die Mac-App: verschlüsselt (https), nur im eigenen Netz und nur nach dem Koppeln.

Die NAS stellt sich beim ersten Start ein eigenes Zertifikat aus. Der Mac merkt sich beim Koppeln dessen Fingerabdruck und
spricht danach nur noch mit genau diesem Gegenüber. Deshalb braucht es keine Zertifikatsstelle und keine Warnung im Browser.
Zum Koppeln schreibt „python3 -m thebrain koppeln“ im Container eine Zeile zum Kopieren in die Mac-App. Der Code darin gilt
einmal und zehn Minuten. Danach hat der Mac einen eigenen Schlüssel, auf der NAS liegt nur dessen Prüfsumme.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import config, geraete

PORT = 27247
CODE_FOR = timedelta(minutes=10)
TRIES = 5
MACS_MAX = 5
START = "brain-nas"
_LINE = re.compile(START + r":([A-Za-z0-9.-]{1,253}):(\d{1,5}):([A-Z0-9]{12}):([A-Za-z0-9_-]{43})")
_lock = threading.Lock()


def _sum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


# --- Zertifikat ------------------------------------------------------------------------------------------------------------
def certificate(home) -> tuple:
    """(Zertifikat, geheimer Schlüssel) als Pfade. Beim ersten Mal entstehen sie."""
    folder = Path(home) / "anschluss"
    cert, key = folder / "zertifikat.pem", folder / "geheim.pem"
    if cert.is_file() and key.is_file():
        return cert, key
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    new_cert, new_key = folder / "neu-zertifikat.pem", folder / "neu-geheim.pem"
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "7300",
                        "-subj", "/CN=Sternbasis", "-keyout", str(new_key), "-out", str(new_cert)],
                       check=True, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise OSError(f"Das Zertifikat ließ sich nicht ausstellen: {getattr(e, 'stderr', b'') or e}") from None
    os.chmod(new_key, 0o600)
    os.replace(new_key, key)
    os.replace(new_cert, cert)
    return cert, key


def mark(der: bytes) -> str:
    """Fingerabdruck eines Zertifikats, 43 Zeichen."""
    return base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode("ascii").rstrip("=")


def fingerprint(home) -> str:
    return mark(ssl.PEM_cert_to_DER_cert(certificate(home)[0].read_text(encoding="ascii")))


# --- Koppeln ---------------------------------------------------------------------------------------------------------------
def new_line(home, now: datetime, host: str, port: int = PORT) -> str:
    """Neuer Einmal-Code als Zeile zum Kopieren. Ein älterer Code gilt danach nicht mehr."""
    if not host:
        raise ValueError("In der Einrichtung der NAS fehlt THEBRAIN_ADRESSE. Trag sie in der Datei .env ein.")
    code = "".join(secrets.choice(geraete.CODE_LETTERS) for _ in range(12))
    line = f"{START}:{host}:{port}:{code}:{fingerprint(home)}"
    config.write_json(Path(home) / "anschluss" / "code.json",
                      {"pruefsumme": _sum(code), "bis": (now + CODE_FOR).isoformat(timespec="seconds"), "versuche": 0}, private=True)
    return line


def read_line(text: str) -> dict:
    """Die Zeile aus dem Container, zerlegt für den Mac."""
    found = _LINE.fullmatch("".join(str(text or "").split()))
    if not found or not 1 <= int(found[2]) <= 65535:
        raise ValueError(f"Das ist nicht die ganze Zeile. Sie beginnt mit „{START}:“ und steht so im Terminal.")
    return {"host": found[1], "port": int(found[2]), "code": found[3], "fingerabdruck": found[4]}


def macs(home) -> list:
    keys = ("name", "seit", "pruefsumme")
    rows = _read(Path(home) / "anschluss" / "macs.json").get("macs")
    return [m for m in rows if isinstance(m, dict) and all(isinstance(m.get(k), str) for k in keys)] if isinstance(rows, list) else []


def pair(home, code, name, now: datetime) -> str:
    """Tauscht den Einmal-Code gegen einen Schlüssel für diesen Mac."""
    file = Path(home) / "anschluss" / "code.json"
    with _lock:
        kept = _read(file)
        try:
            valid = now <= datetime.fromisoformat(kept["bis"]) and int(kept["versuche"]) < TRIES
        except (KeyError, TypeError, ValueError):
            valid = False
        if not valid:
            file.unlink(missing_ok=True)
            raise geraete.PairingError("Der Code ist abgelaufen. Lass dir auf der NAS eine neue Zeile geben.")
        if not hmac.compare_digest(str(kept.get("pruefsumme")), _sum(str(code or ""))):
            config.write_json(file, {**kept, "versuche": int(kept["versuche"]) + 1}, private=True)
            raise geraete.PairingError("Der Code stimmt nicht. Er gilt nur einmal, lass dir auf der NAS eine neue Zeile geben.")
        token = secrets.token_urlsafe(32)
        label = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(name or "")).split())[:40] or "Mac"
        rows = [*macs(home), {"name": label, "seit": now.isoformat(timespec="seconds"), "pruefsumme": _sum(token)}]
        config.write_json(file.with_name("macs.json"), {"macs": rows[-MACS_MAX:]}, private=True)
        file.unlink(missing_ok=True)
    return token


def known(home, token: str) -> bool:
    wanted = _sum(token)
    return bool(token) and any([hmac.compare_digest(m["pruefsumme"], wanted) for m in macs(home)])


def context(home) -> ssl.SSLContext:
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.load_cert_chain(*map(str, certificate(home)))
    return tls


def forget_all(home) -> int:
    """Trennt jeden Mac. Liefert, wie viele es waren."""
    count = len(macs(home))
    for name in ("macs.json", "code.json"):
        (Path(home) / "anschluss" / name).unlink(missing_ok=True)
    return count
