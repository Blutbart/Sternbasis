// Die Bühne des Gehirns: Kamera, Maus, Finger, Tasten und der Ablauf der Bilder. Sie versteht dieselben Aufrufe wie die Station (buehne.js).
// Gezeichnet wird in gehirnbild.js, gerechnet in gehirnblick.js, die Schilder stehen in gehirnschilder.js.
import { $, clamp } from './basis.js';
import { NEON } from './farben.js';
import { createPicture } from './gehirnbild.js';
import { createView, farFor, smooth } from './gehirnblick.js';
import { FLOOR, loadBrain } from './gehirnform.js';
import { createBillboards, measureTitle } from './gehirnplakat.js';
import { createSigns } from './gehirnschilder.js';
import { buildTown, createStreets } from './gehirnstadt.js';
import { createAds } from './gehirnwerbung.js';
import { add, length, unit } from './raum.js';
import { createNap } from './wechsel.js';

const PHONE = 820; // bis zu dieser Breite liegt die Tafel unten
const REST = 25; // Sekunden nach der letzten Bewegung wird nicht mehr gezeichnet, das schont den Akku
const DISTRICT = 1.12, CITY = 1.9; // Abstand vor einem Bereich und vor einer Auswahl von Seiten
const TAGS = 14; // so viele Seiten einer Auswahl bekommen auch von weitem ein Schild
const SHARP = [1, 0.8, 0.62, 0.5]; // Stufen der Auflösung, wenn der Rechner nicht mitkommt
const FRONT = { yaw: 0.36, pitch: 0.16 }; // erster Blick, schräg von vorn

