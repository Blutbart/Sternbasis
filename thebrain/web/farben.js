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
