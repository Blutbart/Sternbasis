// Die Reise verbindet alle Ereignisse. Hier stehen Begrüßung, Zwischenstücke und Abschied, geführt vom Lotsen, einem kleinen Würfel (lotse.js).
import { cross, plus, smooth, times, within } from './film.js';
import { pilotAt, syllables } from './lotse.js';
import { createStory } from './schauspiel.js';
import { placed } from './schiffe.js';

const UP = [0, 1, 0], METER = 1 / 230;

/** Ein Auftritt des Lotsen. angle, r, y: wo er schwebt (um die Station), size: seine Kante in m, facing: wohin er schaut (Winkel, 0 = nach außen),
 *  moods, looks, twists: was er tut (lotse.js), comes und goes: Sekunden, in denen er sich zusammensetzt und auflöst, shots: Kamera in seinem Maß
 *  (1 = seine Kante, x zu seiner Linken, z nach vorn), wenn shot.own gilt */
function scene({ long, lines, shots, angle, r, y, size, facing = 0, moods, looks, twists, comes = [0, 0.01], goes = null, lamps = () => ({}), pages }) {
  const out = [Math.sin(angle), 0, Math.cos(angle)], ahead = plus(times(out, Math.cos(facing)), cross(UP, out), Math.sin(facing)), middle = plus(times(out, r), UP, y);
  const matrix = (t) => placed(plus(plus(middle, UP, 0.035 * size * METER * Math.sin(t * 0.9)), cross(UP, ahead), 0.02 * size * METER * Math.sin(t * 0.53)), ahead, 0, size), still = matrix(0);
  const sharp = shots.map((shot) => (shot.own ? { ...shot, keys: shot.keys.map(([at, eye, target, , blur, field]) => [at, eye, target, (Math.hypot(...plus(eye, target, -1)) - 0.45) * size * METER, 0.5 * blur, field]) } : shot)); // scharf ist seine Vorderseite, nicht seine Mitte
  const place = (shot, v) => (shot.own ? within(still, v) : v), talking = (t) => lines.some(([from, , text]) => t > from + 0.1 && t < from + 0.4 + text.length * 0.052); // so lange braucht er für den Satz
  return createStory({
    long, hold: long + 1, chapters: [{ at: 0, name: 'Der Lotse' }], lines, shots: sharp, light: angle + 0.25, place, pages,
    state(t, more, _, loud) {
      const s = t + more, here = smooth(...comes, t) * (goes ? 1 - smooth(...goes, t) : 1), frame = { middle, reach: 1.6 * size * METER }, light = lamps(t);
      if (here <= 0) return { frame, ...light };
      const pilot = pilotAt({ matrix: matrix(s), moods, looks, twists, here, says: loud ?? Number(talking(t)) * syllables(s), seed: angle * 7, t, s });
      return { ...pilot, frame, ...light, flares: [...pilot.flares, ...(light.flares ?? [])] };
    },
  });
}

