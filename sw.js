const CACHE = 'outage-v2';
const SHELL = ['./', 'index.html', 'bg.webp', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'native-notify.js'];

self.addEventListener('install', e => {
  e.waitUntil(
    caches.open(CACHE)
      .then(c => Promise.all(SHELL.map(u => c.add(u).catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// ключ без ?t=..., щоб кеш не роздувався
const keyOf = url => new Request(url.origin + url.pathname);

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  const networkFirst = req.mode === 'navigate' || url.pathname.endsWith('/schedule.json') || url.pathname.includes('/data/')
    || url.pathname.endsWith('/index.html') || url.pathname.endsWith('/sw.js');

  if (networkFirst) {
    e.respondWith(
      fetch(req).then(res => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(keyOf(url), copy)); }
        return res;
      }).catch(() => caches.match(keyOf(url)).then(r => r || caches.match('index.html')))
    );
  } else {
    e.respondWith(
      caches.match(keyOf(url)).then(r => r || fetch(req).then(res => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(keyOf(url), copy)); }
        return res;
      }))
    );
  }
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
      for (const c of list) { if ('focus' in c) return c.focus(); }
      return self.clients.openWindow('./');
    })
  );
});
