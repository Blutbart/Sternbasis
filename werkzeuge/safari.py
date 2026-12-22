"""Geht die Oberfläche in Safari durch und legt Bilder davon ab. Nur auf dem Mac, auch im CI.

    python3 werkzeuge/safari.py ZIELORDNER            Safari auf dem Mac
    python3 werkzeuge/safari.py ZIELORDNER iPhone     nachgestelltes iPhone (oder iPad) aus Xcode, gekoppelt wie in echt

Safari hat denselben Unterbau (WebKit) wie das Fenster der App. Zu sehen ist ein erfundenes Beispiel-Brain, eigene
Ordner bleiben unberührt. Einmal vorher nötig, im Terminal: sudo safaridriver --enable
Die Bilder sind Fotos vom Bildschirm, denn auf Safaris eigenen Bildern fehlt das 3D-Bild. Auf dem Mac braucht das Terminal
dafür die Erlaubnis „Bildschirmaufnahme“, und das Fenster muss vorn bleiben.
Meldet die Oberfläche einen Fehler, endet das Werkzeug mit 1.
"""
import base64
import http.cookiejar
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
ON_DEVICE = ("gehirn", "bereich", "seite", "suche", "fragen")
DARK = ("gehirn", "seite", "regeln")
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
# Kommt das 3D-Bild auf der Leinwand an? Schaut während einer Bewegung nach, denn danach ist der Bildspeicher leer.
CANVAS = """const done = arguments[arguments.length - 1], canvas = document.querySelector('#buehne'), gl = canvas.getContext('webgl2');
const small = Object.assign(document.createElement('canvas'), { width: 32, height: 20 }).getContext('2d', { willReadFrequently: true });
const info = gl?.getExtension('WEBGL_debug_renderer_info');
let colors = 0, frames = 0, late = 0;
const start = performance.now();
canvas.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }));
const look = (now) => {
  small.drawImage(canvas, 0, 0, 32, 20);
  const { data } = small.getImageData(0, 0, 32, 20), seen = new Set();
  for (let i = 0; i < data.length; i += 4) seen.add(`${data[i]},${data[i + 1]},${data[i + 2]}`);
  colors = Math.max(colors, seen.size);
  if (++frames < 40 && now - start < 4000) return requestAnimationFrame(look);
  late = Math.round((now - start) / frames);
  return done(`${canvas.width}×${canvas.height} für ${innerWidth}×${innerHeight} bei ${devicePixelRatio}, ${document.visibilityState}, `
    + `${!gl ? 'kein WebGL2' : gl.isContextLost() ? 'Grafikkarte weg' : `Fehler ${gl.getError()}`}, ${info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : '?'}, `
    + `${colors} Farben, ${late} ms je Bild`);
};
requestAnimationFrame(look);"""
# Fünf kleine Leinwände in einer Farbe: Zeigt dieses Safari überhaupt 3D? Die letzte ist zum Vergleich ohne 3D.
PROBE = """const kinds = [['webgl2', {}], ['webgl2', { alpha: false, antialias: false }], ['webgl2', { powerPreference: 'high-performance' }],
  ['webgl2', { preserveDrawingBuffer: true }], ['webgl', {}], ['2d', {}]];
const row = Object.assign(document.createElement('div'), { id: 'probe' });
row.style.cssText = 'position:fixed;left:20px;top:120px;z-index:999;display:flex;gap:10px;background:#fff;padding:10px';
document.body.append(row);
return kinds.map(([kind, options]) => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 60, height: 60 }), c = canvas.getContext(kind, options);
  row.append(canvas);
  if (!c) return `${kind} nein`;
  if (kind === '2d') { c.fillStyle = 'red'; c.fillRect(0, 0, 60, 60); } else { c.clearColor(1, 0, 0, 1); c.clear(c.COLOR_BUFFER_BIT); }
  return `${kind} ja`;
}).join(', ')"""
READY = "return !document.body.classList.contains('laedt')"


