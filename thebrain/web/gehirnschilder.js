// Schilder im Gehirn: von weitem die Namen der Bereiche an Masten, näher die Titel über den Häusern.
// Ist der Titel schon auf der Werbung am Haus lesbar, verschwindet das Schild. Kein Schild steht vor einem anderen oder hinter einem Haus.
import { clamp, h, plural, show, svgNode, today } from './basis.js';
import { NEON } from './farben.js';
import { smooth } from './gehirnblick.js';
import { FLOOR, MM } from './gehirnform.js';
import { headOf, letterOf } from './gehirnplakat.js';
import { CORE, RAW, SOURCES, hitHome } from './gehirnstadt.js';
import { add, cross, dot, length, sub, unit } from './raum.js';

const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const NEAR = 1.1; // so weit weg darf ein Haus stehen, das ein Schild bekommt
const MASTS = [0.15, 0.23, 0.31]; // Höhen eines Masts: Ist kein Platz, wird er länger
const RIPE = 0.35, KEEP = 12; // Sekunden, bis ein Schild erscheint; Vorsprung für ein Schild, das schon steht
const CHOSEN = 1e6, POINTED = 5e5, TAGGED = 2e4, AREA = 1e4;
const ruler = document.createElement('canvas').getContext('2d'); // nur zum Messen

/** Breite eines Textes bei Schriftgröße 1 */
function wideOf(text) {
  ruler.font = `700 100px ${FONT}`;
  return ruler.measureText(text).width / 100;
}
const cut = (title) => (title.length > 40 && headOf(title, 40) !== title ? `${headOf(title, 38).trimEnd()} …` : title);

