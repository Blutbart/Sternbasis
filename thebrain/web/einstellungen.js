// Einstellungen: Ordner, Aussehen, KI, Sicherungen, iPhone und iPad, NAS, Skills und MCP-Server, die App selbst.
import { $, api, ask, bytes, button, copy, dayOf, diffView, gently, get, h, icon, listed, longDate, moment, notify, plural, post, redraw, shell, show, svgNode, tellShell, upperFirst } from './basis.js';
import { play } from './alltag.js';
import { changeLook, openBrain, reload, setView } from './app.js';
import { ai, app, busyAi, inVault, loadInfo, look, nameOf, vaultUrl, wording } from './zustand.js';

const PARTS = {
  ordner: ['Ordner', folders], aussehen: ['Aussehen', appearance], ki: ['KI', aiPart], sicherungen: ['Sicherungen', backups],
  geraete: ['iPhone und iPad', devices], nas: ['NAS', nas], skills: ['Skills und MCP', skills], app: ['App', about],
};

export async function openSettings(room, { rest, alive }) {
  const [part, ...more] = rest.split('/'), name = PARTS[part] ? part : part === 'claude' ? 'ki' : 'ordner', box = h('div.teil');
  show(room, h('h1', 'Einstellungen'), h('nav.auswahl', { 'aria-label': 'Teile der Einstellungen' },
    Object.entries(PARTS).map(([key, [label]]) => h('a', { href: `#/einstellungen/${key}`, 'aria-current': key === name ? 'page' : null }, label))), box);
  app.stage.look('home');
  return PARTS[name][1](box, { rest: more.join('/'), alive });
}

// --- Bausteine -------------------------------------------------------------------------------------------------------------
async function tryTo(work) {
  try {
    await work();
    return true;
  } catch (error) {
    notify(error.message);
    return false;
  }
}

/** Speichert, was im Feld steht. Geht das nicht, zeigt das Feld wieder den gespeicherten Stand. */
const saving = (last, change, what = 'value') => async (e) => {
  const field = e.target, wanted = field[what];
  if (await tryTo(() => change(wanted))) last = wanted;
  else field[what] = last;
};

const tick = (label, on, change, below) => h('label.schalter', h('input', { type: 'checkbox', checked: on, onchange: saving(on, change, 'checked') }), h('span', label, below && h('small', below)));
const select = (label, options, now, change) => h('label.feld', h('span', label), h('select', { onchange: saving(now, change) }, options.map(([value, text]) => h('option', { value, selected: value === now }, text))));
const field = (label, value, change, { below, ...props } = {}) => h('label.feld', h('span', label), h('input.eingabe', { type: 'text', value, ...props, onchange: saving(value, change) }), below && h('small', below));

function choice(legend, group, options, now, change) {
  let line = Promise.resolve(), last = 0; // Wer mit den Pfeiltasten weitergeht, wählt unterwegs alles einmal: Es zählt eins nach dem anderen
  const inputs = new Map(options.map(([value]) => [value, h('input', { type: 'radio', name: group, value, checked: value === now, onchange: () => {
    const mine = ++last;
    line = line.then(async () => {
      if (mine === last && await tryTo(() => change(value))) now = value;
      if (mine === last) inputs.get(now).checked = true;
    });
  } })]));
  return h('fieldset', h('legend', legend), options.map(([value, label]) => h('label', inputs.get(value), h('span', label))));
}

/** Mehrere Ordner: Hier wählt man, um welchen es geht. */
function whichFolder(changed) {
  if (app.info.vaults.length < 2) return null;
  return select('Ordner', app.info.vaults.map((v) => [v.id, v.name]), app.vault.id, (id) => openBrain(id, null).then(changed));
}

// --- Ordner ------------------------------------------------------------------------------------------------------------------
function folders(box) {
  const opened = new Set(), fresh = new Map(); // aufgeklappte Karten, und wie sich Name und Stand einer Karte erneuern

  function draw() {
    fresh.clear();
    show(box, app.info.vaults.map(folderCard), !app.info.vaults.length && h('p', 'Noch ist kein Ordner eingebunden.'),
      h('div.reihe', h('a.knopf.still', { href: '#/neu/ordner' }, 'Ordner einbinden'), h('a.knopf.still', { href: '#/neu' }, 'Neues Brain')));
  }

  /** Nur Name und Stand: Wer gerade in einem Feld steht, soll es nicht verlieren. */
  const renew = () => app.info.vaults.forEach((vault) => fresh.get(vault.id)?.(vault));

  function state({ reachable, running, report, pdf }) {
    if (!reachable) return 'Gerade nicht verbunden.';
    if (running) return 'Wird eingelesen.';
    if (!report) return 'Noch nicht eingelesen.';
    return `${plural(report.notes, 'Seite', 'Seiten')} mit ${plural(report.edges, 'Verweis', 'Verweisen')}${pdf.pdfs ? `, ${plural(pdf.pdfs, 'PDF durchsuchbar', 'PDFs durchsuchbar')}` : ''}.`;
  }

  function folderCard(vault) {
    const { report, settings } = vault, title = h('h2', vault.name), line = h('p.leise', state(vault));
    fresh.set(vault.id, (now) => {
      title.textContent = now.name;
      line.textContent = state(now);
    });
    const change = async (changes) => {
      await api('PATCH', vaultUrl(vault.id), changes);
      await reload();
      renew();
    };
    const lines = (text) => text.split('\n').map((line) => line.trim()).filter(Boolean);
    return h('section.karte', title, h('p.datei', vault.path), line,
      report?.warnings.length > 0 && h('details', h('summary', plural(report.warnings.length, 'Hinweis beim Einlesen', 'Hinweise beim Einlesen')), h('ul.funde', report.warnings.slice(0, 50).map((text) => h('li', h('span', text))))),
      h('details', { open: opened.has(vault.id), ontoggle: (e) => opened[e.target.open ? 'add' : 'delete'](vault.id) }, h('summary', 'Einstellungen zu diesem Ordner'),
        field('Name in der App', vault.name, (name) => change({ name }), { maxlength: '80' }),
        h('label.feld', h('span', 'Nicht einlesen'), h('textarea', { rows: '3', value: settings.exclude.join('\n'), spellcheck: 'false', onchange: saving(settings.exclude.join('\n'), (text) => change({ exclude: lines(text) })) }),
          h('small', `Je Zeile ein Ordner, zum Beispiel „Entwürfe/“, egal wo er liegt. Willst du nur einen bestimmten, schreib den Weg dorthin dazu: „/Haus/Entwürfe/“. Er fehlt dann auf der Station, in der Suche und in der Pflege, und auch die KI liest dort nichts. Ausgenommen ist, was du selbst hineingibst.`)),
        tick('Änderungen von selbst bemerken', settings.watch, (watch) => change({ watch })),
        tick('PDFs durchsuchen', settings.pdf_search, (on) => change({ pdf_search: on })),
        tick('Text in Bildern und Scans erkennen', settings.ocr, (ocr) => change({ ocr }), wording('Das macht dein Mac selbst, nichts wird verschickt.', 'Das macht deine NAS selbst, nichts wird verschickt.')),
        tick('Eine Übersicht aller Seiten als INDEX.md führen', settings.catalog, (catalog) => change({ catalog }), `Für Programme ohne Sternbasis. ${ai()} braucht sie nicht.`),
        field('Ordner für Korrekturen', settings.comment_dir, (name) => change({ comment_dir: name }), { below: 'Entsteht erst, wenn du eine Korrektur meldest.' })),
      h('div.reihe', button('Neu einlesen', async () => {
        await post(`${vaultUrl(vault.id)}/index`);
        notify('Der Ordner wird neu eingelesen.');
      }, { kind: 'still' }),
      button('Entfernen', async () => {
        if (!(await ask(`„${vault.name}“ entfernen?`, 'Der Ordner verschwindet nur aus der App. An deinen Dateien ändert sich nichts, und die Sicherungen bleiben.', 'Entfernen'))) return;
        await api('DELETE', vaultUrl(vault.id));
        await reload();
        draw();
      }, { kind: 'text' })));
  }

  draw();
  return { changed: () => (box.contains(document.activeElement?.closest('details')) ? renew() : draw()) };
}

