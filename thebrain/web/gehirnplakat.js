// Malt die Werbung an den Häusern und hält sie bereit: Nur die nächsten Häuser haben echte Bilder, die allernächsten in voller Schärfe.
// Jeder Spruch stimmt: Er nennt nur Zahlen und Tage, die wirklich zu der Seite gehören.
import { clamp, plural, today } from './basis.js';
import { NEON } from './farben.js';
import { MM } from './gehirnform.js';
import { smooth } from './gehirnblick.js';
import { CORE, SOURCES } from './gehirnstadt.js';
import { AD, SHEET, boardHigh } from './gehirnwerbung.js';
import { add, dot, length, linear, sequence, sub } from './raum.js';

const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif', INK = '#050608', WHITE = '#ffffff';
const ruler = document.createElement('canvas').getContext('2d'); // nur zum Messen
const font = (x, px, weight = 900) => { x.font = `${weight} ${px}px ${FONT}`; };
const number = (n) => n.toLocaleString('de-DE');
const letters = (text) => Array.from(new Intl.Segmenter('de').segment(text), ({ segment }) => segment); // Zeichen, wie man sie sieht: Ein Emoji ist eines
/** Die ersten Zeichen eines Textes. Kein Emoji wird dabei zerschnitten. */
export const headOf = (text, count) => letters(text).slice(0, count).join('');
const MONTH = new Intl.DateTimeFormat('de-DE', { month: 'long', year: 'numeric', timeZone: 'UTC' });

/** Leuchtfarbe eines Hauses auf seinem Plakat. Sie bleibt auch bei Tag kräftig. */
const tone = (scene, region) => {
  const { areas, core, source, neutral } = NEON.dark, color = scene.areas[region]?.color ?? -1;
  return region === CORE ? core : region === SOURCES ? source : color >= 0 ? areas[color % 12] : neutral;
};
const secondTone = (home) => NEON.dark.areas[home.second];

/** Maß des Schriftzugs. Lange Titel werden gekürzt, sonst liest sie niemand. */
export function measureTitle(title) {
  const head = headOf(title, 34), text = head === title ? title : `${head.replace(/\s+\S*$/, '')} …`;
  font(ruler, 80);
  const wide = ruler.measureText(text).width + 80 * 0.62, px = 80 * Math.min(1, 508 / wide);
  return { text, px, wide: Math.min(508, wide), high: Math.min(SHEET.strip, px * 1.4) };
}

/** Ein überlanges Wort in Stücken, sonst würde die Schrift winzig: { text, joined: gehört an das Stück davor, soft: Trennt die Zeile hier, kommt ein Strich dazu }.
 *  Getrennt wird zuerst an Bindestrichen, die schon dastehen. Schriften, deren Buchstaben zusammenhängen, bleiben ganz. */
export function pieces(word) {
  const dense = /\p{Script=Han}|\p{Script=Hiragana}|\p{Script=Katakana}|\p{Script=Hangul}/u.test(word), long = (part) => letters(part.replace(/\p{P}+$/u, '')).length >= (dense ? 9 : 18);
  if (!long(word) || !(dense || /^[\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{N}\p{P}\p{S}]+$/u.test(word))) return [{ text: word }];
  const out = [];
  for (const part of dense ? [word] : word.match(/[^-]+-*|-+/g)) {
    const all = letters(part), count = long(part) ? Math.ceil(all.length / (dense ? 7 : 13)) : 1;
    for (let i = 0, from = 0; i < count; i++) {
      const to = i === count - 1 ? all.length : dense ? Math.ceil(((i + 1) * all.length) / count) : syllable(all, Math.ceil(((i + 1) * all.length) / count));
      out.push({ text: all.slice(from, to).join(''), joined: out.length > 0, soft: !dense && i < count - 1 });
      from = to;
    }
  }
  return out;
}

/** Eine Stelle nahe bei at, an der sich ein Wort trennen lässt: vor einem Mitlaut, auf den ein Selbstlaut folgt. „ch“, „ck“, „ph“ und „th“ bleiben zusammen. */
function syllable(all, at) {
  const vowel = (i) => /^[aeiouyäöüàâáéèêëíîïóôúû]$/i.test(all[i] ?? ''), letter = (i) => /^\p{L}$/u.test(all[i] ?? '');
  const good = (i) => letter(i - 1) && letter(i) && !vowel(i) && vowel(i + 1) && !/^(ch|ck|ph|th)$/i.test(all[i - 1] + all[i]);
  return [0, -1, 1, -2, 2, -3, 3, -4, 4].map((d) => at + d).find((i) => i > 2 && i < all.length - 2 && good(i)) ?? at;
}