/** small: iPhone und iPad. solid(): alle Häuser, die gerade stehen */
export function createSigns({ nav, masts, box }, { model, view, boards, solid, small = false }) {
  const most = small ? 16 : 30, sizes = small ? { area: [22, 26], page: [17, 34], read: 9 } : { area: [25, 32], page: [18, 42], read: 10 };
  let scene = null, town = null, ads = null, day = null;
  let areas = [], pages = new Map(), spare = [], round = 0; // Schilder der Bereiche, Haus → Schild, unbenutzte Schilder
  let seen = new Map(), order = []; // Haus → { readable, spots }, was gerade anklickbar ist

  const tone = (region) => {
    const { areas: list, core, source, raw, neutral } = NEON.dark, color = scene.areas[region]?.color ?? -1;
    return region === CORE ? core : region === SOURCES ? source : region === RAW ? raw : color >= 0 ? list[color % 12] : neutral;
  };

  // --- Bereiche -----------------------------------------------------------------------------------------------------------
  function counted(area) {
    if (day === null) return area.pages.length.toLocaleString('de-DE');
    return `${area.pages.filter((p) => p.born <= day).length} von ${area.pages.length.toLocaleString('de-DE')}`;
  }

  function told(area) {
    if (day !== null) return `${area.name}, ${counted(area)} Seiten`;
    const fresh = area.pages.filter((p) => p.updated >= today()).length;
    return `${area.name}, ${plural(area.pages.length, 'Seite', 'Seiten')}${fresh ? `, ${fresh} heute` : ''}`;
  }

  function entry({ name, count, title, href, places, region, area = -1 }) {
    const b = h('b', name), span = h('span', count), node = h('a.viertel', { href, draggable: 'false', 'aria-label': title }, b, span), line = svgNode('line');
    node.style.setProperty('--f', tone(region));
    line.style.setProperty('--f', tone(region));
    nav.append(node);
    masts.append(line);
    return { kind: 'area', name, count, href, places, region, area, node, line, span, place: places[0], mast: 0, high: MASTS[0], alpha: 0, ripe: 0, on: false, worth: AREA + (area < 0 ? 0 : scene.areas[area].pages.length) };
  }

  /** Ein Bereich hat auf jeder Hälfte ein Viertel. Das Schild steht auf der, die man sieht. */
  function makeAreas() {
    show(nav);
    show(masts);
    areas = town.areas.filter(({ index, parts }) => parts.length && scene.areas[index].pages.length).map(({ index, parts }) => {
      const area = scene.areas[index];
      return entry({ name: area.name, count: counted(area), title: told(area), href: `#/bereich/${encodeURIComponent(area.key)}`, region: index, area: index, places: parts.map(({ p }) => model.hullAt(p)) });
    });
    if (scene.sources.length) {
      const places = [1, -1].map((side) => model.hullAt([side * 0.42, -0.62, -0.5]));
      areas.push(entry({ name: 'Quellen', count: String(scene.sources.length), title: `Quellen, ${plural(scene.sources.length, 'Auszug', 'Auszüge')}`, href: '#/quellen', region: SOURCES, places }));
    }
    if (scene.originals.length) {
      const far = Math.max(...scene.originals.slice(0, 400).map((point) => Math.hypot(town.homes[point.gid].p[0], town.homes[point.gid].p[1] + 0.22)));
      const places = [{ reach: Math.max(0.42, far * 0.8), p: [0, 0, FLOOR], n: [0, 0, 1], upright: true }]; // wandert mit dem Blick um den Stamm
      areas.push(entry({ name: 'Originale', count: scene.originalCount.toLocaleString('de-DE'), title: `Originale, ${plural(scene.originalCount, 'Datei', 'Dateien')}`, href: '#/originale', region: RAW, places }));
    }
  }

  // --- Was die Werbung schon zeigt ----------------------------------------------------------------------------------------------
  /** Merkt je Haus, wo seine Werbung im Bild steht und ob man den Titel dort lesen kann. Sind die Namen aus, steht dort keiner. Je Bild ist ein Viertel der Häuser dran. */
  function watch(s, near, names) {
    for (const home of seen.keys()) if (!boards.ready.has(home)) seen.delete(home);
    for (const [home, { on }] of boards.ready) {
      if (((home.point.gid + round) & 3) && seen.has(home)) continue;
      const spots = [], { ads: list, column } = ads.planOf(home);
      let readable = false;
      const test = (o, n, u, v, w, high, letter, both) => {
        const q = sub(o, s.eye), z = -dot(q, s.z), far = length(q);
        if (z < 0.01) return;
        const turn = n ? -dot(n, q) / far : 1, facing = both ? Math.abs(turn) : turn;
        if (facing < 0.12) return;
        const { x, y } = view.project(o, s), k = (s.zoom * MM) / z;
        if (x < 0 || y < 0 || x > s.w || y > s.h) return;
        if (hitHome(near, s.eye, unit(q), far - 0.002, (other) => other !== home && (other.stand ?? 1) > 0.5)) return;
        spots.push([x, y, k * (Math.abs(dot(u, s.x)) * w + Math.abs(dot(v, s.x)) * high), k * (Math.abs(dot(u, s.y)) * w + Math.abs(dot(v, s.y)) * high)]);
        if (names && facing > 0.3 && ((letter * s.zoom) / z) * Math.sqrt(facing) > sizes.read) readable = true;
      };
      if ((home.stand ?? 1) > 0.6 && on > 0.4) {
        for (const ad of list) test(ad.o, ad.n, ad.u, ad.v, ad.w, ad.h, letterOf(ad), ad.both);
        if (column) test(add(column.p, column.t, 0.95 * MM), null, s.x, column.t, 0.5, 0.95, 0, true);
      }
      seen.set(home, { readable, spots });
    }
  }

  // --- Aufstellen -----------------------------------------------------------------------------------------------------------------
  function pageSign(home) {
    const { point } = home, node = spare.pop() ?? box.appendChild(h('div.hausschild')), text = cut(point.title);
    node.textContent = text;
    node.style.setProperty('--f', tone(home.region));
    return { kind: 'page', home, node, wide: wideOf(text), alpha: 0, ripe: 0, on: false, clear: true, asked: -9 };
  }

  /** Steht ein Haus davor, oder das Gehirn selbst? Je Schild nur jedes sechste Bild, das reicht */
  function clear(sign, s, near) {
    if (round - sign.asked < 6) return sign.clear;
    sign.asked = round;
    const { home, z, w, o } = sign, half = (w / 2 / s.zoom) * z;
    if (s.low > 0.45) {
      sign.clear = [-0.8, 0, 0.8].every((k) => {
        const v = sub(add(o, s.x, half * k), s.eye), far = length(v), found = hitHome(near, s.eye, unit(v), far - 0.035, (other) => other !== home && (other.stand ?? 1) > 0.3);
        return !found;
      });
    } else {
      const v = sub(add(home.p, home.t, 0.02), s.eye), found = model.hit(s.eye, unit(v));
      sign.clear = !found || found.t > length(v) - 0.03;
    }
    return sign.clear;
  }

  /** Alle Schilder, die infrage kommen, mit Ort und Wert */
  function propose(s, wants, near) {
    const { tagged, main, pointer, focus, top } = wants, out = [], offer = (home, worth) => {
      const { p, t, high } = home, ground = home.point.kind === 'raw', a = s.eye[0] - p[0], b = s.eye[1] - p[1], c = s.eye[2] - p[2], far = Math.hypot(a, b, c);
      const strong = worth >= POINTED, facing = ground ? 1 : (a * t[0] + b * t[1] + c * t[2]) / far;
      if (facing < -0.05 && !strong) return;
      if ((home.stand ?? 1) < 0.5 && !strong) return;
      let k = high + 0.022;
      for (let i = 0; i < 9 && s.low > 0.3; i++) { // ragt das Dach oben aus dem Bild, rutscht das Schild an der Fassade herunter
        const v = add(add(p, t, k), s.z, 0.03), q = view.project(v, s);
        if (q.z > 0.03 && q.y > top + 30) break;
        k = (high + 0.022) * (1 - (i + 1) / 10);
      }
      const o = add(add(p, t, k), s.z, 0.03), { x, y, z } = view.project(o, s);
      if (z < 0.02) return;
      const old = pages.get(home), size = clamp((0.0185 * s.zoom) / z, ...sizes.page), sign = old ?? pageSign(home);
      if (!old) pages.set(home, sign);
      const letter = size * 0.6, w = sign.wide * letter + size * 0.7;
      Object.assign(sign, { o, z, x, y: y - (1 - s.low) * (size / 2 + 6), size, letter, w, facing, tilt: clamp(Math.atan2(dot(t, s.x), dot(t, s.y)), -0.2, 0.2) * s.low, worth: worth + (sign.on && !strong ? KEEP : 0), strong, dim: facing < 0.05 && strong && s.low < 0.4 });
      sign.h = size + w * Math.abs(Math.sin(sign.tilt));
      out.push(sign);
    };
    const taken = new Set();
    const put = (home, worth) => {
      if (!home || home.lot || taken.has(home)) return;
      taken.add(home);
      offer(home, worth);
    };
    put(main, CHOSEN);
    put(pointer, POINTED);
    if (wants.names) {
      tagged.forEach((home, i) => put(home, TAGGED - i));
      if (s.low > 0.45 || (focus < 0 && s.u > 0.4)) {
        const best = [];
        for (const home of near) {
          if (home.lot || taken.has(home)) continue;
          const far = Math.hypot(home.p[0] - s.eye[0], home.p[1] - s.eye[1], home.p[2] - s.eye[2]);
          if (far < NEAR) best.push([home.point.degree * 1.2 + 30 / (far + 0.05) - (focus >= 0 && home.region !== focus ? 40 : 0) + (pages.get(home)?.on ? KEEP : 0), home]);
        }
        best.sort((a, b) => b[0] - a[0]);
        for (const [worth, home] of best.slice(0, most * 5)) put(home, worth);
      }
    }
    if (wants.names && wants.far && s.u < 0.48) {
      for (const sign of areas) {
        if (sign.place.reach) {
          const n = unit([s.eye[0] + s.x[0] * 0.8, s.eye[1] + 0.22 + s.x[1] * 0.8, 0]), { reach } = sign.place;
          Object.assign(sign.place, { n, p: [n[0] * reach, n[1] * reach - 0.22, FLOOR] });
        }
        const facingOf = ({ p, n }) => dot(n, unit(sub(s.eye, p)));
        for (const place of sign.places) if (facingOf(place) > facingOf(sign.place) + 0.12) Object.assign(sign, { place, alpha: Math.min(sign.alpha, 0.02) });
        const { p, n, upright } = sign.place, goal = MASTS[sign.mast];
        sign.high += (goal - sign.high) * (wants.calm ? 1 : 1 - Math.exp(-wants.dt * 6));
        const foot = view.project(upright ? p : add(p, n, 0.008), s), { x, y, z } = view.project(add(p, upright ? [0, 0, 1] : n, sign.high), s), size = clamp((0.055 * s.zoom) / z, ...sizes.area), letter = size * 0.56;
        const w = (sign.wide ??= [wideOf(sign.name), wideOf(sign.count)])[0] * letter + sign.wide[1] * letter * 0.8 + size * 1.05;
        Object.assign(sign, { x, y, z, size, letter, w, h: size, foot, facing: facingOf(sign.place), tilt: 0, strong: false, dim: false });
        out.push(sign);
      }
    }
    return out.sort((a, b) => b.worth - a.worth);
  }

  /** wants: { names, tagged (Häuser mit Schild), main (gewählt), pointer (unter dem Zeiger), focus (Bereich), far (Namen der Bereiche),
   *  blocked (belegte Flächen { x, y, w, h }), top, calm, dt }. true, solange noch etwas ein- oder ausblendet */
  function draw(s, wants) {
    round++;
    const { dt, calm } = wants, near = s.u > 0.4 ? solid().filter((home) => Math.abs(home.p[0] - s.eye[0]) < 1.3 && Math.abs(home.p[1] - s.eye[1]) < 1.3 && Math.abs(home.p[2] - s.eye[2]) < 1.3) : [];
    watch(s, near, wants.names);
    const list = propose(s, wants, near), shown = [], live = new Set(list), quick = calm ? 1 : 1 - Math.exp(-dt * 9);
    const blocked = [...wants.blocked, ...(seen.get(wants.main)?.spots ?? []).map(([x, y, w, high]) => ({ x, y, w: 2 * w, h: 2 * high }))]; // die Werbung am gewählten Haus bleibt frei
    const free = (x, y, w, high) => !blocked.some((b) => Math.abs(b.x - x) < (b.w + w) / 2 + 7 && Math.abs(b.y - y) < (b.h + high) / 2 + 5) && !shown.some((b) => Math.abs(b.x - x) < (b.w + w) / 2 + 7 && Math.abs(b.y - y) < (b.h + high) / 2 + 5);
    let moving = false;
    for (const sign of list) {
      const { x, y, w, h: high, strong } = sign, area = sign.kind === 'area';
      const over = strong ? w / 2 : sign.on ? w * 0.2 : 6; // so weit darf es aus dem Bild ragen
      let on = shown.length < most && x > w / 2 - over && x < s.w - w / 2 + over && y > -20 && y < s.h + 20 && (area ? sign.facing > 0.16 : sign.facing > -0.05 || strong);
      if (on && !area) on = !seen.get(sign.home)?.readable;
      if (on && !strong) {
        on = free(x, y, w, high);
        if (area && !on && sign.facing > 0.16) { // längerer Mast, wenn dort Platz ist
          const other = MASTS.findIndex((k) => {
            const q = view.project(add(sign.place.p, sign.place.upright ? [0, 0, 1] : sign.place.n, k), s);
            return free(q.x, q.y, w, high);
          });
          if (other >= 0 && other !== sign.mast) sign.mast = other;
        }
      }
      if (on && !area && !strong) on = clear(sign, s, near);
      sign.ripe = on ? sign.ripe + dt : 0;
      sign.on = on && (sign.on || sign.ripe > RIPE || calm || strong);
      if (on && !sign.on) moving = true;
      if (sign.on) shown.push(sign);
    }
    order = shown;
    for (const sign of [...areas, ...pages.values()]) {
      const area = sign.kind === 'area', level = !sign.on || !live.has(sign) ? 0 : area ? 1 - smooth(0.36, 0.46, s.u) : sign.dim ? 0.62 : 1;
      if (!live.has(sign)) Object.assign(sign, { on: false, ripe: 0 });
      sign.alpha += (level - sign.alpha) * quick;
      if (Math.abs(level - sign.alpha) < 0.01) sign.alpha = level;
      else moving = true;
      if (!area && !sign.alpha && !sign.on && !sign.ripe) {
        pages.delete(sign.home);
        sign.node.style.opacity = '0';
        if (spare.length < 40) spare.push(sign.node);
        else sign.node.remove();
        continue;
      }
      place(sign);
    }
    return moving;
  }

  /** Die Werbefläche, die der Blick durch diesen Bildpunkt zuerst trifft. Steht ein Haus davor, keine. */
  function adAt(px, py) {
    const close = [...seen].filter(([, { spots }]) => spots.some(([x, y, w, high]) => Math.abs(px - x) < w + 2 && Math.abs(py - y) < high + 2));
    if (!close.length) return null;
    const s = view.look(), { o, r } = view.ray(px, py, s);
    let best = 9, found = null;
    for (const [home] of close) {
      const { ads: list, column } = ads.planOf(home), tests = [...list];
      if (column) { // eine Säule sieht von jeder Seite gleich aus: eine Fläche, die zum Auge blickt
        const v = unit(cross(column.t, r));
        tests.push({ o: add(column.p, column.t, 0.95 * MM), n: cross(v, column.t), u: v, v: column.t, w: 0.5, h: 0.95, both: true });
      }
      for (const { o: middle, n, u, v, w, h: high, both } of tests) {
        const turn = dot(r, n), t = dot(sub(middle, o), n) / turn;
        if (!(both ? turn : turn < 0) || !(t > 0 && t < best)) continue;
        const q = sub(add(o, r, t), middle);
        if (Math.abs(dot(q, u)) < w * MM && Math.abs(dot(q, v)) < high * MM) [best, found] = [t, home];
      }
    }
    const body = found && view.under(px, py, s);
    return found && !(body?.home && body.home !== found && body.t < best) ? { home: found } : null;
  }

  function place(sign) {
    const { node, line, x, y, alpha, letter, tilt, foot, strong, size } = sign, seen = alpha > 0.01;
    node.style.opacity = alpha.toFixed(2);
    node.classList.toggle('fort', !seen); // auch die Tabulatortaste überspringt ihn dann
    if (line) line.style.opacity = (alpha * 0.7).toFixed(2);
    if (!seen) return;
    const px = `${(Math.round(letter * 2) / 2).toFixed(1)}px`;
    if (sign.px !== px) node.style.fontSize = sign.px = px;
    node.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -50%) rotate(${tilt.toFixed(3)}rad)`;
    if (!line) return void node.classList.toggle('stark', strong);
    for (const [key, value] of [['x1', foot.x], ['y1', foot.y], ['x2', x], ['y2', y + size / 2]]) line.setAttribute(key, value.toFixed(1));
  }

  return {
    draw,
    setContent(nextScene, nextTown, nextAds) {
      for (const { node } of pages.values()) node.remove();
      for (const node of spare) node.remove();
      [scene, town, ads, pages, spare, seen, order] = [nextScene, nextTown, nextAds, new Map(), [], new Map(), []];
      if (town) makeAreas();
      else {
        show(nav);
        show(masts);
        areas = [];
      }
    },
    /** Zeitreise: Die Schilder der Bereiche zählen mit */
    setDay(next) {
      day = next;
      for (const sign of areas) {
        if (sign.area < 0) continue;
        sign.count = sign.span.textContent = counted(scene.areas[sign.area]);
        sign.node.setAttribute('aria-label', told(scene.areas[sign.area]));
        sign.wide = undefined;
      }
    },
    /** Was unter einem Bildpunkt steht: { home } (Schild oder Werbung), { area }, { href } oder null */
    at(px, py) {
      for (const sign of order) {
        if (sign.alpha < 0.5 || Math.abs(px - sign.x) > sign.w / 2 + 4 || Math.abs(py - sign.y) > sign.h / 2 + 5) continue;
        return sign.kind === 'page' ? { home: sign.home } : sign.area >= 0 ? { area: sign.area } : { href: sign.href };
      }
      return adAt(px, py);
    },
  };
}
