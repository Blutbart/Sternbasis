// Ereignisse abspielen: Kapitel, Texte, Anhalten, Umsehen, Anklicken. Was geschieht, steht je Ereignis in einer eigenen Datei,
// geladen wird sie erst beim Start.
import { $, get, h, icon, notify, show } from './basis.js';
import { app, go, inBrain, inVault, isBrain, isDevice, pageHref } from './zustand.js';

/** Alle Ereignisse. load liefert den Ablauf, next den Ort, an dem es danach weitergeht */
export const EVENTS = [
  { id: 'wurmloch', name: 'Das Wurmloch', about: 'Ein Frachter bringt etwas Neues. Du siehst, wo das Original bleibt und auf welche Seiten sein Wissen wandert.',
    load: async () => (await import('./wurmloch.js')).loadArrival(app.scene, app.stage.shape), next: ['Etwas Neues hineingeben', '#/eingang'] },
  { id: 'warpkanal', name: 'Der Warp-Kanal', about: 'So holt sich Claude Auskunft von anderen Diensten. Jeder MCP-Server ist ein Kanal, und du siehst deine eigenen.',
    load: async () => (await import('./warpkanal.js')).loadChannels(await toolsOf('mcp'), app.stage.shape), next: ['Deine Verbindungen ansehen', '#/einstellungen/skills'] },
  { id: 'fachleute', name: 'Die Fachleute', about: 'Kleine Schiffe legen an, jedes hat eine Anleitung dabei. Sie stehen für deine Skills.',
    load: async () => (await import('./fachleute.js')).loadExperts(await toolsOf('skill'), app.stage.shape), next: ['Zu deinen Skills', '#/einstellungen/skills'] },
  { id: 'wartungstrupp', name: 'Der Wartungstrupp', about: 'Einmal in der Woche räumt Claude auf. Drohnen zeigen dir die fünf Aufgaben an der Außenhaut.',
    load: async () => (await import('./wartung.js')).loadCrew(app.scene, app.stage.shape, await careOf()), next: ['Zur Pflege', '#/pflege'] },
  { id: 'beiboot', name: 'Das Beiboot', about: 'Vor jeder Änderung legt ein Boot mit einer Abschrift ab. Geht etwas schief, kommt es zurück.',
    load: async () => (await import('./beiboot.js')).loadBoats(app.scene, app.stage.shape, await backupsOf()), next: ['Zu den Sicherungen', '#/einstellungen/sicherungen'] },
  { id: 'wuerfel', name: 'Das Würfelschiff', about: 'Ein ungebetener Gast greift an. Zwölf Schildfelder halten ihn ab, jedes ist eine deiner Regeln.', load: async () => (await import('./angriff.js')).loadAttack(await rulesOf()),
    next: ['Deine Regeln ansehen', '#/regeln'] },
];

const BACK = 2.6; // Sekunden nach dem Loslassen, bis die Kamera auf ihren Weg zurückkehrt
let playing = null;

/** Die Regeln des Brains, verteilt auf die zwölf Grundregeln. null: Es gibt noch keine oder der Ordner ist nicht erreichbar, dann zeigt der Schild die Grundregeln */
async function rulesOf() {
  if (isDevice() || !isBrain()) return null;
  try {
    const { file, rules, shield } = await get(inBrain('rules'));
    if (!file) return null;
    const card = (i, title = '') => {
      const text = rules[i].text.replaceAll('`', ''), [, head, rest] = text.match(/^\*\*(.+?)\*\*\s*([\s\S]*)$/) ?? [null, title || text.split(/(?<=[.!?:])\s/)[0], text];
      return { nr: rules[i].nr, title: head, text: rest.replaceAll('**', '') };
    };
    const fields = shield.fields.map(({ title, there, rule }) => ({ there, ...(there && rule !== null ? card(rule, title) : { nr: '', title, text: there ? 'Das steht bei dir verteilt in der Regeldatei.' : '' }) }));
    return { fields, extra: shield.extra.map((i) => card(i)) };
  } catch {
    return null;
  }
}

/** Die MCP-Server (mcp) oder Skills (skill), die Claude kennt. null: Von hier aus lässt sich das nicht feststellen */
async function toolsOf(kind) {
  try {
    return (await get(`/api/skills?v=${encodeURIComponent(app.vault.id)}`)).filter((s) => s.kind === kind);
  } catch {
    return null;
  }
}

/** Was gerade auf den Wochenlauf wartet, oder null */
async function careOf() {
  if (isDevice() || !isBrain()) return null;
  try {
    return await get(inBrain('care'));
  } catch {
    return null;
  }
}

