// Leise Geräusche zu den Ereignissen, ab Werk aus. Nichts davon ist aufgenommen: Der Browser rechnet alles aus Rauschen und einfachen Tönen.
// Was zu hören ist, folgt dem Bild: Triebwerke in der Nähe rauschen, Lichter klingen, wenn sie ankommen.
const SCALE = [440, 523.25, 587.33, 659.25, 783.99, 880, 1046.5], LOUD = 0.5, BEHIND = 0.4;
const limit = (x) => Math.min(1, Math.max(0, x));
const farFrom = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

/** Wie laut jede Klangfläche ist (0 bis 1). state: was das Ereignis gerade zeigt (schauspiel.js), eye: Ort der Kamera */
export function mixOf(state, eye) {
  let engine = 0;
  for (const { matrix, drive = 0 } of state.ships ?? []) {
    const size = Math.hypot(matrix[0], matrix[1], matrix[2]) * 230;
    engine = Math.max(engine, limit(drive) * Math.sqrt(size) * limit(0.16 / (0.05 + farFrom([matrix[12], matrix[13], matrix[14]], eye))));
  }
  const beam = Math.max(0, ...(state.beams ?? []).map((b) => b.force), ...(state.fans ?? []).map((f) => 0.35 * f.force));
  return { engine: limit(engine), gate: state.gate ? limit(state.gate.open) * limit(1.4 / (0.6 + farFrom(state.gate.p, eye))) : 0, tube: limit(Math.max(0, ...(state.tubes ?? []).map((t) => t.open))),
    beam: limit(beam), guide: limit(state.guide ?? 0) };
}

/** Was in diesem Bild neu geschieht: Lichter, die ankommen, und Funken, die losfliegen. seen merkt sich das vorige Bild. */
export function newsOf(state, seen) {
  const news = [], now = new Map();
  for (const { points, head } of state.trails ?? []) {
    const end = points.at(-1), id = `l${end.map((v) => v.toFixed(3))}`;
    now.set(id, head);
    if (head >= 1 && (seen.get(id) ?? 1) < 1) news.push({ kind: 'light', tone: SCALE[Math.floor(Math.abs(end[0] * 37 + end[1] * 71 + end[2] * 53)) % SCALE.length] });
  }
  for (const { p, age, force } of state.sparks ?? []) {
    const id = `f${p.map((v) => v.toFixed(3))}`;
    now.set(id, Math.min(age, now.get(id) ?? Infinity));
    if (age < 0.2 && age < (seen.get(id) ?? 1)) news.push({ kind: 'spark', force: limit(force) });
  }
  seen.clear();
  for (const entry of now) seen.set(...entry);
  return news.slice(0, 4); // mehr auf einmal wäre nur Lärm
}

/** Ein Anschluss an den Lautsprecher: { audio, close(Sekunden zum Ausklingen) }. null, wenn der Browser keinen Ton hat.
 *  Ohne Berührung schweigt der Browser, und im Hintergrund soll nichts weiterlaufen. */
export function openAudio() {
  const Context = globalThis.AudioContext ?? globalThis.webkitAudioContext;
  if (!Context) return null;
  const audio = new Context(), calls = [[document, 'visibilitychange'], [window, 'pointerdown'], [window, 'keydown']];
  const care = () => { if (document.hidden) audio.suspend().catch(() => {}); else audio.resume().catch(() => {}); };
  for (const [at, type] of calls) at.addEventListener(type, care, true);
  care();
  return {
    audio,
    close(after) {
      for (const [at, type] of calls) at.removeEventListener(type, care, true);
      setTimeout(() => audio.close().catch(() => {}), after * 1000);
    },
  };
}

