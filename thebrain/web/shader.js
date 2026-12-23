// Programme für die Grafikkarte (GLSL). Gerechnet wird mit linearem Licht, erst „picture“ macht daraus Bildschirmfarben.

export const HEAD = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
`;

// Richtung aus zwei Zahlen (Oktaeder-Abbildung), spart Platz im Modell
export const OCT = `
vec3 oct(vec2 e) {
  vec3 v = vec3(e, 1. - abs(e.x) - abs(e.y));
  if (v.z < 0.) v.xy = (1. - abs(v.yx)) * vec2(v.x >= 0. ? 1. : -1., v.y >= 0. ? 1. : -1.);
  return normalize(v);
}`;

// --- Fasern --------------------------------------------------------------------------------------------------------
// Jede Verbindung ist eine Kette kurzer Stücke. uState: r = Hervorhebung (0,5 = normal), b = wie weit sie gewachsen ist
const FIBRE_VERTEX = `${HEAD}
layout(location = 0) in vec4 aStart;     // Ort und Weg entlang der Faser (0 bis 1)
layout(location = 1) in vec4 aInfo;      // Nummer der Verbindung, Farbe am Anfang und am Ende, wie zart (ganze Zahl) und eine Zufallszahl
layout(location = 2) in vec4 aEnd;
uniform mat4 uView;
uniform vec2 uPixels;
uniform float uWidth, uDistance;
uniform sampler2D uState;
uniform vec4 uColors[24];
out float vAcross, vAlong, vSeed, vMark, vGrown, vNear;
out vec3 vColor;
out float vLink;
void main() {
  float end = float(gl_VertexID & 1), side = float(gl_VertexID >> 1) * 2. - 1.;
  vec4 p = uView * vec4(aStart.xyz, 1.), q = uView * vec4(aEnd.xyz, 1.);
  if (aEnd.w <= aStart.w || p.w < .08 || q.w < .08) {
    gl_Position = vec4(2., 2., 2., 1.);
    return;
  }
  vec2 d = (q.xy / q.w - p.xy / p.w) * uPixels;
  float l = length(d);
  d = l > 1e-4 ? d / l : vec2(1., 0.);
  int link = int(aInfo.x + .5);
  vec4 state = texelFetch(uState, ivec2(link & 63, link >> 6), 0);
  vMark = state.r;
  vGrown = state.b;
  vec4 c = mix(p, q, end);
  float width = uWidth * (1. + 1.3 * smoothstep(.55, 1., vMark));
  c.xy += vec2(-d.y, d.x) * side * (width + 1.) / uPixels * c.w;
  gl_Position = c;
  vAcross = side * (width + 1.) / width;
  vAlong = mix(aStart.w, aEnd.w, end);
  vSeed = aInfo.w;
  vLink = aInfo.x;
  vColor = mix(uColors[int(aInfo.y + .5)].rgb, uColors[int(aInfo.z + .5)].rgb, smoothstep(.15, .85, vAlong));
  vNear = clamp((uDistance + 1.1 - c.w) / 2.2, 0., 1.);
}`;

const FIBRE_FRAGMENT = `${HEAD}
in float vAcross, vAlong, vSeed, vMark, vGrown, vNear;
in vec3 vColor;
in float vLink;
out vec4 color;
uniform float uTime, uGain, uLight, uFlow, uCrowd; // uCrowd: zarter, wenn sehr viele hervorgehoben sind
uniform vec3 uTravel;                    // Verbindung, auf der gerade geflogen wird, wie weit, Richtung
void main() {
  float edge = 1. - smoothstep(.55, 1., abs(vAcross));
  float normal = smoothstep(0., .45, vMark), strong = smoothstep(.55, 1., vMark);
  float share = exp2(-.25 * floor(vSeed)), seed = fract(vSeed);
  // kleine Pulse, die ab und zu eine Faser entlanglaufen
  float gap = fract(fract(uTime * (.10 + .10 * seed) + seed * 7.3) - vAlong);
  float running = step(fract(seed * 31.7), (uFlow + .5 * strong) * mix(.22, 1., share));
  float pulse = running * exp(-gap * 22.) * (1. - smoothstep(.9, 1., vAlong)) * sqrt(max(share, strong));
  float travel = 0.;
  if (abs(vLink - uTravel.x) < .5) {
    float q = uTravel.y - (uTravel.z > 0. ? vAlong : 1. - vAlong);
    travel = q > 0. ? exp(-q * 9.) : exp(q * 60.);
  }
  float ends = smoothstep(0., .05, vAlong) * (1. - smoothstep(.95, 1., vAlong));
  float base = mix(.08, 1., normal) * (1. + 1.9 * strong) * mix(.35, 1., vNear) * mix(share, uCrowd, strong);
  float grown = 1. - smoothstep(vGrown * 1.08 - .08, vGrown * 1.08, vAlong);
  edge *= grown * step(.004, vGrown);
  if (uLight < .5) {
    vec3 c = vColor * base * uGain * .25 + mix(vColor, vec3(1.), .45) * pulse * uGain * 1.25 * mix(.2, 1., normal)
      + mix(vColor, vec3(1.), .7) * travel * 5.;
    c *= edge * (.25 + .75 * ends);
    color = vec4(c, min(1., 1.2 * max(c.r, max(c.g, c.b)))); // deckt ein wenig: dichte Bündel werden satt statt weiß
  } else {
    float a = clamp((.30 * base + .7 * pulse * mix(.2, 1., normal)) * uGain + travel, 0., 1.) * edge * (.3 + .7 * ends);
    color = vec4(mix(vColor, vColor * .55, clamp(pulse + travel, 0., 1.)) * a, a);
  }
}`;

// --- Punkte: Seiten, Startseite & Co., Quellen, Originale ----------------------------------------------------------------
// uState: r = Hervorhebung (0,5 = normal), g = Wellenring, b = sichtbar
const POINT_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPoint;     // Ort und Größe
layout(location = 1) in vec4 aInfo;      // Farbe, Nummer, Zufallszahl, Art (3 = Original)
uniform mat4 uView;
uniform vec2 uPixels;
uniform vec3 uEye;
uniform float uZoom, uMinimum;
uniform sampler2D uState;
uniform vec4 uColors[24];
out vec2 vAt;
out vec3 vColor;
out float vMark, vSeed, vRing, vRadius, vShown;
void main() {
  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2. - 1.;
  int number = int(aInfo.y + .5);
  vec4 state = texelFetch(uState, ivec2(number & 63, number >> 6), 0);
  vMark = state.r;
  vRing = state.g;
  vShown = state.b;
  vec4 p = uView * vec4(aPoint.xyz + normalize(uEye - aPoint.xyz) * aPoint.w * .9, 1.);
  float strong = smoothstep(.55, 1., vMark);
  float radius = clamp(aPoint.w * uZoom / p.w * (1. + .35 * strong), uMinimum, 60.) * mix(.3, 1., state.b);
  if (vShown < .004) {
    gl_Position = vec4(2., 2., 2., 1.);
    return;
  }
  p.xy += corner * radius * 2.6 / uPixels * p.w;
  gl_Position = p;
  vAt = corner * 2.6;
  vRadius = radius;
  vColor = uColors[int(aInfo.x + .5)].rgb;
  vSeed = aInfo.z;
}`;

