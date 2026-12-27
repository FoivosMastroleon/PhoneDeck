// Drawings, colours and key rendering used by both the phone deck and the editor.
const GLYPHS = {
  play: '<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>',
  playpause: '<path d="M3.5 5v14l9-7z" fill="currentColor"/><path d="M16 5.5v13M20.5 5.5v13"/>',
  pause: '<path d="M8.5 5v14M15.5 5v14" stroke-width="3"/>',
  next: '<path d="M5 5v14l10-7z" fill="currentColor"/><path d="M18.5 5v14"/>',
  prev: '<path d="M19 5v14L9 12z" fill="currentColor"/><path d="M5.5 5v14"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"/>',
  volup: '<path d="M4 9.5v5h3.5L12 18.5v-13L7.500 9.500z" fill="currentColor"/><path d="M18.500 9v6M15.500 12h6"/>',
  voldown: '<path d="M4 9.5v5h3.500L12 18.500v-13L7.500 9.500z" fill="currentColor"/><path d="M15.500 12h6"/>',
  mute: '<path d="M4 9.500v5h3.500L12 18.500v-13L7.500 9.500z" fill="currentColor"/><path d="M16 9.500l5 5M21 9.500l-5 5"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor"/><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>',
  live: '<circle cx="12" cy="12" r="2.500" fill="currentColor"/><path d="M7.700 7.700a6 6 0 0 0 0 8.600M16.300 7.700a6 6 0 0 1 0 8.600M4.800 4.800a10.200 10.200 0 0 0 0 14.400M19.200 4.800a10.200 10.200 0 0 1 0 14.400"/>',
  record: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5" fill="currentColor"/>',
  camera: '<rect x="2.500" y="6.500" width="13" height="11" rx="2"/><path d="M15.500 11l6-3.500v9l-6-3.500z" fill="currentColor"/>',
  scene: '<rect x="3" y="4.500" width="18" height="12" rx="1.500"/><path d="M8 20h8M12 16.500V20"/>',
  replay: '<path d="M4 12a8 8 0 1 0 2.600-5.900M4 4v4.500h4.500"/><path d="M10 9v6l5-3z" fill="currentColor"/>',
  gamepad: '<path d="M7.500 7h9c3 0 4.700 3 5 7.500.2 3-2.700 3.500-4 1.500L16 14H8l-1.500 2c-1.300 2-4.200 1.500-4-1.500C2.800 10 4.500 7 7.500 7z"/><path d="M8 9v3M6.500 10.500h3M15.500 9.500v.01M17.500 11.500v.01"/>',
  music: '<path d="M9 17.500V5l11-2v12.500"/><circle cx="6.500" cy="17.500" r="2.500" fill="currentColor"/><circle cx="17.500" cy="15.500" r="2.500" fill="currentColor"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3.500 6 3.500 9s-.5 6-3.500 9c-3-3-3.500-6-3.500-9S9 6 12 3z"/>',
  app: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M6 6.500v.01M8.500 6.500v.01"/>',
  file: '<path d="M6 3h8l4.500 4.500V21H6z"/><path d="M14 3v5h4.500"/>',
  folder: '<path d="M3 6h6.500l2 2.500H21V19H3z"/>',
  keyboard: '<rect x="2.500" y="6" width="19" height="12" rx="2"/><path d="M6.500 10v.01M10 10v.01M14 10v.01M17.500 10v.01M8 14h8"/>',
  text: '<path d="M5 7V5h14v2M12 5v14M9.500 19h5"/>',
  undo: '<path d="M8.500 5L4 9.500 8.500 14"/><path d="M4 9.500h10a5.500 5.500 0 0 1 0 11h-3"/>',
  redo: '<path d="M15.500 5L20 9.500 15.500 14"/><path d="M20 9.500H10a5.500 5.500 0 0 0 0 11h3"/>',
  save: '<path d="M4 4h12.500L20 7.500V20H4z"/><path d="M8 4v5h7V4M7.500 20v-6.500h9V20"/>',
  copy: '<rect x="8.500" y="8.500" width="12" height="12" rx="1.500"/><path d="M5.500 15.500h-2v-12h12v2"/>',
  paste: '<path d="M8 5H5v16h14V5h-3"/><rect x="8" y="3" width="8" height="4" rx="1"/><path d="M9 12h6M9 16h6"/>',
  cut: '<circle cx="6" cy="6.500" r="2.500"/><circle cx="6" cy="17.500" r="2.500"/><path d="M8.200 8L20 17.500M8.200 16L20 6.500"/>',
  markin: '<path d="M10 4H6v16h4M20 12h-9M14.500 8.500L11 12l3.500 3.500"/>',
  markout: '<path d="M14 4h4v16h-4M4 12h9M9.500 8.500L13 12l-3.500 3.500"/>',
  marker: '<path d="M6 21V4h12l-3 4.500 3 4.500H6"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>',
  export: '<path d="M12 15V4M7.500 8L12 3.500 16.500 8M4 15v5h16v-5"/>',
  star: '<path d="M12 3.500l2.600 5.500 6 .8-4.400 4.200 1.100 6L12 17l-5.300 3 1.100-6-4.400-4.200 6-.8z"/>',
  tabs: '<path d="M2.500 19.500V6a1.500 1.500 0 0 1 1.500-1.500h5L11 7.500h9a1.500 1.500 0 0 1 1.500 1.500v10.500z"/><path d="M2.500 7.500H11"/><path d="M12 11.500l4.500 4 -2 .3 1.200 2.400" fill="currentColor"/>',
  shot: '<path d="M3 8V4.500A1.500 1.500 0 0 1 4.500 3H8M16 3h3.500A1.500 1.500 0 0 1 21 4.500V8M21 16v3.500a1.500 1.500 0 0 1-1.500 1.500H16M8 21H4.500A1.500 1.500 0 0 1 3 19.500V16"/><circle cx="12" cy="12" r="3.500" fill="currentColor"/>',
  bolt: '<path d="M13 2.500L5 13.500h6l-1 8 8-11h-6z" fill="currentColor"/>',
  power: '<path d="M12 3v8"/><path d="M7 6.2a7.5 7.5 0 1 0 10 0"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
  sleep: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  restart: '<path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4v4.5h-4.5"/>',
  signout: '<path d="M14 4H5v16h9"/><path d="M10 12h10M16.5 8.5L20 12l-3.5 3.5"/>',
  gauge: '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-5"/><circle cx="12" cy="17" r="1.3" fill="currentColor"/>',
  speed: '<path d="M3.5 15a8.5 8.5 0 0 1 17 0"/><path d="M12 15l5.5-4.5"/><path d="M6 19h12"/>',
  monitor: '<rect x="2.5" y="4" width="19" height="12.5" rx="1.5"/><path d="M8.5 20.5h7M12 16.5v4"/>',
};
const COLORS = {  // soft clay colours: [key colour, dark text for it]
  slate: ['#a3adc2', '#1c222b'], red: ['#ff8a7a', '#2b0905'], amber: ['#ffbe6b', '#2b1c00'],
  green: ['#72d496', '#07260a'], teal: ['#62d2c6', '#02251f'], blue: ['#86b2ff', '#04193a'],
  violet: ['#ad9cff', '#1b0b40'], pink: ['#ff8fb4', '#35061d'],
};
// Light or dark clay: "auto" follows the device's own setting. Each device remembers its choice.
function theme(set) {
  try { if (set) localStorage.pdTheme = set; } catch (e) {}
  let t = 'auto'; try { t = localStorage.pdTheme || 'auto'; } catch (e) {}
  const dark = t === 'dark' || (t === 'auto' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = dark ? '#252936' : '#e8e4f3';
  return t;
}
theme();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => theme());
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const glyph = n => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.900" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (GLYPHS[n] || GLYPHS.star) + '</svg>';

function keyFace(k) {
  const i = k.icon || {};
  let art;
  if (i.type === 'img') art = '<img class="' + (i.cover ? 'cover' : '') + '" src="/icons/' + esc(i.v) + '" alt="" draggable="false">';
  else if (i.type === 'emoji') art = '<span class="emoji">' + esc(i.v) + '</span>';
  else art = glyph(i.v);
  const badge = k.action && k.action.type === 'voice' && i.type !== 'glyph' ? '<span class="badge">' + glyph('mic') + '</span>' : '';
  return '<span class="art">' + art + badge + '</span><span class="tape">' + (esc(k.label) || '&nbsp;') + '</span>';
}
function paint(el, k) {
  const c = COLORS[k.color] || COLORS.slate;
  el.style.setProperty('--tape', c[0]);
  el.style.setProperty('--ink', c[1]);
}
