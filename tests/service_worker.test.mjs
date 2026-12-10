import assert from "node:assert/strict";
import test from "node:test";
import {readFile} from "node:fs/promises";
import vm from "node:vm";

test("offline shell includes in-page anchors but never caches record APIs or another query", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map(), keys = [], network = [];
  vm.runInNewContext(source, {
    URL, encodeURIComponent, AbortController, setTimeout, clearTimeout,
    self: {registration: {scope: "http://127.0.0.1:55555/brewscribe/"},
      addEventListener: (name, handler) => handlers.set(name, handler)},
    caches: {open: async () => ({match: async key => { keys.push(key); return "cached shell"; }})},
    fetch: request => { network.push(request.url); throw new Error("Must not use network"); },
  });
  const fetch = async (url, method = "GET") => {
    let response;
    handlers.get("fetch")({request: {url, method}, respondWith: promise => { response = promise; }});
    return response ? await response : null;
  };
  assert.equal(await fetch("http://127.0.0.1:55555/brewscribe/#history-heading"), "cached shell");
  assert.deepEqual(keys, ["http://127.0.0.1:55555/brewscribe/"]);
  assert.equal(await fetch("http://127.0.0.1:55555/brewscribe/#composer"), "cached shell");
  assert.equal(await fetch("http://127.0.0.1:55555/brewscribe/api/days#history-heading"), null);
  assert.equal(await fetch("http://127.0.0.1:55555/brewscribe/?private=1"), null);
  assert.equal(await fetch("http://127.0.0.1:55555/brewscribe/", "POST"), null);
  assert.deepEqual(network, ["http://127.0.0.1:55555/brewscribe/#history-heading",
    "http://127.0.0.1:55555/brewscribe/#composer"]);
});

test("offline shell caches the icons and the manifest, so the tab icon shows offline", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const scope = "http://127.0.0.1:55555/brewscribe/", handlers = new Map();
  let cached = [], installing;
  vm.runInNewContext(source, {
    URL, Request, encodeURIComponent,
    self: {registration: {scope}, addEventListener: (name, handler) => handlers.set(name, handler), skipWaiting: async () => {}},
    caches: {open: async () => ({addAll: async list => { cached = list; }})},
  });
  handlers.get("install")({waitUntil: promise => { installing = promise; }});
  await installing;
  assert.ok(cached.every(request => request.cache === "reload"), "Precache must bypass stale HTTP-cache assets");
  const urls = new Set(cached.map(request => request.url));
  for (const name of ["icon.svg", "icon-32.png", "apple-touch-icon.png", "icon-192.png", "icon-512.png",
    "icon-maskable-512.png", "manifest.webmanifest"]) {
    assert.ok(urls.has(scope + name), name);
  }
});

test("online shell requests bypass an old shell cache and revalidate the HTTP cache", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map(), requests = [], reads = [];
  vm.runInNewContext(source, {
    URL, encodeURIComponent, AbortController, setTimeout, clearTimeout,
    self: {registration: {scope: "http://localhost/brewscribe/"},
      addEventListener: (name, handler) => handlers.set(name, handler)},
    caches: {open: async () => ({match: async url => { reads.push(url); return "old shell"; }})},
    fetch: async (request, options) => { requests.push([request.url, options.cache]); return {status: 200, body: "new shell"}; },
  });
  for (const name of ["", "app.js", "style.css", "recipe.js"]) {
    let response;
    handlers.get("fetch")({request: {url: `http://localhost/brewscribe/${name}`, method: "GET"},
      respondWith: promise => { response = promise; }});
    assert.equal((await response).body, "new shell");
  }
  assert.equal(requests.length, 4);
  assert.ok(requests.every(([, mode]) => mode === "no-cache"));
  assert.deepEqual(reads, []);
});

test("server outages use the installed offline shell, but an uncached failure still rejects", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map();
  let cached = "offline shell", status = 503;
  vm.runInNewContext(source, {
    URL, encodeURIComponent, AbortController, setTimeout, clearTimeout,
    self: {registration: {scope: "http://localhost/"}, addEventListener: (name, handler) => handlers.set(name, handler)},
    caches: {open: async () => ({match: async () => cached})},
    fetch: async () => ({status, body: "server response"}),
  });
  const request = async () => {
    let response;
    handlers.get("fetch")({request: {url: "http://localhost/app.js", method: "GET"},
      respondWith: promise => { response = promise; }});
    return response;
  };
  assert.equal(await request(), "offline shell");
  cached = undefined;
  await assert.rejects(request(), /503/);
  status = 404;
  assert.equal((await request()).status, 404, "A removed asset must not masquerade as an offline copy");
});

test("a stalled network falls back without hanging offline reopening", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map();
  let abort;
  vm.runInNewContext(source, {
    URL, encodeURIComponent, AbortController, clearTimeout: () => {},
    setTimeout: (callback, delay) => { assert.equal(delay, 4000); abort = callback; },
    self: {registration: {scope: "http://localhost/"}, addEventListener: (name, handler) => handlers.set(name, handler)},
    caches: {open: async () => ({match: async () => "offline shell"})},
    fetch: async (request, {signal}) => new Promise((resolve, reject) =>
      signal.addEventListener("abort", () => reject(new Error("network stalled")))),
  });
  let response;
  handlers.get("fetch")({request: {url: "http://localhost/", method: "GET"},
    respondWith: promise => { response = promise; }});
  abort();
  assert.equal(await response, "offline shell");
});

test("the active worker identifies its installed version without navigating or discarding a worksheet", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map(), messages = [];
  vm.runInNewContext(source, {
    URL, encodeURIComponent,
    self: {registration: {scope: "http://localhost/"}, addEventListener: (name, handler) => handlers.set(name, handler)},
  });
  handlers.get("message")({data: {type: "brewscribe-shell-version"}, source: {postMessage: value => messages.push(value)}});
  assert.equal(messages.length, 1);
  assert.equal(messages[0].type, "brewscribe-shell-version");
  assert.match(messages[0].version, /^0\.1\.0\.dev\d+$/);
});
