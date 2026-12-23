// Die feinen Teile auf der Außenhaut der Station: Luken, Rohre, Antennen, Andocktore, Laufstege. Jede Form liegt einmal auf der
// Grafikkarte, dazu eine Liste mit Ort und Drehung. Gezeichnet wird nur, was im Bild ist und groß genug: nah fein, fern grob.
// Formen und Liste erzeugt werkzeuge/sternenbasis/bauteile.py.
const NEAR_SIZE = 13, LEAST = 1.3; // ab diesem Radius in Bildpunkten fein, darunter gar nicht mehr
const WIDE = 768; // Breite der Zahlentextur, durch 3 teilbar

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };

/** Richtung aus zwei Bytes, wie oct() in shader.js */
export function direction(x, y) {
  const a = x / 127, b = y / 127, z = 1 - Math.abs(a) - Math.abs(b);
  return unit(z < 0 ? [(1 - Math.abs(b)) * (a >= 0 ? 1 : -1), (1 - Math.abs(a)) * (b >= 0 ? 1 : -1), z] : [a, b, z]);
}

/** Datei → Formen und die Liste der Teile mit Ort, Achsen, Größe, freiem Himmel und Platz auf der Station */
export function unpackParts(head, data, scale) {
  const bytes = new Uint8Array(data), count = head.liste, parts = [];
  let at = head.points * 12 + head.indices * 2;
  const column = (size, signed) => {
    const out = new Int32Array(count);
    for (let i = 0, last = 0; i < count; i++) {
      let step = 0;
      for (let k = 0; k < size; k++) step |= bytes[at + k * count + i] << (8 * k);
      last = (last + step) & (size === 2 ? 0xffff : 0xff);
      out[i] = signed && last >= 1 << (8 * size - 1) ? last - (1 << (8 * size)) : last;
    }
    at += count * size;
    return out;
  };
  const place = [0, 1, 2].map(() => column(2, true)), nx = column(1, true), ny = column(1, true), turn = column(1), size = column(1), open = column(1), slot = column(2);
  for (const [name, { first, count: number, reach, size: [long, wide, high] }] of Object.entries(head.teile)) {
    for (let i = first; i < first + number; i++) {
      const n = direction(nx[i], ny[i]), u = unit(cross(Math.abs(n[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0], n)), w = cross(u, n), a = (turn[i] / 128) * Math.PI, s = size[i] / 128;
      const x = u.map((v, c) => v * Math.cos(a) + w[c] * Math.sin(a));
      parts.push({ name, p: place.map((c) => (c[i] / 32767) * scale), n, x, z: cross(x, n), size: s, reach: reach * s, open: open[i] / 255, slot: slot[i], long: long * s, wide: wide * s, high: high * s });
    }
  }
  return parts;
}

/** Welche Teile einem Punkt im Weg stehen: Sie werden ausgeblendet, solange dort eine Seite liegt. spots: Orte auf der Hülle */
export function hiddenBy(parts, spots, margin = 0.006) {
  const grid = new Map(), key = (p) => p.map((v) => Math.floor(v / 0.08)).join(), hidden = new Uint8Array(parts.length);
  for (const p of spots) for (let i = -1; i < 2; i++) for (let j = -1; j < 2; j++) for (let k = -1; k < 2; k++) {
    const cell = key([p[0] + i * 0.08, p[1] + j * 0.08, p[2] + k * 0.08]);
    if (!grid.has(cell)) grid.set(cell, []);
    grid.get(cell).push(p);
  }
  parts.forEach((part, i) => {
    if (part.high < 0.0045) return; // flache Teile stören nicht
    hidden[i] = (grid.get(key(part.p)) ?? []).some((p) => {
      const d = p.map((v, c) => v - part.p[c]), along = (a) => Math.abs(d[0] * a[0] + d[1] * a[1] + d[2] * a[2]);
      return along(part.n) < 0.03 && along(part.x) < part.long + margin && along(part.z) < part.wide + margin;
    }) ? 1 : 0;
  });
  return hidden;
}

/** head, data: die Datei, parts: Ergebnis von unpackParts */
export function createParts({ gl, buffer }, head, data, parts) {
  const names = Object.keys(head.teile), count = parts.length;
  const shapes = names.map((name) => ({ near: head.modelle[name], far: head.modelle[`${name}-grob`], ...head.teile[name] }));

  // Ort, Größe, Achsen und freier Himmel als Textur: drei Bildpunkte je Teil
  const rows = Math.max(1, Math.ceil((count * 3) / WIDE)), numbers = new Float32Array(WIDE * rows * 4), table = gl.createTexture();
  parts.forEach(({ p, size, x, open, n }, i) => numbers.set([...p, size, ...x, open, ...n, (i * 0.61803) % 1], i * 12));
  gl.bindTexture(gl.TEXTURE_2D, table);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, WIDE, rows, 0, gl.RGBA, gl.FLOAT, numbers);
  for (const kind of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, kind, gl.NEAREST);

  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  buffer(gl.ARRAY_BUFFER, new Uint8Array(data, 0, head.points * 12));
  for (const [at, size, type, offset] of [[0, 3, gl.SHORT, 0], [1, 2, gl.BYTE, 6], [2, 2, gl.UNSIGNED_BYTE, 8]]) {
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, true, 12, offset);
  }
  const short = new Uint16Array(data, head.points * 12, head.indices), wide = new Uint32Array(head.indices);
  for (const m of Object.values(head.modelle)) for (let i = m.start; i < m.start + m.count; i++) wide[i] = short[i] + m.first;
  buffer(gl.ELEMENT_ARRAY_BUFFER, wide);
  const list = new Uint32Array(count * 2), shown = gl.createBuffer(); // Nummer des Teils, darüber sein Bereich
  gl.bindBuffer(gl.ARRAY_BUFFER, shown);
  gl.bufferData(gl.ARRAY_BUFFER, list.byteLength, gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(3);
  gl.vertexAttribDivisor(3, 1);
  gl.bindVertexArray(null);

  let regions = new Uint8Array(count), hidden = new Uint8Array(count), runs = [];
  const flat = new Float32Array(count * 7);
  parts.forEach(({ p, n, reach }, i) => flat.set([...p, ...n, reach], i * 7));

  return {
    get table() { return table; },
    get wide() { return WIDE; },
    get shown() { return runs.reduce((sum, run) => sum + run.count, 0); },
    /** region: Bereich je Teil. hide: 1 = steht einer Seite im Weg */
    lay(region, hide) {
      regions = region;
      hidden = hide;
    },

    /** Auswählen, was zu sehen ist. v: Blick aus raum.js, zoom: Bildpunkte je Maß im Abstand 1 */
    choose({ eye, view: m, fine: height, tan }, coarse = 1) {
      const zoom = height / 2 / tan, edge = NEAR_SIZE * coarse, least = LEAST * coarse;
      let at = 0;
      runs = [];
      shapes.forEach((shape) => {
        const start = at, far = [];
        for (let i = shape.first; i < shape.first + shape.count; i++) {
          if (hidden[i]) continue;
          const k = i * 7, x = flat[k], y = flat[k + 1], z = flat[k + 2], r = flat[k + 6];
          const w = m[3] * x + m[7] * y + m[11] * z + m[15];
          if (w < -r) continue;
          const size = (r * zoom) / Math.max(w, 0.02);
          if (size < least) continue;
          const dx = eye[0] - x, dy = eye[1] - y, dz = eye[2] - z, d = Math.sqrt(dx * dx + dy * dy + dz * dz);
          if (dx * flat[k + 3] + dy * flat[k + 4] + dz * flat[k + 5] < -r - 0.25 * d) continue; // auf der abgewandten Seite
          const cx = m[0] * x + m[4] * y + m[8] * z + m[12], cy = m[1] * x + m[5] * y + m[9] * z + m[13], reach = w + r * 4.2;
          if (cx > reach || cx < -reach || cy > reach || cy < -reach) continue;
          const row = i + regions[i] * 16777216;
          if (size > edge) list[at++] = row;
          else far.push(row);
        }
        if (at > start) runs.push({ mesh: shape.near, first: start, count: at - start });
        const next = at;
        for (const row of far) list[at++] = row;
        if (at > next) runs.push({ mesh: shape.far, first: next, count: at - next });
        if (at > start) runs.push({ mesh: shape.far, first: start, count: at - start, shadow: true });
      });
      gl.bindBuffer(gl.ARRAY_BUFFER, shown);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, list.subarray(0, at));
    },

    /** Gewählte Teile zeichnen. at: Uniforms des Programms, shadow: für die Schattenkarte, dort genügt die grobe Form */
    draw(at, shadow = false) {
      gl.activeTexture(gl.TEXTURE0 + 6);
      gl.bindTexture(gl.TEXTURE_2D, table);
      gl.activeTexture(gl.TEXTURE0);
      gl.uniform1i(at.uTable, 6);
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, shown);
      for (const run of runs) {
        if (Boolean(run.shadow) !== shadow) continue;
        gl.vertexAttribIPointer(3, 1, gl.UNSIGNED_INT, 4, run.first * 4);
        gl.uniform1f(at.uSize, run.mesh.scale);
        gl.drawElementsInstanced(gl.TRIANGLES, run.mesh.count, gl.UNSIGNED_INT, run.mesh.start * 4, run.count);
      }
      gl.bindVertexArray(null);
    },
  };
}