// --- Aussehen --------------------------------------------------------------------------------------------------------------------
function appearance(box) {
  const now = look();
  show(box, choice('Farben', 'farben', [['system', 'Wie der Mac'], ['light', 'Hell'], ['dark', 'Dunkel']], now.theme, (theme) => changeLook({ theme })),
    choice('Schrift beim Lesen', 'schrift', [['small', 'Klein'], ['medium', 'Mittel'], ['large', 'Groß']], now.reading, (reading) => changeLook({ reading })),
    choice('Startansicht', 'ansicht', [['station', 'Station'], ['gehirn', 'Gehirn'], ['liste', 'Liste']], app.info.state.view, (view) => setView(view)),
    tick('Namen im Bild zeigen', now.names, (names) => changeLook({ names }), 'Betrifft die Namen deiner Bereiche. Ohne sie siehst du nur das Bild, praktisch, wenn jemand mitschaut.'),
    tick('Bewegung', now.motion, (motion) => changeLook({ motion }), 'Aus: Das Bild steht still, Wechsel gehen ohne Kamerafahrt. „Bewegung reduzieren“ in den Systemeinstellungen gilt immer.'),
    tick('Kurze Szenen im Alltag', now.scenes, (scenes) => changeLook({ scenes }), 'Geschieht etwas, siehst du es draußen an der Station: Beim Wochenlauf fliegt der Wartungstrupp aus, eine geänderte Regel wird neu geschmiedet. Ohne Bewegung gibt es auch keine Szenen.'),
    tick('Geräusche', now.sound, (sound) => changeLook({ sound }), 'Leise Klänge zu Ereignissen und Szenen: Triebwerke, Funken, das Summen der Station.'),
    tick('Vorlesen', now.voice, (voice) => changeLook({ voice }), 'Der Lotse spricht seine Texte auf der großen Reise und in den Ereignissen selbst, mit einer KI-Stimme. Alles liegt fertig in der App, ins Internet geht dafür nichts.'));
  return {};
}

// --- KI --------------------------------------------------------------------------------------------------------------------------------
const MODELS = {
  claude: { ask: 'model_ask', care: 'model_care', list: [['', 'Wie in Claude Code eingestellt'], ['haiku', 'Haiku'], ['sonnet', 'Sonnet'], ['opus', 'Opus'], ['fable', 'Fable']] },
  chatgpt: { ask: 'gpt_ask', care: 'gpt_care', list: [['', 'Vorgabe von OpenAI'], ['gpt-6-luna', 'GPT-6 Luna, schnell und sparsam'], ['gpt-6.2-sol', 'GPT-6.2 Sol, für jeden Tag'], ['gpt-6.3-astra', 'GPT-6.3 Astra, am gründlichsten']] },
};

