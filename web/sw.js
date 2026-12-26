// Keeps a copy of the deck so it still opens (and shows "Waiting for the PC") when the PC is off.
const NAME = 'deck-1', FILES = ['/', '/shared.js', '/shared.css', '/app.webmanifest', '/app-icon.png'];
self.addEventListener('install', e => e.waitUntil(caches.open(NAME).then(c => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || !FILES.includes(u.pathname)) return;
  e.respondWith(fetch(e.request).then(r => {
    const copy = r.clone();
    caches.open(NAME).then(c => c.put(u.pathname, copy));
    return r;
  }).catch(() => caches.match(u.pathname)));
});
