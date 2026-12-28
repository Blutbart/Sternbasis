// Die Bühne: Kamera, Namen am Rand, Schilder an den Punkten, Maus, Finger und Tasten. Gezeichnet wird in raum.js.
import { $, clamp, h, plural, show, svgNode, today } from './basis.js';
import { PALETTES } from './farben.js';
import { createSpace, lerp, loadModel, mix } from './raum.js';
import { createNap } from './wechsel.js';

const PHONE = 820; // bis zu dieser Breite liegt die Tafel unten
const REST = 25; // Sekunden nach der letzten Bewegung wird nicht mehr gezeichnet, das schont den Akku
const STILL = 24; // so viele Bilder fließen im Stillstand noch zusammen, dann ist es in voller Schärfe da
/** So fein wird die Szene höchstens gezeichnet. Auf feinen Bildschirmen reicht weniger: Den Rest holt optik.js aus den Bildern davor. */
const finest = () => (devicePixelRatio >= 2 ? 0.75 : 1);
const TAGS = 18; // so viele Seitennamen stehen höchstens im Bild
const TURN = Math.PI * 2;

const smooth = (a, b, x) => {
  const t = clamp((x - a) / (b - a), 0, 1);
  return t * t * (3 - 2 * t);
};
/** Blick genau auf eine Stelle der Oberfläche */
const towards = (n) => ({ az: Math.atan2(n[0], n[2]), el: clamp(Math.asin(clamp(n[1], -1, 1)) * 0.75, -0.25, 0.85) });
const nearest = (angle, to) => angle + Math.round((to - angle) / TURN) * TURN;
const scaled = (p, s) => p.map((v) => v * s);

