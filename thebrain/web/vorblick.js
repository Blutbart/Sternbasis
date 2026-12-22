// Vorblick: Bleibt die Maus kurz auf einem Verweis stehen, erscheint der Anfang der Seite dahinter.
import { get, h, show } from './basis.js';
import { inVault } from './zustand.js';

const card = h('div.vorblick', { role: 'tooltip', hidden: true });
let over = null, timer = 0;

/** link: der Verweis unter der Maus oder null */
export function peek(link) {
  if (link === over) return;
  over = link;
  card.hidden = true;
  clearTimeout(timer);
  if (link) timer = setTimeout(open, 450, link);
}

async function open(link) {
  const page = await get(inVault('preview', { id: link.dataset.note })).catch(() => null); // ohne Vorblick geht es auch
  if (link !== over || !link.isConnected || !page?.text) return;
  show(card, h('b', page.title), h('p', page.text));
  document.body.append(card);
  card.hidden = false;
  const at = link.getClientRects()[0], below = at.bottom + 8;
  card.style.left = `${Math.max(12, Math.min(at.left, innerWidth - card.offsetWidth - 12))}px`;
  card.style.top = `${below + card.offsetHeight + 12 > innerHeight ? Math.max(12, at.top - card.offsetHeight - 8) : below}px`;
}
