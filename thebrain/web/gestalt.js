// Die Lichtgestalt, die durch die Reise führt: Form laden, Haltung ausrechnen, zeichnen. Gebaut wird sie von werkzeuge/sternenbasis/gestalt.py.
import { cross, dot, plus, smooth, times, unit } from './film.js';
import { FIGURE_SHADERS } from './gestaltshader.js';

let files = null;
export const loadFigure = () => (files ??= (async () => {
  const load = async (name) => { const r = await fetch(`/static/sternenbasis/${name}`); if (!r.ok) throw new Error(`${name}: ${r.status}`); return r; };
  const [head, data] = await Promise.all([load('gestalt.json').then((r) => r.json()), load('gestalt.bin.gz').then((r) => r.arrayBuffer())]);
  return { head, data };
})().catch((error) => { files = null; throw error; }));

// --- Haltung ------------------------------------------------------------------------------------------------------------------------
/** Haltungen für den linken Arm: Richtung von Ober- und Unterarm und Hand, wohin die Handfläche schaut, wie krumm die Finger sind, ob der
 *  Zeigefinger zeigt. x nach außen, y nach oben, z nach vorn, rechts gilt dasselbe gespiegelt. */
export const POSES = {
  ruhig: { upper: [0.34, -0.93, 0.02], fore: [0.10, -0.74, 0.66], hand: [0.02, -0.80, 0.60], palm: [-0.90, -0.20, -0.30], curl: 0.34 },
  offen: { upper: [0.60, -0.74, 0.30], fore: [0.56, 0.02, 0.83], hand: [0.62, 0.10, 0.78], palm: [-0.30, 0.94, 0.12], curl: 0.10 },
  weit: { upper: [0.86, -0.42, 0.28], fore: [0.86, 0.32, 0.40], hand: [0.92, 0.22, 0.32], palm: [-0.05, 0.62, 0.78], curl: 0.04 },
  hebt: { upper: [0.56, -0.62, 0.55], fore: [0.18, 0.90, 0.40], hand: [0.14, 0.97, 0.18], palm: [-0.20, -0.10, 0.97], curl: 0.12 },
  zeigt: { upper: [0.84, -0.36, 0.40], fore: [0.90, 0.16, 0.40], hand: [0.95, 0.14, 0.28], palm: [-0.10, -0.95, 0.20], curl: 0.95, point: 1 },
  gefaltet: { upper: [0.42, -0.88, 0.22], fore: [-0.66, 0.08, 0.75], hand: [-0.86, 0.12, 0.50], palm: [-0.10, 0.92, -0.30], curl: 0.30 },
  achsel: { upper: [0.50, -0.86, 0.06], fore: [0.64, 0.36, 0.68], hand: [0.90, 0.10, 0.42], palm: [-0.05, 0.98, 0.15], curl: 0.16 },
  mund: { upper: [0.40, -0.78, 0.48], fore: [-0.46, 0.78, 0.42], hand: [-0.40, 0.90, 0.10], palm: [-0.55, -0.20, -0.80], curl: 0.85, point: 1 },
};