/** Macht den Ton an. null, wenn der Browser keinen hat. */
export function createSound() {
  const line = openAudio();
  if (!line) return null;
  const { audio } = line, seen = new Map(), layers = {}, master = audio.createGain(), press = audio.createDynamicsCompressor(), floor = audio.createBiquadFilter();
  master.gain.value = 0;
  floor.type = 'highpass'; // ganz tiefes Rumpeln hört niemand, es kostet nur Lautstärke
  floor.frequency.value = 38;
  master.connect(floor).connect(press).connect(audio.destination);

  const long = audio.sampleRate * 4, hiss = audio.createBuffer(1, long, audio.sampleRate), wave = hiss.getChannelData(0);
  let last = 0;
  for (let i = 0; i < long; i++) wave[i] = last = 0.96 * last + 0.24 * (Math.random() * 2 - 1); // dunkles Rauschen
  for (let i = 0; i < 4000; i++) wave[i] = wave[i] * (i / 4000) + wave[long - 4000 + i] * (1 - i / 4000); // damit die Schleife nicht knackt

  const gain = (value, to) => { const g = audio.createGain(); g.gain.value = value; g.connect(to); return g; };
  const noise = (type, frequency, q, to) => {
    const source = audio.createBufferSource(), filter = audio.createBiquadFilter();
    source.buffer = hiss;
    source.loop = true;
    source.loopEnd = (long - 4000) / audio.sampleRate;
    filter.type = type;
    filter.frequency.value = frequency;
    filter.Q.value = q;
    source.connect(filter).connect(to);
    source.start();
    return filter;
  };
  const tone = (frequency, value, to, type = 'sine') => {
    const o = audio.createOscillator();
    o.type = type;
    o.frequency.value = frequency;
    o.connect(gain(value, to));
    o.start();
    return o;
  };
  /** Ein Regler, der langsam schwankt */
  const sway = (parameter, seconds, by) => { const o = audio.createOscillator(); o.frequency.value = 1 / seconds; o.connect(gain(by, parameter)); o.start(); };

  // Das Summen der Station ist immer da
  const hum = gain(0.5, master);
  tone(54, 0.10, hum);
  tone(81.3, 0.035, hum);
  sway(noise('lowpass', 130, 0.4, gain(0.20, hum)).frequency, 13, 40);
  const layer = (name, value) => { const g = gain(0, master); layers[name] = { g, value }; return g; };
  const engine = layer('engine', 0.38), gate = layer('gate', 0.26), tube = layer('tube', 0.22), beam = layer('beam', 0.20), guide = layer('guide', 0.075);
  noise('lowpass', 340, 0.6, engine);
  tone(41, 0.16, engine, 'triangle');
  sway(noise('lowpass', 210, 3, gate).frequency, 5.3, 90);
  tone(32.7, 0.35, gate);
  sway(noise('bandpass', 1300, 5, tube).frequency, 7, 420);
  noise('bandpass', 820, 2.5, beam);
  tone(123.5, 0.22, beam, 'sawtooth');
  [220, 329.63, 493.88, 659.25].forEach((f, i) => { const g = gain(0.28, guide); tone(f, 1, g); tone(f * 1.003, 0.7, g); sway(g.gain, 4.1 + 1.3 * i, 0.16); });

  function once({ kind, tone: frequency, force }) {
    const at = audio.currentTime, g = gain(0, master);
    if (kind === 'light') {
      g.gain.setValueAtTime(0, at);
      g.gain.linearRampToValueAtTime(0.045, at + 0.012);
      g.gain.exponentialRampToValueAtTime(0.0001, at + 1.4);
      for (const [f, v] of [[frequency, 1], [frequency * 2.01, 0.25]]) { const o = tone(f, v, g); o.stop(at + 1.5); }
    } else {
      const source = audio.createBufferSource(), filter = audio.createBiquadFilter();
      source.buffer = hiss;
      filter.type = 'highpass';
      filter.frequency.value = 2600;
      g.gain.setValueAtTime(0.8 * force, at);
      g.gain.exponentialRampToValueAtTime(0.0001, at + 0.16 + 0.25 * force);
      source.connect(filter).connect(g);
      source.start(at, Math.random() * 3, 0.5);
    }
    setTimeout(() => g.disconnect(), 1800);
  }

  return {
    /** Nach jedem Bild. still: angehalten, dann bleibt nur das Summen. low: Gerade spricht jemand, dann treten die Geräusche zurück */
    follow(state, eye, still, low = false) {
      const at = audio.currentTime, mix = mixOf(state, eye);
      master.gain.setTargetAtTime(LOUD * (still ? 0.35 : low ? BEHIND : 1), at, low ? 0.15 : 0.5);
      for (const [name, { g, value }] of Object.entries(layers)) g.gain.setTargetAtTime(still ? 0 : value * mix[name], at, 0.25);
      const news = newsOf(state, seen);
      if (!still) news.forEach(once);
    },
    /** Klingt aus und gibt alles frei */
    end() {
      master.gain.setTargetAtTime(0, audio.currentTime, 0.12);
      line.close(0.7);
    },
  };
}
