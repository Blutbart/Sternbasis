// Die Stadt auf dem Gehirn: Jede Seite bekommt ein Haus, jeder Bereich ein Viertel, Verweise laufen durch die Straßen.
import { PARTNERS } from './farben.js';
import { FLOOR, GAP, MM, pillar, tile } from './gehirnform.js';
import { add, clamp, cross, dot, hash, length, mix, sequence, sub } from './raum.js';

const TILES = 1500; // so viele Originale liegen höchstens als Kachel auf dem Boden
export const BOX = 20; // Zahlen je Quader, siehe gehirnshader.js
// Farben: Bereiche (0 bis 15), dann Regelseiten, Originale, Quellen, freier Raum
export const CORE = 16;
export const RAW = 17;
export const SOURCES = 18;
export const NOWHERE = 19;
export const REGIONS = 20;
const middleOf = (list) => list.reduce((sum, p) => add(sum, p, 1 / list.length), [0, 0, 0]);

// --- Viertel -------------------------------------------------------------------------------------------------------------
/** Der Kern vergibt die Plätze eines Bereichs gleichmäßig über seine Fläche. In der Stadt wächst ein Viertel dagegen von der Mitte aus:
 *  Der erste Platz liegt in der Mitte, der nächste daneben. Erst stehen die Häuser weit auseinander, später füllen sich die Lücken.
 *  Die Zuordnung hängt nur an der Fläche, nicht an den Seiten: Ein Haus zieht nicht um, wenn ein neues dazukommt.
 *  Liefert je Platz des Kerns den Platz in der Stadt und je Bereich die Mitte auf jeder Hälfte. */
export function districts({ seats, wide }, region) {
  const groups = new Map(), placeOf = new Int32Array(seats.length), centres = new Map();
  for (let s = 0; s < seats.length; s++) {
    const key = region.charCodeAt(s) * 2 + (s & 1);
    if (groups.has(key)) groups.get(key).push(s);
    else groups.set(key, [s]);
  }
  for (const [key, own] of groups) {
    const middle = middleOf(own.map((s) => seats[s].p)), cost = (s) => length(sub(seats[s].p, middle)) - 0.12 * Math.abs(seats[s].t[0]) - 0.1 * seats[s].t[2];
    const centre = own.reduce((best, s) => (cost(s) < cost(best) ? s : best)), far = (s) => length(sub(seats[s].p, seats[centre].p)) + (s >> 1 < wide ? 0 : 10);
    [...own].sort((a, b) => far(a) - far(b) || a - b).forEach((s, i) => { placeOf[own[i]] = s; });
    const letter = key >> 1;
    centres.set(letter, [...(centres.get(letter) ?? []), { seat: centre, half: key & 1, size: own.length }]);
  }
  return { placeOf, centres };
}

// --- Häuser ----------------------------------------------------------------------------------------------------------------
/** Baut die Stadt für den Inhalt eines Brains. homes: je Punkt (gid) sein Haus, boxes: alle Quader, areas: je Bereich seine Viertel */
export function buildTown(model, scene) {
  const { seats, base } = model, { placeOf, centres } = districts(model, scene.region), homes = scene.points.map(() => null), shared = new Map();
  for (const point of scene.points) {
    if (point.kind !== 'page' && point.kind !== 'source') continue;
    const page = point.kind === 'page', lot = page ? placeOf[point.seat] : point.seat, spot = page ? seats[lot] : base.shelves[lot], key = `${page}${lot}`;
    if (!shared.has(key)) shared.set(key, []);
    shared.get(key).push(point.gid);
    homes[point.gid] = { point, ...spot, room: 9, region: page ? point.area : SOURCES };
  }
  scene.core.forEach((point, i) => { homes[point.gid] = { point, ...pillar(i, scene.core.length), room: 5 * MM, region: CORE }; });
  scene.originals.forEach((point, i) => { homes[point.gid] = { point, ...tile(Math.min(i, TILES)), room: 9, hidden: i >= TILES, region: RAW }; });
  neighbours(homes.filter((home) => home?.point.kind === 'page'));
  for (const group of shared.values()) if (group.length > 1) split(group.map((gid) => homes[gid]));
  const most = Math.max(4, ...scene.points.filter((p) => p.kind === 'page').map((p) => p.degree));
  const boxes = homes.flatMap((home) => (home && !home.hidden ? raise(home, most, scene.areas[home.point.area]?.color ?? -1) : []));
  const areas = scene.areas.map((area) => {
    const parts = (centres.get(65 + area.index) ?? []).map(({ seat, half, size }) => {
      const { p, t } = seats[seat], own = area.pages.filter((page) => (page.seat & 1) === half), reach = own.map((page) => length(sub(homes[page.gid].p, p))).sort((a, b) => a - b);
      return { p, t, size, count: own.length, reach: reach[Math.floor(reach.length * 0.9)] ?? 0.06 };
    });
    return { index: area.index, parts: parts.sort((a, b) => b.count - a.count || b.size - a.size) };
  });
  return { homes, areas, boxes: new Float32Array(boxes) };
}

