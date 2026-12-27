// Ereignisse abspielen: Kapitel, Texte, Anhalten, Umsehen, Anklicken. Was geschieht, steht je Ereignis in einer eigenen Datei,
// geladen wird sie erst beim Start.
import { $, get, h, icon, notify, show } from './basis.js';
import { createVoice } from './stimme.js';
import { createSound } from './ton.js';
import { app, go, inBrain, inVault, isBrain, isDevice, look, pageHref, remember } from './zustand.js';

/** Alle Ereignisse. load liefert den Ablauf, next den Ort, an dem es danach weitergeht */
export const EVENTS = [
  { id: 'wurmloch', name: 'Das Wurmloch', about: 'Ein Frachter bringt etwas Neues. Du siehst, wo das Original bleibt und auf welche Seiten sein Wissen wandert.',
    load: async () => (await import('./wurmloch.js')).loadArrival(app.scene, app.stage.shape), next: ['Etwas Neues hineingeben', '#/eingang'] },
  { id: 'warpkanal', name: 'Der Warp-Kanal', about: 'So holt sich die KI Auskunft von anderen Diensten. Jeder MCP-Server ist ein Kanal, und du siehst deine eigenen.',
    load: async () => (await import('./warpkanal.js')).loadChannels(await toolsOf('mcp'), app.stage.shape), next: ['Deine Verbindungen ansehen', '#/einstellungen/skills'] },
  { id: 'fachleute', name: 'Die Fachleute', about: 'Kleine Schiffe legen an, jedes hat eine Anleitung dabei. Sie stehen für deine Skills.',
    load: async () => (await import('./fachleute.js')).loadExperts(await toolsOf('skill'), app.stage.shape), next: ['Zu deinen Skills', '#/einstellungen/skills'] },
  { id: 'wartungstrupp', name: 'Der Wartungstrupp', about: 'Einmal in der Woche räumt die KI auf. Drohnen zeigen dir die fünf Aufgaben an der Außenhaut.',
    load: async () => (await import('./wartung.js')).loadCrew(app.scene, app.stage.shape, await careOf()), next: ['Zur Pflege', '#/pflege'] },
  { id: 'beiboot', name: 'Das Beiboot', about: 'Vor jeder Änderung legt ein Boot mit einer Abschrift ab. Geht etwas schief, kommt es zurück.',
    load: async () => (await import('./beiboot.js')).loadBoats(app.scene, app.stage.shape, await backupsOf()), next: ['Zu den Sicherungen', '#/einstellungen/sicherungen'] },
  { id: 'wuerfel', name: 'Das Würfelschiff', about: 'Ein ungebetener Gast greift an. Zwölf Schildfelder halten ihn ab, jedes ist eine deiner Regeln.', load: async () => (await import('./angriff.js')).loadAttack(await rulesOf()),
    next: ['Deine Regeln ansehen', '#/regeln'] },
];

/** Die Reise: alle Ereignisse nacheinander, dazwischen führt der Lotse */
export const JOURNEY = { id: 'reise', name: 'Die große Reise', about: 'Ein kleiner Würfel zeigt dir alles: sechs Flüge, etwa zehn Minuten. Du kannst jederzeit weiterspringen oder aussteigen.', next: ['Etwas fragen', '#/fragen'] };
const ORDER = ['wurmloch', 'wuerfel', 'wartungstrupp', 'beiboot', 'warpkanal', 'fachleute'];
const guide = (part) => async () => (await import('./reise.js')).loadPart(part, app.scene, app.stage.shape);
const journey = () => [{ name: 'Begrüßung', load: guide('begruessung') }, ...ORDER.flatMap((id, i) => {
  const { name, load } = EVENTS.find((e) => e.id === id);
  return [guide(id), load].map((part) => ({ name: `Flug ${i + 1} von ${ORDER.length}: ${name}`, load: part }));
}), { name: 'Abschied', load: guide('abschied') }];

const WAIT = 14; // so viele Sekunden wartet die Reise an einem Halt, wenn niemand etwas anfasst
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

