// Die Schiffe der Sternenbasis: wo sie fliegen und wie sie auf die Grafikkarte kommen. Gebaut werden sie von
// werkzeuge/sternenbasis/schiffe.py in Metern, auf der Station ist eine Einheit 230 m.
const DEGREE = Math.PI / 180, METER = 1 / 230;

const plus = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
const times = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => times(a, 1 / (Math.hypot(...a) || 1));

/** Lage eines Schiffs als Matrix: Ort, Richtung des Bugs, Neigung zur Seite, Größe (1 = wahre Größe) */
export function placed(at, ahead, bank = 0, size = 1) {
  const z = unit(ahead), x0 = unit(cross([0, 1, 0], z)), y0 = cross(z, x0), c = Math.cos(bank), s = Math.sin(bank), k = size * METER;
  const x = plus(times(x0, c), y0, s), y = plus(times(y0, c), x0, -s);
  return new Float32Array([...times(x, k), 0, ...times(y, k), 0, ...times(z, k), 0, ...at, 1]);
}

/** Festgemacht an einer der zwölf Andockstellen am Ring, Bug zum Tor. nose: Abstand der Schiffsmitte vom Bug in m */
export function berth(number, nose, high = 0) {
  const a = (number * 30 + 7.5) * DEGREE, way = [Math.sin(a), 0, Math.cos(a)];
  return placed(plus(times(way, 1.232 + nose * METER), [0, high, 0]), times(way, -1));
}

/** Das Lager im Frachtgitter: Höhe der Mitte, darin je Deck und Lage die Mitte der Türen (in m) */
export const DECKS = { middle: -0.785, count: 5, places: 12, levels: 2, door: 21.85, high: (deck, level) => -22 + 9.4 * deck + 2.3 + 4.05 * level };

/** Runde um die Station. Zeit in Sekunden, start in Runden. */
const round = ({ radius, high, tilt = 0, turn = 0, seconds, start }) => {
  const at = (t) => {
    const a = (t / seconds + start) * Math.PI * 2;
    return [Math.sin(a) * radius, high + tilt * Math.sin(a + turn), Math.cos(a) * radius];
  };
  return (time) => placed(at(time), plus(at(time + 0.05 * Math.abs(seconds)), at(time), -1), seconds > 0 ? 0.16 : -0.16);
};
const fixed = (matrix) => () => matrix;

// Lack der Schiffe: erste und zweite Farbe
const BLUE = [0.035, 0.16, 0.34], RUST = [0.34, 0.095, 0.035], TEAL = [0.03, 0.22, 0.23], SAND = [0.40, 0.27, 0.10], ORANGE = [0.62, 0.20, 0.035], GREEN = [0.06, 0.20, 0.10];
/** Je Modell: Kacheln der Außenhaut je m, Räume hinter den Fenstern (Breite, Höhe, Tiefe in m), Lack, Anteil heller Fenster */
export const KIND = {
  fernschiff: { tiles: 0.030, room: [2.3, 3.4, 3.6], paint: BLUE, second: SAND, lit: 0.74 },
  frachter: { boxes: [-18.6, 26.6], tiles: 0.040, room: [2.1, 3.0, 3.2], paint: RUST, second: TEAL, lit: 0.6 },
  faehre: { tiles: 0.11, room: [2.2, 2.4, 2.6], paint: BLUE, second: SAND, lit: 0.85 },
  eilbote: { tiles: 0.075, room: [2.3, 2.4, 2.2], paint: TEAL, second: SAND, lit: 0.8 },
  fachschiff: { tiles: 0.085, room: [1.9, 2.4, 2.4], paint: SAND, second: BLUE, lit: 0.8 },
  beiboot: { tiles: 0.13, room: [1.6, 2.0, 2.0], paint: ORANGE, second: BLUE, lit: 1 },
  drohne: { tiles: 0.40, room: [1, 1, 1], paint: ORANGE, second: BLUE, lit: 1 },
  kiste: { tiles: 0.30, room: [1, 1, 1], paint: TEAL, second: BLUE, lit: 1 },
  hafen: { tiles: 0.075, room: [1.5, 2.2, 2.2], paint: ORANGE, second: BLUE, lit: 0.85 },
  lager: { boxes: [-99, 99], tiles: 0.05, room: [1, 1, 1], paint: [0.21, 0.068, 0.034], second: [0.030, 0.105, 0.125], lit: 1 },
};
const PILOT = { tiles: 0.9, room: [1, 1, 1], paint: [0.66, 0.61, 0.52], second: [0.50, 0.175, 0.055], lit: 1 }; // die Stücke des Lotsen (lotse.js)
for (const piece of ['ecke', 'kante', 'seite', 'vorn', 'lamelle', 'auge', 'kern', 'reif']) KIND[`lotse_${piece}`] = PILOT;