const OPENING = {
  long: 40, angle: 0.95, r: 1.75, y: 0.10, size: 18, comes: [2.6, 6.2],
  lines: [
    [6.2, 9.6, 'Da bist du ja. Ich wusste, dass du kommst.'],
    [10.2, 14.6, 'Ich weiß nämlich alles. Du musst dir nichts davon merken.'],
    [15.2, 19.8, 'Dafür gibt es die Station. Jedes Licht ist eine Seite, jede Farbe ein Bereich.'],
    [20.4, 25.0, 'Klick eines an, dann liest du. Tipp ein Wort, dann findest du.'],
    [25.6, 31.0, 'Wie dein Wissen hierherkommt und wer darauf aufpasst, zeige ich dir selbst.'],
    [31.6, 38.6, 'Sechs kurze Flüge. Anhalten und aussteigen kannst du jederzeit. Ich merke es sowieso.'],
  ],
  moods: [[0, 'weit'], [5.6, 'wach'], [10.2, 'denkt'], [12.4, 'ruhig'], [15.2, 'wach'], [20.4, 'staunt'], [23.0, 'ruhig'], [25.4, 'prüft'], [28.0, 'wach'], [31.8, 'weit'], [35.6, 'ruhig']],
  looks: [[0, [0.5, 0.25, 0.2]], [5.8, [0.06, 0, 0]], [10.2, [-0.22, 0.10, 0.16]], [12.6, [0.04, 0, 0]], [15.4, [0.85, -0.10, 0]], [18.4, [0.55, 0.22, 0]], [20.4, [0.05, 0, -0.10]], [25.4, [0, 0.05, 0]], [28.2, [-0.10, 0, 0.12]], [31.8, [0.1, -0.05, 0]], [36.0, [0.16, 0.06, 0.24]]],
  twists: [[7.6, 1, 1, 1], [13.0, 2, 1, -1], [22.2, 0, 1, 1], [23.2, 0, -1, -1], [29.2, 1, -1, 1], [33.2, 2, -1, 1], [34.3, 1, 1, -1], [37.2, 2, 1, 1]],
  shots: [
    { whole: 0.5, keys: [[0, [3.9, 1.15, 2.3], [0, 0.05, 0], null, 0.004, 0.60], [6, [2.72, 0.46, 1.70], [1.15, 0.10, 0.80], 1.0, 0.007, 0.56]] },
    { own: true, whole: 0.5, keys: [[6, [1.5, 0.75, 4.4], [0.15, -0.16, 0], null, 0.008, 0.50], [15, [0.85, 0.45, 3.1], [0.05, -0.12, 0], null, 0.010, 0.48]] },
    { own: true, whole: 0.6, keys: [[15, [1.5, 0.45, 3.7], [0.50, -0.10, 0], null, 0.006, 0.56], [25, [0.7, 0.85, 4.2], [0.62, -0.15, 0], null, 0.005, 0.58]] },
    { own: true, whole: 0.5, keys: [[25, [0.35, 0.18, 2.05], [0, -0.08, 0.2], null, 0.016, 0.44], [31, [-0.55, 0.30, 2.35], [0, -0.09, 0.2], null, 0.014, 0.44]] },
    { own: true, whole: 0.7, keys: [[31, [1.0, -0.35, 3.8], [0, -0.12, 0], null, 0.008, 0.54], [40, [2.2, -0.2, 7.5], [0, -0.1, 0], null, 0.004, 0.58]] },
  ],
};

