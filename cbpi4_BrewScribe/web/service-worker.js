const prefix = `brewscribe-shell-${encodeURIComponent(self.registration.scope)}-`;
const cacheName = prefix + "0.1.0.dev57";
const assets = ["./", "./app.js", "./alarms.js", "./storage.js", "./math.js", "./vessels.js", "./recipe.js", "./history.js", "./style.css"];
assets.push("./icon.svg", "./icon-32.png", "./apple-touch-icon.png", "./icon-192.png", "./icon-512.png",
  "./icon-maskable-512.png", "./manifest.webmanifest");
assets.push("./fonts/barlow.css", "./fonts/OFL-Barlow.txt", "./fonts/OFL-BarlowCondensed.txt");
for (const font of ["Barlow-400", "Barlow-500", "Barlow-600",
  "BarlowCondensed-500", "BarlowCondensed-600", "BarlowCondensed-700"]) {
  for (const subset of ["latin", "latin-ext", "vietnamese"]) {
    assets.push(`./fonts/${font}-${subset}.woff2`);
  }
}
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
