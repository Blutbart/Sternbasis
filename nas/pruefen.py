"""Prüft das Abbild so, wie es auf der NAS laufen wird: mit compose.yml, erfundenem Schlüssel und einem kleinen Brain.

Aufruf: python3 nas/pruefen.py <Abbild> [--ohne-texterkennung] [--claude <Ordner mit schon geladenem Claude Code>]
Legt alles in einem eigenen Ordner für Temporäres an und räumt den Container am Ende weg.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

NAS = Path(__file__).resolve().parent
sys.path.insert(0, str(NAS.parent))

from thebrain import laden, leitung  # noqa: E402

KEY = "sk-ant-oat01-erfunden-" + "x" * 40


def say(text: str) -> None:
    print(f"✓ {text}", flush=True)


def expect(ok, text: str) -> None:
    if not ok:
        raise SystemExit(f"✗ {text}")
    say(text)


def docker(*args, check: bool = True, **kw) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, **kw)
    if check and r.returncode:
        raise SystemExit(f"✗ docker {' '.join(args)}\n{r.stdout}{r.stderr}")
    return r.stdout + r.stderr


def wait_for(what, text: str, seconds: int = 90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            got = what()
        except leitung.Unreachable:
            got = None
        if got:
            say(text)
            return got
        time.sleep(0.5)
    raise SystemExit(f"✗ Nach {seconds} Sekunden noch nicht: {text}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("abbild")
    p.add_argument("--ohne-texterkennung", action="store_true")
    p.add_argument("--claude")
    args = p.parse_args()
    work = Path(tempfile.mkdtemp(prefix="the-brain-pruefung-"))
    for name in ("daten", "papierkorb", "Probe/Haus/wiki", "Probe/Haus/raw", "mac"):
        (work / name).mkdir(parents=True)
    brain = work / "Probe" / "Haus"
    (brain / "AGENTS.md").write_text("# Haus: Regeln für die KI\n", encoding="utf-8")
    (brain / "wiki" / "dach.md").write_text("---\ntitel: Das Dach\n---\n# Das Dach\n\nDie Ziegel sind neu.\n", encoding="utf-8")
    (brain / "wiki" / "weg.md").write_text("# Kann weg\n", encoding="utf-8")
    shutil.copy(NAS / "beleg.pdf", brain / "raw" / "beleg.pdf")
    if args.claude:
        shutil.copytree(args.claude, work / "daten" / "claude")
    shutil.copy(NAS / "compose.yml", work)
    (work / ".env").write_text(f"ABBILD={args.abbild}\nVERSION=0\nADRESSE=127.0.0.1\nNAMEN=nas.test\nBENUTZER={os.getuid()}:{os.getgid()}\n"
                               f"APPDATEN={work}/daten\nPAPIERKORB={work}/papierkorb\nBRAINS={work}/Probe\nBRAINS_NAME=Probe\n"
                               f"CLAUDE_CODE_OAUTH_TOKEN={KEY}\n", encoding="utf-8")
    inside = lambda *cmd, **kw: docker("exec", "the-brain", *cmd, **kw)
    try:
        docker("compose", "up", "-d", cwd=work)
        wait_for(lambda: "läuft" in docker("logs", "the-brain"), "Der Container startet")
        inside("python3", "-m", "thebrain", "vault", "add", "/brains/Probe", "--name", "Probe")
        line = next(t for t in inside("python3", "-m", "thebrain", "koppeln").splitlines() if t.startswith("brain-nas:"))
        expect(leitung.pair(work / "mac", line, datetime.now())["an"], "Der Mac koppelt sich über die verschlüsselte Leitung")
        nas = leitung.Nas(leitung.load(work / "mac"))
        wait_for(lambda: any(v["indexed"] for v in nas.ask("GET", "/api/app")["vaults"]) or (nas.ask("POST", "/api/v/probe/index", {}) and None),
                 "Der Ordner ist eingelesen")
        search = lambda words: nas.ask("GET", "/api/v/probe/search?b=Haus&q=" + urllib.parse.quote(words))
        expect("dach" in json.dumps(search("Ziegel")), "Die Suche findet die Seite")
        if not args.ohne_texterkennung:
            wait_for(lambda: "beleg.pdf" in json.dumps(search("Heizungsanlage")), "Die Suche findet Text in einem gescannten Beleg")

        nas.ask("PUT", "/api/state", {"trash_marks": {"probe": ["Haus/wiki/weg"]}})
        plan = nas.ask("POST", "/api/v/probe/trash/preview", {"ids": ["Haus/wiki/weg"]})
        nas.ask("POST", "/api/v/probe/trash/remove", {"ids": ["Haus/wiki/weg"], "expected": {n["path"]: n["fp"] for n in plan["notes"]}})
        expect((work / "papierkorb" / "weg.md").is_file() and not (brain / "wiki" / "weg.md").exists(), "Gelöschtes liegt im Papierkorb neben den App-Daten")

        ready = lambda: (lambda c: c if c["da"] else None)(nas.ask("POST", "/api/ki/check"))
        got = wait_for(ready, "Claude Code ist geladen und geprüft", 300)
        expect(got["version"] == laden.CLAUDE.version and got["schluessel"]["da"], f"Claude Code {got['version']} startet, der Schlüssel ist da")
        nas.ask("PUT", "/api/settings", {"ki": "chatgpt"})
        got = wait_for(ready, "Nach dem Umstellen auf ChatGPT ist Codex geladen und geprüft", 300)
        expect(got["version"] == laden.CODEX.version and got["angemeldet"] is False, f"Codex {got['version']} startet und weiß, dass noch niemand angemeldet ist")
        docker("run", "--rm", "--read-only", "--tmpfs", "/tmp:exec,mode=1777", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
               "-u", f"{os.getuid()}:{os.getgid()}", "-v", f"{NAS.parent}:/quelle:ro", "-v", f"{laden.CODEX.place(work / 'daten').parent}:/codex:ro", "-w", "/quelle",
               "-e", "HOME=/tmp", "-e", "TMPDIR=/tmp", "-e", "THEBRAIN_CODEX_ECHT=/codex/codex",
               args.abbild, "python3", "-m", "unittest", "tests.test_codex_echt")
        say("Die Sperren halten im Container, geprüft mit dem echten Codex gegen einen nachgebauten Dienst")
        nas.ask("PUT", "/api/settings", {"ki": "claude"})

        expect(not docker("exec", "the-brain", "sh", "-c", "touch /app/x /brains/x 2>/dev/null; ls /app/x /brains/x 2>/dev/null", check=False).strip(),
               "Der Container kann nur in seine eigenen Ordner schreiben")
        facts = json.loads(docker("inspect", "the-brain"))[0]
        ports = {b["HostIp"] for entries in facts["HostConfig"]["PortBindings"].values() for b in entries}
        expect(ports == {"127.0.0.1"}, "Die Anschlüsse liegen nur an der eingetragenen Adresse")
        wait_for(lambda: docker("inspect", "-f", "{{.State.Health.Status}}", "the-brain").strip() == "healthy", "Docker sieht, dass der Kern lebt", 90)
        logs = docker("logs", "the-brain") + "".join(f.read_text(encoding="utf-8") for f in (work / "daten" / "logs").iterdir())
        secret = leitung.load(work / "mac")["schluessel"]
        expect(KEY not in logs and secret not in logs and line.split(":")[3] not in logs, "Kein Schlüssel steht im Protokoll")
        kept = "".join(f.read_text(encoding="utf-8", errors="ignore") for f in (work / "daten").rglob("*.json") if not {"claude", "codex"} & set(f.parts))
        expect(KEY not in kept and secret not in kept, "Kein Schlüssel steht in den App-Daten")

        begin = time.monotonic()
        docker("compose", "stop", cwd=work)
        code = docker("inspect", "-f", "{{.State.ExitCode}}", "the-brain").strip()
        expect(code == "0" and time.monotonic() - begin < 20, "Der Container beendet sich geordnet")
        docker("compose", "up", "-d", cwd=work)
        wait_for(lambda: nas.ask("GET", "/api/app"), "Nach dem Neustart gilt die Kopplung weiter")
        print(docker("stats", "--no-stream", "--format", "Speicher {{.MemUsage}}, Rechenzeit {{.CPUPerc}}", "the-brain").strip())
    except BaseException:
        print(docker("logs", "the-brain", check=False)[-4000:], file=sys.stderr)
        raise
    finally:
        docker("compose", "down", check=False, cwd=work)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
