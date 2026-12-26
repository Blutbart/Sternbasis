// Die Stimme des Lotsen, ab Werk aus. Jeder Satz ist eine fertige Aufnahme im Ordner stimme (werkzeuge/stimme), gesprochen von einer KI-Stimme.
// Gesucht wird eine Aufnahme nur über ihren genauen Wortlaut. Ändert sich ein Text, bleibt der Satz stumm, statt etwas Falsches zu sagen.
import { openAudio } from './ton.js';

const LOUD = 0.9, AHEAD = 3; // so viele Sätze liegen schon bereit, bevor sie dran sind
const SLOWEST = 0.5, FADING = 0.2; // so langsam darf das Bild höchstens werden, und so viel vom Nachhall darf in die Pause danach klingen

let book = null; // Wortlaut → [Datei, Sekunden]
const load = () => (book ??= fetch('/static/stimme/stimme.json').then((answer) => {
  if (!answer.ok) throw new Error('Die Stimme des Lotsen fehlt.');
  return answer.json();
}).catch((error) => {
  book = null;
  throw error;
}));

/** Welcher Satz zur Sekunde t dran ist, -1: keiner */
export const turnAt = (lines, t) => lines.findIndex(([from, to]) => t >= from && t < to);
export const wordsOf = ([, , text, aloud = text]) => aloud;

/** Wie schnell das Bild laufen darf, damit ein Satz zu Ende gesprochen ist, bevor sein Text verschwindet. room: Sekunden im Bild, rest: Sekunden der Aufnahme */
export const paceFor = (room, rest) => (rest <= FADING ? 1 : Math.min(1, Math.max(SLOWEST, room / (rest - FADING))));

/** Macht die Stimme an. null, wenn der Browser keinen Ton hat. complain(Meldung): falls die Aufnahmen fehlen */
export function createVoice(complain) {
  const line = openAudio();
  if (!line) return null;
  const { audio } = line, master = audio.createGain(), ear = audio.createAnalyser(), wave = new Float32Array(1024), ready = new Map();
  master.gain.value = LOUD;
  ear.fftSize = wave.length;
  master.connect(ear).connect(audio.destination);
  let lines = [], names = null, ended = false;
  let turn = -1, said = false, speaking = null, level = 0; // welcher Satz dran ist, ob er schon läuft oder lief, was gerade klingt, wie laut

  load().then((all) => { names = all; }, (error) => { if (!ended) complain(error.message); });

  /** Die Aufnahme zu einem Satz: undefined, solange sie lädt, null, wenn es keine gibt */
  function recording(i) {
    const [name] = names?.[wordsOf(lines[i])] ?? [];
    if (!name) return names ? null : undefined;
    if (!ready.has(name)) {
      ready.set(name, undefined);
      fetch(`/static/stimme/${name}.mp3`).then((answer) => (answer.ok ? answer.arrayBuffer() : Promise.reject(new Error(name)))).then((data) => audio.decodeAudioData(data)).then((sound) => ready.set(name, sound), () => ready.set(name, null));
    }
    return ready.get(name);
  }

  function hush(fade = 0.05) {
    if (!speaking) return;
    const { source, gain } = speaking;
    speaking = null;
    gain.gain.setTargetAtTime(0, audio.currentTime, fade);
    source.stop(audio.currentTime + 6 * fade);
  }
  function speak(sound, from = 0) {
    const source = audio.createBufferSource(), gain = audio.createGain();
    source.buffer = sound;
    source.connect(gain).connect(master);
    source.start(0, from);
    speaking = { source, gain, sound, start: audio.currentTime - from };
  }
  const spent = () => audio.currentTime - speaking.start;
  const rest = () => (speaking ? speaking.sound.duration - spent() : 0);
  let held = null; // angehalten: { sound, from }

  return {
    /** Ein neuer Teil beginnt oder jemand springt: Was gerade klingt, verstummt */
    begin(next = lines) {
      hush();
      lines = next;
      turn = -1;
      held = null;
      said = false;
    },
    /** Vor jedem Bild: t ist die Sekunde im Ereignis. Liefert, wie schnell das Bild weiterlaufen soll */
    follow(t, paused) {
      if (audio.state !== 'running') return 1;
      if (paused) {
        if (speaking) held = { sound: speaking.sound, from: spent() };
        hush(0.02);
        return 1;
      }
      if (held) {
        if (held.from < held.sound.duration) speak(held.sound, held.from);
        held = null;
      }
      if (speaking && rest() <= 0) speaking = null;
      const now = turnAt(lines, t);
      if (now >= 0 && now !== turn) {
        turn = now;
        said = false;
      }
      for (let i = Math.max(0, turn); i < Math.min(lines.length, turn + 1 + AHEAD); i++) recording(i);
      if (now >= 0 && !said) {
        const sound = recording(now);
        if (sound !== undefined) said = true;
        if (sound && lines[now][1] - t >= SLOWEST * sound.duration) { // sonst ist es dafür schon zu spät
          hush();
          speak(sound);
        }
      }
      return now >= 0 && speaking ? paceFor(lines[now][1] - t, rest()) : 1;
    },
    get speaks() { return Boolean(speaking); },
    /** Wie laut es gerade ist, 0 bis 1. Danach leuchtet der Lotse. */
    level() {
      ear.getFloatTimeDomainData(wave);
      const loud = Math.min(1, 5 * Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length));
      return (level += (loud - level) * (loud > level ? 0.5 : 0.2));
    },
    end() {
      ended = true;
      hush();
      line.close(0.5);
    },
  };
}
