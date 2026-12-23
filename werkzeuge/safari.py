"""Geht die Oberfläche in Safari durch und legt Bilder davon ab. Nur auf dem Mac, auch im CI.

    python3 werkzeuge/safari.py ZIELORDNER

Safari hat denselben Unterbau (WebKit) wie das Fenster der App. Zu sehen ist ein erfundenes Beispiel-Brain, eigene
Ordner bleiben unberührt. Einmal vorher nötig, im Terminal: sudo safaridriver --enable
Auf Safaris eigenen Bildern fehlt das 3D-Bild. Darum wird es von der Leinwand gelesen und für die Aufnahme darübergelegt.
Das erste Bild, „vergleich“, ist eine schlichte Seite ohne Sternbasis. Bleibt schon sie leer, taugen die Aufnahmen auf
diesem Rechner nichts, etwa in einer virtuellen Maschine. Meldet die Oberfläche einen Fehler, endet das Werkzeug mit 1.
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
    "station": "#/", "bereich": "#/bereich/garten", "seite": PAGE, "suche": "#/suche?q=strom", "fragen": "#/fragen",
    "regeln": "#/regeln", "pflege": "#/pflege", "eingang": "#/eingang", "neu": "#/neu", "ordner": "#/einstellungen",
    "aussehen": "#/einstellungen/aussehen", "geraete": "#/einstellungen/geraete", "hilfe": "#/hilfe",
}
DARK = ("station", "seite", "regeln")
PLAIN = """document.body.innerHTML = `<h1>Vergleich</h1><p>Text auf der Seite</p><button>Knopf</button>
  <p style="position:fixed;top:40px;right:40px;padding:20px;background:#fc3">Fest</p>`"""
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
# Wie flüssig läuft eine Drehung?
PACE = """const done = arguments[arguments.length - 1], canvas = document.querySelector('#buehne'), start = performance.now();
let frames = 0, last = 0, longest = 0;
canvas.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }));
requestAnimationFrame(function look(now) {
  if (last) longest = Math.max(longest, now - last);
  last = now;
  if (++frames && now - start < 3000) return requestAnimationFrame(look);
  return done(`${frames} Bilder in ${Math.round(now - start)} ms, längste Pause ${Math.round(longest)} ms, `
    + `${canvas.width}×${canvas.height} für ${innerWidth}×${innerHeight} bei ${devicePixelRatio}`);
});"""
# Liest das 3D-Bild gleich nach dem Zeichnen von der Leinwand, danach ist ihr Speicher leer, und legt es als normales Bild darüber.
COPY = """const done = arguments[arguments.length - 1], canvas = document.querySelector('#buehne'), gl = canvas.getContext('webgl2');
if (document.body.classList.contains('alsliste')) return done('Liste');
dispatchEvent(new Event('resize')); // zeichnet neu, ohne etwas zu bewegen
return requestAnimationFrame(() => {
  const { width, height } = canvas, raw = new Uint8Array(width * height * 4), row = width * 4;
  gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, raw);
  const copy = Object.assign(document.createElement('canvas'), { width, height, id: 'abbild' }), pen = copy.getContext('2d');
  const image = pen.createImageData(width, height), colors = new Set();
  for (let y = 0; y < height; y++) image.data.set(raw.subarray(y * row, (y + 1) * row), (height - 1 - y) * row);
  for (let i = 0; i < raw.length; i += 404) colors.add((raw[i] << 16) | (raw[i + 1] << 8) | raw[i + 2]);
  pen.putImageData(image, 0, 0);
  copy.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;z-index:' + getComputedStyle(canvas).zIndex;
  canvas.after(copy);
  done(`${colors.size} Farben${gl.isContextLost() ? ', Grafikkarte weg' : ''}`);
});"""
STAGE = "return document.body.classList.contains('alsliste') ? `nein, Liste. ${document.querySelector('#meldung').innerText}` : 'ja'"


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
                session = self.call("", {"capabilities": {"alwaysMatch": {"browserName": "safari"}}})
                self.base += "/" + session["sessionId"]
                print("Safari", {k: v for k, v in session["capabilities"].items() if "ersion" in k})
                return
            except urllib.error.HTTPError as e:
                raise SystemExit(f"Safari startet nicht: {e.read().decode(errors='replace')[:600]}") from None
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
        raise SystemExit("safaridriver antwortet nicht. Hilft „sudo safaridriver --enable“?")

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.load(answer)["value"]

    def run(self, script, kind="sync"):
        return self.call("/execute/" + kind, {"script": script, "args": []})

    def wait(self, script):
        for _ in range(150):
            if self.run(script):
                return
            time.sleep(0.2)
        print("Wartet vergeblich auf:", script[:120])

    def picture(self, path):
        seen = self.run(COPY, "async")
        path.write_bytes(base64.b64decode(self.call("/screenshot")))
        self.run("document.querySelector('#abbild')?.remove()")
        return seen


def visit(safari, url, target):
    wide, high = safari.run("return [screen.availWidth, screen.availHeight]")
    safari.call("/window/rect", {"x": 0, "y": 30, "width": min(1360, wide), "height": min(900, high - 10)})
    safari.call("/url", {"url": "about:blank"})
    safari.run(PLAIN)
    time.sleep(1)
    (target / "vergleich.png").write_bytes(base64.b64decode(safari.call("/screenshot")))
    safari.call("/url", {"url": url})
    safari.run(WATCH)
    safari.wait("return !document.body.classList.contains('laedt')")
    print("3D:", safari.run(STAGE), "|", safari.run(PACE, "async"))
    for look, names in (("", PLACES), ("dunkel-", DARK)):
        if look:
            safari.run("document.querySelector('#licht').click()")
        for name in names:
            safari.run(f"location.hash = '{PLACES[name]}'")
            time.sleep(2.5)   # Kamerafahrt abwarten
            seen = safari.picture(target / f"{look}{name}.png")
            print(look + name, "|", seen, "|", " ".join(safari.run("return document.querySelector('#tafel').innerText").split())[:90])
            print("    rollt:", safari.run(ROLLS) or "nichts")
    print("3D:", safari.run(STAGE), "|", safari.run(PACE, "async"))
    # Fällt die Grafikkarte aus, muss nach ein paar Sekunden die Liste dastehen.
    safari.run("location.hash = '#/'")
    safari.run("document.querySelector('#buehne').getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()")
    safari.wait("return document.body.classList.contains('alsliste')")
    print("Ohne Grafikkarte, 3D:", safari.run(STAGE))
    safari.picture(target / "liste.png")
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