/** Teilt einen Text so in Zeilen, dass die Schrift so groß wie möglich wird */
export function fitted(text, wide, high, most, weight = 900, lines = 5) {
  const words = text.split(/\s+/).filter(Boolean).flatMap(pieces);
  font(ruler, 100, weight);
  const widthOf = (word) => ruler.measureText(word).width / 100, gap = widthOf(' '), dash = widthOf('-'), long = words.map((word) => widthOf(word.text) + (word.soft ? dash : 0));
  const wrap = (px) => {
    const out = [];
    let now = 0;
    words.forEach(({ text: word, joined, soft }, i) => {
      const space = joined ? 0 : gap;
      if (out.length && now + (space + long[i]) * px <= wide) {
        out[out.length - 1] += joined ? word : ` ${word}`;
        now += space * px;
      } else {
        if (words[i - 1]?.soft) out[out.length - 1] += '-';
        out.push(word);
        now = 0;
      }
      now += (long[i] - (soft ? dash : 0)) * px;
    });
    return out;
  };
  let low = 4, up = Math.min(most, wide / Math.max(...long, 0.01));
  for (let i = 0; i < 14; i++) {
    const px = (low + up) / 2, count = wrap(px).length;
    if (count <= lines && count * px * 1.02 <= high) low = px;
    else up = px;
  }
  return { px: low, lines: wrap(low) };
}

/** Ein Satz über die Seite */
function saying({ kind, degree, words, born, updated }, dice) {
  const out = [];
  if (kind === 'core') out.push('Gehört zum Kern. Ohne geht nichts.'); // ihre Verweise zählt der Kern nicht mit
  else if (!degree) out.push('Steht allein. Sucht Anschluss.', 'Noch ohne Verweis. Sei der erste.');
  else if (degree === 1) out.push('Ein Verweis. Aber was für einer.', 'Klein, aber verbunden.');
  else out.push(`Jetzt mit ${number(degree)} Verweisen.`, `${number(degree)} Verweise. Kein Kleingedrucktes.`, `${number(degree)} Wege führen hierher.`);
  if (words) out.push(words < 60 ? `Nur ${plural(words, 'Wort', 'Wörter')}. Passt in jede Pause.` : words > 300 ? `${number(words)} Wörter. Proviant mitnehmen.` : `${number(words)} Wörter. Jedes ein Original.`);
  if (born) out.push(`Am Platz seit ${MONTH.format(born * 864e5)}.`);
  if (updated && updated >= today()) out.push('Heute frisch gestrichen.');
  return out[Math.floor(dice * out.length)];
}

