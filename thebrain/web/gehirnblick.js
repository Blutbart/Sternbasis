// Die Kamera im Gehirn. Von weitem dreht sie sich um die ganze Form, beim Heranzoomen kippt sie auf Straßenhöhe, zuletzt steht sie vor einem Haus.
// Der Abstand (far) läuft dabei logarithmisch von „Gehirn“ bis „Haus“. Hier wird nur gerechnet, nichts gezeichnet.
import { hitHome } from './gehirnstadt.js';
import { add, clamp, cross, dot, length, lerp, mix, multiply, sub, unit } from './raum.js';

export const STREET = 0.24; // Abstand, in dem man auf der Straße steht
const DOOR = 0.105, CLOSEST = 0.075, CLOSE = 0.36; // vor einem Haus, näher geht es nicht, ab hier zielt der Zoom auf Häuser
const WIDE = 24 * Math.PI / 180, TIGHT = 46 * Math.PI / 180; // Öffnungswinkel von weitem und auf der Straße
const FASTEST = 3.2; // so weit geht es in einer Sekunde höchstens heran oder hinaus (Logarithmus des Abstands), sonst reißt das Bild
const LIFT = 0.045, FACADE = -0.34; // Blickhöhe über der Straße, Neigung beim Blick auf eine Fassade
const QUICK = 9 * Math.PI / 180; // dreht sich das Bild beim Zoomen von einem zum nächsten weiter, reißt es
const MIDDLE = [0, 0, -0.1]; // hierhin blickt die Kamera von weitem