function aiPart(box, { alive }) {
  const more = h('div'), checks = {}; // checks: sieht für eine KI noch einmal nach
  let turn = 0; // zählt mit, wie oft neu gezeichnet wurde: Was für das vorige Bild gefragt wurde, gilt nicht mehr
  const save = async (changes) => {
    app.info.settings = await api('PUT', '/api/settings', changes);
  };
  const point = (good, title, text, extra) => h(good ? 'li' : 'li.offen', icon(good ? 'check' : 'open'), h('div', h('b', title), text && h('p.leise', text), extra && h('div.reihe', extra)));

  /** Programm und Anmeldung einer KI, mit allem, was dort zu tun ist. */
  function program(id) {
    const status = h('div'), answer = h('p.leise', { role: 'status' }), mine = turn, here = () => alive() && mine === turn;
    let timer = 0, seen = null; // seen: die Antwort, die gerade dasteht

    /** Der gedrückte Knopf ist nach dem Neuzeichnen weg. Dann geht es mit der Tastatur beim nächsten weiter. */
    const onward = () => document.activeElement === document.body && $('.reihe button', status)?.focus({ preventScroll: true });

    /** Sieht nach, ob Programm und Anmeldung da sind. Lädt noch etwas oder läuft die Anmeldung, schaut es gleich wieder nach. */
    async function check(quiet = false) {
      clearTimeout(timer);
      if (!quiet) {
        seen = null;
        show(status, h('p.leise.arbeitet', 'Einen Moment.'));
      }
      let lost = false;
      const found = await post('/api/ki/check', { ki: id }).catch((error) => ((lost = true), { error: error.message }));
      if (!here()) return;
      if (lost && seen) { // eine Anfrage ging verloren: Was dasteht, gilt weiter, gleich noch einmal
        timer = setTimeout(() => check(true), 2000);
        return;
      }
      for (const known of [app.info.ki, app.info.ki.fragen]) if (known.id === found.id) known.da = found.da;
      if (found.laden && !found.laden.da || found.anmelden?.laeuft) timer = setTimeout(() => check(true), 2000);
      const before = seen, inside = status.contains(document.activeElement);
      seen = found;
      if (JSON.stringify(before) === JSON.stringify(found)) return; // nichts Neues: Der Code zum Anmelden bleibt markiert
      redraw(status, () => show(status, id === 'chatgpt' ? chatgpt(found) : wording(claude, claudeOnNas)(found),
        found.da && found.angemeldet !== false && h('div.reihe', button('Verbindung prüfen', tryOut, { kind: 'still' }))));
      if (inside) onward();
      if (id !== 'chatgpt') return;
      if (found.anmelden?.code && !before?.anmelden?.code) show(answer, 'Der Code ist da.'); // liest auch VoiceOver vor
      else if (before?.anmelden?.laeuft && !found.anmelden?.laeuft) show(answer, found.angemeldet && 'Du bist bei ChatGPT angemeldet.');
    }

    const again = () => check().then(onward);
    checks[id] = check;

    async function tryOut() {
      show(answer, `${nameOf(id)} bekommt eine winzige Frage.`);
      const said = await post('/api/ki/try', { ki: id }).then(() => `${nameOf(id)} hat geantwortet. Alles in Ordnung.`, (problem) => problem.message);
      show(answer, said);
    }

    // --- ChatGPT: Das Programm lädt die App selbst, angemeldet wird im Browser
    function chatgpt({ da, version, laden: loading, angemeldet: signedIn, anmelden: login, error }) {
      if (!da) return [h('p', { class: loading?.anteil == null ? 'hinweis' : 'leise arbeitet' }, loading?.anteil == null ? error : `Codex wird geladen, ${loading.anteil} Prozent. Das ist nur beim ersten Mal nötig.`)];
      const start = async (code) => {
        show(answer);
        await post('/api/ki/login', { code });
        await check(true);
        onward();
      };
      const stop = button('Abbrechen', async () => {
        await api('DELETE', '/api/ki/login');
        show(answer);
        await check(true);
        onward();
      }, { kind: 'text' });
      const ready = point(true, 'Codex liegt bereit', `Version ${version}`);
      if (login?.laeuft) {
        return [h('ul.pruef', ready), login.code ? [h('ol.anleitung',
          h('li', 'Öffne diese Seite von OpenAI und melde dich mit deinem ChatGPT-Konto an: ', h('a', { href: login.link, target: '_blank', rel: 'noopener' }, login.link)),
          h('li', 'Gib dort diesen Code ein: ', h('code.code', login.code), ' ', button('Kopieren', () => copy(login.code), { kind: 'text' })),
          h('li', 'Komm hierher zurück. Sternbasis merkt von selbst, wenn du fertig bist.')),
        h('p.leise', 'Gib den Code nur auf der Seite von OpenAI ein und schick ihn niemandem. Nimmt sie ihn nicht an, erlaube in den Sicherheitseinstellungen von ChatGPT erst die Anmeldung mit Gerätecode.')]
          : login.link ? h('p', 'Im Browser öffnet sich eine Seite von OpenAI. Melde dich dort mit deinem ChatGPT-Konto an und komm dann hierher zurück. Hat sich nichts geöffnet, ', h('a', { href: login.link, target: '_blank', rel: 'noopener' }, 'öffne sie hier'), '.')
            : h('p.leise.arbeitet', 'OpenAI wird gefragt.'), h('div.reihe', stop)];
      }
      return [h('ul.pruef', ready, signedIn === false
        ? point(false, 'Nicht angemeldet', 'Du meldest dich auf der Seite von OpenAI an. Dein Passwort sieht Sternbasis nie.', [button('Bei ChatGPT anmelden', () => start(false)), wording(button('Mit einem Code anmelden', () => start(true), { kind: 'still' }), null)])
        : signedIn && point(true, 'Angemeldet', 'Sternbasis nutzt dein Abo. Ein API-Schlüssel ist nicht nötig.', button('Abmelden', async () => {
          await post('/api/ki/logout');
          show(answer);
          await check(true);
          onward();
        }, { kind: 'text' }))), login?.fehler && h('p.hinweis', { role: 'alert' }, login.fehler)];
    }

    // --- Claude: Am Mac gilt die Anmeldung von Claude Code, auf der NAS ein Schlüssel aus der Datei .env
    function claude({ da, version, path, angemeldet: signedIn, error }) {
      if (!da) {
        return [h('p.hinweis', app.info.settings.claude_path ? error : 'Claude Code wurde auf diesem Mac nicht gefunden.'), h('ol.anleitung',
          h('li', 'Installiere Claude Code nach der Anleitung von Anthropic auf claude.com/claude-code.'),
          h('li', 'Öffne das Terminal, gib ', h('code', 'claude'), ' ein und melde dich mit deinem Abo an.'),
          h('li', 'Klick hier auf „Noch einmal suchen“.')), h('div.reihe', button('Noch einmal suchen', again, { kind: 'still' }))];
      }
      return h('ul.pruef', point(true, 'Gefunden', [version, path].filter(Boolean).join(', ')), signedIn === false
        ? point(false, 'Nicht angemeldet', 'Öffne das Terminal, gib „claude /login“ ein und melde dich mit deinem Abo an.', [button('Befehl kopieren', () => copy('claude /login'), { kind: 'still' }), button('Noch einmal suchen', again, { kind: 'still' })])
        : signedIn && point(true, 'Angemeldet', 'Sternbasis nutzt dein Abo. Ein API-Schlüssel ist nicht nötig.'));
    }

    function claudeOnNas({ da, version, schluessel: key, laden: loading, error }) {
      if (!da) return h('p', { class: loading?.anteil == null ? 'hinweis' : 'leise arbeitet' }, loading?.anteil == null ? error : `Claude Code wird geladen, ${loading.anteil} Prozent. Das ist nur beim ersten Mal nötig.`);
      return [h('ul.pruef', point(true, 'Gefunden', `Version ${version}`),
        key.da ? point(!key.bald, key.bald ? 'Der Schlüssel läuft bald ab' : 'Schlüssel ist eingetragen', `Eingetragen am ${longDate(dayOf(key.seit))}, er gilt etwa bis ${longDate(dayOf(key.bis))}.`) : point(false, 'Der Schlüssel fehlt')),
      (key.bald || !key.da) && h('ol.anleitung', h('li', 'Öffne auf dem Mac das Terminal, gib ', h('code', 'claude setup-token'), ' ein und melde dich an.'),
        h('li', 'Trag den Schlüssel auf der NAS in die Datei .env ein, hinter ', h('code', 'CLAUDE_CODE_OAUTH_TOKEN='), '. Schick ihn nie in einen Chat.'),
        h('li', 'Gib dort im Ordner mit der Datei ', h('code', 'compose.yml'), ' ein: ', h('code', 'docker compose up -d'), '. Ein einfacher Neustart liest die Datei .env nicht neu.'))];
    }

    check();
    return [status, answer];
  }

  // --- Wer macht was?
  const BOTH = 'beide', ONE = [['claude', 'Claude'], ['chatgpt', 'ChatGPT']], IDS = ONE.map(([id]) => id);

  const now = () => (app.info.ki.beide ? BOTH : app.info.ki.id);
  const both = () => 'ki_ask' in app.info.settings; // auf der NAS läuft vielleicht noch 1.4.0
  let before = null; // wie es aufgeteilt war, bevor jemand die Auswahl anfasste
  const remember = () => { before = { ki: app.info.ki.id, ki_ask: app.info.ki.fragen.id }; };

  /** Umstellen. Danach sagt der Kern, wer jetzt was tut. Geht nur diese Antwort verloren, ist trotzdem umgestellt, und der nächste Puls holt sie nach. */
  async function assign(changes) {
    await save(changes);
    await loadInfo().then(() => { drawn = state(); }, () => {});
  }

  async function choose(id) {
    await assign(id === BOTH ? before : { ki: id, ...(both() && { ki_ask: '' }) }); // bei „Beide“ macht erst einmal alles, wer es bisher machte
    details();
  }

  function details() {
    turn += 1;
    const { settings, ki } = app.info, active = ki.beide ? IDS : [ki.id];
    const models = (id, first = 'Für') => [select(`${first} Fragen`, MODELS[id].list, settings[MODELS[id].ask], (model) => save({ [MODELS[id].ask]: model })),
      select(`${first} Wochenlauf, Neues und Korrekturen`, MODELS[id].list, settings[MODELS[id].care], (model) => save({ [MODELS[id].care]: model }))];
    const guarded = 'Geschrieben wird nur im Ordner wiki. Originale und Regeln bleiben gesperrt.', smaller = h('p.leise', 'Kleinere Modelle antworten schneller und verbrauchen weniger von deinem Abo.');
    show(more, ki.beide ? [choice('Wer beantwortet deine Fragen?', 'ki-fragen', ONE, ki.fragen.id, (id) => assign({ ki_ask: id })),
      choice('Wer macht den Wochenlauf, Neues und Korrekturen?', 'ki-pflege', ONE, ki.id, (id) => assign({ ki: id })),
      h('p.leise', 'Ist das Kontingent der einen aufgebraucht, kann die andere einspringen. Sternbasis fragt dich jedes Mal vorher, denn deine Seiten gehen dann auch an den anderen Anbieter.'),
      h('p', `Alles mit KI läuft auf ${wording('deinem Mac', 'deiner NAS')} und zählt zu deinen beiden Abos. ${guarded}`),
      IDS.map((id) => [h('h2', nameOf(id)), program(id), models(id, 'Modell für')]), smaller]
      : [h('p', `Alles mit KI läuft über ${{ claude: 'Claude Code', chatgpt: 'Codex, das Programm von OpenAI für den Rechner' }[ki.id]}, auf ${wording('deinem Mac', 'deiner NAS')}, und zählt zu deinem ${ai()}-Abo. ${guarded}`),
        program(ki.id), h('h2', 'Modell'), smaller, models(ki.id)],
    h('h2', 'Läufe'),
    field('Höchstens so viele Minuten je Lauf', String(settings.run_minutes), (minutes) => save({ run_minutes: Number(minutes) }), { type: 'number', min: '5', max: '120', below: 'Danach bricht die App ab. So bleibt der Verbrauch überschaubar.' }),
    tick('Mitteilung, wenn ein Lauf fertig ist', settings.notify, (on) => save({ notify: on })),
    active.includes('claude') && wording(h('details', h('summary', 'Claude Code liegt an einem besonderen Ort'),
      field('Vollständiger Pfad zum Programm', settings.claude_path, (path) => save({ claude_path: path }).then(() => void checks.claude()), { placeholder: 'Leer lassen, dann sucht Sternbasis selbst', spellcheck: 'false' })), null));
  }

  function draw() {
    drawn = state();
    const main = choice('Wer arbeitet in deinem Brain?', 'ki', both() ? [...ONE, [BOTH, 'Beide']] : ONE, now(), choose);
    main.addEventListener('pointerdown', remember);
    main.addEventListener('focusin', (e) => main.contains(e.relatedTarget) || remember());
    show(box, main, h('p.leise', 'Umstellen kannst du jederzeit. Ein Lauf, der gerade arbeitet, wird noch zu Ende gebracht.', both() && ' „Beide“ passt, wenn du beide Abos hast.'), more);
    details();
  }

  const state = () => [now(), app.info.ki.id, app.info.ki.fragen.id].join();
  let drawn = '';
  remember();
  draw();
  const update = gently(box, draw);
  return { changed: () => state() !== drawn && update() }; // anderswo umgestellt
}

