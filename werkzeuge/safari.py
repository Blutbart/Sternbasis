"""Geht die Oberfläche in Safari durch und legt Bilder davon ab. Nur auf dem Mac, auch im CI.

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
# Versuche auf dem Bildschirm: Womit bleibt das Bild stehen? Art, Größe, Einstellungen, zeichnet das Gehirn
OURS = {"antialias": False, "alpha": False, "powerPreference": "high-performance", "preserveDrawingBuffer": False}
CASES = [["2d", 300, 200, {}, ""], ["webgl2", 300, 200, {}, ""], ["webgl2", 300, 200, OURS, ""], ["webgl2", 1024, 612, OURS, ""],
         ["webgl2", 300, 200, OURS, "gehirn"], ["webgl2", 1024, 612, OURS, "gehirn"], ["webgl2", 1024, 612, OURS, "gehirn, ein Bild"]]
SHOW = """const done = arguments[arguments.length - 1];
(async () => {
  const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h });
  canvas.style.cssText = `position:fixed;left:20px;top:20px;width:${w}px;height:${h}px;z-index:9`;
  document.body.append(canvas);
  let draw;
  if (more) {
    const { arrange, createBrain, loadModel } = await import('/static/gehirn.js'), get = async (path) => (await fetch(path)).json();
    const vault = (await get('/api/app')).vaults[0], own = vault.brains.find((b) => b.kind === 'brain'), model = await loadModel();
    const brain = createBrain(canvas, model);
    brain.show(arrange(model, await get(`/api/v/${vault.id}/brain?b=${encodeURIComponent(own.id)}`)));
    brain.resize(w, h);
    brain.settle();
    draw = (n) => {
      if (more.includes('ein Bild') && n) return;
      brain.step(0.016);
      brain.render();
    };
  } else {
    const c = canvas.getContext(kind, options);
    draw = (n) => {
      if (kind === '2d') {
        c.fillStyle = n % 2 ? 'red' : 'orange';
        return c.fillRect(0, 0, w, h);
      }
      c.clearColor(1, n % 2 ? 0 : 0.6, 0, 1);
      return c.clear(c.COLOR_BUFFER_BIT);
    };
  }
  let frames = 0, last = 0, longest = 0, lost = 0;
  canvas.addEventListener('webglcontextlost', () => lost++);
  const start = performance.now();
  await new Promise((end) => {
    const tick = (now) => {
      if (last) longest = Math.max(longest, now - last);
      last = now;
      draw(frames++);
      if (now - start < 5000) requestAnimationFrame(tick);
      else end();
    };
    requestAnimationFrame(tick);
  });
  return `${frames} Bilder in ${Math.round(performance.now() - start)} ms, längste Pause ${Math.round(longest)}, verloren ${lost}`;
})().then(done, (error) => done(`Fehler: ${error.stack ?? error}`));"""
STAGE = "return document.body.classList.contains('alsliste') ? `nein, Liste. ${document.querySelector('#meldung').innerText}` : 'ja'"
READY = "return !document.body.classList.contains('laedt')"


class Safari:
    """So viel vom WebDriver-Protokoll, wie hier nötig ist."""

    def __init__(self):
        self.area = None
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

    def fit(self):
        """Fenster so groß wie nötig, aber nicht über den Bildschirm hinaus."""
        wide, high = self.run("return [screen.availWidth, screen.availHeight]")
        self.area = {"x": 0, "y": 30, "width": min(1360, wide), "height": min(900, high - 10)}
        self.call("/window/rect", self.area)

    def picture(self, path):
        take = ["screencapture", "-x", "-R", ",".join(str(self.area[k]) for k in ("x", "y", "width", "height")), path]
        if subprocess.run(take, check=False).returncode or not path.exists():
            path.write_bytes(base64.b64decode(self.call("/screenshot")))

def visit(safari, url, target):
    safari.fit()
    safari.call("/url", {"url": url})
    here = safari.run("return location.href")
    for number, case in enumerate(CASES):
        safari.call("/url", {"url": re.match(r"http://[^/]+", here)[0] + "/static/gehirn.js"})
        print("Versuch", number, case, "→", safari.run(f"const [kind, w, h, options, more] = {json.dumps(case)};\n" + SHOW, "async"))
        safari.picture(target / f"versuch{number}.png")
    safari.call("/url", {"url": here})
    safari.run(WATCH)
    safari.wait(READY)
    print("3D:", safari.run(STAGE))
    print("Leinwand:", safari.run(CANVAS, "async"))
    for look, names in (("", PLACES), ("dunkel-", DARK)):
        if look:
            safari.run("document.querySelector('#licht').click()")
        for name in names:
            safari.run(f"location.hash = '{PLACES[name]}'")
            time.sleep(2.5)   # Kamerafahrt abwarten
            safari.picture(target / f"{look}{name}.png")
            print(look + name, "|", " ".join(safari.run("return document.querySelector('#tafel').innerText").split())[:90])
            print("    rollt:", safari.run(ROLLS) or "nichts")
    print("Leinwand:", safari.run(CANVAS, "async"))
    print("3D:", safari.run(STAGE))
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