const POINT_FRAGMENT = `${HEAD}
in vec2 vAt;
in vec3 vColor;
in float vMark, vSeed, vRing, vRadius, vShown;
out vec4 color;
uniform float uTime, uLight, uAlpha;
void main() {
  float r = length(vAt);
  if (r > 2.6) discard;
  float normal = smoothstep(0., .45, vMark), strong = smoothstep(.55, 1., vMark), px = 1. / vRadius;
  float disc = 1. - smoothstep(1. - px * .7, 1. + px * .7, r);
  // Leuchte in einer dunklen Fassung
  float glass = 1. - smoothstep(.70 - px, .70 + px, r);
  vec3 shell = vec3(.030, .034, .042) + .20 * smoothstep(.72, .98, r) * max(dot(normalize(vec3(vAt, .35)), normalize(vec3(-.45, .62, .64))), 0.);
  vec3 c = mix(shell, mix(vColor * 1.25, vec3(1.), .05 + .30 * strong + .40 * (1. - smoothstep(0., .5, r))) * (1. + .35 * strong), glass);
  float shadow = (1. - smoothstep(.85, 1.75, length(vAt - vec2(.16, -.22)))) * mix(.42, .30, uLight) * (1. - disc);
  // Welle: Diese Seite wird gerade gelesen oder geändert
  float phase = fract(uTime * .38 + vSeed);
  float wave = vRing * (1. - smoothstep(px, px * 2.4, abs(r - 1.2 - phase * 1.3))) * (1. - phase);
  float ring = max(wave, strong * (1. - smoothstep(px * .6, px * 1.8, abs(r - 1.55))));
  float a = max(disc, max(shadow, ring));
  c = mix(mix(vec3(.02), c, disc), mix(vColor, vec3(uLight < .5 ? 1. : .15), .55), ring * (1. - disc));
  a *= mix(.16, 1., normal) * uAlpha * vShown;
  color = vec4(c * a, a);
}`;

// --- Fertiges Bild -------------------------------------------------------------------------------------
const FULL_VERTEX = `${HEAD}
out vec2 vAt;
void main() {
  vec2 p = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.);
  vAt = p * .5 + .5;
  gl_Position = vec4(p, 0., 1.);
}`;

const PICTURE_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
uniform float uFade;
uniform vec3 uFadeColor;
vec3 soften(vec3 c) {                    // sehr helle Stellen weich begrenzen, ohne den Farbton zu ändern
  float peak = max(c.r, max(c.g, c.b));
  if (peak < .62) return c;
  float top = 1. - .1444 / (peak - .24);
  return mix(c * top / peak, vec3(top), 1. - 1. / (.12 * (peak - top) + 1.));
}
void main() {
  vec3 c = mix(uFadeColor, clamp(soften(texture(uImage, vAt).rgb), 0., 1.), uFade);
  c = mix(c * 12.92, 1.055 * pow(max(c, vec3(1e-5)), vec3(1. / 2.4)) - .055, step(vec3(.0031308), c));
  float noise = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))); // gegen Streifen im Verlauf
  color = vec4(c + (noise - .5) / 170., 1.);
}`;

export const SHADERS = {
  fibre: [FIBRE_VERTEX, FIBRE_FRAGMENT],
  point: [POINT_VERTEX, POINT_FRAGMENT],
  picture: [FULL_VERTEX, PICTURE_FRAGMENT],
};
