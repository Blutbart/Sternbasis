// iPhone und iPad: einmal koppeln, dann auf den Home-Bildschirm legen.
import { $, button, h, icon, post, show } from './basis.js';

const standalone = () => navigator.standalone || matchMedia('(display-mode: standalone)').matches;
const kind = () => (/iPhone/.test(navigator.userAgent) ? 'iPhone' : /iPad|Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1 ? 'iPad' : 'Gerät');

function open(panel, ...content) {
  document.body.classList.remove('laedt');
  document.body.classList.add('geraet', 'offen', 'allein');
  show(panel, h('div.ort', ...content));
}

/** Dieses Gerät kennt der Mac noch nicht. Der Code steht nach dem QR-Code schon in der Adresse. */
export function pairing(panel, text) {
  const given = decodeURIComponent(/^#koppeln=(.+)$/.exec(location.hash)?.[1] ?? '');
  const code = h('input.eingabe.code', { type: 'text', value: given, placeholder: 'ABCD-EFGH', autocapitalize: 'characters', autocomplete: 'one-time-code', spellcheck: 'false', maxlength: '9' });
  const name = h('input.eingabe', { type: 'text', value: kind(), maxlength: '40' });
  open(panel, h('h1', 'Sternbasis'), h('p', given ? 'Fast fertig. Gib dem Gerät noch einen Namen, damit du es am Mac wiedererkennst.' : text),
    !given && h('p.leise', 'Öffne am Mac Einstellungen, iPhone und iPad, und klick auf „Gerät koppeln“. Dort steht der Code.'),
    h('label.feld', h('span', 'Code vom Mac'), code), h('label.feld', h('span', 'Name dieses Geräts'), name),
    h('div.reihe', button('Koppeln', async () => {
      const { token } = await post('/koppeln', { code: code.value, name: name.value });
      location.replace(`/?k=${encodeURIComponent(token)}`);
    })));
}

/** Gleich nach dem Koppeln. Die Adresse trägt dann den Schlüssel: Der Home-Bildschirm merkt sie sich, der Verlauf soll es nicht. */
export function welcome(panel) {
  const clean = () => history.replaceState(null, '', `/${location.hash}`);
  if (!new URLSearchParams(location.search).has('k')) return Promise.resolve();
  if (standalone()) {
    clean();
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    open(panel, icon('phone'), h('h1', 'Gekoppelt'), h('p', 'Leg die Sternbasis auf den Home-Bildschirm. Dann öffnet sie sich wie eine App, ohne Leisten.'),
      h('ol.anleitung', h('li', 'Tippe in Safari auf „Teilen“.'), h('li', 'Wähl „Zum Home-Bildschirm“ und dann „Hinzufügen“.'), h('li', 'Öffne die Sternbasis ab jetzt von dort.')),
      h('div.reihe', button('Weiter zum Brain', async () => {
        clean();
        document.body.classList.remove('offen', 'allein');
        resolve();
      }, { kind: 'still' })));
    $('.ort', panel).focus?.();
  });
}
