"""Geht alle Orte der Oberfläche in Safari durch und legt Bilder davon ab. Nur auf dem Mac, auch im CI.

    python3 werkzeuge/safari.py ZIELORDNER

Safari hat denselben Unterbau (WebKit) wie das Fenster der App. Zu sehen ist ein erfundenes Beispiel-Brain, eigene
Ordner bleiben unberührt. Einmal vorher nötig, im Terminal: sudo safaridriver --enable
Die Bilder sind Fotos vom Bildschirm, denn auf Safaris eigenen Bildern fehlt das 3D-Bild. Dafür braucht das Terminal die
Erlaubnis „Bildschirmaufnahme“, und das Fenster muss vorn bleiben.
Meldet die Oberfläche einen Fehler, endet das Werkzeug mit 1.
"""
import base64
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = "#/seite/Zuhause/wiki/haus-technik/waermepumpe"
PLACES = {
    "gehirn": "#/", "bereich": "#/bereich/garten", "seite": PAGE, "suche": "#/suche?q=strom", "fragen": "#/fragen",
    "regeln": "#/regeln", "pflege": "#/pflege", "eingang": "#/eingang", "neu": "#/neu", "ordner": "#/einstellungen",
    "aussehen": "#/einstellungen/aussehen", "geraete": "#/einstellungen/geraete", "hilfe": "#/hilfe",
}
WATCH = """window.fehler = [];
addEventListener('error', (e) => fehler.push(`${e.message} (${e.filename}:${e.lineno})`));
addEventListener('unhandledrejection', (e) => fehler.push(String(e.reason?.stack ?? e.reason)));"""
# Was sich gerade rollen lässt: Name, Breite × Höhe, Inhalt, Breite des Balkens
ROLLS = """const name = (e) => (e.id ? `#${e.id}` : `${e.tagName.toLowerCase()}.${e.className}`);
return [...document.querySelectorAll('*')].filter((e) => {
  const { overflowX, overflowY } = getComputedStyle(e);
  const larger = e.scrollHeight > e.clientHeight || e.scrollWidth > e.clientWidth;
  return larger && /auto|scroll/.test(overflowX + overflowY) && e.checkVisibility({ visibilityProperty: true });
}).map((e) => `${name(e)} ${e.clientWidth}×${e.clientHeight}, Inhalt ${e.scrollWidth}×${e.scrollHeight}, Balken ${e.offsetWidth - e.clientWidth}`).join('; ')"""
WINDOW = {"x": 0, "y": 40, "width": 1360, "height": 900}


class Safari:
    """So viel vom WebDriver-Protokoll, wie hier nötig ist."""

    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.driver = subprocess.Popen(["safaridriver", "-p", str(port)])
        self.base = f"http://127.0.0.1:{port}/session"
        for attempt in range(50):
            try:
                self.base += "/" + self.call("", {"capabilities": {"alwaysMatch": {"browserName": "safari"}}})["sessionId"]
                return
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
        raise SystemExit("safaridriver antwortet nicht. Hilft „sudo safaridriver --enable“?")

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.load(answer)["value"]

    def run(self, script):
        return self.call("/execute/sync", {"script": script, "args": []})

    def picture(self, path):
        area = ",".join(str(WINDOW[k]) for k in ("x", "y", "width", "height"))
        if subprocess.run(["screencapture", "-x", "-R", area, path], check=False).returncode or not path.exists():
            path.write_bytes(base64.b64decode(self.call("/screenshot")))


def visit(safari, url, target):
    safari.call("/window/rect", WINDOW)
    safari.call("/url", {"url": url})
    safari.run(WATCH)
    for _ in range(100):
        if safari.run("return !document.body.classList.contains('laedt')"):
            break
        time.sleep(0.2)
    print("3D:", "nein, Liste" if safari.run("return document.body.classList.contains('alsliste')") else "ja")
    for look, places in (("", PLACES), ("dunkel-", {"gehirn": "#/", "seite": PAGE, "regeln": "#/regeln"})):
        if look:
            safari.run("document.querySelector('#licht').click()")
        for name, place in places.items():
            safari.run(f"location.hash = '{place}'")
            time.sleep(2.5)   # Kamerafahrt abwarten
            safari.picture(target / f"{look}{name}.png")
            print(look + name, "|", " ".join(safari.run("return document.querySelector('#tafel').innerText").split())[:90])
            print("    rollt:", safari.run(ROLLS) or "nichts")
    return safari.run("return window.fehler")


def main(argv) -> int:
    if len(argv) != 1 or sys.platform != "darwin":
        print(__doc__)
        return 2
    target = Path(argv[0]).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "THEBRAIN_HOME": f"{tmp}/daten"}
        core = [sys.executable, "-m", "thebrain"]
        folder = f"{tmp}/Mein Wissen"
        subprocess.run([sys.executable, ROOT / "werkzeuge" / "beispiel.py", folder], check=True)
        subprocess.run([*core, "vault", "add", folder, "--name", "Mein Wissen"], check=True, cwd=ROOT, env=env)
        subprocess.run([*core, "index", "mein-wissen"], check=True, cwd=ROOT, env=env)
        server = subprocess.Popen([*core, "serve"], cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
        safari = None
        try:
            url = next(m[0] for line in server.stdout if (m := re.search(r"http://\S+", line)))
            safari = Safari()
            errors = visit(safari, url, target)
        finally:
            if safari:
                safari.driver.terminate()
            server.terminate()
            server.wait(timeout=20)
    for error in errors:
        print("Fehler der Oberfläche:", error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
