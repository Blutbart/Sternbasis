// Farben des Gehirns und der Bereiche, für hell und dunkel. Bereiche tragen im Kern nur eine Nummer (0 bis 11, -1 = „Weitere“).

export const PALETTES = {
  dark: {
    background: ['#26272b', '#1a1b1e', '#101113'], // Mitte, Übergang, Rand
    key: [1.66, 1.58, 1.49], sky: [0.25, 0.265, 0.29], ground: [0.12, 0.115, 0.115], rim: [0.15, 0.155, 0.165],
    crown: [0.635, 0.56, 0.505], deep: [0.43, 0.285, 0.245], // Kuppen und Furchen der Rinde
    tint: 0.2, material: [0.8, 0.46, 0.85, 1.3],
    core: '#e8b86a', source: '#b7abdc', raw: '#d9bd93', neutral: '#9a9ba0',
    areas: ['#d9973f', '#5fae74', '#d4749f', '#d4705c', '#4f9fce', '#9a84d6', '#3fb0a8', '#a9b548', '#7589dc', '#c478c9', '#c98a5a', '#46abc4'],
  },
  light: {
    background: ['#ffffff', '#f5f5f3', '#e8e8e5'],
    key: [1.36, 1.31, 1.25], sky: [0.46, 0.48, 0.51], ground: [0.27, 0.262, 0.255], rim: [0.18, 0.18, 0.18],
    crown: [0.73, 0.66, 0.605], deep: [0.52, 0.355, 0.305],
    tint: 0.2, material: [0.8, 0.48, 0.8, 1.3],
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
