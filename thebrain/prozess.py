"""Ein fremdes Programm starten, mitlesen und beenden: was Claude Code und Codex gemeinsam brauchen.

- Der Auftrag geht immer über die Standardeingabe, nie über die Befehlszeile (dort wäre er für andere Programme sichtbar
  und in der Länge begrenzt).
- Das Programm läuft in einer eigenen Prozessgruppe, Abbrechen beendet die ganze Gruppe.
- Seine Umgebung enthält keine Zugangsdaten der App. PATH wird um die üblichen Orte ergänzt (Apps vom Dock haben nicht
  den PATH des Terminals).
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

EXTRA_PATH = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")
SECRET_ENV = ("THEBRAIN_TOKEN",)
CAFFEINATE = "/usr/bin/caffeinate"
KILL_GRACE = 5.0
MODEL = re.compile(r"^[a-z0-9][a-z0-9.\[\]-]{0,79}$")


class AiError(Exception):
    """Die KI ließ sich nicht fragen, mit Satz für den Menschen. reason: der Grund, wie ihn explain() nennt, sonst leer."""

    def __init__(self, message: str, reason: str = ""):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Order:
    """Was ein Lauf darf und wie er antworten soll. Jede KI übersetzt das in ihre eigenen Sperren."""
    level: str = "lesen"        # „lesen“ oder „bearbeiten“ (Seiten in wiki/ ändern und anlegen)
    root: str = ""              # der eingebundene Ordner
    vault: str = ""             # seine Kennung
    brain: str = ""             # das Brain darin, "" = der ganze Ordner
    hidden: tuple = ()          # Regeln aus „Nicht einlesen“, Schreibweise siehe scan.read_rule
    needs: tuple = ()           # Dateien, die es trotzdem lesen soll, ab dem eingebundenen Ordner
    alone: bool = False         # Regeldateien außerhalb des Brains bleiben ungelesen
    turns: int = 0              # Obergrenze an Schritten, 0 = keine
    schema: "dict | None" = None
    model: str = ""             # "" = Vorgabe des Programms
    resume: str = ""            # Sitzung, die weitergeht


class Running:
    """Ein laufendes Programm: proc, dazu parse(Zeile) → Ereignisse, siehe runs.py. close() räumt danach auf und kommt erst
    zurück, wenn wirklich niemand mehr schreibt."""

    def __init__(self, proc, parse, close=lambda: None):
        self.proc, self.parse, self.close = proc, parse, close


# Winzige Frage, um die Verbindung zu prüfen: (Vorgabe, Text, Schema)
TRY = ("Das ist eine Prüfung der Verbindung.", "Antworte mit ok = true.",
       {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False})


def executable(p: str) -> bool:
    return bool(p) and os.path.isabs(p) and os.path.isfile(p) and os.access(p, os.X_OK)


def default_runner(args, input_text=None, timeout=15, env=None):
    """Ein kurzer Aufruf: (Rückgabewert, Ausgabe), 127 bei jedem Fehler."""
    try:
        r = subprocess.run(args, input=input_text, capture_output=True, text=True, timeout=timeout, env=env,
                           stdin=None if input_text is not None else subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return r.returncode, r.stdout


def child_env(path: str, env=None, secret=SECRET_ENV, **more) -> dict:
    """Umgebung für das Programm: ohne die Zugangsdaten in `secret`, PATH ergänzt, dazu `more`."""
    env = dict(os.environ if env is None else env)
    for k in secret:
        env.pop(k, None)
    env.update(more)
    parts = [str(Path(path).parent)] if path else []
    parts += [os.path.expanduser(p) for p in EXTRA_PATH]
    parts += [p for p in env.get("PATH", "").split(os.pathsep) if p]
    env["PATH"] = os.pathsep.join(dict.fromkeys(parts))
    return env


def start(command: list, cwd, env: dict, name: str, popen=subprocess.Popen):
    """Startet das Programm mit drei Röhren in einer eigenen Prozessgruppe. name: So heißt es in der Meldung."""
    if not executable(command[0]) and popen is subprocess.Popen:
        raise AiError(f"{name} wurde nicht gefunden.")
    try:
        return popen(command, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     start_new_session=True, env=env)
    except OSError as e:
        raise AiError(f"{name} ließ sich nicht starten: {e.strerror or e}") from None


def feed(proc, prompt: str) -> None:
    """Schreibt den Auftrag in die Standardeingabe und schließt sie."""
    try:
        proc.stdin.write(prompt.encode("utf-8"))
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass


def talk(proc, prompt: str, timeout: float, name: str) -> tuple:
    """Auftrag hinein, alles bis zum Ende lesen: (Ausgabe, Fehlerausgabe). Dauert es zu lange, endet die ganze Gruppe."""
    try:
        out, err = proc.communicate(prompt.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        raise AiError(f"{name} hat zu lange gebraucht und wurde abgebrochen.") from None
    except BaseException:
        kill_group(proc)
        raise
    close_pipes(proc)
    if getattr(proc, "stopped", False) or proc.returncode is not None and proc.returncode < 0:
        raise AiError(f"{name} wurde abgebrochen.")
    return out or b"", err or b""


def kill_group(proc, grace: float = KILL_GRACE) -> None:
    """SIGTERM an die ganze Prozessgruppe, nach grace Sekunden SIGKILL. Wartet mit wait().

    Die Gruppe hat die Kennung des gestarteten Prozesses (start_new_session); so werden auch Kinder erreicht,
    wenn der Hauptprozess schon beendet ist."""
    own = os.getpgid(0)
    group = proc.pid if proc.pid != own else None

    def signal_group(sig):
        if group is None:
            return
        try:
            os.killpg(group, sig)
        except (ProcessLookupError, PermissionError):
            pass
    signal_group(signal.SIGTERM)
    if group is None:
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    signal_group(signal.SIGKILL)  # auch Kinder, die SIGTERM überlebt haben
    try:
        proc.kill()
    except OSError:
        pass
    proc.wait()
    close_pipes(proc)


def stop_group(proc, grace: float = KILL_GRACE) -> None:
    """Wie kill_group, aber ohne zu warten (für einen anderen Faden, der den Prozess liest):
    SIGTERM an die Gruppe sofort, SIGKILL nach grace Sekunden, falls dann noch jemand lebt."""
    if proc.pid == os.getpgid(0):
        return
    proc.stopped = True         # Beide Programme fangen SIGTERM ab und enden danach mit einem gewöhnlichen Fehler.

    def send(sig):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
    send(signal.SIGTERM)
    t = threading.Timer(grace, send, args=(signal.SIGKILL,))
    t.daemon = True
    t.start()


def close_pipes(proc) -> None:
    for f in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if f:
                f.close()
        except OSError:
            pass


def keep_awake(pid: int, popen=subprocess.Popen, platform: str = sys.platform, tool: str = CAFFEINATE):
    """Solange der Prozess läuft, schläft der Mac nicht von selbst ein (Zuklappen und der Ruhezustand von Hand gehen
    weiter). Das übernimmt das Bordmittel caffeinate, es endet mit dem Prozess. Ohne geht es auch, nur weniger sicher."""
    if platform != "darwin" or not executable(tool):
        return None
    try:
        helper = popen([tool, "-i", "-w", str(pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    waiting = threading.Thread(target=helper.wait, daemon=True)   # nimmt den beendeten Helfer ab
    waiting.start()
    return waiting


def short(text, limit=300) -> str:
    return " ".join(str(text or "").split())[:limit]


def find_answer(structured, text, name: str = "Die KI") -> dict:
    """Die Antwort nach Schema; fehlt sie, das letzte JSON-Objekt im Text. Sonst AiError."""
    if isinstance(structured, dict):
        return structured
    text = str(text or "").strip()
    fences = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S)
    for part in [text, *reversed(fences), text[text.find("{"):text.rfind("}") + 1]]:
        try:
            data = json.loads(part)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise AiError(f"{name} hat keine lesbare Antwort geliefert.")
