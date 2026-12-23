/* Plataforma Control PWA v0.9.3. Never cache authenticated HTML or API responses. */
const OFFLINE_CACHE = 'control-offline-v093';
const OFFLINE_ASSETS = ['/offline.html'];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(OFFLINE_CACHE).then(cache => cache.addAll(OFFLINE_ASSETS)));
  self.skipWaiting();
});
self.addEventListener('activate', event => {
  event.waitUntil(Promise.all([
    caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith('control-offline-') && k !== OFFLINE_CACHE).map(k => caches.delete(k)))),
    self.clients.claim()
  ]));
});
self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET' || event.request.url.includes('/api/v1/')) return;
  // Network only for application pages, to prevent private data being persisted.
  if (event.request.mode === 'navigate') {
    event.respondWith(fetch(event.request).catch(async () =>
      (await caches.open(OFFLINE_CACHE)).match('/offline.html') || Response.error()));
  }
});
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) {}
  const raw = typeof data.url === 'string' ? data.url : '/';
  // Notifications may only navigate to this same-origin calendar route.
  const url = /^\/calendarios\/[0-9a-f-]{36}$/.test(raw) ? raw : '/';
  event.waitUntil(self.registration.showNotification('Plataforma de Control', {
    body: 'Tienes un recordatorio de calendario. Accede para ver los detalles.',
    icon: '/icons/icon-192.png', badge: '/icons/icon-192.png', tag: /^calendar-reminder-[0-9a-f-]{36}$/.test(data.tag) ? data.tag : 'calendar-reminder',
    data: {url}
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const path = event.notification.data?.url || '/';
  const url = new URL(path, self.location.origin).href;
  event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(async clients => {
    for (const client of clients) {
      if (client.url.startsWith(self.location.origin)) {
        await client.navigate(url);
        return client.focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