// Drehungen als drei Spalten
const frame = (a, b) => { const x = unit(a), y = unit(plus(b, x, -dot(b, x))); return [x, y, cross(x, y)]; };
const turn = (m, v) => plus(plus(times(m[0], v[0]), m[1], v[1]), m[2], v[2]);
const both = (m, n) => n.map((v) => turn(m, v));
const from = (rest, now) => [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map((e) => turn(now, [dot(rest[0], e), dot(rest[1], e), dot(rest[2], e)])); // dreht rest nach now
const spin = (axis, a) => { const c = Math.cos(a), s = Math.sin(a); return [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map((e) => plus(plus(times(e, c), cross(axis, e), s), axis, dot(axis, e) * (1 - c))); };
const ONE = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];

// Zwischen zwei Haltungen drehen sich Arme und Hände auf dem kürzesten Weg und gleichmäßig. Würde nur gemischt, schnellte die Hand auf halbem Weg herum.
const swing = (a, b, u) => { const c = Math.min(1, Math.max(-1, a.reduce((sum, v, i) => sum + v * b[i], 0))), w = Math.acos(c), s = Math.sin(w); return s < 1e-4 ? a : a.map((v, i) => (v * Math.sin((1 - u) * w) + b[i] * Math.sin(u * w)) / s); };
/** Drehung als vier Zahlen, aus drei Spalten */
function whirl([x, y, z]) {
  const q = [1 + x[0] + y[1] + z[2], 1 + x[0] - y[1] - z[2], 1 - x[0] + y[1] - z[2], 1 - x[0] - y[1] + z[2]].map((v) => Math.sqrt(Math.max(0, v)) / 2), most = q.indexOf(Math.max(...q)), k = 1 / (4 * q[most]);
  const a = (y[2] - z[1]) * k, b = (z[0] - x[2]) * k, c = (x[1] - y[0]) * k, xy = (x[1] + y[0]) * k, xz = (z[0] + x[2]) * k, yz = (y[2] + z[1]) * k;
  return [[q[0], a, b, c], [a, q[1], xy, xz], [b, xy, q[2], yz], [c, xz, yz, q[3]]][most];
}
const mixed = (a, b, u) => { // Hand und Handfläche gemeinsam
  const p = whirl(frame(a.hand, a.palm)), q = whirl(frame(b.hand, b.palm)), [w, x, y, z] = swing(p, p.reduce((sum, v, i) => sum + v * q[i], 0) < 0 ? q.map((v) => -v) : q, u);
  return { hand: [1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)], palm: [2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)] };
};

/** Haltung zur Sekunde t. track: [[Sekunde, Name], …], jede ist nach takes Sekunden eingenommen */
export function poseAt(track, t, takes = 1.1) {
  const i = Math.max(0, track.findLastIndex(([at]) => t >= at)), b = POSES[track[i][1]], a = i ? POSES[track[i - 1][1]] : b, u = i ? smooth(0, takes, t - track[i][0]) : 1, late = i ? smooth(0.12, 1.25, (t - track[i][0]) / takes) : 1; // die Hand folgt dem Arm
  const blend = (k) => (a[k] ?? 0) * (1 - late) + (b[k] ?? 0) * late;
  return { upper: swing(unit(a.upper), unit(b.upper), u), fore: swing(unit(a.fore), unit(b.fore), u), ...mixed(a, b, late), curl: blend('curl'), point: blend('point') };
}

/** Rechnet aus einer Haltung die Lage aller Knochen: je Knochen drei Zeilen zu vier Zahlen. pose: { left, right, head: [drehen, nicken, neigen], lean: [drehen, vor] } */
export function bonesOf(bones, { left, right, head = [0, 0, 0], lean = [0, 0] }) {
  const turns = [], places = [], out = new Float32Array(bones.length * 12);
  const set = (i, r) => {
    const [, up, at] = bones[i];
    turns[i] = r;
    places[i] = up < 0 ? at : plus(places[up], turn(turns[up], plus(at, bones[up][2], -1)));
    const move = plus(places[i], turn(r, at), -1);
    for (let row = 0; row < 3; row++) out.set([r[0][row], r[1][row], r[2][row], move[row]], i * 12 + row * 4);
  };
  const chest = both(spin([0, 1, 0], lean[0]), spin([1, 0, 0], lean[1])), look = both(spin([0, 1, 0], head[0]), both(spin([1, 0, 0], head[1]), spin([0, 0, 1], head[2])));
  set(0, ONE);
  set(1, chest);
  set(2, both(chest, both(spin([0, 1, 0], head[0] * 0.4), spin([1, 0, 0], head[1] * 0.3))));
  set(3, both(chest, look));
  for (const [first, pose, s] of [[4, left, 1], [12, right, -1]]) {
    const own = (v) => turn(chest, [v[0] * s, v[1], v[2]]), at = (i) => bones[first + i][2], [shoulder, elbow, wrist] = [0, 1, 2].map(at);
    const upper0 = unit(plus(elbow, shoulder, -1)), fore0 = unit(plus(wrist, elbow, -1)), palm0 = unit(plus([0, 0, 1], fore0, -fore0[2])), down = [0, -1, 0];
    const upper = own(pose.upper), fore = own(pose.fore), hinge0 = unit(cross(upper0, plus(fore0, [0, 0, 1], 0.5))), hinge = unit(cross(upper, plus(fore, own([0, 0, 1]), 0.12)));
    set(first, from(frame(upper0, hinge0), frame(upper, hinge)));
    set(first + 1, from(frame(fore0, down), frame(fore, plus(down, own([0, 0, -1]), 0.35)))); // der Ärmel hängt immer nach unten
    const hand = from(frame(fore0, palm0), frame(own(pose.hand), own(pose.palm)));
    set(first + 2, hand);
    const axis = unit(cross(fore0, palm0)), bend = (a) => both(hand, spin(axis, a)), straight = pose.curl * (1 - pose.point);
    set(first + 3, bend(straight * 0.8));
    set(first + 4, bend(pose.curl * 0.95));
    set(first + 5, bend(pose.curl * 2.4));
    set(first + 6, bend(straight * 2.0));
    set(first + 7, both(hand, spin(unit(plus(fore0, axis, 0.6 * s)), -s * pose.curl * 0.5)));
  }
  return out;
}