// --- Motive: x = Zeichenfläche, w und h = Maße, a und b = Farben, z = Zufallszahlen ----------------------------------------------------
const line = (x, points) => {
  x.beginPath();
  points.forEach(([px, py], i) => (i ? x.lineTo(px, py) : x.moveTo(px, py)));
};
const ring = (x, px, py, r) => {
  x.beginPath();
  x.arc(px, py, r, 0, 7);
};
const MOTIFS = [
  function sunset(x, w, h, a, b) {
    const r = Math.min(w, h) * 0.44, m = h * 0.56, foot = m + r * 0.95;
    x.fillStyle = a;
    ring(x, w / 2, m, r);
    x.fill();
    x.fillStyle = INK;
    for (let i = 0; i < 7; i++) x.fillRect(w / 2 - r, m + r * (i * 0.16 - 0.05), 2 * r, r * (0.03 + i * 0.014));
    x.strokeStyle = b;
    x.lineWidth = 3;
    for (let i = -4; i < 5; i++) {
      line(x, [[w / 2 + i * 18, foot], [w / 2 + i * w * 0.24, h]]);
      x.stroke();
    }
    for (let i = 0; i < 4; i++) {
      const y = foot + (h - foot) * (i / 4) ** 1.6;
      line(x, [[0, y], [w, y]]);
      x.stroke();
    }
  },
  function ripples(x, w, h, a, b, z) {
    const at = [w * (0.25 + 0.5 * z()), h * (0.35 + 0.3 * z())];
    for (let i = 11; i > 0; i--) {
      x.strokeStyle = i % 3 ? a : b;
      x.lineWidth = i % 3 ? 5 : 12;
      ring(x, ...at, i * h * 0.075);
      x.stroke();
    }
  },
  function mountains(x, w, h, a, b, z) {
    for (let k = 0; k < 4; k++) {
      const y = h * (0.3 + 0.17 * k), top = Array.from({ length: 10 }, (_, i) => [(w * i) / 9, y + (i % 2 ? -1 : 1) * h * (0.05 + 0.12 * z()) * (1 - k * 0.15)]);
      line(x, [[-9, h + 9], [-9, y], ...top, [w + 9, h + 9]]);
      x.closePath();
      x.fillStyle = INK;
      x.fill();
      x.strokeStyle = k % 2 ? b : a;
      x.lineWidth = 5;
      x.stroke();
    }
    x.fillStyle = b;
    ring(x, w * 0.72, h * 0.16, h * 0.08);
    x.fill();
  },
  function waves(x, w, h, a, b, z) {
    const p = z() * 6;
    for (let k = 0; k < 13; k++) {
      x.strokeStyle = k % 4 === 1 ? b : a;
      x.lineWidth = k % 4 === 1 ? 9 : 4;
      line(x, Array.from({ length: 49 }, (_, i) => [(i / 48) * w, h * (0.08 + 0.07 * k) + Math.sin((i / 48) * 7 + p + k * 0.35) * h * 0.075 * Math.sin((Math.PI * i) / 48)]));
      x.stroke();
    }
  },
  function arrows(x, w, h, a, b) {
    for (let i = -3; i < 9; i++) {
      const s = (i * w) / 6;
      x.fillStyle = i % 3 ? a : b;
      line(x, [[s, h], [s + w * 0.1, h], [s + w * 0.1 + h / 2, h / 2], [s + w * 0.1, 0], [s, 0], [s + h / 2, h / 2]]);
      x.closePath();
      x.fill();
    }
  },
  function net(x, w, h, a, b, z, { tones }) {
    const m = [w / 2, h / 2];
    tones.forEach((color, i) => {
      const angle = (i / tones.length) * 6.283 + z(), r = h * (0.3 + 0.14 * (i % 2)), p = [m[0] + Math.cos(angle) * r * 1.25, m[1] + Math.sin(angle) * r];
      x.strokeStyle = x.fillStyle = color;
      x.lineWidth = 5;
      line(x, [m, p]);
      x.stroke();
      x.fillRect(p[0] - 15, p[1] - 15, 30, 30);
    });
    x.fillStyle = WHITE;
    x.fillRect(m[0] - 24, m[1] - 24, 48, 48);
    x.strokeStyle = a;
    x.lineWidth = 6;
    x.strokeRect(m[0] - 38, m[1] - 38, 76, 76);
  },
  function initial(x, w, h, a, b, z, { title }) {
    const letter = [...title][0]?.toUpperCase() ?? '?';
    font(x, h * 1.18);
    x.textAlign = 'center';
    x.fillStyle = INK;
    x.lineWidth = 5;
    for (let i = 7; i >= 0; i--) {
      x.strokeStyle = i ? (i % 2 ? a : b) : WHITE;
      x.fillText(letter, w / 2 + i * 9, h * 0.96 - i * 9);
      x.strokeText(letter, w / 2 + i * 9, h * 0.96 - i * 9);
    }
    x.textAlign = 'left';
  },
];

const LOTS = [
  (free) => ['Hier könnte deine Seite stehen.', `Noch ${number(free)} Plätze frei.`],
  (free, area) => ['Bauplatz frei.', area ? `Ruhige Lage. Blick auf ${area}.` : 'Ruhige Lage. Keine Nachbarn.'],
  () => ['Hier denkt noch niemand.', 'Das lässt sich ändern.'],
  () => ['Platz für einen Gedanken.', 'Größe egal. Quelle bitte angeben.'],
  () => ['Demnächst hier.', 'Du hattest da doch so eine Idee.'],
];