/** Die Sicherungen des Ordners, neueste zuerst: { keep, backups }, oder null */
async function backupsOf() {
  if (isDevice()) return null;
  try {
    return await get(inVault('backups'));
  } catch {
    return null;
  }
}

/** Spielt ein Ereignis. Der Rückgabewert beendet es (für den Wechsel des Orts). */
export async function playEvent(id, { alive = () => true } = {}) {
  const event = EVENTS.find((e) => e.id === id), { stage } = app;
  if (!event) return null;
  if (!stage.perform) {
    notify('Die Ereignisse brauchen das Bild der Station. Umschalten kannst du oben rechts im Menü.');
    return null;
  }
  const story = await event.load();
  if (!alive() || app.stage !== stage) return null;
  playing?.end();
  const player = createPlayer(event, story, stage);
  playing = player;
  return { leave: player.end };
}

function createPlayer(event, story, stage) {
  let t = 0, more = 0, paused = false, done = false, ended = false, open = 0, waited = false; // Sekunde, Zeit beim Umsehen, angeklickte Sache, Halt schon gewesen
  let shift = { az: 0, el: 0, zoom: 1 }, rest = BACK; // eigener Blick und Sekunden seit der letzten Berührung

  // --- Bedienung ----------------------------------------------------------------------------------------------------------------
  const text = h('p.sagt', { 'aria-live': 'polite' }), tag = h('div.feld', { hidden: true }), knob = (name, label, onclick) => h('button.rund', { type: 'button', 'aria-label': label, title: label, onclick }, icon(name));
  const play = knob('pause', 'Anhalten', () => toggle()), on = h('button.knopf', { type: 'button', hidden: true, onclick: () => carryOn() }, 'Weiter');
  const dots = story.chapters.map((c) => h('button.kapitel', { type: 'button', 'aria-label': c.name, title: c.name, onclick: () => jump(c.at) }, h('span')));
  const last = h('div.reihe', { hidden: true }, h('a.knopf', { href: event.next[1] }, event.next[0]), h('button.knopf.still', { type: 'button', onclick: () => jump(0) }, 'Noch einmal'), h('a.knopf.still', { href: '#/' }, 'Zur Station'));
  const marks = h('div.ringe');
  const box = h('section', { id: 'ereignis', 'aria-label': event.name }, marks, tag, h('div.unten', text, last,
    h('div.steuer', play, h('div.kapitelreihe', { role: 'group', 'aria-label': 'Kapitel' }, dots), on, h('a.rund', { href: '#/', 'aria-label': 'Ereignis beenden', title: 'Beenden (Esc)' }, icon('close')))));
  document.body.append(box);
  document.body.classList.add('ereignis');

  const holding = () => t >= story.hold && !waited;
  function toggle(to = !paused) {
    paused = to;
    show(play, icon(paused ? 'play' : 'pause'));
    play.setAttribute('aria-label', paused ? 'Weiter abspielen' : 'Anhalten');
    play.title = play.getAttribute('aria-label');
    if (!paused && done) jump(0);
    stage.wake();
  }
  function carryOn() {
    waited = true;
    pick(0);
    if (paused) toggle(false);
    stage.wake();
  }
  function jump(to) {
    t = to;
    more = 0;
    done = false;
    waited = to > story.hold;
    shift = { az: 0, el: 0, zoom: 1 };
    pick(0);
    if (paused) toggle(false);
    stage.wake();
  }
  const step = (way) => {
    const now = story.chapters.findLastIndex((c) => t >= c.at - 0.01), late = t - story.chapters[now].at > 1.5;
    jump(story.chapters[Math.min(story.chapters.length - 1, Math.max(0, now + (way < 0 && late ? 0 : way)))].at);
  };
  function pick(id) {
    open = id;
    story.choose(id);
    stage.wake();
  }

  function keys(e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const onButton = e.target.closest?.('button, a'), work = { ArrowRight: () => step(1), ArrowLeft: () => step(-1), Escape: () => (open ? pick(0) : go('#/')), ' ': onButton ? null : () => (holding() ? carryOn() : toggle()) }[e.key];
    if (!work) return;
    e.preventDefault();
    e.stopPropagation();
    work();
  }
  addEventListener('keydown', keys, true);

  // --- Je Bild ---------------------------------------------------------------------------------------------------------------------
  function words() {
    const line = done ? story.line(story.long - 0.01) : story.line(t), now = story.chapters.findLastIndex((c) => t >= c.at - 0.01);
    if (text.textContent !== line) {
      text.classList.toggle('leer', !line);
      if (line) text.textContent = line;
    }
    dots.forEach((dot, i) => {
      const from = story.chapters[i].at, to = story.chapters[i + 1]?.at ?? story.long;
      dot.style.setProperty('--v', `${Math.round(Math.min(1, Math.max(0, (t - from) / (to - from))) * 100)}%`);
      if (i === now) dot.setAttribute('aria-current', 'step');
      else dot.removeAttribute('aria-current');
    });
    on.hidden = !holding() || done;
    last.hidden = !done;
  }

  function label(project) {
    const number = open || story.attack(t);
    if (!number) { tag.hidden = true; return; }
    if (tag.dataset.nr !== `${number}${open ? 'auf' : ''}`) {
      tag.dataset.nr = `${number}${open ? 'auf' : ''}`;
      show(tag, story.cards(number, open).map((card) => h('div', card.kind ? h('span', card.kind) : null, h('b', card.title), open && card.text ? h('p', card.text) : null, open && card.page ? h('a', { href: pageHref(card.page) }, 'Seite öffnen') : null, open && card.link ? h('a', { href: card.link }, 'Ansehen') : null)));
    }
    tag.hidden = false;
    const q = project(story.spot(number)), wide = tag.offsetWidth, high = tag.offsetHeight, x = q.w > 0 ? q.x * innerWidth : innerWidth / 2, y = q.w > 0 ? q.y * innerHeight : innerHeight * 0.3;
    const left = Math.max(16, Math.min(innerWidth - wide - 16, x + 46 + wide > innerWidth - 16 && x > innerWidth / 2 ? x - wide - 46 : x + 46)), top = Math.min(innerHeight - high - 220, Math.max(16, y - high - 26));
    tag.style.transform = `translate(${left.toFixed(1)}px, ${Math.max(16, top).toFixed(1)}px)`;
  }

  /** Kleine Ringe um alles, was sich anklicken lässt. Sie sind echte Knöpfe, also auch mit der Tastatur zu erreichen. */
  function rings(project) {
    const ids = story.marks?.(t) ?? [];
    if (marks.dataset.ids !== ids.join()) {
      marks.dataset.ids = ids.join();
      show(marks, ids.map((id) => h('button.ring', { type: 'button', 'aria-label': story.cards(id)[0].title, onclick: () => { pick(id === open ? 0 : id); rest = 0; } })));
    }
    ids.forEach((id, i) => {
      const { x, y, w } = project(story.spot(id)), node = marks.children[i];
      node.hidden = w <= 0 || x < 0 || x > 1 || y < 0 || y > 1;
      node.setAttribute('aria-pressed', String(id === open));
      node.style.transform = `translate(${(x * innerWidth).toFixed(1)}px, ${(y * innerHeight).toFixed(1)}px)`;
    });
  }

  const actor = {
    make: story.make, light: story.light,
    get still() { return paused || done; },
    /** Eine Runde weiter. Liefert die Kamera. room: wie viel weiter weg sie auf schmalen Bildschirmen muss */
    step(dt, calm, room) {
      rest += dt;
      if (!paused) {
        if (done || holding()) more += dt;
        else {
          t = Math.min(story.long, t + dt);
          if (t >= story.long) done = true;
        }
        if (holding() && !calm && !done) shift.az += rest > BACK ? dt * 0.06 : 0;
        else if (rest > BACK && !open) { // wer loslässt, findet zurück auf den Weg
          const back = Math.exp(-dt * 1.6);
          shift.az = Math.atan2(Math.sin(shift.az), Math.cos(shift.az)) * back;
          shift.el *= back;
          shift.zoom **= back;
        }
      }
      story.set(t, more);
      words();
      return { ...story.camera(t, calm, room), ...shift };
    },
    drawn(project) {
      rings(project);
      label(project);
    },
    turn(az, el) { shift.az += az; shift.el += el; rest = 0; },
    zoom(by) { shift.zoom = Math.min(2.2, Math.max(0.35, shift.zoom * by)); rest = 0; },
    pick: (eye, way) => story.pick(eye, way, t),
    click(eye, way) {
      const id = story.pick(eye, way, t);
      pick(id === open ? 0 : id);
      rest = 0;
    },
    lost: () => go('#/'),
  };
  stage.perform(actor);
  words();
  play.focus({ preventScroll: true });

  return {
    end() {
      if (ended) return;
      ended = true;
      playing = null;
      removeEventListener('keydown', keys, true);
      stage.perform(null);
      document.body.classList.remove('ereignis');
      box.remove();
      $('#buehne').focus({ preventScroll: true });
    },
  };
}