/** Was im Alltag an und um die Station zu sehen ist. at: Lage zur Zeit t, drive: Schub der Triebwerke */
export const FLEET = [
  { model: 'lager', at: fixed(placed([0, DECKS.middle, 0], [0, 0, 1])), drive: 0 }, // kein Schiff, aber ebenso gebaut: die Behälter im Frachtgitter
  { model: 'fernschiff', at: round({ radius: 1.66, high: 0.66, tilt: 0.12, turn: 1.6, seconds: 300, start: 0.49 }), drive: 0.8 },
  { model: 'fernschiff', at: fixed(berth(4, 58)), drive: 0.06 },
  { model: 'frachter', at: fixed(berth(9, 45)), drive: 0.06 },
  { model: 'frachter', at: round({ radius: 2.7, high: 0.72, tilt: 0.22, turn: 1, seconds: -420, start: 0.92 }), drive: 0.8, second: GREEN },
  { model: 'eilbote', at: fixed(berth(7, 15.8)), drive: 0.06 },
  { model: 'fachschiff', at: fixed(berth(11, 11)), drive: 0.06 },
  { model: 'faehre', at: round({ radius: 0.86, high: 0.17, tilt: 0.03, seconds: 58, start: 0.20 }), drive: 0.7 },
  { model: 'faehre', at: round({ radius: 1.42, high: 0.16, tilt: 0.24, turn: 2.2, seconds: 74, start: 0.05 }), drive: 0.7, paint: RUST },
  { model: 'faehre', at: round({ radius: 0.48, high: 0.42, tilt: 0.12, turn: 0.7, seconds: -52, start: 0.42 }), drive: 0.7, paint: TEAL },
  { model: 'faehre', at: round({ radius: 0.80, high: -0.26, tilt: 0.06, turn: 4, seconds: -66, start: 0.30 }), drive: 0.7, paint: SAND },
];

const thrust = (ship, time) => (typeof ship.drive === 'function' ? ship.drive(time) : ship.drive);