// --- Zeichnen -------------------------------------------------------------------------------------------------------------------------
/** Zeichnet state.figures: { matrix (siehe placed), left, right, head, lean, here: 0 bis 1 erschienen, seed, force } */
export function createFigure({ gl, program, buffer }, { head, data }, state) {
  const programs = Object.fromEntries(Object.entries(FIGURE_SHADERS).map(([name, source]) => [name, program(source)])), shape = gl.createVertexArray();
  gl.bindVertexArray(shape);
  const kept = [buffer(gl.ARRAY_BUFFER, new Uint8Array(data, 0, head.points * head.stride))];
  for (const [at, size, type, whole, offset] of [[0, 3, gl.SHORT, false, 0], [1, 3, gl.BYTE, false, 8], [2, 1, gl.UNSIGNED_BYTE, false, 11], [3, 4, gl.UNSIGNED_BYTE, true, 12], [4, 4, gl.UNSIGNED_BYTE, false, 16]]) {
    gl.enableVertexAttribArray(at);
    if (whole) gl.vertexAttribIPointer(at, size, type, head.stride, offset);
    else gl.vertexAttribPointer(at, size, type, true, head.stride, offset);
  }
  kept.push(buffer(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(data, head.points * head.stride, head.indices)));
  gl.bindVertexArray(null);

  function use(name, v, day, figure, bones) {
    const { p, at } = programs[name];
    gl.useProgram(p);
    gl.uniformMatrix4fv(at.uView, false, v.view);
    gl.uniformMatrix4fv(at.uModel, false, figure.matrix);
    gl.uniform4fv(at.uBones, bones);
    gl.uniform3fv(at.uEye, v.eye);
    gl.uniform3fv(at.uLight, v.key);
    const m = figure.matrix, tone = [-0.80, 0.42, 0.42]; // in ihren eigenen Richtungen
    gl.uniform3fv(at.uSide, unit([0, 1, 2].map((r) => m[r] * tone[0] + m[4 + r] * tone[1] + m[8 + r] * tone[2])));
    gl.uniform3f(at.uForm, figure.here ?? 1, figure.seed ?? 0, figure.force ?? 1);
    for (const [key, value] of [['uTime', state.time], ['uDay', day], ['uPixel', v.pixel], ['uSize', head.scale]]) gl.uniform1f(at[key], value);
    return at;
  }

  return {
    over(v, day) {
      for (const figure of state.figures ?? []) {
        if ((figure.here ?? 1) <= 0) continue;
        const bones = bonesOf(head.bones, figure), at = use('body', v, day, figure, bones), draw = () => gl.drawElements(gl.TRIANGLES, head.indices, gl.UNSIGNED_SHORT, 0);
        gl.bindVertexArray(shape);
        gl.uniform1f(at.uPass, 2);
        draw();
        gl.uniform1f(at.uPass, 0);
        gl.depthMask(true);
        gl.colorMask(false, false, false, false);
        draw();
        gl.colorMask(true, true, true, true);
        gl.depthMask(false);
        gl.uniform1f(at.uPass, 1);
        draw();
        use('mote', v, day, figure, bones);
        gl.drawArrays(gl.POINTS, 0, head.points);
        gl.bindVertexArray(null);
      }
    },
    release() {
      for (const b of kept) gl.deleteBuffer(b);
      gl.deleteVertexArray(shape);
      for (const { p } of Object.values(programs)) gl.deleteProgram(p);
    },
  };
}
