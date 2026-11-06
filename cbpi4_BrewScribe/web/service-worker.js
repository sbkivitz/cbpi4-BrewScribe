const prefix = `brewscribe-shell-${encodeURIComponent(self.registration.scope)}-`;
const cacheName = prefix + "0.1.0.dev33+logger.1";
const assets = ["./", "./app.js", "./storage.js", "./math.js", "./vessels.js", "./recipe.js", "./style.css"];
const urls = new Set(assets.map(path => new URL(path, self.registration.scope).href));
self.addEventListener("install", event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(assets)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(
    keys.filter(key => key.startsWith(prefix) && key !== cacheName).map(key => caches.delete(key))
  )).then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  url.hash = "";
  if (event.request.method === "GET" && urls.has(url.href)) {
    event.respondWith(caches.open(cacheName).then(async cache =>
      (await cache.match(url.href)) || fetch(event.request)));
  }
});