/** Die MCP-Server (mcp) oder Skills (skill), die die KI kennt. null: Von hier aus lässt sich das nicht feststellen */
async function toolsOf(kind) {
  try {
    return (await get(`/api/skills?v=${encodeURIComponent(app.vault.id)}&ki=${app.info.ki.id}`)).filter((s) => s.kind === kind);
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
  const found = [JOURNEY, ...EVENTS].find((e) => e.id === id), { stage } = app;
  if (!found) return null;
  const event = app.vault || isDevice() ? found : { ...found, next: ['Dein Brain anlegen', '#/neu'] }; // beim ersten Start gibt es noch nichts anderes zu sehen
  if (!stage.perform) {
    notify('Die Ereignisse brauchen das Bild der Station. Umschalten kannst du oben rechts im Menü.');
    return null;
  }
  const legs = found === JOURNEY ? journey() : [event], story = await legs[0].load();
  if (!alive() || app.stage !== stage) return null;
  playing?.end();
  const player = createPlayer(event, legs, story, stage);
  playing = player;
  return { leave: player.end };
}

/** legs: was nacheinander läuft, je { name, load }. Meist ist es nur eines, die Reise hat vierzehn. first: das erste, schon geladen */
function createPlayer(event, legs, first, stage) {
  let story = first, leg = 0, coming = null, turning = false; // was gerade läuft, das wievielte, das nächste (lädt schon), Wechsel läuft
  let t = 0, more = 0, paused = false, done = false, ended = false, open = 0, waited = false; // Sekunde, Zeit beim Umsehen, angeklickte Sache, Halt schon gewesen
  let sound = look().sound ? createSound() : null, voice = null, speed = 1, eye = [0, 0, 5]; // speed: Spricht die Stimme länger, als der Text steht, läuft das Bild so lange langsamer
  let shift = { az: 0, el: 0, zoom: 1 }, rest = BACK; // eigener Blick und Sekunden seit der letzten Berührung

  // --- Bedienung ----------------------------------------------------------------------------------------------------------------
  const text = h('p.sagt', { 'aria-live': 'polite' }), tag = h('div.feld', { hidden: true }), knob = (name, label, onclick) => h('button.rund', { type: 'button', 'aria-label': label, title: label, onclick }, icon(name));
  const play = knob('pause', 'Anhalten', () => toggle()), on = h('button.knopf', { type: 'button', hidden: true, onclick: () => carryOn() }, 'Weiter');
  let dots = [];
  const noise = knob('mute', '', () => hear(!sound)), reader = knob('quiet', '', () => readOut(!voice));
  const row = h('div.kapitelreihe', { role: 'group', 'aria-label': 'Kapitel' }), where = h('p.flug', { hidden: legs.length < 2 }), skip = knob('skip', 'Zum nächsten Flug', () => nextFlight());
  const chapters = () => show(row, dots = story.chapters.map((c) => h('button.kapitel', { type: 'button', 'aria-label': c.name, title: c.name, onclick: () => jump(c.at) }, h('span'))));
  const last = h('div.reihe', { hidden: true }, h('a.knopf', { href: event.next[1] }, event.next[0]), h('button.knopf.still', { type: 'button', onclick: () => (leg ? turn(0) : jump(0)) }, 'Noch einmal'), h('a.knopf.still', { href: '#/' }, 'Zur Station'));
  const marks = h('div.ringe');
  const box = h('section', { id: 'ereignis', 'aria-label': event.name }, marks, tag, h('div.unten', text, last, where,
    h('div.steuer', play, row, on, skip, reader, noise, h('a.rund', { href: '#/', 'aria-label': 'Ereignis beenden', title: 'Beenden (Esc)' }, icon('close')))));
  document.body.append(box);
  document.body.classList.add('ereignis');

  /** Geräusche an oder aus, gemerkt für das nächste Mal */
  function hear(yes, keep = true) {
    if (!yes) sound?.end();
    sound = yes ? sound ?? createSound() : null;
    show(noise, icon(sound ? 'sound' : 'mute'));
    noise.title = sound ? 'Geräusche ausschalten' : 'Geräusche einschalten';
    noise.setAttribute('aria-label', noise.title);
    if (keep) remember({ appearance: { sound: yes } }).catch((error) => notify(error.message));
    stage.wake();
  }
  hear(Boolean(sound), false);

  /** Vorlesen an oder aus, gemerkt für das nächste Mal */
  function readOut(yes, keep = true) {
    voice?.end();
    voice = yes ? createVoice(notify) : null;
    voice?.begin(story.lines);
    if (!voice) story.hear?.(null);
    show(reader, icon(voice ? 'voice' : 'quiet'));
    reader.title = voice ? 'Vorlesen ausschalten' : 'Vorlesen einschalten';
    reader.setAttribute('aria-label', reader.title);
    text.setAttribute('aria-live', voice ? 'off' : 'polite'); // zwei Stimmen auf einmal versteht niemand
    if (keep) remember({ appearance: { voice: yes } }).catch((error) => notify(error.message));
    stage.wake();
  }
  readOut(look().voice, false);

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
    speed = 1;
    voice?.begin(story.lines);
    done = false;
    waited = to > story.hold;
    shift = { az: 0, el: 0, zoom: 1 };
    pick(0);
    if (paused) toggle(false);
    stage.wake();
  }
  /** Zu einem anderen Teil der Reise */
  async function turn(to) {
    if (turning) return;
    turning = true;
    try {
      const next = await (coming?.to === to ? coming.story : legs[to].load());
      if (ended) return;
      story = next;
      leg = to;
      jump(0);
      begin();
    } catch (error) {
      notify(error.message);
      go('#/');
    } finally {
      turning = false;
    }
  }
  /** Der nächste Flug beginnt beim nächsten anderen Namen, das Zwischenstück gehört schon dazu */
  function nextFlight() {
    const to = legs.findIndex((l, i) => i > leg && l.name !== legs[leg].name);
    if (to > 0) turn(to);
    else jump(story.chapters.at(-1).at);
  }
  function begin() {
    const ahead = legs[leg + 1];
    chapters();
    where.textContent = legs[leg].name ?? '';
    skip.hidden = legs.at(-1).name === legs[leg].name;
    coming = ahead ? { to: leg + 1, story: ahead.load() } : null;
    coming?.story.catch(() => {}); // gemeldet wird es erst, wenn es dran ist
    stage.perform(actor);
  }
  const step = (way) => {
    const now = story.chapters.findLastIndex((c) => t >= c.at - 0.01), late = t - story.chapters[now].at > 1.5;
    if (way > 0 && now === story.chapters.length - 1 && legs[leg + 1]) return void turn(leg + 1);
    if (way < 0 && now === 0 && !late && leg) return void turn(leg - 1);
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
    make: (tools) => story.make(tools),
    get light() { return story.light; },
    get still() { return paused || done; },
    /** Eine Runde weiter. Liefert die Kamera. room: wie viel weiter weg sie auf schmalen Bildschirmen muss */
    step(dt, calm, room) {
      rest += dt;
      if (!paused) {
        if (done || holding()) {
          more += dt;
          if (legs[leg + 1] && !done && !open && more > WAIT && rest > WAIT / 2) carryOn();
        } else {
          t = Math.min(story.long, t + dt * speed);
          if (t >= story.long) legs[leg + 1] ? turn(leg + 1) : (done = true);
        }
        if (holding() && !calm && !done) shift.az += rest > BACK ? dt * 0.06 : 0;
        else if (rest > BACK && !open) { // wer loslässt, findet zurück auf den Weg
          const back = Math.exp(-dt * 1.6);
          shift.az = Math.atan2(Math.sin(shift.az), Math.cos(shift.az)) * back;
          shift.el *= back;
          shift.zoom **= back;
        }
      }
      const pace = voice?.follow(t, paused) ?? 1;
      speed += (pace - speed) * (1 - Math.exp(-dt * 6));
      if (voice) story.hear?.(voice.level());
      story.set(t, more);
      words();
      const dark = legs.length < 2 ? 1 : (leg ? Math.min(1, t / 0.7) : 1) * (legs[leg + 1] ? Math.min(1, Math.max(0, (story.long - t) / 0.7)) : 1);
      const view = story.camera(t, calm, room);
      eye = view.eye;
      return { ...view, ...shift, fade: dark };
    },
    drawn(project) {
      rings(project);
      label(project);
      sound?.follow(story.now(), eye, paused || done, voice?.speaks);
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
  begin();
  words();
  play.focus({ preventScroll: true });

  return {
    end() {
      if (ended) return;
      ended = true;
      sound?.end();
      voice?.end();
      playing = null;
      removeEventListener('keydown', keys, true);
      stage.perform(null);
      document.body.classList.remove('ereignis');
      box.remove();
      $('#buehne').focus({ preventScroll: true });
    },
  };
}