// --- Sicherungen -------------------------------------------------------------------------------------------------------------------------
async function backups(box, { rest: id, alive }) {
  if (!app.vault) return show(box, h('p', 'Noch ist kein Ordner eingebunden.')) && {};
  if (id) return backup(box, id, alive);

  async function draw() {
    const { keep, backups: list, papierkorb: trash } = await get(inVault('backups'));
    if (!alive()) return;
    show(box, h('p', `Vor jedem Lauf und vor jeder Änderung sichert Sternbasis die Seiten auf ${wording('diesem Mac', 'der NAS')}. Hier holst du einen alten Stand zurück.`), whichFolder(draw),
      list.length ? h('ul.liste', list.map((b) => h('li', h('a.treffer', { href: `#/einstellungen/sicherungen/${b.id}` }, h('b', upperFirst(moment(b.created))), h('span', plural(b.count, 'Datei', 'Dateien')), b.reason && h('p', upperFirst(b.reason))))))
        : h('p.leise', 'Noch keine Sicherung.'),
      h('div.reihe', button('Jetzt sichern', () => make(false)), wording(button('Im Finder zeigen', () => post(inVault('backups/folder')), { kind: 'still' }), null)),
      field('So viele Sicherungen behalten', String(keep), async (text) => {
        await api('PATCH', vaultUrl(app.vault.id), { backup_keep: Number(text) });
        notify('Gespeichert.');
      }, { type: 'number', min: '3', max: '50', below: 'Ältere fallen weg. Einzelne gesicherte Seiten zählen nicht mit.' }),
      trash && [h('h2', 'Papierkorb'), h('p', trash.dateien ? `${plural(trash.dateien, 'Datei', 'Dateien')}, ${bytes(trash.groesse)}. ` : 'Der Papierkorb ist leer. ', 'Er liegt auf der NAS im Ordner ', h('code', trash.ort), '. Er leert sich nie von selbst, das machst du im Finder oder in der Dateiverwaltung der NAS.')]);
  }

  async function make(force) {
    const made = await post(inVault('backups'), { force });
    if (made.ask) {
      if (await ask('Trotzdem sichern?', `Der Ordner ist mit ${plural(made.count, 'Datei', 'Dateien')} und ${bytes(made.size)} sehr groß.`, 'Sichern')) await make(true);
      return;
    }
    notify(`Gesichert: ${plural(made.count, 'Datei', 'Dateien')}, ${bytes(made.size)}.`);
    play('beiboot');
    await draw();
  }

  await draw();
  return {};
}

