// Zeichnet, was in den Ereignissen leuchtet: Strahlen, Funken, Lichtblitze, Leuchtspuren, das Wurmloch, die Kanäle. Was davon wann zu sehen ist,
// steht im Zustand (state), den das Ereignis für jedes Bild neu setzt.
import { EFFECT_SHADERS, TRAIL_POINTS, TUBE } from './effektshader.js';
import { plus, unit } from './film.js';

const ORANGE = [1, 0.3, 0.05];

/** tools: gl, program, buffer aus raum.js. state: Listen beams, sparks, flares, trails, tubes, fans, sheets und dazu gate, jedes darf fehlen */
export function createEffects({ gl, program, buffer }, state) {
  const programs = {}, kept = [], ball = gl.createVertexArray(), empty = gl.createVertexArray(), path = new Float32Array(TRAIL_POINTS * 3);
  const keep = (thing) => { kept.push(thing); return thing; };

  const ACROSS = 128, DOWN = 80, points = [], corners = [];
  for (let j = 0; j <= DOWN; j++) for (let i = 0; i <= ACROSS; i++) {
    const a = (i / ACROSS) * 2 * Math.PI, b = (j / DOWN) * Math.PI;
    points.push(Math.sin(b) * Math.sin(a), Math.cos(b), Math.sin(b) * Math.cos(a));
    if (i < ACROSS && j < DOWN) { const k = j * (ACROSS + 1) + i, l = k + ACROSS + 1; corners.push(k, l, k + 1, k + 1, l, l + 1); }
  }
  gl.bindVertexArray(ball);
  keep(buffer(gl.ARRAY_BUFFER, new Float32Array(points)));
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  keep(buffer(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(corners)));
  gl.bindVertexArray(null);

  /** Programm einschalten, mit allem, was jedes braucht. Übersetzt wird es erst, wenn es das erste Mal vorkommt. */
  function use(name, v, day) {
    const { p, at } = (programs[name] ??= program(EFFECT_SHADERS[name]));
    gl.useProgram(p);
    gl.uniformMatrix4fv(at.uView, false, v.view);
    gl.uniform3fv(at.uEye, v.eye);
    for (const [key, value] of [['uTime', state.time], ['uDay', day], ['uPixel', v.pixel], ['uTurn', v.turn]]) gl.uniform1f(at[key], value);
    gl.uniform3fv(at.uRight, v.right);
    gl.uniform3fv(at.uUp, v.up);
    gl.uniform3f(at.uLens, v.focus ?? 1, v.blur ?? 0, v.most ?? 0);
    return at;
  }
  const sphere = () => {
    gl.bindVertexArray(ball);
    gl.drawElements(gl.TRIANGLES, corners.length, gl.UNSIGNED_SHORT, 0);
    gl.bindVertexArray(null);
  };
  const strip = (count = 4) => gl.drawArrays(gl.TRIANGLE_STRIP, 0, count);
  const some = (list) => list?.length > 0;

  function portal(at, { p, axis, size, open, cross }) {
    gl.uniform3fv(at.uAt, p);
    gl.uniform3fv(at.uAxis, axis);
    gl.uniform1f(at.uSize, size);
    gl.uniform1f(at.uOpen, open);
    gl.uniform4fv(at.uCross, cross ?? [0, 0, 0, 0]);
  }

  /** Kanäle: { p: Mündung, axis: Richtung hinaus, size: Halbmesser, long, open, inside: Kamera darin, seed, color } */
  function channels(v, day) {
    const at = use('tube', v, day);
    gl.bindVertexArray(empty);
    for (const { p, axis, size, long, open, inside = 0, seed = 0, color } of state.tubes) {
      gl.uniform3fv(at.uAt, p);
      gl.uniform3fv(at.uAxis, axis);
      gl.uniform3fv(at.uColor, color);
      gl.uniform2f(at.uInside, inside, seed);
      for (let shell = 0; shell < TUBE.shells; shell++) { // von außen nach innen
        gl.uniform4f(at.uForm, size, long, open, shell);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * TUBE.around + 2, TUBE.along);
      }
    }
    gl.bindVertexArray(null);
  }

  /** Licht vor der Szene. Es liegt über der Tiefenschärfe und rechnet seine Unschärfe selbst. */
  function lights(v, day) {
    gl.bindVertexArray(empty);
    if (some(state.trails)) {
      const at = use('trail', v, day);
      for (const [test, gain] of [[gl.GREATER, 0.7], [gl.LEQUAL, 1]]) { // in der Station scheint es durch die Wände, nur schwächer
        gl.depthFunc(test);
        for (const { points: way, head, tail = 0.2, wide = 0.0022, force, color } of state.trails) {
          way.forEach((p, i) => path.set(p, i * 3));
          gl.uniform3fv(at.uPath, path);
          gl.uniform4f(at.uRun, head, tail, wide, force * gain);
          gl.uniform3fv(at.uColor, color);
          strip(82);
        }
      }
    }
    if (some(state.beams)) {
      const at = use('beam', v, day);
      for (const { from, to, force, head, wide, color = ORANGE } of state.beams) {
        gl.uniform3fv(at.uFrom, from);
        gl.uniform3fv(at.uTo, to);
        gl.uniform3f(at.uForce, force, head, wide);
        gl.uniform3fv(at.uColor, color);
        strip();
      }
    }
    if (some(state.fans)) {
      const at = use('fan', v, day);
      for (const { p, from, to, force, color } of state.fans) {
        gl.uniform3fv(at.uAt, p);
        gl.uniform3fv(at.uFrom, from);
        gl.uniform3fv(at.uTo, to);
        gl.uniform1f(at.uForce, force);
        gl.uniform3fv(at.uColor, color);
        strip(26);
      }
    }
    if (some(state.sheets)) {
      const at = use('sheet', v, day);
      for (const { p, wide, tall, open = 0, typed = open, seed = 0, force, color } of state.sheets) {
        gl.uniform3fv(at.uAt, p);
        gl.uniform3fv(at.uWide, wide);
        gl.uniform3fv(at.uTall, tall);
        gl.uniform3f(at.uOpen, open, typed, seed);
        gl.uniform1f(at.uForce, force);
        gl.uniform3fv(at.uColor, color);
        strip();
      }
    }
    if (some(state.sparks)) {
      const at = use('spark', v, day);
      for (const { p, n, age, force, size = 1 } of state.sparks) {
        gl.uniform3fv(at.uAt, p);
        gl.uniform3fv(at.uNormal, n);
        gl.uniform3f(at.uAge, age, force, size);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 220);
      }
    }
    if (some(state.flares)) {
      const at = use('flare', v, day);
      for (const { p, size, force, color, streak = 0, near = 0 } of state.flares) {
        gl.uniform3fv(at.uAt, plus(p, unit(plus(v.eye, p, -1)), near));
        gl.uniform3fv(at.uColor, color);
        gl.uniform3f(at.uForce, size, force, streak);
        strip();
      }
    }
    gl.bindVertexArray(null);
  }

  return {
    sphere,
    /** Was fest ist und verdeckt */
    solid(v, day) {
      if (!state.gate) return;
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(true);
      gl.disable(gl.BLEND);
      portal(use('gate', v, day), state.gate);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(gl.BACK);
      sphere();
      gl.disable(gl.CULL_FACE);
    },
    /** Was durchscheint, vor der Szene. extras: Zeichner, die nur ein Ereignis hat */
    over(v, day, extras = []) {
      gl.enable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      if (state.gate) {
        const at = use('mist', v, day);
        portal(at, state.gate);
        gl.bindVertexArray(empty);
        for (const half of [0, 1]) {
          gl.uniform1f(at.uFront, half);
          strip();
        }
        gl.bindVertexArray(null);
      }
      if (some(state.tubes)) channels(v, day);
      for (const extra of extras) extra.over(v, day);
      lights(v, day);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
    },
    release() {
      for (const b of kept) gl.deleteBuffer(b);
      for (const a of [ball, empty]) gl.deleteVertexArray(a);
      for (const { p } of Object.values(programs)) gl.deleteProgram(p);
    },
  };
}
