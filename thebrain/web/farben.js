// Farben der Bereiche, für hell und dunkel. Bereiche tragen im Kern nur eine Nummer (0 bis 11, -1 = „Weitere“).

export const PALETTES = {
  dark: {
    core: '#e8b86a', source: '#b7abdc', raw: '#d9bd93', neutral: '#9a9ba0',
    areas: ['#d9973f', '#5fae74', '#d4749f', '#d4705c', '#4f9fce', '#9a84d6', '#3fb0a8', '#a9b548', '#7589dc', '#c478c9', '#c98a5a', '#46abc4'],
  },
  light: {
    core: '#b9791a', source: '#7a68b8', raw: '#9c7238', neutral: '#7e8188',
    areas: ['#c07a1a', '#38915a', '#bd4a80', '#c0503c', '#2a80b8', '#7359c4', '#178c84', '#83911c', '#4c63c8', '#a24ba8', '#a3642f', '#1a86a0'],
  },
};

/** Leuchtfarben im Gehirn, in derselben Reihenfolge */
export const NEON = {
  dark: {
    core: '#8fdcff', source: '#b06bff', raw: '#ffcf86', neutral: '#8fdcff',
    areas: ['#ff9a1f', '#2dff7a', '#ff4fb0', '#ff4a33', '#22b4ff', '#9a6bff', '#18f0d8', '#d8ff2e', '#5a7dff', '#e557ff', '#ffc14a', '#3fe0ff'],
  },
  light: {
    core: '#0b7fb8', source: '#7a35d6', raw: '#a86a10', neutral: '#7a93a6',
    areas: ['#e07a00', '#009a4e', '#dd1f85', '#dc3018', '#0a82d8', '#6a3be6', '#009f90', '#7f9600', '#3252e6', '#ab28d2', '#b87400', '#0093ba'],
  },
};
/** Je Leuchtfarbe drei andere, die sich gut von ihr absetzen */
export const PARTNERS = [[4, 9, 6], [9, 4, 10], [6, 7, 4], [6, 11, 10], [2, 0, 7], [6, 10, 1], [2, 0, 9], [9, 4, 2], [0, 2, 6], [6, 7, 4], [4, 9, 5], [2, 0, 7]];

/** CSS-Farbe eines Bereichs. Wechselt von selbst mit hell und dunkel. */
export const areaColor = (number) => (number >= 0 ? `var(--b${number})` : 'var(--b-rest)');

export function applyColors(theme) {
  const style = document.documentElement.style;
  const palette = PALETTES[theme];
  palette.areas.forEach((color, i) => style.setProperty(`--b${i}`, color));
  style.setProperty('--b-rest', palette.neutral);
  style.setProperty('--kern', palette.core);
  style.setProperty('--quelle', palette.source);
  style.setProperty('--original', palette.raw);
}