async function backup(box, id, alive) {
  async function draw() {
    const { created, reason, changed, missing, new: fresh, same } = await get(inVault(`backups/${id}`));
    if (!alive()) return;
    const wanted = [...changed, ...missing.map((path) => (typeof path === 'string' ? { path, fp: null } : path))];
    const row = (file, label) => h('li', h('details', { ontoggle: (e) => e.target.open && load(e.target, file.path) }, h('summary', file.path, h('span', label)), h('div.vergleichen')),
      button('Zurückholen', () => restore([file]), { kind: 'text' }));
    show(box, h('a.weg', { href: '#/einstellungen/sicherungen' }, 'Alle Sicherungen'), h('h2', upperFirst(moment(created))), reason && h('p.leise', upperFirst(reason)),
      h('p', wanted.length ? `Verglichen mit heute: ${listed([changed.length && plural(changed.length, 'Datei ist anders', 'Dateien sind anders'), missing.length && plural(missing.length, 'Datei fehlt', 'Dateien fehlen'), `${plural(same, 'ist gleich', 'sind gleich')}`].filter(Boolean))}.` : 'Alles ist noch genau wie damals.'),
      wanted.length > 0 && h('ul.funde.dateien', changed.map((file) => row(file, 'geändert')), missing.map((file) => row(typeof file === 'string' ? { path: file, fp: null } : file, 'fehlt heute'))),
      fresh.length > 0 && h('p.leise', `${plural(fresh.length, 'Datei kam', 'Dateien kamen')} seitdem dazu und ${fresh.length === 1 ? 'bleibt' : 'bleiben'}.`),
      wanted.length > 1 && h('div.reihe', button('Alles zurückholen', () => restore(wanted), { kind: 'warnt' })));
  }

  async function load(details, path) {
    const place = details.lastChild;
    if (place.childNodes.length) return;
    try {
      const { lines, too_large: large } = await get(inVault(`backups/${id}/diff`, { path }));
      show(place, large ? h('p.leise', 'Zu groß für einen Vergleich.') : lines.length ? diffView(lines) : h('p.leise', 'Kein Text, den man vergleichen kann.'));
    } catch (error) {
      show(place, h('p.leise', error.message));
    }
  }

  async function restore(files) {
    if (files.length > 1 && !(await ask('Alles zurückholen?', `${plural(files.length, 'Datei bekommt', 'Dateien bekommen')} wieder den Stand dieser Sicherung. Der heutige Stand wird vorher gesichert.`, 'Zurückholen'))) return;
    const { results } = await post(inVault(`backups/${id}/restore`), { files: Object.fromEntries(files.map((f) => [f.path, f.fp])) });
    const bad = results.filter((r) => r.status !== 'ok');
    notify(bad.length ? `${bad[0].path}: ${bad[0].message}` : files.length === 1 ? 'Zurückgeholt.' : `${plural(results.length, 'Datei', 'Dateien')} zurückgeholt.`);
    await draw();
  }

  await draw();
  return {};
}

