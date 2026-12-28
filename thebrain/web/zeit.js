// Zeitreise: Ein Regler lässt Station oder Gehirn von der ersten Seite bis heute wachsen.
import { $, h, icon, longDate, plural, show, today } from './basis.js';
import { app, pages } from './zustand.js';

const LONG = 14; // Sekunden für die ganze Reise
const FRESH = 5; // so viele Seiten bekommen gerade ein Schild

let days = null; // Tag jeder Seite, aufsteigend
let list = []; // Seiten in dieser Reihenfolge
let at = 0, frame = 0, last = 0; // Tag (mit Bruchteil), Bild, Zeit des letzten Bildes
let slider, date, count, play, tag;

const box = $('#zeit');
const first = () => days[0];
const born = (day) => { // Zahl der Seiten bis zu diesem Tag
  let a = 0, b = days.length;
  while (a < b) {
    const middle = (a + b) >> 1;
    if (days[middle] <= day) a = middle + 1;
    else b = middle;
  }
  return a;
};

function build() {
  slider = h('input', { type: 'range', min: '0', max: '1000', step: '1', 'aria-label': 'Tag', oninput: () => {
    stop();
    set(first() + (slider.value / 1000) * (today() - first()));
  } });
  date = h('b');
  count = h('span');
  play = h('button.rund', { type: 'button', onclick: () => (frame ? stop() : run()) });
  tag = h('div.tag', { role: 'status' }, date, count);
  show(box, play, tag, slider, h('button.rund', { type: 'button', 'aria-label': 'Zeitreise beenden', title: 'Zeitreise beenden', onclick: () => timeTravel.end() }, icon('close')));
}

function set(day) {
  at = day;
  const whole = Math.floor(day), n = born(whole);
  app.stage.setDay(whole, list.slice(Math.max(0, n - FRESH), n).filter((page) => whole - page.born < 14).reverse());
  slider.value = Math.round(((day - first()) / Math.max(1, today() - first())) * 1000);
  slider.style.setProperty('--v', `${slider.value / 10}%`);
  date.textContent = longDate(whole);
  count.textContent = `${n} von ${plural(days.length, 'Seite', 'Seiten')}`;
}

function run() {
  if (at >= today() - 0.5) at = first();
  last = 0;
  frame = requestAnimationFrame(step);
  button();
}

function step(now) {
  const dt = last ? Math.min((now - last) / 1000, 0.1) : 0;
  last = now;
  const end = today();
  set(Math.min(end, at + (dt * Math.max(1, end - first())) / LONG));
  frame = at < end ? requestAnimationFrame(step) : 0;
  if (!frame) button();
}

function stop() {
  cancelAnimationFrame(frame);
  frame = 0;
  button();
}

function button() {
  const text = frame ? 'Anhalten' : 'Abspielen';
  show(play, icon(frame ? 'pause' : 'play'));
  play.setAttribute('aria-label', text);
  play.title = text;
  tag.setAttribute('aria-live', frame ? 'off' : 'polite'); // unterwegs liest die Bedienungshilfe nicht jeden Tag vor
}

export const timeTravel = {
  get running() {
    return days !== null;
  },
  start() {
    list = pages().sort((a, b) => a.born - b.born);
    if (list.length < 2) return;
    days = list.map((page) => page.born);
    if (!play) build();
    document.body.classList.add('zeitreise');
    box.hidden = false;
    at = first();
    set(at);
    run();
    play.focus({ preventScroll: true });
  },
  end() {
    if (!days) return;
    stop();
    days = null;
    list = [];
    document.body.classList.remove('zeitreise');
    box.hidden = true;
    app.stage.setDay(null);
  },
};
