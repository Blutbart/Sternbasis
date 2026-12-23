// Die Reise verbindet alle Ereignisse. Hier stehen Begrüßung, Zwischenstücke und Abschied, geführt von der Lichtgestalt (gestalt.js).
import { cross, plus, smooth, times, within } from './film.js';
import { createFigure, loadFigure, poseAt } from './gestalt.js';
import { createStory } from './schauspiel.js';
import { placed } from './schiffe.js';

const UP = [0, 1, 0], METER = 1 / 230;
const track = (keys, t) => { const i = Math.max(0, keys.findLastIndex(([at]) => t >= at)), u = i ? smooth(0, 1.4, t - keys[i][0]) : 1; return keys[i][1].map((v, k) => (i ? keys[i - 1][1][k] : v) * (1 - u) + v * u); };

/** Ein Auftritt der Lichtgestalt. angle, r, y: wo ihre Brust schwebt (um die Station), size: Größe (1 = Mensch), looks: wohin sie schaut (Winkel, 0 = nach
 *  außen), left, right, head: ihre Bewegungen, comes und goes: Sekunden, shots: Kamera in ihren Metern (x zu ihrer Linken, z nach vorn), wenn shot.own gilt */
function scene({ long, lines, shots, angle, r, y, size, looks = 0, left, right, head, comes = [0, 0.01], goes = null, lamps = () => ({}), pages }, files) {
  const out = [Math.sin(angle), 0, Math.cos(angle)], side = cross(UP, out), ahead = plus(times(out, Math.cos(looks)), side, Math.sin(looks)), chest = plus(times(out, r), UP, y);
  const matrix = (t) => placed(plus(chest, UP, -1.25 * size * METER + 0.02 * size * METER * Math.sin(t * 0.9)), ahead, 0, size), still = matrix(0);
  const place = (shot, v) => (shot.own ? within(still, v) : v);
  return createStory({
    long, hold: long + 1, chapters: [{ at: 0, name: 'Die Lichtgestalt' }], lines, shots, light: angle + 0.9, place, pages, extras: [(tools, state) => createFigure(tools, files, state)],
    state(t, more) {
      const s = t + more, here = smooth(...comes, t) * (goes ? 1 - smooth(...goes, t) : 1), nod = track(head, t);
      const figure = { matrix: matrix(s), left: poseAt(left, t), right: poseAt(right, t), here, seed: angle * 7, force: 1,
        head: [nod[0] + 0.03 * Math.sin(s * 0.7), nod[1] + 0.02 * Math.sin(s * 1.1), nod[2] + 0.02 * Math.sin(s * 0.5)], lean: [nod[0] * 0.25, 0.03 + 0.015 * Math.sin(s * 0.9)] };
      return { figures: here > 0 ? [figure] : [], frame: { middle: chest, reach: 0.4 }, ...lamps(t, still) };
    },
  });
}

const OPENING = {
  long: 40, angle: 0.95, r: 1.75, y: 0.10, size: 26, comes: [3.0, 6.4],
  lines: [
    [6.2, 9.6, 'Da bist du ja. Ich wusste, dass du kommst.'],
    [10.2, 14.6, 'Ich weiß nämlich alles. Du musst dir nichts davon merken.'],
    [15.2, 19.8, 'Dafür gibt es die Station. Jedes Licht ist eine Seite, jede Farbe ein Bereich.'],
    [20.4, 25.0, 'Klick eines an, dann liest du. Tipp ein Wort, dann findest du.'],
    [25.6, 31.0, 'Wie dein Wissen hierherkommt und wer darauf aufpasst, zeige ich dir selbst.'],
    [31.6, 38.6, 'Sechs kurze Flüge. Anhalten und aussteigen kannst du jederzeit. Ich merke es sowieso.'],
  ],
  left: [[0, 'ruhig'], [6.4, 'offen'], [10.4, 'ruhig'], [15.4, 'zeigt'], [20.6, 'hebt'], [25.4, 'gefaltet'], [32, 'weit'], [36, 'ruhig']],
  right: [[0, 'ruhig'], [6.6, 'offen'], [10.2, 'ruhig'], [11.6, 'mund'], [15, 'ruhig'], [25.4, 'gefaltet'], [31.8, 'weit'], [36.2, 'achsel']],
  head: [[0, [0, 0.10, 0]], [6.4, [0.05, 0, 0]], [11, [-0.10, 0.10, 0.08]], [15.4, [0.55, -0.05, 0]], [20.6, [0.10, 0, 0]], [25.4, [0, 0.12, 0.05]], [31.8, [0, -0.08, 0]], [36.2, [0.12, 0.05, 0.12]]],
  shots: [
    { whole: 0.5, keys: [[0, [3.9, 1.15, 2.3], [0, 0.05, 0], null, 0.004, 0.60], [6, [2.72, 0.46, 1.70], [1.15, 0.10, 0.80], 1.0, 0.007, 0.56]] },
    { own: true, whole: 0.5, keys: [[6, [0.75, 1.55, 4.6], [0.12, 1.15, 0], null, 0.010, 0.52], [15, [0.35, 1.62, 3.2], [0.05, 1.32, 0], null, 0.013, 0.50]] },
    { own: true, whole: 0.6, keys: [[15, [-2.2, 1.3, 4.2], [0.5, 1.15, 0], null, 0.008, 0.62], [25, [-2.6, 1.8, 5.0], [0.6, 1.10, 0], null, 0.007, 0.62]] },
    { own: true, whole: 0.5, keys: [[25, [0.15, 1.60, 1.75], [0, 1.50, 0], null, 0.018, 0.46], [31, [-0.2, 1.62, 2.0], [0, 1.48, 0], null, 0.018, 0.46]] },
    { own: true, whole: 0.7, keys: [[31, [0.6, 0.9, 4.4], [0, 1.0, 0], null, 0.010, 0.58], [40, [1.4, 0.8, 7.5], [0, 1.0, 0], null, 0.005, 0.60]] },
  ],
};

