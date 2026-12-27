// Der erste Start: Noch ist kein Ordner eingebunden. Über der leeren Station steht ein kurzer Gruß, von hier geht es auf die Reise oder gleich los.
import { h } from './basis.js';
import { ai } from './zustand.js';

let box = null;

/** Zeigt den Gruß oder nimmt ihn wieder weg */
export function greet(on) {
  document.body.classList.toggle('neuhier', on);
  if (!on) {
    box?.remove();
    box = null;
    return;
  }
  if (box) return;
  box = h('section', { id: 'gruss', 'aria-label': 'Willkommen' }, h('h1', 'Willkommen an Bord'),
    h('p', `Hier wohnt bald dein Wissen. Jede Seite wird ein Licht an der Station, und ${ai()} hält alles in Ordnung.`),
    h('div.reihe', h('a.knopf', { href: '#/ereignis/reise' }, 'Zeig mir alles'), h('a.knopf.still', { href: '#/neu' }, 'Gleich loslegen')),
    h('p.leise', 'Die Reise dauert etwa zehn Minuten. Du kannst jederzeit weiterspringen oder aussteigen. Mit der Sprechblase unten liest der Lotse dir vor.'));
  document.body.append(box);
}