// Ein Zwischenstück vor jedem Flug: eine Einstellung, ein, zwei Sätze. Ihre Zeiten: erscheinen, reden, vergehen.
const between = (long, lines, more) => ({ long, lines, comes: [0.1, 1.9], goes: [long - 1.5, long - 0.1], ...more });
export const PARTS = {
  begruessung: OPENING,
  wurmloch: between(9.4, [[1.6, 5.0, 'Fangen wir vorne an. Irgendwo muss dein Wissen ja herkommen.'], [5.4, 9.0, 'Meistens kommt es von sehr weit her.']], {
    angle: 0.62, r: 0.98, y: -0.62, size: 16, facing: 0.2, moods: [[0, 'wach'], [5.2, 'staunt']], looks: [[0, [-0.25, 0.06, 0]], [5.2, [0.55, -0.22, 0.05]]], twists: [[3.2, 1, 1, 1], [6.4, 2, 1, 1]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [-0.7, 0.55, 3.2], [0.10, -0.12, 0], null, 0.007, 0.56], [9.4, [0.9, 0.25, 3.4], [0.30, -0.12, 0], null, 0.007, 0.56]] }] }),
  wuerfel: between(10.6, [[1.6, 5.4, 'Diese Station hat zwölf Regeln. Ich brauche keine. Du schon.'], [5.9, 10.2, 'Wozu sie gut sind, merkst du, sobald Besuch kommt.']], {
    angle: 2.35, r: 0.86, y: 0.62, size: 16, facing: -0.3, moods: [[0, 'ruhig'], [3.6, 'prüft'], [5.9, 'wach'], [8.0, 'prüft']], looks: [[0, [0.35, 0.02, 0]], [3.4, [0.42, 0.06, 0.14]], [5.9, [-0.65, -0.28, 0]]], twists: [[2.4, 0, 1, 1], [4.4, 1, -1, -1], [8.4, 2, 1, 1]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [1.5, 0.75, 2.9], [-0.05, -0.12, 0], null, 0.007, 0.56], [10.6, [-0.9, 0.45, 3.2], [-0.25, -0.10, 0], null, 0.007, 0.56]] }] }),
  wartungstrupp: between(9.6, [[1.6, 4.8, 'Nach so einem Besuch muss jemand aufräumen.'], [5.2, 9.2, 'Ich nicht. Ich habe Leute dafür. Noch kleinere.']], {
    angle: 1.42, r: 1.17, y: 0.165, size: 9, facing: 0.35, moods: [[0, 'denkt'], [5.2, 'wach'], [7.2, 'ruhig']], looks: [[0, [-0.30, 0.42, 0]], [4.9, [0.45, 0.05, 0.20]], [7.2, [0.40, 0.30, 0.10]]], twists: [[3.0, 1, 1, -1], [5.8, 0, -1, 1]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [2.0, 0.85, 2.6], [0, -0.14, 0], null, 0.008, 0.56], [9.6, [1.4, 0.70, 3.0], [0, -0.12, 0], null, 0.008, 0.56]] }] }),
  beiboot: between(9.8, [[1.6, 5.2, 'Falls dabei etwas schiefgeht, und das tut es natürlich nie:'], [5.6, 9.4, 'Es gibt Beiboote.']], {
    angle: 1.30, r: 1.52, y: 0.06, size: 13, facing: 0.5, moods: [[0, 'ruhig'], [3.4, 'prüft'], [5.4, 'staunt'], [7.6, 'ruhig']], looks: [[0, [-0.10, 0.05, 0.10]], [3.2, [-0.18, 0.08, 0.26]], [5.4, [0.60, 0, 0]]], twists: [[2.2, 2, 1, 1], [6.8, 1, 1, 1]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [-0.7, 0.55, 2.8], [0.05, -0.12, 0], null, 0.009, 0.54], [9.8, [1.0, 0.35, 3.3], [0.25, -0.12, 0], null, 0.008, 0.54]] }] }),
  warpkanal: between(9.6, [[1.6, 5.0, 'Manches steht nicht in deinem Brain. Es wohnt woanders.'], [5.4, 9.2, 'Dann machen wir eben eine Tür auf.']], {
    angle: 3.75, r: 1.72, y: 0.30, size: 16, facing: 2.7, moods: [[0, 'ruhig'], [3.0, 'denkt'], [5.2, 'weit']], looks: [[0, [0.35, 0, 0]], [3.0, [-0.55, -0.12, 0.08]], [5.2, [0.10, -0.10, 0]]], twists: [[2.2, 1, -1, 1], [6.4, 2, 1, 1], [7.4, 2, -1, -1]],
    shots: [{ own: true, whole: 0.7, keys: [[0, [1.7, 0.45, 3.0], [-0.1, -0.12, 0], null, 0.006, 0.58], [9.6, [0.9, -0.25, 3.8], [0, -0.12, 0], null, 0.005, 0.60]] }] }),
  fachleute: between(9.4, [[1.6, 5.0, 'Zuletzt die Fachleute. Jeder kann genau eine Sache.'], [5.4, 9.0, 'Die dafür besser als du. Nimm es nicht persönlich.']], {
    angle: 0.36, r: 1.56, y: 0.12, size: 13, facing: -0.25, moods: [[0, 'wach'], [3.6, 'prüft'], [5.4, 'ruhig'], [7.4, 'wach']], looks: [[0, [0.30, 0, 0]], [5.2, [0.05, 0.10, -0.22]], [7.4, [0.12, 0, 0.05]]], twists: [[2.4, 1, 1, 1], [3.4, 1, -1, -1], [6.0, 2, 1, 1]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [1.2, 0.75, 3.2], [0, -0.13, 0], null, 0.008, 0.54], [9.4, [0.5, 0.45, 2.6], [0, -0.10, 0], null, 0.010, 0.52]] }] }),
  abschied: {
    long: 29, angle: 0.95, r: 1.75, y: 0.12, size: 18, comes: [0.2, 2.4], goes: [18.2, 21.6], spread: 18.6,
    lines: [[1.8, 6.4, 'Das war alles. Mehr musst du nicht wissen, dafür bin ich ja da.'], [7.0, 12.0, 'Ab jetzt gehört die Station dir. Leg etwas hinein, lies, frag nach.'], [12.6, 17.6, 'Und ich? Ich bin dann mal überall.'], [23.4, 28.6, 'Keine Sorge, ich schaue nicht hin. Meistens.']],
    moods: [[0, 'wach'], [4.4, 'ruhig'], [7.2, 'wach'], [12.4, 'denkt'], [15.0, 'staunt'], [16.8, 'weit']],
    looks: [[0, [0.05, 0.04, 0]], [4.4, [-0.08, 0.05, 0.16]], [7.2, [0.75, -0.06, 0]], [12.4, [0.10, 0.16, 0]], [15.0, [0.04, -0.10, 0]], [17.0, [0.05, -0.30, 0]]], twists: [[5.0, 1, 1, 1], [10.0, 0, 1, 1], [13.4, 2, 1, -1]],
    shots: [
      { own: true, whole: 0.5, keys: [[0, [-0.9, 0.55, 3.2], [0, -0.12, 0], null, 0.009, 0.50], [7, [-0.35, 0.35, 2.5], [0, -0.10, 0], null, 0.011, 0.48]] },
      { own: true, whole: 0.6, keys: [[7, [1.6, 0.5, 3.4], [0.45, -0.12, 0], null, 0.006, 0.56], [12.4, [0.9, 0.85, 3.9], [0.60, -0.15, 0], null, 0.006, 0.58]] },
      { own: true, whole: 0.6, keys: [[12.4, [0.7, -0.25, 3.1], [0, -0.10, 0], null, 0.008, 0.56], [18.4, [0.3, 0.1, 5.8], [0, 0, -1], null, 0.004, 0.60], [29, [-8, 9, 30], [0, 0, -14], null, 0.001, 0.62]] },
    ],
  },
};

