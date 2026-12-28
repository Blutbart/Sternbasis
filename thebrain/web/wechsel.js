// Der Wechsel zwischen Station und Gehirn: Die Lichter der Seiten fliegen von ihrem Platz in der einen Welt an ihren Platz in der anderen.
// Dazu der Schlaf: Eine Welt, die niemand sieht, gibt den Speicher der Grafikkarte frei.
import { clamp, h } from './basis.js';

const MOST = 600; // mehr Lichter erkennt niemand einzeln
const LEAVE = 0.35, FLIGHT = 1.15, SPREAD = 0.3; // Sekunden: alte Welt weg, Flug, Abstand zwischen dem ersten und dem letzten Licht
const BACK = 4000; // so lange darf die Grafikkarte zum Aufwachen brauchen

const ease = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);

/** Hebt ab, was eine Bühne gerade zeigt. calm: wenig Bewegung, dann wird nur übergeblendet.
 *  land(stage): dorthin fliegen, sobald sie so weit ist. back(): Es bleibt doch bei der alten Welt. */
export function liftOff(from, { calm = false } = {}) {
  const canvas = h('canvas', { id: 'wechsel', 'aria-hidden': 'true' }), x = canvas.getContext('2d'), scale = Math.min(devicePixelRatio || 1, 2);
  const all = calm ? [] : from.lights(), step = Math.max(1, all.length / MOST), start = Array.from({ length: Math.min(all.length, MOST) }, (_, i) => all[Math.floor(i * step)]);
  const color = () => getComputedStyle(document.body).getPropertyValue('--stage'), ground = [color(), null];
  let time = 0, last = 0, cover = 0, target = null, landing = -1, over = false, finish = null;
  document.body.append(canvas);

  function tick(now) {
    if (over) return;
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
    last = now;
    time += dt;
    if (landing < 0 && target?.ready && time > (calm ? 0.2 : LEAVE)) landing = 0;
    else if (landing >= 0) landing += dt;
    draw();
    if (landing > (calm ? 0.25 : FLIGHT + SPREAD)) return end();
    requestAnimationFrame(tick);
  }

  function draw() {
    const w = innerWidth, high = innerHeight, goal = landing >= 0 && !calm ? new Map(target.lights().map((light) => [light.gid, light])) : null;
    if (canvas.width !== Math.round(w * scale)) canvas.width = Math.round(w * scale);
    if (canvas.height !== Math.round(high * scale)) canvas.height = Math.round(high * scale);
    x.setTransform(scale, 0, 0, scale, 0, 0);
    x.clearRect(0, 0, w, high);
    cover = landing < 0 ? clamp(time / (calm ? 0.2 : LEAVE), 0, 1) : 1 - clamp(calm ? landing / 0.25 : (landing - FLIGHT * 0.45) / (FLIGHT * 0.5), 0, 1);
    x.globalAlpha = cover;
    x.fillStyle = landing >= 0 && ground[1] ? ground[1] : ground[0];
    x.fillRect(0, 0, w, high);
    start.forEach((light, i) => {
      const dice = ((i * 0.618) % 1), t = ease(clamp((landing - dice * SPREAD) / FLIGHT, 0, 1)), aim = goal?.get(light.gid), turn = time * (0.7 + dice) + i;
      const drift = 5 * (1 - t) * clamp(time / LEAVE, 0, 1), sx = light.x + drift * Math.cos(turn), sy = light.y + drift * Math.sin(turn * 0.8);
      const ex = aim?.x ?? sx, ey = aim?.y ?? sy, bend = 0.22 * Math.sin(Math.PI * t) * (i % 2 ? 1 : -1);
      const px = sx + (ex - sx) * t - (ey - sy) * bend, py = sy + (ey - sy) * t + (ex - sx) * bend;
      const begin = light.front ? 1 : 0.35, finalOne = !aim ? 0 : aim.front ? 1 : 0.2, fade = 1 - clamp((landing - FLIGHT * 0.8 - dice * SPREAD) / (FLIGHT * 0.2), 0, 1);
      x.globalAlpha = clamp(time / 0.2, 0, 1) * (begin + (finalOne - begin) * t) * fade;
      x.fillStyle = t < 0.5 || !aim ? light.color : aim.color;
      x.beginPath();
      x.arc(px, py, 1.7 + 1.5 * Math.sin(Math.PI * t), 0, 7);
      x.fill();
    });
    x.globalAlpha = 1;
  }

  function end() {
    if (over) return;
    over = true;
    canvas.remove();
    finish?.();
  }
  requestAnimationFrame(tick);
  return {
    /** Promise: fertig, sobald alle Lichter da sind */
    land(stage) {
      target = stage;
      ground[1] = color();
      return new Promise((done) => {
        finish = done;
        if (over) done();
      });
    },
    end,
  };
}

/** Lässt eine Welt schlafen, solange sie niemand sieht, und weckt sie wieder. Der Browser meldet beides wie einen Ausfall der Grafikkarte. */
export function createNap(canvas) {
  const gl = canvas.getContext('webgl2'), tool = gl?.getExtension('WEBGL_lose_context');
  let timer = 0, asleep = false, gone = false;
  canvas.addEventListener('webglcontextlost', () => { gone = true; });
  canvas.addEventListener('webglcontextrestored', () => { gone = asleep = false; }); // auch wenn sie länger braucht als BACK
  const once = (type, work) => new Promise((done) => {
    const limit = setTimeout(() => finish(false), BACK), heard = () => finish(true);
    const finish = (good) => {
      clearTimeout(limit);
      canvas.removeEventListener(type, heard);
      done(good);
    };
    canvas.addEventListener(type, heard);
    work?.();
  });
  return {
    get asleep() {
      return asleep;
    },
    /** wait: erst nach so vielen Millisekunden. Wer gleich zurückkommt, wartet dann nicht */
    sleep(wait) {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!tool || gone) return;
        asleep = true;
        tool.loseContext();
      }, wait);
    },
    /** Promise: false, wenn die Grafikkarte nicht wiederkommt */
    async rouse() {
      clearTimeout(timer);
      if (!asleep) return !gone;
      if (!gone && !(await once('webglcontextlost'))) return false;
      await new Promise((done) => { setTimeout(done); }); // zurückholen geht erst, wenn der Browser mit der Meldung fertig ist
      const back = await once('webglcontextrestored', () => tool.restoreContext());
      asleep = !back;
      return back;
    },
  };
}
