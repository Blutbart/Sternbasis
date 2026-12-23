// Handwerkszeug der Ereignisse: rechnen mit Vektoren, weiche Fahrten durch Stützpunkte, Kamera und Texte zur Sekunde t.
export const plus = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
export const times = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const unit = (a) => { const l = Math.hypot(...a) || 1; return times(a, 1 / l); };
export const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

/** Um einen bewegten Körper: Raum → Würfel von -1 bis 1 und zurück (optik.js). matrix: seine Lage, wide: halbe Kante in seinem Maß */
export function boxOf(m, wide) {
  const q = (m[0] ** 2 + m[1] ** 2 + m[2] ** 2) * wide, into = new Float32Array(16), out = new Float32Array(m);
  for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) { into[k * 4 + i] = m[i * 4 + k] / q; out[i * 4 + k] = m[i * 4 + k] * wide; }
  for (let i = 0; i < 3; i++) into[12 + i] = -[0, 1, 2].reduce((sum, k) => sum + into[k * 4 + i] * m[12 + k], 0);
  into[15] = 1;
  return { into, out };
}

/** Ort im Maß eines Körpers → Raum */
export const within = (m, p) => [0, 1, 2].map((r) => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]);

/** Weiche Kurve durch Stützpunkte mit ungleichen Abständen. Sie schwingt nie über: Die Schärfe liefe sonst erst in die falsche Richtung. */
export function along(keys, t, pick) {
  let i = 0;
  while (i < keys.length - 2 && t > keys[i + 1][0]) i++;
  const a = keys[i], b = keys[i + 1], long = b[0] - a[0], u = Math.min(1, Math.max(0, (t - a[0]) / long)), slope = (k) => {
    const rise = (j) => (keys[j] && keys[j + 1] ? (pick(keys[j + 1]) - pick(keys[j])) / (keys[j + 1][0] - keys[j][0]) : null), before = rise(k - 1), after = rise(k);
    if (before === null || after === null) return before ?? after;
    return before * after <= 0 ? 0 : (2 * before * after) / (before + after);
  };
  const u2 = u * u, u3 = u2 * u;
  return pick(a) * (2 * u3 - 3 * u2 + 1) + slope(i) * long * (u3 - 2 * u2 + u) + pick(b) * (3 * u2 - 2 * u3) + slope(i + 1) * long * (u3 - u2);
}

/** Ort auf einer Kurve durch [Sekunde, Ort, …] */
export const pathAt = (keys, t, k = 1) => [0, 1, 2].map((c) => along(keys, t, (key) => key[k][c]));

/** Text zur Sekunde t. lines: [von, bis, Text] */
export const lineAt = (lines, t) => lines.find(([from, to]) => t >= from && t < to)?.[2] ?? '';

/** Kamera zur Sekunde t. Je Einstellung Stützpunkte: Sekunde, Ort der Kamera, wohin sie schaut, Entfernung der Schärfe (null: dorthin, wohin
 *  sie schaut), Blende, Öffnungswinkel. calm: „Bewegung reduzieren“, dann steht jede Einstellung still. room: so viel weiter weg muss die Kamera auf
 *  schmalen Bildschirmen, wenn alles aufs Bild soll (whole: true, oder 0 bis 1 für einen Teil davon). place: rechnet einen Ort der Einstellung in den Raum um. shake: Erschütterung. */
export function filmAt(shots, t, { calm = false, room = 1, place = (shot, v) => v, shake = [0, 0, 0] } = {}) {
  const shot = shots.findLast((s) => t >= s.keys[0][0]) ?? shots[0], { keys } = shot, when = calm ? keys[0][0] + 0.8 * (keys.at(-1)[0] - keys[0][0]) : t;
  const target = place(shot, pathAt(keys, when, 2)), back = 1 + (room - 1) * Number(shot.whole ?? 0), way = plus(place(shot, pathAt(keys, when, 1)), target, -1), far = Math.hypot(...way);
  const focus = keys[0][3] === null ? far : along(keys, when, (key) => key[3]);
  return { eye: plus(plus(target, way, back), shake, 0.5), target: plus(target, shake), focus: Math.max(0.01, focus + (back - 1) * far), blur: Math.max(0, along(keys, when, (key) => key[4])), field: along(keys, when, (key) => key[5]) };
}