const part = (x) => clamp(x, 0, 1);
/** Abstand, aus dem eine Einheit der Form so viele Bildpunkte hoch erscheint */
export const farFor = (high, pixels) => high / (2 * Math.tan(WIDE / 2) * pixels);
export const smooth = (a, b, x) => {
  const t = part((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const heading = (yaw, pitch) => [Math.cos(pitch) * Math.cos(yaw), Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch)];
/** Dreht v um die Achse k */
const turned = (v, k, w) => {
  const c = Math.cos(w), s = Math.sin(w), q = cross(k, v), d = dot(k, v) * (1 - c);
  return [v[0] * c + q[0] * s + k[0] * d, v[1] * c + q[1] * s + k[1] * d, v[2] * c + q[2] * s + k[2] * d];
};
/** Der Teil von v, der quer zu n liegt, als Richtung */
const across = (v, n) => unit(add(v, n, -dot(v, n)));

/** Von einer Richtung zur anderen, gleichmäßig auf dem Kreis */
function swing(a, b, t) {
  const d = clamp(dot(a, b), -1, 1);
  if (d > 0.9995) return unit(mix(a, b, t));
  let q = add(b, a, -d);
  if (length(q) < 1e-4) q = cross(a, [0.3, 0.5, 0.8]);
  const w = Math.acos(d) * t, side = unit(q);
  return add(a.map((v) => v * Math.cos(w)), side, Math.sin(w));
}

// Eine Haltung der Kamera als eine Zahl aus vier Teilen (Quaternion). So dreht sich das Bild von einer zur anderen in einem Zug.
/** z: vom Ziel zum Auge, up: ungefähr oben */
function posed(z, up) {
  const y = across(up, z), x = cross(y, z), m = [x, y, z], trace = x[0] + y[1] + z[2];
  if (trace > 0) {
    const s = Math.sqrt(trace + 1) * 2;
    return [(y[2] - z[1]) / s, (z[0] - x[2]) / s, (x[1] - y[0]) / s, s / 4];
  }
  const i = x[0] > y[1] && x[0] > z[2] ? 0 : y[1] > z[2] ? 1 : 2, j = (i + 1) % 3, k = (i + 2) % 3, s = Math.sqrt(1 + m[i][i] - m[j][j] - m[k][k]) * 2, q = [0, 0, 0, 0];
  q[i] = s / 4;
  q[j] = (m[j][i] + m[i][j]) / s;
  q[k] = (m[k][i] + m[i][k]) / s;
  q[3] = (m[j][k] - m[k][j]) / s;
  return q;
}
/** Zurück zu [z, y] */
const axes = ([a, b, c, d]) => [[2 * (a * c + b * d), 2 * (b * c - a * d), 1 - 2 * (a * a + b * b)], [2 * (a * b - c * d), 1 - 2 * (a * a + c * c), 2 * (b * c + a * d)]];
const alike = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2] + p[3] * q[3];
/** p und -p sind dieselbe Haltung. Hier die von beiden, die näher an q liegt */
const facing = (p, q) => (alike(p, q) < 0 ? p.map((v) => -v) : p);
/** Von Haltung zu Haltung, gleichmäßig. Auf dem kürzeren Weg, mit side = 1 so herum, wie die beiden angegeben sind */
function turnTo(p, q, t, side = alike(p, q) < 0 ? -1 : 1) {
  const w = Math.acos(clamp(alike(p, q) * side, -1, 1)), wide = Math.sin(w), a = wide < 1e-4 ? 1 - t : Math.sin(w * (1 - t)) / wide, b = side * (wide < 1e-4 ? t : Math.sin(w * t) / wide);
  return p.map((v, i) => v * a + q[i] * b);
}

/** Vorwärts auf der Straße: vom Blick von außen abgeleitet, in die Ebene quer zu n gelegt */
function onward(yaw, pitch, n) {
  const d = heading(yaw, pitch);
  return across(add([-d[2] * d[0], -d[2] * d[1], 1 - d[2] * d[2]], d, -0.7), n);
}

/** Ist das Haus eingefahren, ist es nicht zu sehen. Dann fängt es keinen Klick ab, und kein Zoom zielt darauf. */
const stands = (home) => (home.stand ?? 1) > 0.5;

/** solid(): alle Häuser und Bautafeln. frontOf(home): seine Schauseite { n, wide, stops: Höhen der Werbung }, siehe gehirnwerbung.js */
export function createView(model, { solid, frontOf }) {
  const start = model.hullAt([0.7, 0, 0.2]);
  const cam = { yaw: 0.36, pitch: 0.16, far: 4.4, at: start.p, up: start.n, lift: LIFT, turn: 0, tilt: 0, ahead: null, home: null };
  const frame = { w: 1280, h: 800, sx: 0, sy: 0, limit: 4.4 }, shift = [0, 0]; // Fenster, Mitte des freien Platzes, größter Abstand
  let film = null, push = null, rest = null, time = 0, spinning = [0, 0], held = false, limit = frame.limit;
  // rest: Wer mitten im Flug eingreift, sieht die Kamera erst noch dort, wo sie gerade war. Sie geht weich in ihren neuen Stand über: { eye, pose, to, t }
  let apart = 0; // Winkel zwischen dem Blick von weitem und dem auf der Straße: Je größer, desto langsamer geht es hinüber
  // So weit weicht die Kamera nach oben aus, weil sonst ein Haus an ihrer Stelle stünde: asked = nötig, risen = schon erreicht. null: gleich ganz
  let asked = 0, risen = null;
  let quiet = 0, place = null; // so viele Sekunden steht sie schon an ihrem Ort. Dann bleibt risen, wie es ist: Haus und Kamera schöben sich sonst manchmal endlos hin und her
  let way = null; // auf welchem Weg die Kamera gerade kippt: [Blick von weitem, Blick auf der Straße]
  let aimed = null; // wohin der letzte Zoom zielte. Solange der Zeiger ruht, bleibt das Ziel

  /** u: 0 = ganzes Gehirn, 1 = Straße. low: wie weit die Kamera schon auf Straßenhöhe gekippt ist */
  function depth(far) {
    const u = part(Math.log(frame.limit / far) / Math.log(frame.limit / STREET));
    return { u, low: smooth(0.34, 0.76, u), close: smooth(0.06, 0.5, u) };
  }

  /** Wohin die Kamera von selbst gehört: Haltung und Auge für einen Stand c (wie cam). Von weitem steht sie senkrecht, auf der Straße nach dem Boden unter ihr. */
  function stance(c, high = c === cam ? risen : null) {
    const { u, low, close } = depth(c.far), { yaw, pitch, up: n, at } = c, field = lerp(WIDE, TIGHT, smooth(0.3, 0.95, u)), dist = (c.far * Math.tan(WIDE / 2)) / Math.tan(field / 2);
    const ahead = turned(across(c.ahead ?? onward(yaw, pitch, n), n), n, c.turn * low), slope = clamp(0.62 + c.tilt, 0.22, 1.35);
    const whole = posed(heading(yaw, pitch), [0, 0, 1]), street = posed(add(n.map((v) => v * Math.sin(slope)), ahead, -Math.cos(slope)), n), pose = c === cam ? tip(whole, street, low) : turnTo(whole, street, low), [back, up] = axes(pose);
    const focus = mix(MIDDLE, add(at, n, c.lift * low), close), from = add(focus, back, dist);
    const least = Math.min(0.075, 0.012 + c.far * 0.2) * smooth(0.3, 0.7, low), above = close > 0.3 ? outside(from, least) : from, rise = low > 0.3 ? inTheWay(above, c) : 0; // nie in der Form
    const eye = rise || high ? add(above, n, (high ?? rise) * smooth(0.3, 0.6, low)) : above;
    if (c === cam) {
      asked = rise;
      if (!place || length(sub(above, place)) > 1e-6) [place, quiet] = [above, 0];
    }
    return { u, low, close, field, dist, focus, ahead, up: n, rise, eye, pose: eye === from ? pose : posed(unit(sub(eye, focus)), up) };
  }

  /** Kippt vom Blick von weitem zu dem auf der Straße. Liegen beide weit auseinander, wäre mal der eine, mal der andere Weg der kürzere, und das Bild spränge.
   *  Darum bleibt es unterwegs bei dem Weg, auf dem die Kamera losging. */
  function tip(high, street, low) {
    if (film || low === 0 || low === 1) way = null;
    const from = way ? facing(high, way[0]) : high, to = facing(street, way ? way[1] : from);
    way = [from, to];
    apart = 2 * Math.acos(clamp(alike(from, to), -1, 1));
    return turnTo(from, to, low, 1);
  }

  /** Alles, was ein Bild braucht. Im Flug und kurz danach stehen Auge und Haltung noch zwischen zwei Ständen. */
  function look() {
    const own = stance(cam), t = rest ? smooth(0, 1, rest.t) : 1;
    if (rest) rest.to = facing(own.pose, rest.to ?? rest.pose); // zieht jemand weiter, bleibt es bei der Richtung, in der sich das Bild schon dreht
    const { eye, pose } = film ?? (rest ? { eye: outside(mix(rest.eye, own.eye, t), 0.012), pose: turnTo(rest.pose, rest.to, t, 1) } : own), [z, y] = axes(pose);
    return { ...own, eye, pose, x: cross(y, z), y, z, sx: shift[0], sy: shift[1], w: frame.w, h: frame.h, zoom: frame.h / 2 / Math.tan(own.field / 2) };
  }

  /** Schiebt einen Punkt hinaus, bis er mindestens so hoch über der Hülle liegt */
  function outside(p, least) {
    for (let i = 0; i < 3; i++) { // zwischen Kleinhirn und Stamm genügt ein Schritt nicht
      const { n, h } = model.hullAt(p);
      if (h > least - 1e-4) break;
      p = add(p, n, least - h);
    }
    return p;
  }

  /** So viel höher muss die Kamera, damit sie über die Häuser kommt, die an ihrer Stelle stehen */
  function inTheWay(eye, { far, home: own }) {
    let rise = 0;
    for (const home of solid()) {
      const { p, t } = home, a = eye[0] - p[0], b = eye[1] - p[1], c = eye[2] - p[2], high = a * t[0] + b * t[1] + c * t[2];
      const beside = Math.sqrt(Math.max(0, a * a + b * b + c * c - high * high)), wall = Math.hypot(home.wide, home.deep) / 2 + 0.012, reach = wall * (home === own ? 1.12 : 1.1 + 1.1 * part(far / STREET));
      if (high < -0.02 || beside > reach) continue;
      rise = Math.max(rise, (home.high + 0.03 - high) * (1 - smooth(wall, reach, beside)) * smooth(0.35, 0.9, home.stand ?? 1) * (own ? smooth(0.26, 0.46, far) : 1));
    }
    return rise;
  }

  /** Alles zusammen als eine Matrix */
  function matrix(s) {
    const near = Math.max(0.004, Math.min(0.012, s.dist * 0.12), s.dist * 0.06), far = s.dist + 4.5, t = 1 / Math.tan(s.field / 2), d = near - far;
    return multiply([(t * s.h) / s.w, 0, 0, 0, 0, t, 0, 0, -s.sx, -s.sy, (far + near) / d, -1, 0, 0, (2 * far * near) / d, 0],
      [s.x[0], s.y[0], s.z[0], 0, s.x[1], s.y[1], s.z[1], 0, s.x[2], s.y[2], s.z[2], 0, -dot(s.x, s.eye), -dot(s.y, s.eye), -dot(s.z, s.eye), 1]);
  }

  /** Vom Auge durch einen Bildpunkt */
  function ray(px, py, s) {
    const t = Math.tan(s.field / 2), a = ((px / s.w) * 2 - 1 - s.sx) * t * (s.w / s.h), b = (1 - (py / s.h) * 2 - s.sy) * t;
    return { o: s.eye, r: unit([0, 1, 2].map((i) => s.x[i] * a + s.y[i] * b - s.z[i])) };
  }

  /** Was unter einem Bildpunkt liegt: { home } oder { spot } (Stelle der Form) oder null */
  function under(px, py, s = look(), test = stands) {
    const { o, r } = ray(px, py, s), spot = model.hit(o, r), found = s.u > 0.3 ? hitHome(solid(), o, r, (spot?.t ?? 9) + 0.02, test) : null;
    return found ? { home: found.home, t: found.t } : spot && { spot };
  }

  /** Der Blick von weitem, der gerade auf eine Stelle mit der Richtung n nach außen schaut */
  const facingTo = (n) => ({ yaw: Math.atan2(n[1], n[0]), pitch: clamp(Math.asin(clamp(n[2], -1, 1)) * 0.8 + 0.08, -0.25, 0.85) });

  /** Hält einen Flug an, ohne dass das Bild springt. Unterwegs passen Blickrichtung und Stelle nicht zusammen, die eine kann noch vorn liegen und die andere schon hinten:
   *  Von weitem zählt, wo die Kamera steht, aus der Nähe die Stelle. */
  function breakOff() {
    if (!film) return;
    rest = { eye: film.eye, pose: film.pose, t: 0 };
    film = risen = null;
    if (depth(cam.far).low > 0.5) return Object.assign(cam, facingTo(cam.up));
    const out = unit(sub(rest.eye, MIDDLE)), { p, n } = model.hullAt(out.map((v) => v * 0.7));
    Object.assign(cam, { yaw: Math.atan2(out[1], out[0]), pitch: clamp(Math.asin(clamp(out[2], -1, 1)), -0.45, 1.25), at: p, up: n, ahead: null, home: null, turn: 0 });
  }

  // --- Zoomen --------------------------------------------------------------------------------------------------------------------
  /** Das Haus, das dem Zeiger am nächsten steht */
  function closest(o, r, spot) {
    const at = spot ?? add(o, r, cam.far);
    let best = 0.3, found = null;
    for (const home of solid()) {
      if (!stands(home) && home !== cam.home) continue;
      const { p, t, high } = home, a = p[0] + t[0] * high * 0.5 - o[0], b = p[1] + t[1] * high * 0.5 - o[1], c = p[2] + t[2] * high * 0.5 - o[2], l = a * r[0] + b * r[1] + c * r[2];
      if (l < 0.02) continue;
      const w = Math.hypot(a - r[0] * l, b - r[1] * l, c - r[2] * l) + 0.35 * Math.hypot(at[0] - p[0], at[1] - p[1], at[2] - p[2]);
      if (w < best) [best, found] = [w, home];
    }
    return found;
  }

  /** Welche Stelle der Form ein Strahl trifft. Durch den Spalt zwischen den Hälften fällt er bis aufs Kleinhirn oder ganz hindurch: Dann zählt, wo er in die glatte Hülle eintritt. */
  function spotOf(o, r) {
    const spot = model.hit(o, r), end = spot ? spot.t - 0.1 : 9;
    for (let i = 0, t = 0; i < 60 && t < end; i++) {
      const p = add(o, r, t), { h } = model.hullAt(p);
      if (h < 0.004) return { p, t };
      t += Math.max(h * 0.8, 0.004);
    }
    return spot;
  }

  /** Wohin der Zoom geht: zum Haus unter dem Zeiger, sonst zur Stelle der Form. Aus der Nähe immer zu einem Haus.
   *  want: Haus, dessen Schild unter dem Zeiger steht. keep: Bei diesem Haus bleibt es */
  function goalAt(px, py, s, want, keep) {
    if (![want, keep].every((home) => !home || solid().includes(home))) return goalAt(px, py, s); // ein Original auf dem Boden ist kein Haus
    const { o, r } = ray(px, py, s), spot = spotOf(o, r), hit = !keep && !want && s.u > 0.3 ? hitHome(solid(), o, r, (spot?.t ?? 9) + 0.02, stands) : null, near = cam.far < CLOSE;
    const home = keep ?? want ?? hit?.home ?? (near ? closest(o, r, spot?.p) : null);
    if (!home) return { at: model.hullAt(spot ? spot.p : add(o, r, -dot(o, r))).p, lift: LIFT, home: null };
    let high = hit ? dot(sub(add(o, r, hit.t), home.p), home.t) : home.high * 0.55;
    if (near) high = frontOf(home).stops.reduce((a, b) => (Math.abs(b - high) < Math.abs(a - high) ? b : a));
    const over = model.hullAt(add(home.p, home.t, clamp(high, 0.012, Math.max(0.012, home.high * 1.2))));
    return { at: over.p, lift: clamp(over.h, 0.012, 0.2), home };
  }

  /** Dreht den Blick auf die Seite des Hauses, die der Blickrichtung am nächsten liegt, am liebsten auf die mit dem Plakat */
  function faceFront(home, share) {
    const n = cam.up, now = across(cam.ahead, n), side = cross(home.t, home.x), minus = (v) => v.map((x) => -x);
    let next = across(minus(frontOf(home).n), n);
    if (home.lot && dot(next, now) < 0) next = minus(next); // eine Bautafel hat zwei gleiche Seiten
    else if (!home.lot && dot(next, now) < 0.17) [next] = [home.x, minus(home.x), side, minus(side)].map((v) => across(v, n)).sort((a, b) => dot(b, now) - dot(a, now));
    cam.ahead = swing(now, next, share);
  }

  /** Den Blick von weitem in eine Richtung auf der Straße übersetzen. Danach wird sie mitgeführt und nie neu abgeleitet.
   *  Umgesehen hat man sich damit auch: Sonst drehte sich das beim Hinauszoomen alles wieder zurück. */
  function fixAhead(s) {
    cam.ahead = s.ahead;
    cam.turn = 0;
  }

  /** Stellt sich auf die Hülle. Ein Haus steht oft etwas schräg darauf, und vor ihm steht die Kamera wie das Haus. Danach richtet sie sich nach und nach wieder auf. */
  function stand({ p, n }) {
    cam.up = unit(add(n, sub(cam.up, model.hullAt(cam.at).n), 0.9));
    cam.at = p;
  }

  /** Setzt den Ort auf der Hülle. Mit dem Anteil share dreht sich der Blick von außen mit. */
  function settle({ p, n }, share) {
    const before = cam.up;
    stand({ p, n });
    if (!(share > 0)) cam.ahead = null;
    else {
      const k = cross(before, cam.up), s = length(k);
      if (s > 1e-6) {
        const w = Math.atan2(s, dot(before, cam.up)), axis = unit(k), out = turned(heading(cam.yaw, cam.pitch), axis, w * share);
        cam.pitch = clamp(Math.asin(clamp(out[2], -1, 1)), -0.55, 1.25);
        cam.yaw = Math.atan2(out[1], out[0]);
        if (cam.ahead) cam.ahead = turned(cam.ahead, axis, w);
      }
    }
  }

  /** Springt das Bild beim Zoomen, etwa weil das nächste Haus hinter einer Spalte steht, geht es stattdessen weich hinüber. before: das Bild davor */
  function soften(before, dt) {
    const now = look(), turn = 2 * Math.acos(Math.min(1, Math.abs(alike(before.pose, now.pose))));
    if (turn < Math.max(1, dt * 60) * QUICK) return;
    rest = { eye: before.eye, pose: before.pose, t: 0 };
    way = null;
  }

  /** factor unter 1: näher an die Stelle unter dem Zeiger */
  function zoom(factor, px, py, want = null) {
    breakOff();
    const s = look(), before = cam.far, next = clamp(before * factor, CLOSEST, frame.limit);
    if (s.low > 0.01) fixAhead(s);
    if (factor < 1) {
      const near = before < CLOSE, rests = aimed && Math.hypot(px - aimed.x, py - aimed.y) <= 12;
      if (!rests || aimed.near !== near || (time - aimed.time > 0.35 && !(near && cam.home && cam.home === aimed.goal.home))) {
        aimed = { x: px, y: py, near, goal: goalAt(px, py, s, want, rests && near ? cam.home : null) };
      }
      aimed.time = time;
      const { goal } = aimed, share = s.close < 0.15 ? 1 : 1 - (next / before) ** (near ? 2.6 : 1.25);
      settle(model.hullAt(mix(cam.at, goal.at, share)), s.close < 0.15 ? 0 : s.low);
      if (next < 0.6) {
        cam.lift = lerp(cam.lift, goal.lift, share);
        cam.home = goal.home;
        if (cam.home && next < 0.34 && cam.ahead) {
          faceFront(cam.home, share * 0.8);
          cam.tilt = lerp(cam.tilt, FACADE, share);
        }
      }
    } else if (before > 0.1) {
      const share = 1 - (before / next) ** 1.6;
      cam.lift = lerp(cam.lift, LIFT, share);
      cam.tilt = lerp(cam.tilt, 0, share);
      if (next > 0.6) cam.home = null;
    }
    cam.far = next;
  }

  // --- Drehen und Gehen ------------------------------------------------------------------------------------------------------------
  function spin(yaw, pitch) {
    const lean = clamp(cam.pitch + pitch, -0.45, 1.25) - cam.pitch;
    cam.yaw += yaw;
    cam.pitch += lean;
    const along = (v) => turned(turned(v, [0, 0, 1], yaw), [Math.sin(cam.yaw), -Math.cos(cam.yaw), 0], lean);
    if (cam.ahead) cam.ahead = along(cam.ahead);
    if (depth(cam.far).close > 0.01) stand(model.hullAt(along(cam.at))); // die Stelle in der Mitte wandert mit, sonst stünde die Kamera bald auf der falschen Seite
  }

  function roll(dx, dy) {
    const k = 4.2 / Math.min(frame.w, frame.h * 1.3);
    spinning = [-dx * k, dy * k];
    spin(...spinning);
  }

  /** Umsehen auf der Straße. Von weitem gibt es noch nichts zum Umsehen. */
  function lookRound(turn, tilt, share = smooth(0, 0.3, depth(cam.far).low)) {
    cam.turn += turn * share;
    cam.tilt = clamp(cam.tilt + tilt * share, -0.4, 0.7);
  }

  /** Ziehen: von weitem dreht es das Gehirn, auf der Straße geht man damit. turning: umsehen statt gehen */
  function drag(dx, dy, turning = false) {
    breakOff();
    push = null;
    const s = look();
    if (turning) {
      lookRound(-dx * 0.006, dy * 0.005);
      if (s.close < 0.9) roll(dx, dy);
      return;
    }
    if (s.close < 0.9) return roll(dx * (1 - s.low), dy * (1 - s.low));
    fixAhead(s);
    const step = (s.dist * 2 * Math.tan(s.field / 2)) / frame.h, forward = across(sub(s.y, s.z), cam.up), facade = 1 - smooth(0.15, 0.32, cam.far);
    cam.lift = clamp(cam.lift + dy * step * facade, 0.006, 0.16); // vor einem Haus geht es daran hinauf und hinab
    settle(model.hullAt(add(add(cam.at, s.x, -dx * step), forward, dy * step * 1.35 * (1 - facade))), 1);
    if (cam.home) {
      const e = sub(cam.at, cam.home.p);
      if (length(add(e, cam.home.t, -dot(e, cam.home.t))) > 0.022) cam.home = null;
    }
  }

  // --- Hinfliegen ----------------------------------------------------------------------------------------------------------------------
  /** Erst hinaus, dann hinüber, dann hinab. n: Diese Seite soll zum Betrachter zeigen.
   *  Auge und Haltung laufen je auf einem Bogen vom Start zum Ziel. Dazwischen zieht sie ein Punkt weit draußen an, von dem aus die Kamera auf die Mitte blickt.
   *  So kann das Bild weder kreiseln noch durch das Gehirn fahren, wo Start und Ziel auch liegen. */
  function fly({ p, n, far, seconds = 2.6, home = null, ahead = null, turn = 0, tilt = 0, then = null }) {
    const over = model.hullAt(p), s = look(), { yaw, pitch } = facingTo(n);
    const short = Math.atan2(Math.sin(cam.yaw - yaw), Math.cos(cam.yaw - yaw)), wide = Math.acos(clamp(dot(cam.up, over.n), -1, 1));
    const arc = Math.max(0, Math.log(Math.min(frame.limit * 0.62, 0.7 + wide * 1.1) / Math.max(cam.far, far)));
    fixAhead(s);
    const up = home ? home.t : over.n, lift = home ? clamp(dot(sub(p, over.p), up), 0.012, 0.2) : LIFT, to = { yaw, pitch, far, at: over.p, up, lift, turn, tilt, home, ahead: ahead ? across(ahead, up) : onward(yaw, pitch, up) };
    const goal = stance(to).eye, half = swing(unit(s.eye), unit(goal), 0.5), out = heading(Math.atan2(half[1], half[0]), clamp(Math.asin(clamp(half[2], -1, 1)), -0.45, 1.1));
    const reach = Math.max((length(s.eye) + length(goal)) / 2, 1.1 + 2.4 * (Math.acos(clamp(dot(unit(s.eye), unit(goal)), -1, 1)) / Math.PI));
    push = rest = null;
    spinning = [0, 0];
    film = { t: 0, seconds, arc, then, risen: null, eye: s.eye, pose: s.pose, first: { eye: s.eye, pose: s.pose }, over: { eye: out.map((v) => v * reach), pose: posed(out, [0, 0, 1]) }, from: { ...cam, yaw: yaw + short }, to };
    cam.home = home;
  }

  const follow = (now, goal, dt) => (now === null ? goal : now + (goal - now) * (1 - Math.exp(-dt * 10)));

  function flyOn(dt) {
    const f = film, { from: a, to: b, first, over } = f;
    f.t = Math.min(1, f.t + dt / Math.max(f.seconds, 1e-3));
    const k = f.t < 0.5 ? 4 * f.t ** 3 : 1 - (2 - 2 * f.t) ** 3 / 2, skin = model.hullAt(swing(unit(a.at), unit(b.at), k).map((v) => v * lerp(length(a.at), length(b.at), k)));
    if (f.t >= 1) {
      Object.assign(cam, b);
      risen = f.risen;
      film = way = null;
      return f.then?.();
    }
    const end = k < 0.5 ? a : b, hold = Math.abs(2 * k - 1) ** 6, goal = stance(b, f.risen); // an den Enden genau der gewünschte Ort, dazwischen der auf der Hülle
    f.risen = follow(f.risen, goal.rise, dt);
    for (const key of ['yaw', 'pitch', 'turn', 'tilt', 'lift']) cam[key] = lerp(a[key], b[key], k);
    cam.far = Math.exp(lerp(Math.log(a.far), Math.log(b.far), k) + f.arc * 3.6 * k * (1 - k));
    cam.at = mix(skin.p, end.at, hold);
    cam.up = unit(mix(skin.n, end.up, hold));
    cam.ahead = swing(across(a.ahead, cam.up), across(b.ahead, cam.up), k);
    f.pose = turnTo(turnTo(first.pose, over.pose, k), turnTo(over.pose, goal.pose, k), k);
    f.eye = outside(mix(mix(first.eye, over.eye, k), mix(over.eye, goal.eye, k), k), 0.012 + 0.1 * smooth(0, 0.1, k) * smooth(1, 0.9, k));
  }

  /** Vor die Seite mit dem Plakat, so nah, dass das Haus gerade ins Bild passt */
  function toHome(home, { far = clamp(home.high * 3.34, 0.17, 0.44), ...more } = {}) {
    const { n, stops } = frontOf(home);
    fly({ p: add(home.p, home.t, far < 0.2 ? stops[0] : home.high * 0.55), n: home.t, far, home, ahead: n.map((v) => -v), tilt: FACADE, ...more });
  }

  const whole = () => cam.far >= frame.limit * 0.97;

  /** Der freie Platz ändert sich, etwa durch die Tafel: Der größte Abstand geht weich mit. Wer das ganze Gehirn sieht, sieht es weiter ganz. */
  function widen(share) {
    const all = whole(), before = frame.limit, gap = limit - before, changes = Math.abs(gap) > 1e-3;
    frame.limit = changes ? before + gap * share : limit;
    if (film?.whole) film.to.far = frame.limit;
    else if (!film) cam.far = all && changes ? lerp(cam.far * (frame.limit / before), frame.limit, share) : Math.min(cam.far, frame.limit);
    return frame.limit !== limit;
  }

  /** Eine Runde weiter. drift: wie schnell sich das Gehirn von selbst dreht. calm: Bei wenig Bewegung weicht die Kamera sofort aus. true, solange sich etwas bewegt */
  function step(dt, drift = 0, calm = false) {
    time += dt;
    let moving = widen(1 - Math.exp(-dt * 6));
    if (rest) {
      rest.t += dt / 0.9;
      if (rest.t >= 1) rest = null;
      moving = true;
    }
    [frame.sx, frame.sy].forEach((goal, i) => {
      const gap = goal - shift[i];
      if (Math.abs(gap) > 4e-4) moving = true;
      shift[i] = Math.abs(gap) > 4e-4 ? shift[i] + gap * (1 - Math.exp(-dt * 6)) : goal;
    });
    if (film) {
      flyOn(dt);
      return true;
    }
    quiet += dt;
    if (quiet < (calm ? 0.2 : 1.5)) {
      if (Math.abs(asked - (risen ?? asked)) > 1e-4) moving = true;
      risen = calm ? null : follow(risen, asked, dt);
    } else risen ??= asked;
    if (push) {
      const most = FASTEST * Math.min(1, 1.5 / apart) * dt, rest = clamp(push.rest * (1 - Math.exp(-dt * 14)), -most, most), { x, y, want } = push;
      push.rest -= rest;
      const left = push, before = look();
      zoom(Math.exp(rest), x, y, want);
      soften(before, dt);
      push = Math.abs(left.rest) > 1e-3 ? left : null;
      return true;
    }
    if (Math.abs(spinning[0]) + Math.abs(spinning[1]) > 1e-4) {
      if (!held) spin(spinning[0] * dt * 60, spinning[1] * dt * 60);
      const fade = Math.exp(-dt * (held ? 25 : 5));
      spinning = spinning.map((v) => v * fade);
      return true;
    }
    if (drift) spin(dt * drift, 0);
    return moving || Boolean(drift);
  }

  /** Häuser direkt vor der Kamera und zwischen ihr und dem Haus im Blick fahren ein: home.stand läuft auf 0. true, solange sich eines bewegt */
  function makeWay(s, dt) {
    const main = cam.home && s.low > 0.6 ? cam.home : null, fast = Boolean(film || rest), quick = 1 - Math.exp(-dt * (fast || push ? 14 : 7)); // im Flug weichen sie früher aus
    const from = fast ? 0.09 : Math.min(0.055, s.dist * 0.5), to = fast ? 0.2 : Math.min(0.105, s.dist * 0.92);
    const line = sub(s.focus, s.eye), long = length(line), d = unit(line), wide = main ? frontOf(main).wide / 2 : 0;
    let moving = false;
    for (const home of solid()) {
      const { p, t, high } = home;
      let wanted = 1;
      if (home !== main && (s.low > 0.05 || fast)) {
        const a = p[0] - s.eye[0], b = p[1] - s.eye[1], c = p[2] - s.eye[2], h = Math.min(0.06, high * 0.8), gap = Math.hypot(a + t[0] * h, b + t[1] * h, c + t[2] * h);
        wanted = smooth(from, to, gap);
        if (main && gap < long + 0.2) { // Abstand der Hausachse von der Sichtlinie
          const slant = dot(d, t), along = a * d[0] + b * d[1] + c * d[2], up = a * t[0] + b * t[1] + c * t[2], q = 1 - slant * slant, near = Math.hypot(home.wide, home.deep) / 2;
          const y = clamp((q > 1e-4 ? (along - up * slant) / q : along) * slant - up, 0, high), x = clamp(along + y * slant, 0, long), share = x / long;
          const off = Math.hypot(a + t[0] * y - d[0] * x, b + t[1] * y - d[1] * x, c + t[2] * y - d[2] * x), beside = Math.sqrt(Math.max(0, a * a + b * b + c * c - up * up));
          if (-up < high + 0.03) wanted = Math.min(wanted, smooth(near + 0.008, (near + 0.008) * 1.5, beside));
          if (share < 0.93) wanted = Math.min(wanted, smooth(near * 0.9, near * 1.25, off - wide * share));
        }
      }
      const now = home.stand ?? 1, gap = wanted - now;
      home.stand = Math.abs(gap) > 0.004 ? now + gap * quick : wanted;
      if (home.stand > 0) { // höher als das Auge steht nie ein Haus an dessen Stelle, so schnell es auch herankommt
        const e = sub(s.eye, p), up = dot(e, t);
        if (up > 0 && up < high && Math.abs(dot(e, home.x)) < home.wide / 2 && Math.abs(dot(e, cross(t, home.x))) < home.deep / 2) home.stand = Math.min(home.stand, Math.max(0, up - 0.006) / high);
      }
      if (home.stand !== now) moving = true;
    }
    return moving;
  }

  return {
    cam, frame, look, matrix, ray, under, zoom, drag, spin, fly, toHome, step, makeWay,
    /** Ort im Raum → Bildpunkt und Entfernung in Blickrichtung */
    project(p, s) {
      const v = sub(p, s.eye), z = -dot(v, s.z);
      return { x: (dot(v, s.x) / z) * s.zoom + (s.w / 2) * (1 + s.sx), y: (s.h / 2) * (1 - s.sy) - (dot(v, s.y) / z) * s.zoom, z };
    },
    /** Neues Maß des Fensters, siehe frame. now: ohne Übergang */
    fit({ limit: next, ...size }, now = false) {
      Object.assign(frame, size);
      limit = next;
      if (!now) return;
      [shift[0], shift[1]] = [frame.sx, frame.sy];
      widen(1);
    },
    /** Zoom sammeln, step() führt ihn weich aus. log: Logarithmus des Faktors, unter 0 = näher */
    push(log, x, y, want = null) {
      breakOff();
      push = { rest: clamp((push?.rest ?? 0) + log, -4, 4), x, y, want };
    },
    /** Weich auf einen bestimmten Abstand zoomen, für den Regler */
    pushTo(far, x, y, want = null) {
      breakOff();
      push = { rest: Math.log(far / cam.far), x, y, want };
    },
    /** Umsehen mit zwei Fingern: drehen und neigen */
    twist: (turn, tilt) => lookRound(turn, tilt),
    /** Der Inhalt ist neu gebaut: find(home) liefert dasselbe Haus in der neuen Stadt oder null */
    swap(find) {
      const same = (home) => home && (find(home) ?? null);
      cam.home = same(cam.home);
      if (film) film.to.home = same(film.to.home);
      if (push) push.want = same(push.want);
      aimed = place = null;
    },
    /** Das ganze Gehirn */
    toWhole({ yaw = null, pitch = 0.16, seconds = 2.2 } = {}) {
      if (!film && whole() && yaw === null) return;
      const n = yaw === null ? cam.up : heading(yaw, pitch);
      fly({ p: yaw === null ? cam.at : n.map((v) => v * 0.7), n, far: frame.limit, seconds });
      if (yaw !== null) film.to.pitch = pitch;
      film.whole = true;
    },
    /** Stellung des Reglers: 0 = ganzes Gehirn, 1 = vor einem Haus */
    get level() { return part(Math.log(frame.limit / cam.far) / Math.log(frame.limit / DOOR)); },
    farOf: (level) => frame.limit * (DOOR / frame.limit) ** part(level),
    get whole() { return film ? Boolean(film.whole) : whole(); },
    get flying() { return Boolean(film); },
    get pushing() { return Boolean(push); },
    set held(value) {
      held = value;
      if (value) spinning = [0, 0];
    },
    /** Sofort ankommen, für Tests und bei wenig Bewegung */
    arrive() {
      if (film) flyOn(film.seconds + 1);
      [shift[0], shift[1]] = [frame.sx, frame.sy];
      widen(1);
    },
    halt() {
      breakOff();
      push = null;
      spinning = [0, 0];
    },
  };
}
