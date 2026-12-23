"""Der Kern im Container auf der NAS: vorbereiten, starten, koppeln. Aufruf: python3 -m thebrain nas

Vor dem ersten Start mit einer neuen Version sichert er seine App-Daten nach vor-update/. Die Seiten selbst liegen in den
eingebundenen Ordnern und sind davon nicht berührt.
"""
import logging
import os
import shutil
import tarfile
from datetime import datetime
from pathlib import Path

from . import __version__, anschluss, api, claude_laden, config, geraete, ort, server, trash

log = logging.getLogger("thebrain")
KEEP = 3        # so viele Sicherungen der App-Daten bleiben
LEAVE_OUT = ("claude", "heim", "logs", "sicherungen", "tmp", "vor-update",      # lässt sich neu holen oder ändert sich nie
             "anschluss", "geraete.json",       # sonst käme beim Zurückholen herein, wer inzwischen abgemeldet ist
             "pflege.json", "ruht")             # sonst liefe die Pflege dieser Woche noch einmal


def save_before_update(home: Path, now: datetime) -> str:
    """Sichert die App-Daten, wenn zuletzt eine andere Version lief. Liefert den Namen der Sicherung oder ""."""
    mark = home / "version.txt"
    last = mark.read_text(encoding="utf-8").strip()[:40] if mark.is_file() else ""
    if last == __version__:
        return ""
    name = ""
    if last:
        folder = home / "vor-update"
        folder.mkdir(exist_ok=True)
        name = f"{now:%Y-%m-%d-%H%M%S}-version-{last}.tar.gz"
        part = folder / "wird-geschrieben"
        with tarfile.open(part, "w:gz", compresslevel=3) as archive:
            for entry in sorted(home.iterdir()):
                if entry.name not in LEAVE_OUT:
                    archive.add(entry, entry.name, filter=_wanted)
        os.chmod(part, 0o600)
        os.replace(part, folder / name)
        for old in sorted(folder.glob("*.tar.gz"))[:-KEEP]:
            old.unlink()
    mark.write_text(__version__ + "\n", encoding="utf-8")
    return name


def _wanted(entry: tarfile.TarInfo):
    """Das Verzeichnis der Seiten entsteht beim Einlesen neu."""
    return None if entry.name.startswith("vaults/") and entry.name.endswith("/index.sqlite") else entry


def prepare(home: Path, now: datetime) -> None:
    for folder in (home, home / "tmp", home / "heim"):
        folder.mkdir(parents=True, exist_ok=True)
        if not os.access(folder, os.W_OK):
            raise OSError(f"In {folder} darf der Container nicht schreiben. Gehört der Ordner auf der NAS dem Benutzer aus der Datei .env?")
    try:
        os.chmod(home, 0o700)       # Darin stehen die Texte aller Seiten. Andere Benutzer der NAS gehen sie nichts an.
    except OSError:
        pass
    config.find_again(home)
    for text in _closed(home):
        print(f"Achtung: {text}", flush=True)
    for left in (home / "tmp").glob("thebrain-*"):      # von einem harten Ende
        shutil.rmtree(left, ignore_errors=True)
    saved = save_before_update(home, now)
    if saved:
        print(f"App-Daten der vorigen Version gesichert: vor-update/{saved}", flush=True)
    os.environ["THEBRAIN_CLAUDE"] = str(claude_laden.place(home))


def _closed(home: Path) -> list:
    """Sätze zu Ordnern, die fehlen oder in die der Container nicht schreiben darf. Lesen geht trotzdem."""
    places = [os.environ.get("THEBRAIN_PAPIERKORB", ""), *(v.path for v in config.load_registry(home))]
    return [f"In {p} darf der Container nicht schreiben. Gehört der Ordner auf der NAS dem Benutzer aus der Datei .env?" if os.path.isdir(p)
            else f"{p} fehlt. Steht der Ordner in compose.yml, und stimmt sein Name?" for p in places if p and not os.access(p, os.W_OK)]


def serve(home, clock=datetime.now, port: int = anschluss.PORT) -> int:
    """Der Anschluss für die Mac-App, der für iPhone und iPad, und was ein Kern von allein tut."""
    home = Path(home)
    prepare(home, clock())
    server.setup_log(home)
    services = api.Services(clock=clock, trash=trash.helper_runner())
    services.devices = geraete.Devices(home, services.clock, server.device_opener(home, services))
    door = server.make_nas_server(home, services, port)
    print(f"Sternbasis {__version__} läuft. Anschluss für den Mac: {door.server_address[1]}", flush=True)
    log.info("Version %s auf der NAS, Anschluss %s", __version__, door.server_address[1])
    return server.run(home, door, services, (*server.own_jobs(home, services), lambda done: claude_laden.keep(home, done)))


def pairing(home, now: datetime, everyone_out: bool = False) -> None:
    if everyone_out:
        print(f"Getrennt: {anschluss.forget_all(home)} Mac(s). Zum Koppeln ruf den Befehl noch einmal ohne Zusatz auf.\n"
              "Sieh danach unter Einstellungen → iPhone und iPad nach, ob dort nur Geräte stehen, die du kennst.")
        return
    line = anschluss.new_line(home, now, ort.address())
    print("Kopiere diese Zeile in die Mac-App (Einstellungen, NAS). Sie gilt einmal und zehn Minuten:\n")
    print(line, flush=True)