export function createShips({ gl, buffer }, { head, data }) {
  const shapes = gl.createVertexArray(), room = new Float32Array(3);
  gl.bindVertexArray(shapes);
  buffer(gl.ARRAY_BUFFER, new Uint8Array(data, 0, head.points * 12));
  for (const [at, size, type, offset] of [[0, 3, gl.SHORT, 0], [1, 2, gl.BYTE, 6], [2, 2, gl.UNSIGNED_BYTE, 8]]) {
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, true, 12, offset);
  }
  buffer(gl.ELEMENT_ARRAY_BUFFER, unfold(head, new Uint16Array(data, head.points * 12, head.indices)));
  gl.bindVertexArray(null);

  /** Fein oder grob? Entscheidend ist, wie groß das Schiff im Bild steht. */
  function shape(ship, matrix, v, from) {
    const size = head.modelle[ship.model].scale * Math.hypot(matrix[0], matrix[1], matrix[2]);
    const far = Math.max(0.01, Math.hypot(matrix[12] - v.eye[0], matrix[13] - v.eye[1], matrix[14] - v.eye[2]));
    return head.modelle[ship.model + (size / far / v.pixel > from ? '' : '-grob')];
  }

  return {
    /** Nur die Form, für die Schattenkarte */
    cast(at, v, more = []) {
      gl.bindVertexArray(shapes);
      for (const ship of [...FLEET, ...more]) {
        const matrix = ship.at(v.time);
        if (!matrix) continue;
        const m = shape(ship, matrix, v, 400);
        gl.uniformMatrix4fv(at.uModel, false, matrix);
        gl.uniform1f(at.uSize, m.scale);
        gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, m.start * 4);
      }
    },
    /** list: was gezeichnet wird, die Flotte oder die Schiffe eines Ereignisses. glow: Leuchten eines Stücks ohne Triebwerk */
    draw(at, v, list) {
      gl.enable(gl.DEPTH_TEST);
      gl.bindVertexArray(shapes);
      gl.uniform1f(at.uTime, v.time);
      list.forEach((ship, i) => {
        const matrix = ship.at(v.time);
        if (!matrix) return;
        const m = shape(ship, matrix, v, 70), kind = KIND[ship.model], beat = (v.time * 0.8 + i * 0.37) % 1;
        gl.uniformMatrix4fv(at.uModel, false, matrix);
        gl.uniform1f(at.uSize, m.scale);
        gl.uniform1f(at.uScale, kind.tiles);
        gl.uniform1f(at.uLit, kind.lit);
        gl.uniform1f(at.uGloss, kind.gloss ?? 1);
        gl.uniform2f(at.uBoxes, ...(kind.boxes ?? [9, -9]));
        gl.uniform1f(at.uBlink, beat < 0.12 ? 1.6 : 0.25);
        gl.uniform1f(at.uDrive, ship.glow ?? thrust(ship, v.time));
        room.set(kind.room);
        gl.uniform3fv(at.uRoom, room);
        gl.uniform3fv(at.uPaint, ship.paint ?? kind.paint);
        gl.uniform3fv(at.uSecond, ship.second ?? kind.second);
        gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, m.start * 4);
      });
      gl.disable(gl.DEPTH_TEST);
    },
    /** Abgasstrahl, wo ein Triebwerk läuft. Er ist nur Licht und verdeckt nichts. */
    jets(at, v, more = []) {
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(false);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE);
      for (const ship of [...FLEET, ...more]) {
        const drive = thrust(ship, v.time), matrix = drive > 0.1 && ship.at(v.time);
        if (!matrix) continue;
        const m = head.modelle[ship.model], away = unit(plus(v.eye, [matrix[12], matrix[13], matrix[14]], -1)), ahead = unit([matrix[8], matrix[9], matrix[10]]);
        gl.uniformMatrix4fv(at.uModel, false, matrix);
        gl.uniform1f(at.uDrive, drive);
        gl.uniform1f(at.uAlong, Math.min(1, 2.2 * Math.hypot(...cross(ahead, away))));
        for (const jet of m.duesen) {
          gl.uniform4fv(at.uJet, jet);
          gl.drawArrays(gl.TRIANGLES, 0, 12);
        }
      }
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      gl.disable(gl.DEPTH_TEST);
    },
  };
}

/** Dreiecke mit durchgehenden Punktnummern. In der Datei zählt jedes Modell oder Stück von null an. */
export function unfold(head, short) {
  const wide = new Uint32Array(head.indices);
  for (const m of Object.values(head.modelle)) {
    const pieces = m.stuecke ?? [[m.start, m.first]];
    pieces.forEach(([start, first], i) => { for (let k = start, end = pieces[i + 1]?.[0] ?? m.start + m.count; k < end; k++) wide[k] = short[k] + first; });
  }
  return wide;
}