/** Malt das ganze Blatt eines Hauses. scale: 0,5, 1 oder 2. names: false = nur Motive, keine Titel. there(home): In der Zeitreise steht es schon */
function paintSheet(canvas, home, plan, scene, scale, names, there) {
  const x = canvas.getContext('2d'), z = sequence(home.seed + 31), first = tone(scene, home.region), second = secondTone(home);
  canvas.width = SHEET.wide * scale;
  canvas.height = SHEET.high * scale;
  x.scale(scale, scale);
  x.fillStyle = INK;
  x.fillRect(0, 0, SHEET.wide, SHEET.high);
  x.lineJoin = x.lineCap = 'round';
  z();
  const clip = (left, top, w, h, draw) => {
    x.save();
    x.beginPath();
    x.rect(left, top, w, h);
    x.clip();
    x.translate(left, top);
    draw(w, h);
    x.restore();
  };
  const text = (lines, left, top, px, step = 1) => lines.forEach((l, i) => x.fillText(l, left, top + i * px * step));
  const board = boardHigh(plan.ads[0]);
  if (home.lot) return clip(0, SHEET.strip, SHEET.wide, board, (w, h) => paintLot(x, w, h, home, names && scene.areas[home.region]?.name, first, second, text));
  const about = { title: home.point.title, tones: tonesOf(scene, home) };
  if (names) clip(0, 0, plan.strip.wide, plan.strip.high, () => paintStrip(x, plan.strip, z() < 0.5 ? first : second));
  else clip(0, 0, plan.strip.wide, plan.strip.high, (w, h) => MOTIFS[4](x, w, h, first, second, z));
  clip(0, SHEET.strip, SHEET.wide, board, (w, h) => paintBoard(x, w, h, home, scene, { first, second, z, about, names, text }));
  if (plan.column) clip(0, SHEET.strip + SHEET.board, SHEET.wide, SHEET.column, (w, h) => paintColumn(x, w, h, plan.targets, scene, (target) => names && there(target), text));
}

const tonesOf = (scene, home) => (scene.near[home.point.gid] ?? []).filter(({ point }) => point.kind !== 'raw').slice(0, 9)
  .map(({ point }) => tone(scene, point.kind === 'page' ? point.area : point.kind === 'core' ? CORE : SOURCES));

/** Schriftzug als Leuchtröhre: farbiger Rand, dunkler Grund, weißer Kern */
function paintStrip(x, { text, px, high }, color) {
  const left = px * 0.31, foot = high / 2 + px * 0.35;
  font(x, px);
  x.strokeStyle = color;
  x.lineWidth = px * 0.15;
  x.strokeText(text, left, foot);
  x.fillStyle = INK;
  x.fillText(text, left, foot);
  x.strokeStyle = WHITE;
  x.lineWidth = px * 0.045;
  x.strokeText(text, left, foot);
}