/** open bekommt, was angeklickt wurde: { point } oder { area } oder null (daneben). lost: Die Grafikkarte ist weg oder (true) viel zu langsam. */
export async function createStage({ open, lost }) {
  const canvas = $('#buehne'), panel = $('#tafel'), names = $('#namen'), lines = $('#linien'), tagBox = $('#schilder');
  const space = createSpace(canvas, await loadModel());
  if (!space) return null;
  const { cam, goal } = space, nap = createNap(canvas);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const tags = Array.from({ length: TAGS }, () => h('div.seitenname', { hidden: true }));
  show(tagBox, tags);

  let scene = null, kind = 'home', data = null; // was gerade gezeigt wird
  const stand = (name) => space.shape.views[name]; // Blick auf die Station: home, rules, care, new
  let view = stand('home'), zoom = 1, base = 4, middle = view.az, idle = 0; // Kamera: Ziel, eigener Zoom, Ruhezeit
  let shownTags = [], pointer = null, flight = null; // Schilder, Punkt unter dem Zeiger, Flug entlang einer Faser
  let ownGlass = 0, withNames = true, motion = true, working = false, day = null;
  let labels = [], sides = null; // Namen am Rand und ihre Verteilung auf links und rechts
  let wanted = '', arrival = 0, shown = false; // hell oder dunkel, wie zuletzt gewünscht; Rest des Anflugs beim Start (1 bis 0); schon zu sehen
  let actor = null; // spielt gerade ein Ereignis (ereignisse.js), führt es die Kamera
  let visitor = null, leads = false, ledFor = 0, touched = -Infinity, homeAt = 0; // kurze Szene im Alltag (alltag.js), sie führt gerade die Kamera, zuletzt etwas angefasst, dann ist die Kamera wieder daheim
  let frame = 0, still = 0, last = 0, quality = finest(), slowUntil = 0, sum = 0, frames = 0, jams = [];

  const hidden = () => document.hidden || nap.asleep || ['alsliste', 'imgehirn'].some((name) => document.body.classList.contains(name)); // hinter Liste und Gehirn ruht das Bild
  const moves = () => motion && !reduced.matches;
  const phone = () => innerWidth <= PHONE;
  const panelOpen = () => document.body.classList.contains('offen');

  // --- Kamera -----------------------------------------------------------------------------------------------------------
  /** Platz, der der Station neben Tafel und Namen bleibt. */
  function room() {
    const w = innerWidth, wide = panelOpen(), greeting = document.querySelector('#gruss h1'), high = innerHeight;
    if (greeting && !wide) return { x0: 14, x1: w - 14, y0: 76, y1: greeting.getBoundingClientRect().top - 10, tall: 2.12 }; // der Gruß beim ersten Start steht unten (willkommen.js)
    if (phone()) return wide ? { x0: 14, x1: w - 14, y0: 84, y1: high * 0.4 - 6, tall: 1.95 } : { x0: 14, x1: w - 14, y0: 100, y1: high - 168, tall: 2.5 };
    if (wide) return { x0: 36, x1: w - panel.offsetWidth - 36, y0: 70, y1: high - 34, tall: 1.95 };
    const edge = withNames ? 236 : 72;
    return { x0: edge, x1: w - edge, y0: 70, y1: high - 34 - (day === null ? 0 : space.shape.foot), tall: 2.12 };
  }

  function aim(next = view, now = false) {
    view = { ...stand('home'), ...next };
    const r = room(), pixels = Math.max(40, Math.min((r.x1 - r.x0) / space.shape.wide, (r.y1 - r.y0) / (r.tall * space.shape.tall)));
    base = innerHeight / (2 * Math.tan(space.field / 2) * pixels);
    middle = nearest(view.az, cam.az);
    Object.assign(goal, {
      az: middle, el: view.el, tx: view.at[0], ty: view.at[1], tz: view.at[2], dist: distance(),
      sx: (r.x0 + r.x1) / innerWidth - 1, sy: 1 - (r.y0 + r.y1) / innerHeight,
    });
    idle = 0;
    if (now) Object.assign(cam, goal);
  }

  const distance = () => Math.max(base / (view.zoom * zoom), 1.25);

  function zoomBy(step) {
    if (actor) { actor.zoom(Math.exp(step)); return wake(); }
    if (flight) return;
    letGo(true);
    zoom = clamp(zoom * Math.exp(-step), 0.7, 3.2);
    goal.dist = distance();
    idle = 0;
    wake();
  }

  function turnBy(az, el) {
    if (actor) { actor.turn(az, el); return wake(); }
    if (flight) return;
    letGo(true);
    goal.az += az;
    goal.el = clamp(goal.el + el, -0.7, 1.35);
    middle = goal.az;
    idle = 0;
    wake();
  }

  /** Leichtes Wiegen, solange niemand etwas tut. Es klingt aus, danach steht das Bild. */
  function sway(dt) {
    idle += dt;
    if (working && kind === 'care') {
      middle += dt * 0.12;
      goal.az = middle;
      return;
    }
    if (!moves() || leads || flight || fingers.size || kind === 'new' || idle < 1.6 || idle > REST) return;
    const wide = kind === 'home' ? 0.15 : 0.05, end = smooth(REST, REST - 8, idle);
    goal.az = middle + wide * end * Math.sin((idle - 1.6) * 0.21);
  }

  // --- Kurze Szenen im Alltag ---------------------------------------------------------------------------------------------------
  /** Eine Runde weiter. Wer nichts anfasst, bekommt gezeigt, wo etwas geschieht. Danach fährt die Kamera zurück. */
  function attend(dt) {
    const now = visitor.step(dt);
    if (!now) return visit(null);
    if (!leads) {
      if (cam.blur > goal.blur) cam.blur += (goal.blur - cam.blur) * (1 - Math.exp(-dt * 5)); // auf dem Rückweg wird es schnell wieder scharf
      return;
    }
    if (now.view === null || kind !== 'home' || panelOpen() || day !== null) return letGo();
    if (!now.view) return;
    const { az, el, at, far } = now.view;
    view = { ...stand('home'), ...now.view };
    Object.assign(goal, { az: nearest(az, cam.az), el, tx: at[0], ty: at[1], tz: at[2], dist: far * Math.max(1, base / 5.4), glass: 0 });
    middle = goal.az;
    ledFor += dt;
    space.stiffness = 1.7 + 4 * smooth(1.2, 3.4, ledFor); // erst sanft hin, dann dicht dran
  }

  /** Die Szene gibt die Kamera zurück. stay: Jemand hat etwas angefasst, dann bleibt der Blickwinkel */
  function letGo(stay = false) {
    if (!leads) return;
    leads = false;
    space.stiffness = 3.4;
    aim(stand('home'));
    goal.glass = kind === 'home' ? ownGlass : goal.glass;
    if (stay) Object.assign(goal, { az: cam.az, el: cam.el });
    middle = goal.az;
    homeAt = performance.now() + (stay ? 300 : 1500);
    toggleNames();
    setTimeout(toggleNames, homeAt - performance.now() + 20);
  }

  /** next: siehe alltag.js, null beendet die Szene. false: Gerade ist kein Platz dafür. */
  function visit(next) {
    if (!next && !visitor) return true;
    if (next && (actor || !shown || !scene || !moves() || hidden() || kind === 'new' || day !== null || (phone() && panelOpen()))) return false;
    const old = visitor;
    letGo();
    visitor = next;
    if (!actor) space.invite(next?.make ?? null, true);
    leads = Boolean(next) && kind === 'home' && !panelOpen() && !flight && !fingers.size && performance.now() - touched > 3000;
    ledFor = 0;
    old?.ended();
    toggleNames();
    wake();
    return true;
  }
  for (const what of ['pointerdown', 'pointermove', 'wheel', 'keydown']) addEventListener(what, () => { touched = performance.now(); }, { capture: true, passive: true });

  /** Aus der Nähe bekommt das Bild Tiefe: Scharf ist, worum es geht, dahinter wird es weich. Von weitem bleibt alles scharf. */
  function sharpen() {
    const spot = flight ? flight.spot : kind === 'page' ? data.p : kind === 'area' ? scene.areas[data]?.anchors[0]?.p : leads ? view.spot : null;
    goal.focus = spot ? Math.hypot(...space.eyeOf(cam).map((v, i) => v - spot[i])) : Math.max(0.45, cam.dist - 0.95); // ohne Ziel: auf das, was vorn liegt
    goal.blur = leads ? 0.0055 * smooth(4.6, 1.6, goal.focus) : flight ? 0.004 + 0.007 * flight.high : 0; // wer sich frei umsieht, sieht alles scharf, auch die Schiffe an den Toren
  }

  // --- Was gezeigt wird -----------------------------------------------------------------------------------------------------
  const marks = (points, value) => new Map(points.map((p) => [p.gid, value]));
  const byDegree = (points, count) => [...points].sort((a, b) => b.degree - a.degree).slice(0, count);
  const inside = (test) => new Set(scene.links.flatMap((link, i) => (i < scene.inner && test(link) ? [i] : [])));

  const PLANS = {
    home: () => ({ view: stand('home'), glass: ownGlass }),
    area(index) {
      const area = scene.areas[index], [anchor] = area?.anchors ?? [];
      if (!anchor) return PLANS.home();
      return { view: { ...towards(anchor.n), at: scaled(anchor.p, 0.36), zoom: 1.2 }, glass: ownGlass, focus: index,
        marks: marks(area.pages, 0.6), rest: 0.12, links: inside((l) => l.a.area === index || l.b.area === index), tags: byDegree(area.pages, 14) };
    },
    page(point) {
      const near = scene.near[point.gid].filter(({ point: p }) => p.kind !== 'core' || point.kind === 'core');
      const others = near.map(({ point: p }) => p), lit = marks(others, 0.86).set(point.gid, 1);
      const way = point.kind === 'core' ? stand('rules') : point.kind === 'raw' ? { ...towards(point.n), at: scaled(point.p, 0.06) } : { ...towards(point.look), at: scaled(point.p, 0.28), zoom: 1.08 };
      return { view: way, glass: point.kind === 'raw' ? 0.5 : 0.9, marks: lit, rest: 0.05, links: new Set(near.map(({ number }) => number)),
        tags: [point, ...byDegree(others, TAGS - 1)] };
    },
    /** Eine Auswahl von Seiten: Treffer der Suche, gelesene oder gepflegte Seiten. also: dürfen schwächer mitleuchten,
     *  front: dieser Seite wendet sich das Bild zu */
    points({ points, also = [], front = null, glass = 0.55, rest = 0.06 }) {
      const way = front?.kind === 'page' ? { ...towards(front.look), at: scaled(front.p, 0.18) } : { ...stand('home'), el: 0.24 };
      if (!points) return { view: way, glass };
      const lit = new Map([...marks(also, 0.5), ...marks(points, 1)]);
      return { view: way, glass, marks: lit, rest, links: new Set(), tags: points.slice(0, 12) };
    },
    rules: () => ({ view: stand('rules'), glass: 0.94, marks: marks(scene.core, 0.72), rest: 0.12,
      links: inside((l) => l.a.kind === 'core' && l.b.kind === 'core'), tags: scene.core }),
    care: (points) => ({ ...(points?.length ? PLANS.points({ points, rest: 0.3 }) : {}), view: stand('care'), glass: Math.max(ownGlass, working ? 0.45 : 0.25) }),
    new: () => ({ view: stand('new'), glass: 0 }),
  };

  /** Zeigt einen Ausschnitt. name: Eintrag in PLANS, wohin: Bereich (Nummer), Punkt oder { points } */
  function look(name, what = null) {
    const before = kind === 'page' ? data : null;
    kind = PLANS[name] ? name : 'home';
    data = what;
    flight = pointer = null;
    zoom = 1;
    if (!scene) return;
    space.stiffness = 3.4;
    if (space.preview && kind !== 'new') {
      space.showPreview(null);
      cam.fold = Math.min(cam.fold, 0.5);
    }
    const plan = PLANS[kind](what);
    space.focus = plan.focus ?? -1;
    space.hover = -1;
    space.mark(plan.marks ?? null, plan.rest, plan.links ?? null);
    shownTags = plan.tags ?? [];
    goal.pages = kind === 'new' ? 0 : 1;
    goal.sleep = working && kind === 'care' ? 1 : 0;
    glassTo(plan.glass);
    toggleNames();
    $('.regler').hidden = kind === 'new' || !scene.points.length;
    aim(plan.view);
    if (kind === 'page' && before && before !== what) fly(before, what, plan.view);
    wake();
  }

  function glassTo(value) {
    goal.glass = value;
    const slider = $('#glas');
    slider.value = Math.round(value * 100);
    slider.style.setProperty('--v', `${slider.value}%`);
  }

  // --- Flug von einer Seite zur nächsten, ihrer Faser entlang ------------------------------------------------------------------
  function fly(from, to, target) {
    const near = scene.near[from.gid].find(({ point }) => point === to), path = near && scene.links[near.number].path;
    if (!path || !moves()) return;
    const forward = scene.links[near.number].a === from;
    flight = { path: forward ? path : [...path].reverse(), time: 0, long: 1.5, spot: path[forward ? 0 : path.length - 1], high: 0, az: cam.az, el: cam.el, to: { ...stand('home'), ...target }, dist: goal.dist };
    space.travel(near.number, forward, flight.long);
    space.stiffness = 7.5;
  }

  function flyOn(dt) {
    const f = flight;
    f.time += dt;
    const t = clamp(f.time / f.long, 0, 1), e = t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) ** 2, high = Math.sin(Math.PI * t);
    const at = e * (f.path.length - 1), i = Math.min(Math.floor(at), f.path.length - 2), p = mix(f.path[i], f.path[i + 1], at - i);
    goal.az = f.az + (nearest(f.to.az, f.az) - f.az) * e;
    goal.el = lerp(f.el, f.to.el, e) + 0.12 * high;
    Object.assign(f, { spot: p, high });
    const spot = mix(scaled(p, 0.34 + 0.5 * high), f.to.at, e * e);
    [goal.tx, goal.ty, goal.tz] = spot;
    goal.dist = f.dist * (1 - 0.5 * high);
    space.warp = high;
    if (t < 1) return;
    flight = null;
    space.warp = 0;
    space.stiffness = 3.4;
    aim();
  }

  // --- Namen am Rand, wie im Atlas ------------------------------------------------------------------------------------------------
  function makeLabels() {
    show(names);
    show(lines);
    sides = null;
    const entry = (name, below, href, places, area = -1) => {
      const node = h('a.bereich', { href, draggable: 'false' }, h('b', name), h('span', below)), group = svgNode('g');
      const path = svgNode('path'), dot = svgNode('circle', { r: 2.2 });
      group.append(path, dot);
      names.append(node);
      lines.append(group);
      node.addEventListener('pointerenter', () => hover(area));
      node.addEventListener('pointerleave', () => hover(-1));
      return { name, node, group, path, dot, places, area, place: places[0], side: null, y: null, wanted: 0, alpha: 0, w: 0, h: 0 };
    };
    labels = scene.areas.filter((area) => area.anchors.length)
      .map((area) => entry(area.name, areaText(area), `#/bereich/${encodeURIComponent(area.key)}`, area.anchors, area.index));
    if (scene.sources.length) {
      labels.push(entry('Quellen', plural(scene.sources.length, 'Auszug', 'Auszüge'), '#/quellen',
        space.shape.sources));
    }
    if (scene.originals.length) labels.push(entry('Originale', plural(scene.originalCount, 'Datei', 'Dateien'), '#/originale', space.shape.originals));
  }

  function areaText(area) {
    if (day !== null) return `${area.pages.filter((p) => p.born <= day).length} von ${plural(area.pages.length, 'Seite', 'Seiten')}`;
    const fresh = area.pages.filter((p) => p.updated >= today()).length;
    return plural(area.pages.length, 'Seite', 'Seiten') + (fresh ? `, ${fresh} heute` : '');
  }

  /** Die Namen brauchen links und rechts Platz: nur ohne Tafel und nicht auf dem iPhone. */
  const named = () => !actor && !leads && performance.now() >= homeAt && kind === 'home' && withNames && !panelOpen() && !phone();

  function toggleNames() {
    names.classList.toggle('aus', !named());
    lines.classList.toggle('aus', !named());
  }

  function hover(area) {
    space.hover = area;
    wake();
  }

  function drawLabels(dt) {
    if (!named() || !labels.length) return;
    const w = innerWidth, high = innerHeight;
    const spots = labels.map((label) => {
      const seen = (place) => (place.n ? space.facing(place.p, place.n) : 1);
      for (const place of label.places) if (seen(place) > seen(label.place) + 0.15) label.place = place;
      const q = space.project(label.place.p);
      return { x: q.x * w, y: q.y * high, front: seen(label.place) };
    });
    if (!sides || Math.abs(sides.az - cam.az) > 0.42 || sides.w !== w) spreadLabels(spots, w);
    for (const side of [0, 1]) stack(sides[side], spots, 104, high - (side ? 118 : 158));
    labels.forEach((label, i) => {
      const { x, y, front } = spots[i];
      label.y = label.y === null || !moves() ? label.wanted : label.y + (label.wanted - label.y) * (1 - Math.exp(-dt * 7));
      label.alpha = moves() ? Math.min(1, label.alpha + dt * 3) : 1;
      const strong = smooth(-0.05, 0.22, front) * label.alpha, left = label.side ? w - 24 - label.w : 24;
      label.node.style.transform = `translate(${left.toFixed(1)}px, ${(label.y - label.h / 2).toFixed(1)}px)`;
      label.node.style.opacity = ((0.42 + 0.58 * strong) * label.alpha * cam.fade).toFixed(2);
      label.group.style.opacity = (strong * 0.62 * cam.fade).toFixed(2);
      if (strong < 0.01) return;
      const start = label.side ? left - 12 : left + label.w + 12;
      label.path.setAttribute('d', `M${start.toFixed(1)} ${label.y.toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}`);
      label.dot.setAttribute('cx', x.toFixed(1));
      label.dot.setAttribute('cy', y.toFixed(1));
    });
  }

  /** Links steht, was links liegt. Wechselt ein Name die Seite, blendet er dort neu ein. */
  function spreadLabels(spots, w) {
    const order = labels.map((_, i) => i).sort((a, b) => spots[a].x - spots[b].x), half = Math.floor(order.length / 2);
    order.forEach((i, k) => {
      const label = labels[i], side = k < half ? 0 : 1;
      if (label.side !== side) {
        Object.assign(label, { side, alpha: 0, y: null });
        label.node.classList.toggle('r', side === 1);
      }
      label.w = label.node.offsetWidth;
      label.h = label.node.offsetHeight;
    });
    const column = (side) => order.filter((i) => labels[i].side === side).sort((a, b) => spots[a].y - spots[b].y);
    sides = { az: cam.az, w, 0: column(0), 1: column(1) };
  }

  /** Höhen ohne Überschneidung: jeder Name so nah wie möglich an seiner Stelle. */
  function stack(column, spots, top, bottom) {
    if (!column.length) return;
    const gap = Math.min(66, (bottom - top) / Math.max(column.length - 1, 1)), y = column.map((i) => clamp(spots[i].y, top, bottom));
    for (let k = 1; k < y.length; k++) y[k] = Math.max(y[k], y[k - 1] + gap);
    y[y.length - 1] = Math.min(y[y.length - 1], bottom);
    for (let k = y.length - 2; k >= 0; k--) y[k] = Math.min(y[k], y[k + 1] - gap);
    column.forEach((i, k) => { labels[i].wanted = y[k]; });
  }

  // --- Schilder an den Punkten -----------------------------------------------------------------------------------------------------
  function drawTags() {
    const w = innerWidth, high = innerHeight, r = room(), right = panelOpen() && !phone() ? w - panel.offsetWidth : w;
    const bottom = phone() && panelOpen() ? high * 0.4 - 26 : high - 24, taken = [];
    let list = withNames || kind === 'page' ? shownTags : [], used = 0;
    if (flight) list = [data];
    if (actor || leads) list = [];
    if (pointer) list = [pointer, ...list.filter((p) => p !== pointer)];
    for (const point of list) {
      if (used >= TAGS) break;
      if (day !== null && point.born > day) continue;
      const front = point.kind === 'core' || !point.n ? 1 : space.facing(point.p, point.n), through = cam.glass > 0.5 && kind !== 'area';
      if (front < 0.08 && !through && point !== pointer) continue;
      const q = space.project(point.p), x = q.x * w, y = q.y * high, tag = tags[used];
      if (tag.textContent !== point.title) {
        tag.textContent = point.title;
        tag.hidden = false;
        tag.size = [tag.offsetWidth, tag.offsetHeight];
      }
      tag.hidden = false;
      tag.classList.toggle('stark', point === data || point === pointer);
      const [tw, th] = tag.size, left = clamp(x > (r.x0 + r.x1) / 2 ? x - tw - 12 : x + 12, 6, Math.max(6, right - tw - 6)), top = y - th / 2;
      const box = [left, top, left + tw, top + th];
      const hit = taken.some((b) => box[0] < b[2] + 4 && box[2] > b[0] - 4 && box[1] < b[3] + 2 && box[3] > b[1] - 2);
      if (top < 60 || top > bottom || hit) {
        tag.hidden = true;
        continue;
      }
      taken.push(box);
      tag.style.transform = `translate(${left.toFixed(1)}px, ${top.toFixed(1)}px)`;
      tag.style.opacity = (cam.fade * (front < 0.08 ? 0.62 : 1)).toFixed(2);
      used++;
    }
    for (const tag of tags.slice(used)) tag.hidden = true;
  }

  // --- Maus, Finger, Tasten ------------------------------------------------------------------------------------------------------------
  const fingers = new Map();
  let drag = null;
  const place = (e) => [e.clientX / innerWidth, e.clientY / innerHeight, innerWidth, innerHeight];
  const pickable = () => scene && !flight && kind !== 'new';
  const pointAt = (e) => space.pick(...place(e), phone() || e.pointerType === 'touch' ? 24 : 15);
  const spread = () => {
    const [a, b] = [...fingers.values()];
    return Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1]));
  };

  const other = (e) => e.pointerType === 'mouse' && (e.button > 0 || e.ctrlKey); // rechte Taste oder Klick mit ⌃
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    if (other(e)) return;
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    canvas.setPointerCapture(e.pointerId);
    drag = fingers.size === 1 ? { x: e.clientX, y: e.clientY, far: 0, speed: 0 } : null;
    wake();
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!fingers.has(e.pointerId)) {
      if (pickable()) hoverAt(e);
      return;
    }
    if (fingers.size === 2) {
      const before = spread();
      fingers.set(e.pointerId, [e.clientX, e.clientY]);
      zoomBy(Math.log(before / spread()));
      return;
    }
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, k = 3.4 / Math.min(innerWidth, 1100);
    drag.far += Math.abs(dx) + Math.abs(dy);
    drag.x = e.clientX;
    drag.y = e.clientY;
    if (drag.far < 5) return;
    canvas.classList.add('zieht');
    space.stiffness = 13;
    pointer = null;
    drag.speed = lerp(drag.speed, -dx * k, 0.4);
    turnBy(-dx * k, dy * k * 0.8);
  });
  const release = (e) => {
    if (!fingers.delete(e.pointerId)) return;
    canvas.classList.remove('zieht');
    if (actor) {
      if (drag && drag.far < 5 && e.type === 'pointerup') actor.click(...sightTo(e));
      drag = null;
      return wake();
    }
    if (drag && drag.far >= 5) {
      if (moves()) turnBy(drag.speed * 9, 0);
      if (!flight) space.stiffness = 3.4;
    } else if (drag && e.type === 'pointerup' && pickable()) {
      const point = pointAt(e), area = point ? -1 : space.pickArea(...place(e));
      open(point ? { point } : area >= 0 ? { area } : null);
    }
    drag = null;
    wake();
  };
  canvas.addEventListener('pointerup', release);
  canvas.addEventListener('pointercancel', release);
  canvas.addEventListener('pointerleave', () => {
    pointer = null;
    hover(-1);
  });

  /** Ort der Kamera und Richtung durch den Zeiger */
  function sightTo(e) {
    const [x, y] = place(e);
    return space.ray(x, y);
  }

  function hoverAt(e) {
    if (actor) return void canvas.classList.toggle('zeigt', Boolean(actor.pick(...sightTo(e))));
    const point = pointAt(e), through = cam.glass > 0.6 && kind !== 'home';
    const area = point ? (point.kind === 'page' ? point.area : -1) : through ? -1 : space.pickArea(...place(e));
    if (point !== pointer || kind === 'home') {
      pointer = point;
      hover(kind === 'home' ? area : -1);
    }
    canvas.classList.toggle('zeigt', Boolean(point) || area >= 0);
  }

  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    zoomBy(clamp(e.deltaY * (e.ctrlKey ? 0.01 : 0.0016), -0.3, 0.3));
  }, { passive: false });
  let pinch = 1; // Zwei Finger auf dem Trackpad: Safari meldet das als Geste
  canvas.addEventListener('gesturestart', (e) => {
    e.preventDefault();
    pinch = e.scale;
  });
  canvas.addEventListener('gesturechange', (e) => {
    e.preventDefault();
    if (!fingers.size) zoomBy(Math.log(pinch / e.scale));
    pinch = e.scale;
  });
  canvas.addEventListener('keydown', (e) => {
    const KEYS = { ArrowLeft: () => turnBy(-0.2, 0), ArrowRight: () => turnBy(0.2, 0), ArrowUp: () => turnBy(0, 0.15), ArrowDown: () => turnBy(0, -0.15),
      '+': () => zoomBy(-0.2), '=': () => zoomBy(-0.2), '-': () => zoomBy(0.2), 0: () => look(kind, data) };
    if (e.metaKey || e.ctrlKey || e.altKey || !KEYS[e.key]) return;
    e.preventDefault();
    KEYS[e.key]();
  });

  // --- Bildfolge --------------------------------------------------------------------------------------------------------------------------
  function size(share) {
    const scale = Math.min(devicePixelRatio || 1, 2);
    space.resize(Math.max(2, Math.round(innerWidth * scale)), Math.max(2, Math.round(innerHeight * scale)), share);
  }

  function wake() {
    idle = Math.min(idle, 1.6);
    if (frame || hidden()) return;
    last = 0;
    frame = requestAnimationFrame(tick);
  }

  function tick(now) {
    frame = 0;
    if (hidden() || !scene) return;
    const long = last ? now - last : 16;
    last = now;
    if (!measure(long, now)) return lost(true);
    const dt = Math.min(long / 1000, 0.05);
    if (actor) space.step(dt);
    else if (flight) flyOn(dt);
    else if (arrival > 0) {
      arrival = Math.max(0, arrival - dt / 1.4);
      space.warp = arrival ** 2;
    }
    if (actor) film(dt);
    else {
      if (visitor) attend(dt);
      sway(dt);
      sharpen();
    }
    const moving = actor ? !actor.still || fingers.size : space.step(dt) || visitor || flight || arrival > 0 || fingers.size || working || idle < REST;
    still = moving ? 0 : still + 1;
    size(quality);
    draw(dt);
    if (still < STILL) frame = requestAnimationFrame(tick);
  }

  /** Ein Ereignis führt die Kamera: Ort, Blick, Schärfe, dazu der eigene Blick des Betrachters (az, el, zoom) */
  function film(dt) {
    const tele = phone() ? 1.5 : 1, c = actor.step(dt, !moves(), clamp((1.45 * innerHeight) / innerWidth / tele, 1, 2.1)), d = c.eye.map((v, i) => v - c.target[i]), far = Math.hypot(...d), looks = c.zoom === 1 && !c.az && !c.el;
    const next = { az: nearest(Math.atan2(d[0], d[2]) + c.az, cam.az), el: clamp(Math.asin(d[1] / far) + c.el, -1.5, 1.5), dist: far * c.zoom, tx: c.target[0], ty: c.target[1], tz: c.target[2],
      sx: 0, sy: 0.04, focus: looks ? c.focus : c.focus + far * (c.zoom - 1), blur: c.blur * (looks ? 1 : 0.6), field: Math.min(1.1, c.field * tele), glass: 0, sleep: 0, fold: 1, pages: c.pages ?? 1, fade: shown ? c.fade ?? 1 : 0 };
    Object.assign(goal, next);
    Object.assign(cam, next);
    space.nearest = clamp(0.12 * c.focus, 0.004, 0.05);
  }

  function draw(dt) {
    if (!shown) cam.fade = 0; // erst zeigen, wenn alle Bilder da sind
    space.render();
    drawLabels(dt);
    drawTags();
    actor?.drawn(space.project);
    visitor?.drawn(space.eyeOf(cam));
  }

  /** Ist der Rechner zu langsam, sinkt die Auflösung, solange sich etwas bewegt. Später probiert sie es wieder höher.
   *  30 Bilder je Sekunde sind in Ordnung: So viele erlaubt Safari im Stromsparmodus höchstens.
   *  false: Das Bild stand dreimal in einer Minute, auch mit der kleinsten Auflösung. Dann steht auch alles andere im Fenster. */
  function measure(long, now) {
    sum += Math.min(long, 2000); // eine einzelne lange Pause sagt nicht mehr aus
    if (++frames < 24 && sum < 2000 && long < 1500) return true;
    const average = sum / frames, jam = average > 400 || long > 1500;
    sum = frames = 0;
    if (jam) jams = [...jams.filter((at) => now - at < 60000), now];
    if (jams.length > 2) {
      jams = [];
      return false;
    }
    if (average > 40 && quality > 0.45) {
      quality = jam ? 0.45 : Math.max(0.45, quality * 0.82);
      slowUntil = now + 20000;
    } else if (average < 19 && quality < finest() && now > slowUntil) quality = Math.min(finest(), quality * 1.15);
    return true;
  }

  addEventListener('resize', () => {
    sides = null;
    toggleNames();
    aim();
    wake();
  });
  document.addEventListener('visibilitychange', wake);
  let lostTimer = 0, lostAt = -Infinity;
  canvas.addEventListener('webglcontextlost', (e) => {
    e.preventDefault();
    if (nap.asleep) return;
    const now = performance.now(), again = now - lostAt < 60000; // kommt sie zurück und fällt gleich wieder aus, hilft kein Warten
    lostAt = now;
    clearTimeout(lostTimer);
    lostTimer = setTimeout(lost, again ? 0 : 6000);
  });
  canvas.addEventListener('webglcontextrestored', () => {
    clearTimeout(lostTimer);
    actor?.lost();
    visit(null);
    space.restore().then(() => {
      begin(); // nach dem Schlaf
      wake();
    }, () => lost());
    setDay(day);
    look(kind, data);
  });

  // --- Zeitreise -------------------------------------------------------------------------------------------------------------------------------
  /** Zeigt den Stand dieses Tages. Mit dem Wissen gehen die Fenster an. null = heute.
   *  fresh: Seiten, die gerade dazugekommen sind, sie bekommen ein Schild. */
  function setDay(next, fresh = []) {
    const bar = (day === null) !== (next === null); // die Zeitleiste kommt oder geht
    day = next;
    if (!scene) return;
    if (bar) aim();
    if (kind === 'home') shownTags = fresh;
    space.setDay(day);
    for (const label of labels) if (label.area >= 0) label.node.lastChild.textContent = areaText(scene.areas[label.area]);
    wake();
  }

  /** Der erste Blick auf die Station: ein kurzer Anflug, sobald Inhalt und Bilder da sind */
  function begin() {
    if (shown || !scene || !space.dressed) return;
    shown = true;
    aim(view, true);
    if (!moves()) return;
    Object.assign(cam, { fold: 0, fade: 0, dist: goal.dist * 1.22, az: goal.az - 0.75, el: 0.42 });
    arrival = 1;
  }

  return {
    get lost() {
      return space.lost;
    },
    /** Form der Station (stationsbau.js) */
    get shape() {
      return space.shape;
    },
    setContent(next) {
      scene = next;
      if (!scene) return;
      space.show(scene);
      makeLabels();
      if (day !== null) setDay(day);
      begin();
      wake();
    },
    look,
    wake,
    visit,
    /** Ein Ereignis spielen (siehe ereignisse.js), null beendet es. Danach fährt die Kamera zurück zur Station. */
    perform(next) {
      if (Boolean(next) !== Boolean(actor)) pointer = null;
      visit(null);
      actor = next;
      space.invite(next?.make ?? null);
      space.lightFrom = next?.light ?? null;
      toggleNames();
      if (next) {
        flight = null;
        arrival = space.warp = 0;
        space.mark(null);
      } else {
        space.nearest = 0.05;
        Object.assign(goal, { blur: 0, field: space.field });
        look(kind, data);
      }
      wake();
    },
    setDay,
    /** Neues Brain: Aufteilung der Bereiche zeigen, noch ohne Seiten */
    preview(areas, region) {
      space.showPreview({ areas, region });
      shownTags = [];
      if (moves()) cam.fold = Math.min(cam.fold, 0.35);
      wake();
    },
    /** Zeigt auf eine Seite, über der in der Tafel gerade die Maus steht. */
    pointTo(point) {
      if (flight) return;
      pointer = point;
      wake();
    },
    /** Die KI arbeitet: Das Bild bleibt in Bewegung, geänderte Seiten bekommen einen Ring. */
    setWork(on, points = []) {
      if (!scene) return;
      space.rings(points.map((p) => p.gid));
      if (on === working) return; // der Takt fragt alle paar Sekunden: Davon darf das Bild nicht wieder anlaufen
      working = on;
      goal.sleep = working && kind === 'care' ? 1 : 0;
      if (!on) aim();
      wake();
    },
    setGlass(value) {
      ownGlass = value;
      glassTo(value);
      wake();
    },
    setNames(on) {
      withNames = on;
      toggleNames();
      aim();
      wake();
    },
    setMotion(on) {
      motion = on;
      wake();
    },
    get ready() {
      return Boolean(space.dressed);
    },
    sleep: nap.sleep,
    rouse: nap.rouse,
    /** Für den Wechsel der Welten (wechsel.js): Wo leuchten gerade welche Seiten? */
    lights() {
      if (!space.drawn) return []; // noch kein Bild, etwa solange das Fenster verdeckt ist
      const { areas, neutral } = PALETTES[document.documentElement.dataset.theme];
      return scene.points.filter((point) => point.kind === 'page').map((point) => {
        const { x, y } = space.project(point.p), color = scene.areas[point.area].color;
        return { gid: point.gid, x: x * innerWidth, y: y * innerHeight, front: !point.n || space.facing(point.p, point.n) > 0.05, color: color < 0 ? neutral : areas[color % areas.length] };
      });
    },
    /** Hell und dunkel haben eigene Bilder. Bis sie da sind, bleibt die Station, wie sie war. */
    async setTheme(theme) {
      if (theme === wanted) return;
      wanted = theme;
      space.palette(theme);
      try {
        await space.dress(theme);
        begin();
      } catch (error) {
        if (wanted === theme) wanted = '';
        throw error;
      } finally {
        wake();
      }
    },
    panelMoved() {
      aim();
      wake();
    },
  };
}