class Safari:
    """So viel vom WebDriver-Protokoll, wie hier nötig ist. device: „iPhone“ oder „iPad“, sonst Safari auf dem Mac."""

    def __init__(self, device=""):
        self.device, self.area = device, None
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.driver = subprocess.Popen(["safaridriver", "-p", str(port)])
        self.base = f"http://127.0.0.1:{port}/session"
        wanted = {"browserName": "safari"}
        if device:
            wanted |= {"platformName": "iOS", "safari:useSimulator": True, "safari:deviceType": device}
        for attempt in range(50):
            try:
                session = self.call("", {"capabilities": {"alwaysMatch": wanted}})
                self.base += "/" + session["sessionId"]
                print("Safari", {k: v for k, v in session["capabilities"].items() if "ersion" in k or "device" in k})
                return
            except urllib.error.HTTPError as e:
                raise SystemExit(f"Safari startet nicht: {e.read().decode(errors='replace')[:600]}") from None
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
        raise SystemExit("safaridriver antwortet nicht. Hilft „sudo safaridriver --enable“?")

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=400) as answer:     # ein nachgestelltes iPhone startet erst
            return json.load(answer)["value"]

    def run(self, script, kind="sync"):
        return self.call("/execute/" + kind, {"script": script, "args": []})

    def wait(self, script):
        for _ in range(150):
            if self.run(script):
                return
            time.sleep(0.2)
        print("Wartet vergeblich auf:", script[:120])

    def press(self, text):
        find = f"[...document.querySelectorAll('button, a')].find((e) => e.textContent.trim() === {json.dumps(text)})"
        self.wait(f"return Boolean({find})")
        self.run(f"{find}.click()")

    def fit(self):
        """Fenster so groß wie nötig, aber nicht über den Bildschirm hinaus."""
        wide, high = self.run("return [screen.availWidth, screen.availHeight]")
        self.area = {"x": 0, "y": 30, "width": min(1360, wide), "height": min(900, high - 10)}
        self.call("/window/rect", self.area)

    def picture(self, path):
        if self.device:
            take = ["xcrun", "simctl", "io", "booted", "screenshot", path]
        else:
            take = ["screencapture", "-x", "-R", ",".join(str(self.area[k]) for k in ("x", "y", "width", "height")), path]
        if subprocess.run(take, check=False).returncode or not path.exists():
            path.write_bytes(base64.b64decode(self.call("/screenshot")))

    def dark(self):
        if self.device:
            subprocess.run(["xcrun", "simctl", "ui", "booted", "appearance", "dark"], check=False)
        else:
            self.run("document.querySelector('#licht').click()")


def pairing_link(url) -> str:
    """Schaltet den Zugang für iPhone und iPad ein und holt einen Code, wie am Mac unter „Einstellungen“."""
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    browser.open(url).read()

    def ask(method, path, body):
        head = {"Content-Type": "application/json", "X-TheBrain": "1"}
        request = urllib.request.Request(re.match(r"http://[^/]+", url)[0] + path, json.dumps(body).encode(), head, method=method)
        return json.load(browser.open(request))

    print("Zugang:", {k: v for k, v in ask("PUT", "/api/devices", {"an": True}).items() if k in ("laeuft", "fehler")})
    return ask("POST", "/api/devices/code", {})["url_ip"]


def visit(safari, url, target):
    before = f"{safari.device.lower()}-" if safari.device else ""
    if not safari.device:
        safari.fit()
    safari.call("/url", {"url": pairing_link(url) if safari.device else url})
    safari.run(WATCH)
    if safari.device:
        safari.wait("return document.body.innerText.includes('Koppeln')")
        safari.picture(target / f"{before}koppeln.png")
        safari.press("Koppeln")
        safari.press("Weiter zum Brain")
    safari.wait(READY)
    print("3D:", "nein, Liste" if safari.run("return document.body.classList.contains('alsliste')") else "ja")
    print("Probe:", safari.run(PROBE))
    time.sleep(1)
    safari.picture(target / f"{before}probe.png")
    safari.run("document.querySelector('#probe').remove()")
    print("Leinwand:", safari.run(CANVAS, "async"))
    for look, names in (("", ON_DEVICE if safari.device else PLACES), ("dunkel-", DARK[:2] if safari.device else DARK)):
        if look:
            safari.dark()
        for name in names:
            safari.run(f"location.hash = '{PLACES[name]}'")
            time.sleep(2.5)   # Kamerafahrt abwarten
            safari.picture(target / f"{before}{look}{name}.png")
            print(before + look + name, "|", " ".join(safari.run("return document.querySelector('#tafel').innerText").split())[:90])
            print("    rollt:", safari.run(ROLLS) or "nichts")
    print("Leinwand:", safari.run(CANVAS, "async"))
    return safari.run("return window.fehler")


def main(argv) -> int:
    if not argv or len(argv) > 2 or argv[1:] not in ([], ["iPhone"], ["iPad"]) or sys.platform != "darwin":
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
            safari = Safari(*argv[1:])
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