function paintBoard(x, w, h, home, scene, { first, second, z, about, names, text }) {
  const { point } = home, k = Math.min(1, h / 520), edge = 26, motif = MOTIFS[Math.floor(z() * MOTIFS.length)], says = saying(point, z());
  if (!names) return (motif.name === 'initial' ? MOTIFS[3] : motif)(x, w, h, first, second, z, about);
  /** Fußzeile: Bereich, Umfang, Strichcode */
  const foot = (back, ink) => {
    x.fillStyle = back;
    x.fillRect(0, h - 46 * k, w, 46 * k);
    x.fillStyle = ink;
    font(x, 23 * k, 600);
    const place = home.region === CORE ? 'Kern' : home.region === SOURCES ? 'Quellen' : scene.areas[home.region]?.name ?? '', size = point.words === undefined ? '' : plural(point.words, 'Wort', 'Wörter'), right = w - edge - 92 * k - x.measureText(size).width;
    x.fillText(size, right, h - 15 * k);
    x.fillText(place, edge, h - 15 * k, Math.max(40, right - edge - 20));
    for (let i = 0, at = w - edge - 78 * k; i < 17; i++) {
      const thick = (1 + 3 * z()) * k;
      x.fillRect(at, h - 36 * k, thick, 26 * k);
      at += thick + (1.4 + 1.8 * z()) * k;
    }
  };
  const half = (top, high, back, a, b) => {
    x.save();
    x.beginPath();
    x.rect(0, top, w, high);
    x.clip();
    x.translate(0, top);
    if (back) {
      x.fillStyle = back;
      x.fillRect(0, 0, w, high);
    }
    motif(x, w, high, a, b, z, about);
    x.restore();
  };
  let kind = Math.floor(z() * 3);
  const framed = fitted(point.title, w - 2 * edge - 96, h * 0.44, 150);
  if (kind === 2 && framed.px < 66) kind = z() < 0.5 ? 0 : 1;
  if (kind === 0) { // oben das Bild, darunter der Titel in Weiß
    half(0, h * 0.52, null, first, second);
    x.fillStyle = second;
    x.fillRect(0, h * 0.52, w, 5);
    const title = fitted(point.title, w - 2 * edge, h * 0.27, 150), note = fitted(says, w - 2 * edge, 40 * k, 34 * k, 600, 1);
    font(x, title.px);
    x.fillStyle = WHITE;
    text(title.lines, edge - 2, h * 0.55 + title.px * 0.86, title.px);
    font(x, note.px, 600);
    x.fillStyle = first;
    text(note.lines, edge, h - 66 * k, note.px);
    return foot(first, INK);
  }
  if (kind === 1) { // farbige Fläche, Titel in Schwarz
    half(h * 0.46, h * 0.54, second, INK, WHITE);
    x.fillStyle = second;
    x.fillRect(0, 0, w, h * 0.5);
    const title = fitted(point.title, w - 2 * edge, h * 0.34, 170), note = fitted(says, w - 2 * edge, 38 * k, 34 * k, 700, 1);
    font(x, title.px);
    x.fillStyle = INK;
    text(title.lines, edge - 3, h * 0.035 + title.px * 0.86, title.px, 0.98);
    font(x, note.px, 700);
    text(note.lines, edge, h * 0.475, note.px);
    return foot(INK, second);
  }
  for (let i = 0; i < 4; i++) { // vier Rahmen, in der Mitte der Titel als Leuchtröhre
    x.strokeStyle = i % 2 ? second : first;
    x.lineWidth = 5;
    x.strokeRect(12 + i * 13, 12 + i * 13, w - 24 - i * 26, h - 24 - i * 26 - 46 * k);
  }
  const { px, lines } = framed, middle = (h - 46 * k) * 0.44 - (lines.length - 1) * px * 0.51, note = fitted(says, w - 2 * edge - 96, 72 * k, 36 * k, 600, 2);
  x.textAlign = 'center';
  font(x, px);
  lines.forEach((l, i) => {
    const y = middle + px * (0.34 + i * 1.02);
    x.strokeStyle = first;
    x.lineWidth = px * 0.13;
    x.strokeText(l, w / 2, y);
    x.fillStyle = INK;
    x.fillText(l, w / 2, y);
    x.strokeStyle = WHITE;
    x.lineWidth = px * 0.04;
    x.strokeText(l, w / 2, y);
  });
  font(x, note.px, 600);
  x.fillStyle = second;
  text(note.lines, w / 2, h - 124 * k - (note.lines.length - 1) * note.px * 1.12, note.px, 1.12);
  x.textAlign = 'left';
  foot(first, INK);
}

/** Vier Plakate rund um die Säule, jedes für eine verlinkte Seite in der Nähe */
function paintColumn(x, w, h, targets, scene, named, text) {
  for (let i = 0; i < 4; i++) {
    const { home, far } = targets[i % targets.length], names = named(home), color = tone(scene, home.region), full = i % 2 === 1, wide = w / 4, left = i * wide, ink = full ? INK : WHITE;
    x.fillStyle = full ? color : '#0a0b0f';
    x.fillRect(left + 5, 12, wide - 10, h - 24);
    if (!full) {
      x.strokeStyle = color;
      x.lineWidth = 4;
      x.strokeRect(left + 9, 16, wide - 18, h - 32);
    }
    x.save();
    x.beginPath();
    x.rect(left + 14, 20, wide - 28, names ? h * 0.34 : h - 40);
    x.clip();
    x.translate(left + 14, 20);
    MOTIFS[(home.seed + i) % 5](x, wide - 28, names ? h * 0.34 : h - 40, full ? INK : color, full ? WHITE : secondTone(home), sequence(home.seed + 3));
    x.restore();
    if (!names) continue;
    const title = fitted(home.point.title, wide - 30, h * 0.3, 32);
    font(x, title.px);
    x.fillStyle = ink;
    text(title.lines, left + 15, h * 0.44 + title.px * 0.86, title.px);
    font(x, 17, 600);
    x.fillText(`nur ${number(Math.max(1, Math.round(far)))} mm`, left + 15, h - 28);
  }
}