// --- iPhone und iPad --------------------------------------------------------------------------------------------------------------------------
function qrCode(rows) {
  const n = rows.length, svg = svgNode('svg', { viewBox: `-4 -4 ${n + 8} ${n + 8}`, class: 'qr', role: 'img', 'aria-label': 'QR-Code zum Koppeln', 'shape-rendering': 'crispEdges' });
  const dark = rows.flatMap((row, y) => [...row].map((x, i) => (Number(x) ? `M${i} ${y}h1v1h-1z` : ''))).join('');
  svg.append(svgNode('rect', { x: -4, y: -4, width: n + 8, height: n + 8, fill: '#fff' }), svgNode('path', { d: dark, fill: '#000' }));
  return svg;
}

const rowsOfBrains = () => app.info.vaults.flatMap((vault) => vault.brains.map((brain) => ({ vault: vault.id, brain: brain.id, whole: brain.kind !== 'brain',
  name: brain.kind !== 'brain' ? `Ganzer Ordner ${vault.name}` : app.info.vaults.length > 1 ? `${brain.name} in ${vault.name}` : brain.name })));

/** Ein Brain umfasst alles, was in seinem Ordner liegt, auch ein weiteres Brain (wie brains.within im Kern). */
const includes = ([vault, brain], row) => vault === row.vault && (brain === '' || brain === '*' || brain === row.brain || row.brain.startsWith(`${brain}/`));

/** Häkchen für die Brains, die ein Gerät sehen darf. Was ein anderes Häkchen schon umfasst, ist mit an. */
function brainTicks(chosen, changed) {
  const rows = rowsOfBrains();
  for (const row of rows) {
    row.input = h('input', { type: 'checkbox', onchange: () => {
      chosen = chosen.filter(([vault, brain]) => vault !== row.vault || brain !== row.brain);
      if (row.input.checked) chosen = [...chosen.filter(([vault, brain]) => !includes([row.vault, row.brain], { vault, brain })), [row.vault, row.brain]];
      draw();
      changed(chosen);
    } });
  }
  function draw() {
    for (const row of rows) {
      row.input.disabled = chosen.some((c) => (c[0] !== row.vault || c[1] !== row.brain) && includes(c, row));
      row.input.checked = row.input.disabled || chosen.some((c) => includes(c, row));
    }
  }
  draw();
  return h('fieldset.brainwahl', h('legend', 'Was darf das Gerät sehen?'), rows.map((row) => h('label.schalter', row.input, h('span', row.name, row.whole && h('small', 'Alles darin, auch Seiten außerhalb der Brains.')))));
}

function seenBy(device) {
  if (!device.brains) return 'sieht alle Brains';
  const names = rowsOfBrains().filter((row) => device.brains.some((c) => c[0] === row.vault && c[1] === row.brain)).map((row) => row.name);
  return names.length ? `sieht ${names.join(', ')}` : 'sieht kein Brain';
}

async function devices(box, { alive }) {
  let state = await get('/api/devices'), code = null, byAddress = false, timer = 0, picking = null; // picking: null, 'neu' oder die Kennung eines Geräts

  async function turn(on, port) {
    state = await api('PUT', '/api/devices', { an: on, port });
    code = picking = null;
    draw();
  }

  async function newCode(brains) {
    const known = new Set(state.geraete.map((d) => d.id));
    code = await post('/api/devices/code', { brains });
    picking = null;
    draw();
    clearInterval(timer);
    timer = setInterval(async () => { // wartet, bis sich ein Gerät gemeldet hat
      if (!alive() || !code || new Date(code.bis) < new Date()) return clearInterval(timer);
      const next = await get('/api/devices').catch(() => state), added = next.geraete.find((d) => !known.has(d.id));
      if (!added || !alive()) return;
      clearInterval(timer);
      state = next;
      code = null;
      draw();
      notify(`${added.name} ist gekoppelt.`);
    }, 2000);
  }

  const pick = (what) => () => {
    picking = what;
    draw();
  };

  /** Vor dem Code: Das Gerät bekommt nur, was hier angehakt ist. */
  function newDevice() {
    let chosen = [];
    const go = button('Code zeigen', () => newCode(chosen));
    go.disabled = true;
    return h('section', brainTicks(chosen, (now) => {
      chosen = now;
      go.disabled = !now.length;
    }), h('p.leise', 'Alles andere bleibt auf dem Gerät unsichtbar, auch in der Suche und in Verweisen. Du kannst das später ändern.'), h('div.reihe', go, button('Abbrechen', pick(null), { kind: 'text' })));
  }

  function changeDevice(device) {
    let chosen = device.brains ?? rowsOfBrains().map((row) => [row.vault, row.brain]);
    return h('section', brainTicks(chosen, (now) => { chosen = now; }), h('div.reihe', button('Speichern', async () => {
      state = await api('PUT', `/api/devices/${device.id}`, { brains: chosen });
      picking = null;
      draw();
      notify(`Gespeichert. „${device.name}“ ${seenBy({ brains: chosen })}.`);
    }), button('Abbrechen', pick(null), { kind: 'text' })));
  }

  function codeView() {
    const url = byAddress ? code.url_ip : code.url, rows = byAddress ? code.rows_ip : code.rows;
    return h('section.koppeln', qrCode(rows), h('div', h('ol.anleitung', h('li', 'Verbinde das iPhone oder iPad mit deinem WLAN zu Hause.'), h('li', 'Öffne dort die Kamera und halte sie auf den Code.'), h('li', 'Tippe auf den Link und dann auf „Koppeln“.')),
      h('p.leise', 'Oder in Safari eintippen: ', h('code', url.split('/#')[0]), ', Code ', h('code', code.code), `. Er gilt bis ${moment(code.bis).split(', ').at(-1)}.`),
      code.url_ip && h('div.reihe', button(byAddress ? wording('Mit dem Namen des Macs versuchen', 'Mit dem Namen der NAS versuchen') : 'Seite wird nicht gefunden?', () => {
        byAddress = !byAddress;
        draw();
      }, { kind: 'text' }))));
  }

  function draw() {
    show(box, h('p', wording('Dein Mac', 'Deine NAS'), ' stellt das Brain im Heimnetz bereit. Auf dem iPhone oder iPad öffnest du es in Safari: ansehen, lesen, suchen, fragen und Zeitreise. Ändern geht dort nicht.'),
      tick('Zugang für iPhone und iPad', state.an, (on) => turn(on), wording('Nur gekoppelte Geräte kommen hinein. Sie sind mit diesem Mac verbunden, er muss an sein und Sternbasis laufen. Schaltest du später auf eine NAS um, koppelst du sie neu.', 'Nur gekoppelte Geräte kommen hinein. Dein Mac darf dabei aus sein, denn sie sind mit der NAS verbunden.')),
      state.fehler && h('p.hinweis', state.fehler),
      state.laeuft && (code ? codeView() : picking === 'neu' ? newDevice() : h('div.reihe', button('Gerät koppeln', pick('neu')))),
      state.geraete.length > 0 && [h('h2', 'Gekoppelte Geräte'), h('ul.funde', state.geraete.map((d) => [h('li', h('span', d.name, h('small', `${seenBy(d)}, zuletzt da ${moment(d.zuletzt || d.seit)}`)),
        button('Auswahl ändern', pick(d.id), { kind: 'text' }), button('Sperren', async () => {
          if (!(await ask(`„${d.name}“ sperren?`, 'Das Gerät kommt dann nicht mehr hinein, bis du es neu koppelst.', 'Sperren'))) return;
          state = await api('DELETE', `/api/devices/${d.id}`);
          draw();
        }, { kind: 'text' })), picking === d.id && h('li', changeDevice(d))]))],
      h('details', h('summary', 'Gut zu wissen'), h('p', 'Im Heimnetz geht die Verbindung ohne Verschlüsselung (http). Safari weist vielleicht darauf hin. Unterwegs nimm dein VPN, dann ist auch der Weg dazwischen geschützt.'),
        wording([h('p', 'Fragt der Mac, ob „python3.13“ oder Sternbasis eingehende Verbindungen annehmen darf, wähl „Erlauben“. So heißt der Kern der App.'),
          field('Anschluss (Port)', String(state.port), (port) => turn(state.an, Number(port)), { type: 'number', min: '1024', max: '65535' })], null)));
  }

  if (alive()) draw();
  return { leave: () => clearInterval(timer) };
}