// Ein Zwischenstück vor jedem Flug: eine Einstellung, ein, zwei Sätze. Ihre Zeiten: erscheinen, reden, vergehen.
const between = (long, lines, more) => ({ long, lines, comes: [0.1, 1.9], goes: [long - 1.6, long - 0.1], ...more });
export const PARTS = {
  begruessung: OPENING,
  wurmloch: between(9.4, [[1.6, 5.0, 'Fangen wir vorne an. Irgendwo muss dein Wissen ja herkommen.'], [5.4, 9.0, 'Meistens kommt es von sehr weit her.']], {
    angle: 0.62, r: 0.98, y: -0.62, size: 22, looks: 0.2, left: [[0, 'ruhig'], [1.6, 'offen'], [5.2, 'zeigt']], right: [[0, 'ruhig'], [2.0, 'offen'], [5.0, 'ruhig']], head: [[0, [0, 0.1, 0]], [5.2, [0.5, -0.12, 0]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [-1.1, 0.35, 3.6], [0.35, 1.25, 0], null, 0.008, 0.64], [9.4, [-1.7, 0.5, 3.9], [0.45, 1.25, 0], null, 0.008, 0.64]] }] }),
  wuerfel: between(10.6, [[1.6, 5.4, 'Diese Station hat zwölf Regeln. Ich brauche keine. Du schon.'], [5.9, 10.2, 'Wozu sie gut sind, merkst du, sobald Besuch kommt.']], {
    angle: 2.35, r: 0.86, y: 0.62, size: 22, looks: -0.3, left: [[0, 'gefaltet'], [5.6, 'ruhig']], right: [[0, 'gefaltet'], [5.8, 'hebt']], head: [[0, [0, 0.05, 0]], [5.8, [-0.45, -0.20, 0.05]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [1.6, 1.9, 3.2], [-0.3, 1.25, 0], null, 0.009, 0.60], [10.6, [2.2, 2.1, 3.0], [-0.35, 1.28, 0], null, 0.009, 0.60]] }] }),
  wartungstrupp: between(9.6, [[1.6, 4.8, 'Nach so einem Besuch muss jemand aufräumen.'], [5.2, 9.2, 'Ich nicht. Ich habe Leute dafür. Sehr kleine.']], {
    angle: 1.42, r: 1.17, y: 0.185, size: 15, looks: 0.35, left: [[0, 'ruhig'], [5.2, 'achsel']], right: [[0, 'ruhig'], [1.6, 'offen'], [5.4, 'achsel']], head: [[0, [-0.2, 0.30, 0]], [5.0, [0.1, 0, 0.16]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [1.9, 1.75, 2.9], [0, 1.15, 0], null, 0.010, 0.60], [9.6, [1.3, 1.6, 3.3], [0, 1.15, 0], null, 0.010, 0.60]] }] }),
  beiboot: between(9.8, [[1.6, 5.2, 'Falls dabei etwas schiefgeht, und das tut es natürlich nie:'], [5.6, 9.4, 'Es gibt Beiboote.']], {
    angle: 1.30, r: 1.52, y: 0.06, size: 18, looks: 0.5, left: [[0, 'ruhig'], [1.8, 'mund'], [5.4, 'zeigt']], right: [[0, 'ruhig'], [5.4, 'ruhig']], head: [[0, [0, 0.06, 0.08]], [5.4, [0.42, 0, 0]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [-0.5, 1.7, 2.9], [0.15, 1.30, 0], null, 0.011, 0.58], [9.8, [-0.9, 1.6, 3.6], [0.35, 1.25, 0], null, 0.010, 0.58]] }] }),
  warpkanal: between(9.6, [[1.6, 5.0, 'Manches steht nicht in deinem Brain. Es wohnt woanders.'], [5.4, 9.2, 'Dann machen wir eben eine Tür auf.']], {
    angle: 3.75, r: 1.72, y: 0.30, size: 26, left: [[0, 'ruhig'], [5.0, 'weit']], right: [[0, 'ruhig'], [5.1, 'weit']], head: [[0, [0.1, 0, 0]], [5.0, [0, -0.22, 0]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [2.4, 1.5, -3.6], [0, 1.2, 0], null, 0.006, 0.64], [9.6, [0.9, 1.0, -4.6], [0, 1.3, 0], null, 0.005, 0.66]] }] }),
  fachleute: between(9.4, [[1.6, 5.0, 'Zuletzt die Fachleute. Jeder kann genau eine Sache.'], [5.4, 9.0, 'Die dafür besser als du. Nimm es nicht persönlich.']], {
    angle: 0.36, r: 1.56, y: 0.12, size: 18, looks: -0.25, left: [[0, 'ruhig'], [1.8, 'offen'], [5.4, 'achsel']], right: [[0, 'ruhig'], [2.0, 'hebt'], [5.6, 'offen']], head: [[0, [0, 0, 0]], [5.4, [-0.15, 0.10, 0.14]]],
    shots: [{ own: true, whole: 0.6, keys: [[0, [0.9, 1.9, 3.5], [0, 1.22, 0], null, 0.010, 0.58], [9.4, [0.3, 1.7, 2.8], [0, 1.32, 0], null, 0.012, 0.56]] }] }),
  abschied: {
    long: 29, angle: 0.95, r: 1.75, y: 0.12, size: 26, comes: [0.2, 2.4], goes: [18.2, 22.4], spread: 18.6,
    lines: [[1.8, 6.4, 'Das war alles. Mehr musst du nicht wissen, dafür bin ich ja da.'], [7.0, 12.0, 'Ab jetzt gehört die Station dir. Leg etwas hinein, lies, frag nach.'], [12.6, 17.6, 'Und ich? Ich bin dann mal überall.'], [23.4, 28.6, 'Keine Sorge, ich schaue nicht hin. Meistens.']],
    left: [[0, 'ruhig'], [2.0, 'offen'], [7.2, 'zeigt'], [12.4, 'gefaltet'], [16.8, 'weit']], right: [[0, 'ruhig'], [2.2, 'offen'], [7.0, 'ruhig'], [12.2, 'gefaltet'], [16.9, 'weit']],
    head: [[0, [0, 0.06, 0]], [7.2, [0.45, 0, 0]], [12.4, [0, 0.10, 0]], [16.8, [0, -0.28, 0]]],
    shots: [
      { own: true, whole: 0.5, keys: [[0, [-0.7, 1.55, 3.4], [0, 1.30, 0], null, 0.012, 0.52], [7, [-0.2, 1.60, 2.7], [0, 1.38, 0], null, 0.013, 0.50]] },
      { own: true, whole: 0.6, keys: [[7, [-2.2, 1.5, 4.0], [0.5, 1.15, 0], null, 0.007, 0.62], [12.4, [-2.5, 1.8, 4.6], [0.6, 1.10, 0], null, 0.007, 0.62]] },
      { own: true, whole: 0.6, keys: [[12.4, [0.3, 0.9, 3.6], [0, 1.2, 0], null, 0.009, 0.60], [18.4, [0.1, 1.0, 6.2], [0, 1.0, -1], null, 0.004, 0.62], [29, [-6, 7, 22], [0, 0, -10], null, 0.001, 0.62]] },
    ],
  },
};

/** Zum Abschied zerfließt sie: Ihr Licht läuft zu Seiten rundum und zündet dort. */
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
  const files = await loadFigure(), one = PARTS[part];
  return scene(one.spread ? { ...one, lamps: parting(one, brain, shape) } : one, files);
}