function paintLot(x, w, h, lot, area, first, second, text) {
  const edge = 24, [head, more] = LOTS[lot.seed % LOTS.length](lot.free, area), big = fitted(head, w - 2 * edge, h * 0.52, 120), small = fitted(more, w - 2 * edge, 66, 38, 600, 2);
  for (let i = -2; i < 16; i++) { // Absperrung
    x.fillStyle = i % 2 ? first : INK;
    line(x, [[i * 36, h], [i * 36 + 36, h], [i * 36 + 66, h - 30], [i * 36 + 30, h - 30]]);
    x.closePath();
    x.fill();
  }
  font(x, big.px);
  big.lines.forEach((l, i) => {
    const y = h * 0.055 + big.px * (0.84 + i);
    x.strokeStyle = first;
    x.lineWidth = big.px * 0.13;
    x.strokeText(l, edge, y);
    x.fillStyle = WHITE;
    x.fillText(l, edge, y);
  });
  font(x, small.px, 600);
  x.fillStyle = second;
  text(small.lines, edge, h - 76 - (small.lines.length - 1) * small.px * 1.1, small.px, 1.1);
  font(x, 21, 600);
  x.globalAlpha = 0.8;
  x.fillStyle = WHITE;
  x.fillText(`Platz ${number(lot.number)}`, edge, h - 43);
  x.globalAlpha = 1;
}