// --- NAS -------------------------------------------------------------------------------------------------------------------------------
const PAIR = 'docker exec the-brain python3 -m thebrain koppeln';

async function nas(box, { alive }) {
  const state = await get('/api/nas');
  if (!alive()) return {};

  /** Umgeschaltet wird beim nächsten Start des Kerns. */
  function restart(text) {
    show(box, h('p', text), shell ? h('p.leise.arbeitet', 'Sternbasis startet neu.') : h('p', 'Beende Sternbasis und öffne sie wieder.'));
    if (shell) setTimeout(() => tellShell('restart'), 1200);
  }

  async function turn(on) {
    const done = await api('PUT', '/api/nas', { an: on });
    if (!on && !done.nas_ruht) await ask('Halte den Container auf der NAS an', 'Die NAS war nicht zu erreichen. Der Mac sagt ihr Bescheid, sobald sie wieder da ist. Ist er dann aus, startet der Container den Wochenlauf ein zweites Mal.', 'Verstanden');
    restart(on ? 'Ab jetzt arbeitet Sternbasis auf der NAS.' : 'Ab jetzt arbeitet Sternbasis wieder auf diesem Mac. Der Wochenlauf zählt ab heute neu.');
  }

  function pairing() {
    const line = h('textarea.eingabe', { rows: '3', spellcheck: 'false', placeholder: 'brain-nas:…' });
    const pair = async () => {
      const done = await post('/api/nas/pair', { zeile: line.value });
      if (done.an) return restart('Der Mac ist gekoppelt. Ab jetzt arbeitet Sternbasis auf der NAS.');
      notify('Gekoppelt. Auf der NAS ist noch kein Ordner eingetragen. Zieh zuerst die App-Daten um, oder schalte um und binde die Ordner danach neu ein.');
      return nas(box, { alive });
    };
    return h('div', h('p', 'Gib auf der NAS diesen Befehl ein und kopier die Zeile, die er ausgibt, hierher:'), h('pre', h('code', PAIR)), h('div.reihe', button('Befehl kopieren', () => copy(PAIR), { kind: 'still' })),
      h('label.feld', h('span', 'Zeile aus dem Container'), line, h('small', 'Sie beginnt mit „brain-nas:“, gilt einmal und zehn Minuten.')),
    h('div.reihe', button('Koppeln', pair)));
  }

  const intro = h('p', 'Sternbasis kann dauerhaft auf deiner NAS laufen. Dann gehen iPhone, iPad und der Wochenlauf auch, wenn der Mac aus ist. Wie du die NAS einrichtest, steht in der ', h('a', { href: '#/hilfe/nas' }, 'Hilfe'), '.');
  if (!state.gekoppelt) {
    show(box, h('ul.pruef', h('li.offen', icon('open'), h('div', h('b', 'Gerade arbeitet Sternbasis auf diesem Mac'), h('p.leise', 'Dieser Mac ist noch nicht mit der NAS gekoppelt. Dass deine Ordner auf der NAS liegen, reicht dafür nicht.')))),
      intro, h('h2', 'Diesen Mac koppeln'), pairing(), h('p.leise', 'iPhone und iPad koppelst du nach dem Umschalten neu.'));
  }
  else if (!state.an) {
    show(box, intro, h('p', `Dieser Mac ist mit der NAS unter ${state.host} gekoppelt, arbeitet aber selbst.`),
      h('div.reihe', button('Auf die NAS umschalten', () => turn(true))), h('details', h('summary', 'Neu koppeln'), pairing()));
  } else {
    const same = state.version === state.nas_version;
    show(box, h('ul.pruef',
      h(state.erreichbar ? 'li' : 'li.offen', icon(state.erreichbar ? 'check' : 'open'), h('div', h('b', state.erreichbar ? 'Sternbasis läuft auf der NAS' : state.grund ? 'Die NAS lässt diesen Mac nicht herein' : 'Die NAS ist nicht erreichbar'),
        h('p.leise', state.erreichbar ? `Verschlüsselt verbunden mit ${state.host}.` : state.grund ? `${state.grund} Bis dahin zeigt der Mac seinen letzten Stand.` : `Unter ${state.host} antwortet niemand. Läuft der Container, und bist du zu Hause oder im VPN? Bis dahin zeigt der Mac seinen letzten Stand.`))),
      state.erreichbar && h(same ? 'li' : 'li.offen', icon(same ? 'check' : 'open'), h('div', h('b', same ? `Beide auf Version ${state.version}` : 'Zwei verschiedene Versionen'),
        !same && h('p.leise', `Auf dem Mac ${state.version}, auf der NAS ${state.nas_version}. ${state.nas_alt ? 'Erneuere jetzt die NAS.' : 'Erneuere jetzt die Mac-App.'}`)))),
    state.erreichbar && state.nas_alt && nasCommands(state.version),
    state.ruht && h('div', h('p.hinweis', 'Auf der NAS startet gerade nichts von allein, auch nicht der Wochenlauf. Ein Mac hat sie zur Ruhe geschickt, weil er wieder selbst arbeitet.'),
      h('div.reihe', button('Wieder von allein arbeiten lassen', async () => {
        await api('PUT', '/api/nas', { an: true });
        app.info.ruht = false;
        return nas(box, { alive });
      }))),
    h('div.reihe', button('Wieder auf diesem Mac arbeiten', async () => {
      if (await ask('Zurück auf den Mac?', 'Sternbasis arbeitet dann wieder nur, wenn der Mac an ist. Deine Seiten bleiben, wie sie sind. Fragen, Einstellungen und Sicherungen von der NAS bleiben dort.', 'Umschalten')) await turn(false);
    }, { kind: 'still' })), h('details', { open: Boolean(state.grund) }, h('summary', 'Neu koppeln'), h('p', 'Nur nötig, wenn du die NAS neu eingerichtet oder diesen Mac dort abgemeldet hast.'), pairing()));
  }
  return {};
}