/** Wie viel Platz ein Haus hat: der Abstand zum nächsten bebauten Platz */
function neighbours(homes) {
  const cell = 6 * MM, grid = new Map(), key = (p, dx = 0, dy = 0, dz = 0) => `${Math.floor(p[0] / cell) + dx},${Math.floor(p[1] / cell) + dy},${Math.floor(p[2] / cell) + dz}`;
  for (const home of homes) {
    const k = key(home.p);
    if (grid.has(k)) grid.get(k).push(home);
    else grid.set(k, [home]);
  }
  for (const home of homes) {
    home.room = cell;
    for (let n = 0; n < 27; n++) {
      for (const other of grid.get(key(home.p, (n % 3) - 1, (Math.floor(n / 3) % 3) - 1, Math.floor(n / 9) - 1)) ?? []) {
        const far = length(sub(other.p, home.p));
        if (far > 1e-6) home.room = Math.min(home.room, far); // auf demselben Platz: siehe split()
      }
    }
  }
}

/** Teilen sich mehrere Seiten einen Platz, stehen sie als schmale Häuser nebeneinander. */
function split(group) {
  const side = Math.ceil(Math.sqrt(group.length)), step = Math.min(group[0].room, 2.4 * MM) / side;
  group.forEach((home, i) => {
    const y = cross(home.t, home.x);
    home.p = add(add(home.p, home.x, ((i % side) - (side - 1) / 2) * step), y, (Math.floor(i / side) - (side - 1) / 2) * step);
    home.room = step;
  });
}

const SHAPES = [[[1, 0, 1]], [[1, 0, 0.74], [0.7, 0.74, 1]], [[1, 0, 0.62], [0.74, 0.62, 0.86], [0.46, 0.86, 1]]]; // Stufen eines Hauses: Breite, von, bis

/** Die Quader eines Hauses. Viel Verlinktes ragt hoch auf. Maße in mm, gespeichert in der Einheit der Form */
function raise(home, most, color) {
  const { point, p, t, x, region } = home, seed = hash(point.id), z = sequence(seed), out = [];
  const dice = Math.floor(z() * 256) / 256, share = clamp(point.degree / most, 0, 1); // in 256 Schritten, damit die Zahl in der Grafikkarte genau ankommt
  const second = (PARTNERS[color] ?? PARTNERS[0])[Math.floor(z() * 3)]; // zweite Leuchtfarbe des Hauses
  const box = (at, width, depth, from, to, windows, edge, kind = 0) => out.push(...at, ...t, ...x, width * MM, depth * MM, from * MM, to * MM, dice, windows, edge, point.gid, kind, region, second);
  Object.assign(home, { seed, second, stand: 1 });
  if (point.kind === 'raw') {
    Object.assign(home, { wide: 3 * MM, deep: 3 * MM, high: 0.5 * MM });
    box(p, 3, 3, -0.1, 0.5, 0, 0.6, 2);
    return out;
  }
  let wide = 1.65 + 0.75 * z(), deep = wide * (0.82 + 0.36 * z()), high = 3.6 + 10 * share ** 0.75 + 1.8 * z();
  if (point.kind === 'source') [wide, deep, high] = [1.5 + 0.4 * z(), 1.5, 2.2 + 1.6 * z()];
  if (point.kind === 'core') [wide, deep, high] = [3.4, 3.4, 5 + 3 * z()];
  const fits = Math.min(1, (home.room / MM) * 0.92 / Math.hypot(wide, deep));
  wide *= fits;
  deep *= fits;
  high *= fits ** 0.6;
  Object.assign(home, { wide: wide * MM, deep: deep * MM, high: high * MM });
  const shape = SHAPES[point.kind !== 'page' ? 0 : high > 8 ? 2 : high > 5.6 ? 1 : 0], windows = 0.13 + Math.min(0.24, (point.words ?? 0) / 600), y = cross(t, x);
  Object.assign(home, { steps: shape, sign: high > 7 ? z() < 0.4 : z() < 0.6 }); // sign: trägt eine Reklame auf dem Dach (gehirnwerbung.js)
  box(p, wide, deep, -2.4, 0, 0, 0); // der Sockel gleicht die Wölbung der Kuppe aus
  shape.forEach(([w, from, to], k) => box(p, wide * w, deep * w, high * from, high * to, windows, k === shape.length - 1 ? (share > 0.35 ? 0.9 : 0.5) : 0.1));
  if (point.kind !== 'page') return out;
  const top = shape.at(-1)[0];
  for (let k = 0; k < 3; k++) {
    const at = add(add(p, x, (z() - 0.5) * wide * top * 0.55 * MM), y, (z() - 0.5) * deep * top * 0.55 * MM);
    box(at, wide * top * (0.14 + 0.2 * z()), deep * top * (0.14 + 0.2 * z()), high, high + 0.12 + 0.24 * z(), 0, 0, 1);
  }
  if (z() < 0.45 && !home.sign) box(add(p, x, wide * top * 0.3 * MM), 0.05, 0.05, high, high + 1.1 + 1.6 * z(), 0, 0, 1); // Antenne
  return out;
}