// --- Vorrat ---------------------------------------------------------------------------------------------------------------------------
/** Hält die Werbung der nächsten Häuser bereit und zeichnet sie. small: iPhone und iPad */
export function createBillboards(picture, { small = false } = {}) {
  const most = small ? 26 : 46, sheet = document.createElement('canvas'), ready = new Map(); // Haus → { image, mesh, scale, on, seen, mark: was daran steht, stale: vielleicht überholt }
  let ads = null, scene = null, solid = [], names = true, day = null, clock = 0, hurry = false;
  const there = (home, on = day) => on === null || home.point.born <= on;

  function drop(home) {
    const { gl } = picture, entry = ready.get(home);
    gl.deleteTexture(entry.image);
    entry.mesh.free();
    ready.delete(home);
  }

  function image(home, scale) {
    const { gl, sharp } = picture, texture = gl.createTexture();
    paintSheet(sheet, home, ads.planOf(home), scene, scale, names, there);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, sheet);
    gl.generateMipmap(gl.TEXTURE_2D);
    for (const [key, value] of [[gl.TEXTURE_WRAP_S, gl.REPEAT], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, key, value);
    if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);
    return texture;
  }

  function body(home) {
    const { gl } = picture, { vertices, indices } = ads.shapeOf(home), at = (offset) => ({ stride: AD * 4, offset: offset * 4, type: gl.FLOAT });
    return picture.mesh([[0, vertices, 3, at(0)], [1, vertices, 3, at(3)], [2, vertices, 2, at(6)], [3, vertices, 4, at(8)], [4, vertices, 1, at(12)]], indices);
  }

  /** gone: Die Grafikkarte war weg. Was sie hielt, ist verloren und nicht mehr freizugeben */
  function clear(gone = picture.lost) {
    if (gone) ready.clear();
    else for (const home of [...ready.keys()]) drop(home);
  }

  /** Woran man merkt, dass sich an der Werbung eines Hauses etwas geändert hat */
  function markOf(home) {
    const { point, lot, free, region } = home, { ads: list, strip, column, targets } = ads.planOf(home);
    return JSON.stringify([point.title, point.degree, point.words, point.born, point.updated, tone(scene, region), scene.areas[region]?.name, lot && free, home.high, strip, column, list, tonesOf(scene, home), targets.map((target) => [target.home.point.title, target.far, there(target.home)])]);
  }

  /** Malt ein Blatt neu, das nicht mehr stimmt. Bis dahin hängt das alte. true: Es war etwas zu malen */
  function refresh(home, entry) {
    entry.stale = false;
    const mark = markOf(home);
    if (mark === entry.mark) return false;
    picture.gl.deleteTexture(entry.image);
    entry.mesh.free();
    Object.assign(entry, { mark, image: image(home, entry.scale), mesh: body(home) });
    return true;
  }

  return {
    get ready() { return ready; },
    /** same(home): dasselbe Haus in der neuen Stadt oder null. Seine Werbung bleibt hängen, bis die neue gemalt ist, sonst blinkte die ganze Straße. */
    show(nextAds, nextScene, nextSolid, same) {
      [ads, scene, solid] = [nextAds, nextScene, nextSolid];
      for (const [home, entry] of [...ready]) {
        const next = same(home);
        if (!next || length(sub(next.p, home.p)) > 1e-6) drop(home);
        else {
          ready.delete(home);
          ready.set(next, Object.assign(entry, { stale: true }));
        }
      }
    },
    /** Zeitreise: Eine Litfaßsäule nennt nur Seiten, die es an diesem Tag schon gab */
    setDay(next) {
      const before = day;
      day = next;
      if (ads) for (const [home, entry] of ready) if (ads.planOf(home).targets.some((target) => there(target.home, before) !== there(target.home))) entry.stale = true;
    },
    setNames(on) {
      if (on === names) return;
      names = on;
      clear();
    },
    clear,
    /** Prüfbilder: alles sofort fertig */
    set hurry(value) { hurry = value; },
    /** Wählt die nächsten Häuser im Bild. Je Bild entsteht höchstens ein neues Blatt. true, solange noch etwas fehlt oder einblendet */
    tend(s, dt, still = false) {
      if (!ads) return false;
      clock += dt;
      const near = [];
      if (s.low > 0.5) for (const home of solid()) {
        const v = add(sub(home.p, s.eye), home.t, home.high * 0.6), z = -dot(v, s.z), far = length(v);
        if (far > 0.62 || z < -0.05) continue;
        const t = Math.tan(s.field / 2) * Math.max(z, 0.02);
        if (Math.abs(dot(v, s.x)) < ((t * s.w) / s.h) * 1.15 + 0.07 && Math.abs(dot(v, s.y)) < t * 1.15 + 0.1) near.push([far, home]);
      }
      near.sort((a, b) => a[0] - b[0]);
      const now = new Set(near.slice(0, most).map(([, home]) => home));
      let left = hurry ? 99 : 1, looks = 6, moving = false;
      near.slice(0, most).forEach(([far, home], i) => {
        const scale = far < 0.085 && i < 3 && !small ? 2 : far < 0.26 && i < (small ? 5 : 14) ? 1 : 0.5, entry = ready.get(home);
        if (!entry || entry.scale < scale || entry.scale > scale * 2) {
          if (left-- <= 0) moving = true;
          else if (!entry) ready.set(home, { scale, image: image(home, scale), mesh: body(home), on: still ? 1 : 0, seen: clock, mark: markOf(home), stale: false });
          else {
            picture.gl.deleteTexture(entry.image);
            Object.assign(entry, { scale, image: image(home, scale) });
          }
        }
        if (ready.get(home)?.stale) {
          if (left <= 0 || looks-- <= 0) moving = true;
          else if (refresh(home, ready.get(home))) left--;
        }
        if (ready.has(home)) ready.get(home).seen = clock;
      });
      for (const [home, entry] of ready) {
        const goal = now.has(home) ? 1 : 0;
        if (entry.on !== goal) moving = true;
        entry.on = still ? goal : clamp(entry.on + (goal ? 2.2 : -2.2) * dt, 0, 1);
        if (!entry.on && !goal && (clock - entry.seen > 4 || ready.size > most)) drop(home);
      }
      return moving;
    },
    /** all: gemeinsame Werte des Bildes. chosen: dieses Haus leuchtet etwas stärker. shine(home): Helligkeit seines Bereichs */
    draw(all, chosen, shine) {
      const { gl, colors, adProgram: set } = picture;
      set(all);
      gl.activeTexture(gl.TEXTURE0);
      for (const [home, { image: texture, mesh, scale, on }] of ready) {
        const stand = home.stand ?? 1;
        if (on < 0.01 || stand < 0.05) continue;
        gl.bindTexture(gl.TEXTURE_2D, texture);
        set({ uPlace: home.p, uUp: home.t, uStand: stand, uOn: on * smooth(0.1, 0.6, stand), uGain: shine(home) * (home === chosen ? 1.12 : 1), uFirst: colors[home.region], uSecond: linear(NEON[picture.theme].areas[home.second]), uSheet: [SHEET.wide * scale, SHEET.high * scale] });
        mesh.draw();
      }
    },
  };
}

/** Größe der Schrift auf einer Werbefläche in mm, für die Frage: Ist der Titel dort schon lesbar? */
export const letterOf = (ad) => (ad.kind === 1 ? ad.h * 0.24 : ad.h * 1.2) * MM;