// --- Skills und MCP-Server -----------------------------------------------------------------------------------------------------------------------------
async function skills(box, { alive }) {
  if (!app.vault) return show(box, h('p', 'Noch ist kein Ordner eingebunden.')) && {};
  const { ki } = app.info, active = ki.beide ? ['claude', 'chatgpt'] : [ki.id], of = (id) => (ki.beide ? ` von ${nameOf(id)}` : '');
  const lists = await Promise.all(active.map((id) => get(`/api/skills?v=${encodeURIComponent(app.vault.id)}&ki=${id}`)));
  if (!alive()) return {};
  const group = (title, list, empty) => [h('h2', title), list.length ? h('ul.skills', list.map((s) => h('li', h('b', s.name), h('span', s.origin), s.desc && h('p', s.desc)))) : h('p.leise', empty)];
  show(box, h('p', `Was ${active.map(nameOf).join(' und ')} auf deinem Mac zur Verfügung steht. Sternbasis zeigt es nur an, geändert wird es ${ki.beide ? 'dort' : `in ${ai()}`}.`),
    lists.map((all, i) => [group(`Skills${of(active[i])}`, all.filter((s) => s.kind === 'skill'), 'Keine Skills gefunden.'),
      group(`MCP-Server${of(active[i])}`, all.filter((s) => s.kind === 'mcp'), 'Keine MCP-Server gefunden.')]));
  return {};
}

// --- App ---------------------------------------------------------------------------------------------------------------------------------------------------
/** Auf der NAS holt niemand von selbst eine neue Version: Was dort zu tippen ist, steht fertig da. */
const updateNas = (version) => h('div', h('p', 'Erneuere zuerst die Mac-App, dann die NAS.'), nasCommands(version));

const nasCommands = (version) => h('div', h('p', 'Auf der NAS im Ordner mit der Datei ', h('code', 'compose.yml'), ':'),
  h('pre', h('code', `sed -i 's/^VERSION=.*/VERSION=${version}/' .env\ndocker compose pull && docker compose up -d`)),
  h('p.leise', 'Vor dem ersten Start sichert die NAS ihre App-Daten. Wie du zur vorigen Version zurückkommst, steht in der Anleitung.'));

async function about(box, { alive }) {
  const line = h('div.leise');

  async function news(work = get('/api/update')) {
    const update = await work;
    if (!alive()) return;
    show(line, !update.enabled ? 'Die Suche nach neuen Versionen ist aus.' : update.available ? [`Version ${update.version} ist da. `, h('a', { href: update.url, target: '_blank', rel: 'noopener' }, 'Auf GitHub ansehen'), wording(null, updateNas(update.version))] : 'Du hast die neueste Version.');
    show(toggle, tick('Einmal am Tag nach neuen Versionen sehen', update.enabled, (enabled) => news(api('PUT', '/api/update', { enabled })), 'Dabei wird nur GitHub gefragt, nichts über dich verschickt.'));
  }

  const toggle = h('div');
  show(box, h('h2', `Sternbasis ${app.info.version}`), line, toggle, h('div.reihe', h('a.knopf.still', { href: '#/hilfe' }, 'Hilfe'), shell && button('Sternbasis neu starten', async () => {
      if (app.runs.length && app.info.ort !== 'nas' && !(await ask('Trotzdem neu starten?', `${busyAi()} arbeitet gerade. Der Lauf wird dann abgebrochen, und was bis dahin geändert ist, bleibt.`, 'Neu starten'))) return;
      tellShell('restart');
    }, { kind: 'still' })),
    h('p.leise.fuss', 'Freie Software unter der MIT-Lizenz.'));
  news().catch((error) => show(line, error.message));
  return {};
}