/** open bekommt, was angeklickt wurde: { point }, { area }, { href } oder null (daneben). lost: Die Grafikkarte ist weg oder (true) viel zu langsam. */
export async function createBrainStage({ open, lost }) {
  const canvas = $('#gehirn'), panel = $('#tafel'), slider = $('#glas');
  const small = matchMedia('(pointer: coarse)').matches, reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const model = await loadBrain(), picture = createPicture(canvas, model, { small });
  if (!picture) return null;
  const nap = createNap(canvas);
  let scene = null, town = null, ads = null, houses = [], solid = [], lots = false; // Häuser, die gerade stehen, ab der Straße auch Bautafeln
  const view = createView(model, { solid: () => solid, frontOf: (home) => ads.frontOf(home) });
  const boards = createBillboards(picture, { small }), streets = createStreets(model);
  const signs = createSigns({ nav: $('#viertel'), masts: $('#masten'), box: $('#hausschilder') }, { model, view, boards, solid: () => solid, small });

  let kind = 'home', data = null, day = null; // was gerade gezeigt wird
  let main = null, pointer = null, over = -1, tagged = []; // gewähltes Haus, Haus und Bereich unter dem Zeiger, Seiten mit Schild
  let withNames = true, motion = true, working = false, previewing = false, stay = false, again = false; // stay: selbst hingegangen, dann holt nichts die Kamera zurück. again: Es ist noch derselbe Ort, nur neu eingelesen
  let idle = 0, roams = true, arrival = 0, sliding = false, target = null, blocked = []; // roams: Noch hat niemand etwas angefasst, das Gehirn dreht sich langsam. target: Haus, auf das der Regler zufährt
  let frame = 0, last = 0, sharp = 0, slows = 0, slowUntil = 0, sum = 0, frames = 0, jams = [];

  const hidden = () => document.hidden || nap.asleep || !document.body.classList.contains('imgehirn');
  const moves = () => motion && !reduced.matches;
  const phone = () => innerWidth <= PHONE;
  const panelOpen = () => document.body.classList.contains('offen');
  const homeOf = (point) => {
    const home = point && town?.homes[point.gid];
    return home && !home.hidden ? home : null;
  };

  // --- Platz -----------------------------------------------------------------------------------------------------------------
  /** Platz, der dem Gehirn neben Tafel, Kopf und Fuß bleibt */
  function room() {
    const w = innerWidth, high = innerHeight, wide = panelOpen();
    if (phone()) return wide ? { x0: 10, x1: w - 10, y0: 84, y1: high * 0.4 - 6 } : { x0: 10, x1: w - 10, y0: 100, y1: high - 168 };
    if (wide) return { x0: 24, x1: w - panel.offsetWidth - 24, y0: 70, y1: high - 34 };
    return { x0: 48, x1: w - 48, y0: 66, y1: high - (day === null ? 58 : 92) };
  }

  function fit(now = false) {
    const r = room(), w = innerWidth, high = innerHeight, pixels = Math.max(40, Math.min((r.x1 - r.x0) / 1.98, (r.y1 - r.y0) / 1.8));
    view.fit({ w, h: high, sx: (r.x0 + r.x1) / w - 1, sy: 1 - (r.y0 + r.y1) / high, limit: farFor(high, pixels) }, now);
    const box = (x0, y0, x1, y1) => ({ x: (x0 + x1) / 2, y: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0 });
    blocked = [box(0, 0, w, phone() ? 94 : 62)];
    if (phone()) blocked.push(box(0, r.y1 + 6, w, high));
    else if (panelOpen()) blocked.push(box(w - panel.offsetWidth, 0, w, high));
    if (!phone()) for (const node of [$('#lage'), $('.regler')]) {
      const b = node.getBoundingClientRect();
      if (b.width && b.height) blocked.push(box(b.left, b.top, b.right, b.bottom));
    }
  }
  const middle = () => {
    const r = room();
    return [(r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2];
  };

  // --- Was gezeigt wird ---------------------------------------------------------------------------------------------------------
  const born = (home) => day === null || home.point.kind === 'core' || home.point.born <= day;
  function stand() {
    solid = houses.filter(born);
    if (lots && day === null) solid = [...solid, ...ads.lots];
  }
  const byDegree = (points, count) => [...points].sort((a, b) => b.degree - a.degree).slice(0, count);
  const homes = (points) => points.map(homeOf).filter(Boolean);
  const seconds = (long) => (moves() ? long : 0.01);

  function whole(n = null) {
    if (n) view.toWhole({ yaw: Math.atan2(n[1], n[0]), pitch: clamp(Math.asin(clamp(n[2], -1, 1)) * 0.6 + 0.08, -0.12, 0.7), seconds: seconds(2.2) });
    else view.toWhole({ seconds: seconds(2.2) });
  }

  const PLANS = {
    home(before) {
      if (before !== 'home' && !stay) whole();
      return {};
    },
    area(_, index) {
      const parts = town.areas[index]?.parts ?? [];
      if (!parts.length) return PLANS.home('area');
      const { p } = parts[0], { n } = model.hullAt(p);
      if (!again) {
        view.fly({ p, n, far: small ? DISTRICT * 1.12 : DISTRICT, seconds: seconds(2.4) });
        picture.ripple(p);
      }
      return { light: (i) => (i === index ? 1.15 : 0.2), tagged: homes(byDegree(scene.areas[index].pages, TAGS)) };
    },
    page(_, point) {
      const home = homeOf(point);
      if (!home) return PLANS.home('page');
      const others = homes(scene.near[point.gid].map(({ point: p }) => p).filter((p) => p.kind !== 'core' || point.kind === 'core'));
      const aim = phone() ? { p: add(home.p, home.t, ads.frontOf(home).stops[0]) } : {}; // über der Tafel ist wenig Platz: Dort zählt das Plakat
      if (point.kind === 'raw') again || whole(unit([home.p[0], home.p[1], 0.35]));
      else if (!again) view.toHome(home, { ...aim, seconds: seconds(length(add(view.cam.at, home.p, -1)) < 0.4 && view.cam.far < 0.6 ? 1.6 : 2.6) });
      const lit = new Map(others.map((other) => [other.point.gid, 1.15])).set(point.gid, 1.4);
      return { main: home, light: (i) => (i === home.region ? 0.8 : 0.45), marks: lit, rest: 0.85, tagged: others.slice(0, TAGS), ways: streets.ways(home, others.slice(0, 40)) };
    },
    /** Eine Auswahl von Seiten: Treffer der Suche, gelesene oder gepflegte Seiten. also: dürfen schwächer mitleuchten, front: dieser Seite wendet sich das Bild zu */
    points(before, { points, also = [], front = null, rest = 0.6 }) {
      const list = homes(points ?? []), ahead = homeOf(front);
      if (ahead) view.fly({ p: ahead.p, n: ahead.t, far: CITY, seconds: seconds(1.8) });
      else if (list.length && (stay ? !list.some((home) => inPicture(home, view.look())) : visible(list, view.look().eye) < 0.6 * most(list).count)) whole(most(list).n);
      else if (before !== 'points' && !stay) whole();
      if (!points) return {};
      const lit = new Map([...homes(also).map((home) => [home.point.gid, 0.8]), ...list.map((home) => [home.point.gid, 1.7])]);
      return { light: () => 0.22, marks: lit, rest, tagged: list.slice(0, TAGS) };
    },
    rules() {
      const list = homes(scene.core);
      if (!list.length) return PLANS.home('rules');
      const n = unit([0.72, 0.69, 0.04]); // schräg von vorn: So stehen Startseite und Arbeitsregeln beide im Bild
      if (!again) view.fly({ p: add([0, -0.224, -0.76], n, 0.14), n, far: phone() ? 2.7 : 1.55, seconds: seconds(2.4) });
      return { light: (i) => (list[0].region === i ? 1.2 : 0.3), tagged: list };
    },
    care(before, points) {
      if (before !== 'care' && !stay) whole();
      if (!points?.length) return {};
      return { ...PLANS.points('points', { points }), light: () => 0.4 };
    },
    new() {
      whole(unit([1, 0.35, 0.2]));
      return {};
    },
  };

  /** So viele der Seiten zeigen zum Betrachter */
  const visible = (list, eye) => list.filter(({ p, t }) => (eye[0] - p[0]) * t[0] + (eye[1] - p[1]) * t[1] + (eye[2] - p[2]) * t[2] > 0.3 * length(add(eye, p, -1))).length;
  const inPicture = (home, s) => {
    const { x, y, z } = view.project(home.p, s);
    return z > 0 && x > 0 && x < s.w && y > 0 && y < s.h && visible([home], s.eye) > 0;
  };
  /** Das Haus, das der Mitte des Bildes am nächsten steht */
  function nearest() {
    const s = view.look(), [mx, my] = middle(), far = (home) => {
      const { x, y } = view.project(home.p, s);
      return Math.hypot(x - mx, y - my);
    };
    return solid.filter((home) => !home.lot && inPicture(home, s)).map((home) => [far(home), home]).sort((a, b) => a[0] - b[0])[0]?.[1] ?? null;
  }
  /** Von welcher Seite sieht man die meisten? */
  const most = (list) => list.slice(0, 24).map(({ p }) => unit([p[0], p[1], clamp(p[2], -0.1, 0.6)])).map((n) => ({ n, count: visible(list, n.map((v) => v * view.frame.limit)) })).reduce((a, b) => (b.count > a.count ? b : a));

  /** Zeigt einen Ausschnitt. name: Eintrag in PLANS, what: Bereich (Nummer), Punkt oder { points } */
  function look(name, what = null) {
    const before = kind, deep = view.level > 0.35 && !view.flying;
    if (before === 'home' && name !== 'home') stay = deep; // Wer selbst auf der Straße unterwegs war, bleibt nachher dort
    again = stay && name === before && (what?.id ?? what) === (data?.id ?? data);
    kind = PLANS[name] ? name : 'home';
    data = what;
    pointer = null;
    over = -1;
    if (!scene) return;
    if (previewing && kind !== 'new') settle();
    slider.closest('.regler').hidden = kind === 'new' || !scene.points.length;
    if (!town) return wake();
    const plan = PLANS[kind](before, what);
    ({ main = null, tagged = [] } = plan);
    if (kind === 'home') stay = false;
    picture.light(plan.light ?? (() => 1));
    picture.mark(plan.marks ?? null, plan.rest);
    picture.lanes(plan.ways ?? null);
    pointAt();
    fit();
    wake();
  }

  const pointAt = () => picture.point([main, pointer].filter(Boolean).map((home) => home.point.gid).filter((gid) => gid >= 0));

  /** Baut Stadt und Werbung für den offenen Inhalt */
  function settle(other = false) {
    const heights = new Map(town?.homes.map((home) => [home?.point.id, home?.stand]));
    previewing = false;
    town = buildTown(model, scene);
    if (!other) for (const home of town.homes) if (home) home.stand = heights.get(home.point.id) ?? 1; // was gerade eingefahren ist, bleibt es
    ads = createAds(model, scene, town, measureTitle);
    houses = town.homes.filter((home) => home && !home.hidden && home.point.kind !== 'raw');
    lots = false;
    main = pointer = null;
    tagged = [];
    picture.show(scene, town);
    const same = (home) => (other ? null : home.lot ? ads.lots.find((lot) => lot.number === home.number) : homeOf(scene.byId.get(home.point.id))); // dasselbe Haus in der neuen Stadt
    boards.show(ads, scene, () => solid, same);
    signs.setContent(scene, town, ads);
    view.swap(same);
    stand();
    if (day !== null) setDay(day);
  }

  // --- Maus, Finger, Tasten ---------------------------------------------------------------------------------------------------------
  const fingers = new Map();
  let drag = null, grip = null, hoveredAt = 0;
  const pickable = () => town && !previewing && kind !== 'new';
  const other = (e) => e.pointerType === 'mouse' && e.ctrlKey; // Klick mit ⌃ öffnet auf dem Mac das Menü

  function touched(moved = true) {
    idle = 0;
    roams = false;
    if (moved && kind !== 'home') stay = true;
  }

  /** Was unter dem Zeiger liegt: { home }, { area }, { href } oder null */
  function under(x, y, reach = 0) {
    const s = view.look(), sign = signs.at(x, y);
    if (sign) return sign;
    let found = view.under(x, y, s);
    for (const [dx, dy] of [[reach, 0], [-reach, 0], [0, reach], [0, -reach]]) if (reach && s.u > 0.3 && !found?.home) found = view.under(x + dx, y + dy, s) ?? found;
    if (found?.home) return { home: found.home };
    const bright = kind === 'home' ? null : nearestLight(x, y, s, reach ? 24 : 13);
    if (bright) return { home: bright };
    if (!found) return tileAt(x, y, s);
    if (s.u > 0.48) return null;
    const { seat, back } = found.spot, area = seat >= 0 ? scene.region.charCodeAt(seat) - 65 : -1;
    return back && scene.sources.length ? { href: '#/quellen' } : area >= 0 && area < scene.areas.length ? { area } : null;
  }

  /** Ein hervorgehobener Lichtpunkt in der Nähe des Zeigers */
  function nearestLight(x, y, s, reach) {
    let far = reach, found = null;
    for (const home of [main, ...tagged]) {
      if (!home) continue;
      const q = view.project(home.p, s), d = Math.hypot(q.x - x, q.y - y), facing = (s.eye[0] - home.p[0]) * home.t[0] + (s.eye[1] - home.p[1]) * home.t[1] + (s.eye[2] - home.p[2]) * home.t[2];
      if (d < far && q.z > 0 && facing > 0) [far, found] = [d, home];
    }
    return found;
  }

  /** Eine Kachel am Boden: ein Original */
  function tileAt(x, y, s) {
    const { o, r } = view.ray(x, y, s), t = (FLOOR - o[2]) / r[2];
    if (!(t > 0) || t > 9) return null;
    const p = add(o, r, t), found = scene.originals.map(homeOf).find((home) => home && Math.abs(home.p[0] - p[0]) < 0.022 && Math.abs(home.p[1] - p[1]) < 0.022);
    return found ? { home: found } : null;
  }

  function choose(hit) {
    if (hit?.home?.lot) return view.toHome(hit.home, { seconds: seconds(1.6) }); // eine Bautafel kann man nur ansehen
    if (hit?.home) return open({ point: hit.home.point });
    open(hit);
  }

  function hover(hit) {
    const home = hit?.home ?? null, area = hit?.area ?? (hit?.href ? -2 : -1);
    canvas.classList.toggle('zeigt', Boolean(hit));
    if (home === pointer && area === over) return;
    pointer = home;
    over = area;
    if (kind === 'home') picture.light((i) => (i === over ? 1.3 : 1));
    pointAt();
    wake(false);
  }

  const clear = () => {
    if (kind === 'home') picture.light(() => 1);
    pointer = null;
    over = -1;
    pointAt();
  };

  function hold() {
    if (fingers.size !== 2) return null;
    const [a, b] = [...fingers.values()];
    return { far: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])), angle: Math.atan2(b[1] - a[1], b[0] - a[0]), x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 };
  }

  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    if (other(e)) return;
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    canvas.setPointerCapture(e.pointerId);
    drag = fingers.size === 1 ? { x: e.clientX, y: e.clientY, far: 0, turning: e.button === 2 || e.shiftKey } : null;
    grip = hold();
    view.held = true;
    touched(false);
    wake();
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!fingers.has(e.pointerId)) {
      if (e.pointerType !== 'mouse' || !pickable() || view.flying || e.timeStamp - hoveredAt < 60) return;
      hoveredAt = e.timeStamp;
      return hover(under(e.clientX, e.clientY));
    }
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    idle = 0;
    if (fingers.size === 2 && grip) {
      touched();
      const now = hold(), turn = now.angle - grip.angle;
      view.zoom(clamp(grip.far / now.far, 0.7, 1.4), now.x, now.y);
      view.twist(Math.abs(turn) < 1 ? turn : 0, (now.y - grip.y) * 0.004);
      grip = now;
      return wake();
    }
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    drag.far += Math.abs(dx) + Math.abs(dy);
    drag.x = e.clientX;
    drag.y = e.clientY;
    if (drag.far < 5) return;
    if (!canvas.classList.contains('zieht')) {
      canvas.classList.add('zieht');
      touched();
      clear();
    }
    view.drag(dx, dy, drag.turning);
    wake();
  });
  const release = (e) => {
    if (!fingers.delete(e.pointerId)) return;
    canvas.classList.remove('zieht');
    if (!fingers.size) view.held = false;
    if (!moves()) view.halt();
    if (drag && drag.far < 5 && e.type === 'pointerup' && pickable() && !drag.turning) choose(under(e.clientX, e.clientY, e.pointerType === 'mouse' ? 0 : 12));
    drag = grip = null;
    wake();
  };
  canvas.addEventListener('pointerup', release);
  canvas.addEventListener('pointercancel', release);
  canvas.addEventListener('pointerleave', () => {
    if (fingers.size) return;
    hover(null);
  });

  function push(log, x, y) {
    if (kind === 'new' || !town) return;
    touched();
    view.push(log, x, y, log < 0 ? signs.at(x, y)?.home ?? null : null);
    wake();
  }
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    if (e.deltaY) push(clamp(e.deltaY * (e.deltaMode === 1 ? 16 : 1), -60, 60) * (e.ctrlKey ? 0.01 : 0.0032), e.clientX, e.clientY);
  }, { passive: false });
  let pinch = 1; // Zwei Finger auf dem Trackpad: Safari meldet das als Geste
  canvas.addEventListener('gesturestart', (e) => {
    e.preventDefault();
    pinch = e.scale;
  });
  canvas.addEventListener('gesturechange', (e) => {
    e.preventDefault();
    if (!fingers.size) push(Math.log(pinch / e.scale), e.clientX, e.clientY);
    pinch = e.scale;
  });
  canvas.addEventListener('keydown', (e) => {
    const go = (dx, dy) => () => {
      touched();
      view.drag(dx, dy, e.shiftKey);
      view.halt();
    };
    const KEYS = { ArrowLeft: go(34, 0), ArrowRight: go(-34, 0), ArrowUp: go(0, 34), ArrowDown: go(0, -34), '+': () => push(-0.3, ...middle()), '=': () => push(-0.3, ...middle()), '-': () => push(0.3, ...middle()),
      0: () => overview(), Enter: () => pickable() && choose(under(...middle(), 12)) };
    if (e.metaKey || e.ctrlKey || e.altKey || !KEYS[e.key]) return;
    e.preventDefault();
    KEYS[e.key]();
    wake();
  });

  /** Zurück zum ganzen Gehirn */
  function overview() {
    stay = false;
    whole();
    wake();
  }

  // --- Bildfolge ------------------------------------------------------------------------------------------------------------------------
  function size() {
    const scale = Math.min(devicePixelRatio || 1, 2) * SHARP[sharp], w = Math.max(2, Math.round(innerWidth * scale)), high = Math.max(2, Math.round(innerHeight * scale));
    if (canvas.width === w && canvas.height === high) return;
    canvas.width = w;
    canvas.height = high;
  }

  /** fully: Auch die Lichter laufen wieder */
  function wake(fully = true) {
    if (fully) idle = Math.min(idle, 1.6);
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
    const dt = clamp(long / 1000, 0, 0.05);
    idle += dt;
    size();
    const moving = draw(dt);
    if (moving || idle < REST || fingers.size || working) frame = requestAnimationFrame(tick);
  }

  /** Wie schnell sich das Gehirn von selbst dreht */
  function drift() {
    if (!moves() || fingers.size || pointer || over !== -1) return 0;
    if (working && kind === 'care') return 0.09;
    return roams && kind === 'home' && !panelOpen() && day === null && idle > 1 ? 0.055 * smooth(REST, REST - 8, idle) : 0;
  }

  function draw(dt) {
    const calm = !moves(), flow = calm ? 0 : smooth(REST, REST - 6, working ? 0 : idle);
    let busy = view.step(dt, drift(), calm);
    const s = view.look();
    if (!lots && s.u > 0.28 && town) {
      lots = true;
      stand();
    }
    if (town) busy = view.makeWay(s, calm ? 9 : dt) || busy;
    busy = picture.step(dt, flow, calm) || busy;
    if (town) busy = boards.tend(s, dt, calm) || busy;
    picture.render(s, view.matrix(s), town ? (all) => boards.draw(all, main, picture.shine) : null);
    if (town) {
      busy = signs.draw(s, { dt, calm, blocked, top: 62, names: withNames, tagged, main, pointer, far: kind === 'home' || kind === 'care' || kind === 'points', focus: kind === 'area' ? data : -1 }) || busy;
    }
    if (arrival > 0) {
      arrival = Math.max(0, arrival - dt / 0.6);
      canvas.style.opacity = (1 - arrival).toFixed(2);
      busy = true;
    }
    if (!view.pushing) sliding = false;
    if (!sliding) showLevel(view.level);
    return busy;
  }

  function showLevel(level) {
    const value = String(Math.round(level * 100));
    if (slider.value === value) return;
    slider.value = value;
    slider.style.setProperty('--v', `${value}%`);
  }

  /** Ist der Rechner zu langsam, sinkt die Auflösung, danach wird das Netz gröber. Später probiert er es wieder feiner.
   *  false: Das Bild stand dreimal in einer Minute. Dann steht auch alles andere im Fenster. */
  function measure(long, now) {
    sum += Math.min(long, 2000);
    if (++frames < 24 && sum < 2000 && long < 1500) return true;
    const average = sum / frames, jam = average > 400 || long > 1500;
    sum = frames = 0;
    if (jam) jams = [...jams.filter((at) => now - at < 60000), now];
    if (jams.length > 2) {
      jams = [];
      return false;
    }
    if (average > 40) {
      if (sharp < SHARP.length - 1) sharp = jam ? SHARP.length - 1 : sharp + 1;
      else if (picture.fine) picture.fine = false;
      else return true;
      slowUntil = now + 20000 * 2 ** Math.min(slows++, 4);
    } else if (average < 19 && now > slowUntil) {
      if (!small && !picture.fine) picture.fine = true;
      else if (sharp > 0) sharp--;
    }
    return true;
  }

  addEventListener('resize', () => {
    fit();
    wake();
  });
  document.addEventListener('visibilitychange', () => wake());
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
    try {
      boards.clear(true);
      picture.restore();
    } catch {
      return lost();
    }
    wake();
  });

  // --- Zeitreise ---------------------------------------------------------------------------------------------------------------------------
  /** Zeigt den Stand dieses Tages: Spätere Häuser fahren ein. null = heute. fresh: Seiten, die gerade dazugekommen sind, sie bekommen ein Schild. */
  function setDay(next, fresh = []) {
    const bar = (day === null) !== (next === null); // die Zeitleiste kommt oder geht
    day = next;
    if (!town) return;
    if (bar) fit();
    if (kind === 'home') tagged = homes(fresh);
    picture.setDay(day);
    boards.setDay(day);
    signs.setDay(day);
    stand();
    wake();
  }

  return {
    get lost() {
      return picture.lost;
    },
    ready: true,
    setContent(next) {
      const first = !scene, other = first || scene.place !== next?.place; // ein anderes Brain
      scene = next;
      if (!scene || (!other && previewing && kind === 'new')) return; // die Vorschau bleibt stehen, look() holt die Stadt nach
      settle(other);
      if (other) {
        fit(first);
        stay = false;
        view.toWhole({ ...FRONT, seconds: 0.01 });
        arrival = moves() ? 1 : 0;
      }
      wake();
    },
    look,
    wake: () => wake(),
    overview,
    setDay,
    /** Neues Brain: Aufteilung der Bereiche zeigen, noch ohne Seiten */
    preview(areas, region) {
      previewing = true;
      town = null;
      main = pointer = null;
      picture.preview(areas, region);
      signs.setContent(null, null, null);
      picture.ripple();
      wake();
    },
    /** Zeigt auf eine Seite, über der in der Tafel gerade die Maus steht. */
    pointTo(point) {
      const home = homeOf(point);
      if (home === pointer || !town) return;
      pointer = home;
      pointAt();
      wake();
    },
    /** Die KI arbeitet: Das Bild bleibt in Bewegung, geänderte Seiten bekommen einen Ring. */
    setWork(on, points = []) {
      if (!scene) return;
      picture.rings(points.map((p) => p.gid));
      if (on === working) return; // der Takt fragt alle paar Sekunden: Davon darf das Bild nicht wieder anlaufen
      working = on;
      wake();
    },
    /** Der Regler unten: 0 = ganzes Gehirn, 1 = vor einem Haus */
    slide(value) {
      if (!town) return;
      touched();
      if (!sliding) target = main ?? nearest();
      sliding = true;
      slider.style.setProperty('--v', `${value * 100}%`);
      view.pushTo(view.farOf(value), ...middle(), target);
      wake();
    },
    setGlass() {}, // die gläserne Hülle hat nur die Station
    setNames(on) {
      withNames = on;
      boards.setNames(on);
      wake();
    },
    setMotion(on) {
      motion = on;
      wake();
    },
    setTheme(theme) {
      picture.setTheme(theme);
      wake();
    },
    panelMoved() {
      fit();
      wake();
    },
    sleep: nap.sleep,
    rouse: nap.rouse,
    /** Für den Wechsel der Welten (wechsel.js): Wo leuchten gerade welche Seiten? */
    lights() {
      const s = view.look(), { areas, neutral } = NEON[picture.theme];
      return houses.filter((home) => home.point.kind === 'page').map(({ point, p, t }) => {
        const { x, y, z } = view.project(p, s), facing = (s.eye[0] - p[0]) * t[0] + (s.eye[1] - p[1]) * t[1] + (s.eye[2] - p[2]) * t[2], color = scene.areas[point.area].color;
        return { gid: point.gid, x, y, front: z > 0 && facing > 0, color: color < 0 ? neutral : areas[color % areas.length] };
      });
    },
  };
}