/** Welches Haus ein Strahl zuerst trifft, höchstens in der Entfernung far. Liefert { home, t } oder null */
export function hitHome(homes, o, r, far, test = () => true) {
  let best = null, reach = far;
  for (const home of homes) {
    if (!home || home.hidden || !test(home)) continue;
    const q = sub(o, home.p), along = dot(q, r);
    if (dot(q, q) - along * along > 0.036) continue; // zu weit daneben, das spart fast alles
    let from = 0, to = reach;
    for (const [axis, low, high] of [[home.x, -home.wide * 0.62, home.wide * 0.62], [cross(home.t, home.x), -home.deep * 0.62, home.deep * 0.62], [home.t, -0.01, home.high]]) {
      const at = dot(q, axis), speed = dot(r, axis) || 1e-9, a = (low - at) / speed, b = (high - at) / speed;
      from = Math.max(from, Math.min(a, b));
      to = Math.min(to, Math.max(a, b));
    }
    if (from < to) {
      reach = from;
      best = { home, t: from };
    }
  }
  return best;
}

// --- Straßen -----------------------------------------------------------------------------------------------------------------
/** Das Straßennetz aus den Lichtlinien am Rand der Furchen. ways(von, [nach]) liefert die Linienzüge, auf denen Verweise laufen. */
export function createStreets(model) {
  const line = model.part('haupt'), out = model.part('haupt_n'), bridges = model.part('bruecken'), count = line.length / 4, size = 2 * count;
  const at = (i) => model.spot(line, i % count, i < count ? 1 : -1), up = (i) => model.turned(out, i % count, i < count ? 1 : -1);
  let roads = null; // je Ecke: [Nachbar, Kosten]
  function build() {
    roads = Array.from({ length: size }, () => []);
    const join = (a, b, dear) => {
      const cost = length(sub(at(a), at(b))) * dear;
      roads[a].push([b, cost]);
      roads[b].push([a, cost]);
    };
    let first = 0;
    for (const long of model.head.linien.haupt) {
      for (let i = first; i < first + long - 1; i++) for (const half of [0, count]) join(i + half, i + 1 + half, 1);
      first += long;
    }
    for (let i = 0; i < bridges.length; i += 2) for (const half of [0, count]) join(bridges[i] + half, bridges[i + 1] + half, 1.7);
    for (const i of model.head.ueber) join(i, i + count, 2.5);
  }

  /** Nächste Ecke des Netzes auf derselben Hälfte */
  function corner(p) {
    const half = p[0] < 0 ? count : 0, x = (half ? -p[0] : p[0]) - GAP;
    let best = 0, far = Infinity;
    for (let i = 0; i < count; i++) {
      const d = (line[i * 4] / 32767 - x) ** 2 + (line[i * 4 + 1] / 32767 - p[1]) ** 2 + (line[i * 4 + 2] / 32767 - p[2]) ** 2;
      if (d < far) {
        far = d;
        best = i;
      }
    }
    return best + half;
  }

  /** Kürzeste Wege von einer Ecke zu allen anderen (Dijkstra mit Stapel) */
  function spread(from) {
    if (!roads) build();
    const cost = new Float64Array(size).fill(Infinity), back = new Int32Array(size).fill(-1), heap = [[0, from]];
    cost[from] = 0;
    while (heap.length) {
      const [far, i] = pull(heap);
      if (far > cost[i]) continue;
      for (const [j, more] of roads[i]) {
        if (far + more >= cost[j]) continue;
        cost[j] = far + more;
        back[j] = i;
        push(heap, [cost[j], j]);
      }
    }
    return { cost, back };
  }

  /** Eine Brücke von Straße zu Straße oder zum Haus: über die Kuppe hinweg, dicht an der Oberfläche */
  function bridge(a, b) {
    const steps = Math.max(1, Math.ceil(length(sub(a, b)) / (1.1 * MM)));
    return Array.from({ length: steps - 1 }, (_, i) => {
      const { p, n } = model.hullAt(mix(a, b, (i + 1) / steps));
      return add(p, n, 1.1 * MM);
    });
  }

  const lift = (i) => add(at(i), up(i), 0.45 * MM);

  /** Vom Haus zur nächsten Straße. Originale liegen auf dem Boden: Ihr Weg führt am Stamm hinunter. */
  function door(home) {
    if (home.point.kind !== 'raw' && home.point.kind !== 'core') {
      const i = corner(home.p), foot = add(home.p, home.t, 0.5 * MM);
      return { corner: i, way: home.point.kind === 'source' ? [foot, lift(i)] : [foot, ...bridge(foot, lift(i)), lift(i)] };
    }
    const side = home.p[0] < 0 ? -1 : 1, i = corner([side * 0.1, -0.12, -0.42]), top = [side * 0.13, -0.18, -0.5];
    if (home.point.kind === 'core') return { corner: i, way: [add(home.p, home.t, 0.5 * MM), add(home.p, home.t, 2.5 * MM), [home.p[0] * 1.15, home.p[1], -0.56], top, lift(i)] };
    const y = FLOOR + 0.6 * MM; // auf dem Boden geht es an den Linien des Rasters entlang
    return { corner: i, way: [[...home.p.slice(0, 2), y], [home.p[0], -0.23, y], [side * 0.24, -0.23, y], [side * 0.24, -0.23, -0.86], [side * 0.15, -0.2, -0.7], top, lift(i)] };
  }

  /** Linienzüge { points, region } vom Haus from zu jedem Haus in targets. Gemeinsame Stücke kommen nur einmal vor. */
  function ways(from, targets) {
    if (!targets.length) return [];
    const start = door(from), { back } = spread(start.corner), used = new Set([start.corner]), out = [{ points: start.way, region: from.region }];
    for (const home of targets) {
      const end = door(home), path = [];
      let i = end.corner;
      while (i >= 0 && !used.has(i)) {
        path.push(i);
        used.add(i);
        i = back[i];
      }
      if (i >= 0) path.push(i);
      const points = [];
      path.reverse().forEach((j, k) => {
        if (k && Math.abs(j - path[k - 1]) !== 1) points.push(...bridge(at(path[k - 1]), at(j)));
        points.push(lift(j));
      });
      out.push({ points: [...points, ...end.way.reverse().slice(points.length ? 1 : 0)], region: home.region });
    }
    return out.filter((way) => way.points.length > 1);
  }
  return { ways, corner, spread };
}

function push(heap, entry) {
  let i = heap.push(entry) - 1;
  while (i > 0) {
    const above = (i - 1) >> 1;
    if (heap[above][0] <= entry[0]) break;
    heap[i] = heap[above];
    i = above;
  }
  heap[i] = entry;
}

function pull(heap) {
  const [top] = heap, last = heap.pop();
  if (!heap.length) return top;
  let i = 0;
  for (;;) {
    let next = 2 * i + 1;
    if (next >= heap.length) break;
    if (next + 1 < heap.length && heap[next + 1][0] < heap[next][0]) next++;
    if (heap[next][0] >= last[0]) break;
    heap[i] = heap[next];
    i = next;
  }
  heap[i] = last;
  return top;
}