/** Zum Abschied fliegt er auseinander: Sein Licht läuft zu Seiten rundum und zündet dort. */
function parting(part, scene_, shape) {
  const seats = Array.from({ length: 3368 }, (_, i) => shape.seat(i)), own = (scene_?.points ?? []).filter((q) => q.kind === 'page'), list = own.length > 40 ? own : seats, out = [Math.sin(part.angle), 0, Math.cos(part.angle)], heart = plus(times(out, part.r), UP, part.y);
  const facing = list.filter(({ p, n }) => { const way = plus(heart, p, -1); return way[0] * n[0] + way[1] * n[1] + way[2] * n[2] > 0.15 * Math.hypot(...way); }), step = Math.max(1, Math.floor(facing.length / 46)), goals = facing.filter((_, i) => i % step === 0).slice(0, 46);
  const ways = goals.map(({ p, n }, i) => {
    const a = i * 2.4, start = plus(plus(heart, UP, 0.10 * Math.sin(i * 1.7)), cross(UP, out), 0.05 * Math.cos(a)), bow = plus(plus(times(plus(start, p), 0.5), n, 0.32), [Math.sin(a), 0.6 + Math.cos(a), Math.cos(a * 1.3)], 0.16);
    return Array.from({ length: 45 }, (_, k) => { const u = k / 44; return plus(plus(times(start, (1 - u) ** 2), bow, 2 * u * (1 - u)), plus(p, n, 0.004), u * u); });
  });
  return (t) => {
    const trails = [], flares = [];
    ways.forEach((points, i) => {
      const from = part.spread + (i % 9) * 0.22 + 0.05 * (i % 5), long = 2.1 + 0.25 * (i % 4), u = (t - from) / long;
      if (u > 0 && u < 1.25) trails.push({ points, head: Math.min(1, u), tail: 0.30, wide: 0.0026, force: 1.5 * (1 - smooth(1, 1.25, u)), color: i % 3 ? [1.25, 0.86, 0.46] : [0.45, 0.75, 1.3] });
      const lit = t - from - long;
      if (lit > 0 && lit < 5) flares.push({ p: points[44], size: 0.05, force: 1.1 * smooth(0, 0.15, lit) * Math.exp(-lit * 0.9), color: [1.25, 0.86, 0.46] });
    });
    return { trails, flares };
  };
}

/** part: Name eines Stücks aus PARTS. brain: Inhalt der Station, shape: ihre Form */
export async function loadPart(part, brain, shape) {
  const one = PARTS[part];
  return scene(one.spread ? { ...one, lamps: parting(one, brain, shape) } : one);
}
