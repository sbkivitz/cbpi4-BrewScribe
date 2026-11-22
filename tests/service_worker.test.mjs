import assert from "node:assert/strict";
import test from "node:test";
import {readFile} from "node:fs/promises";
import vm from "node:vm";

test("offline shell includes in-page anchors but never caches record APIs or another query", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const handlers = new Map(), keys = [], network = [];
  vm.runInNewContext(source, {
    URL, encodeURIComponent,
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
  assert.deepEqual(network, []);
});

test("offline shell caches the icons and the manifest, so the tab icon shows offline", async () => {
  const source = await readFile(new URL("../cbpi4_BrewScribe/web/service-worker.js", import.meta.url), "utf8");
  const scope = "http://127.0.0.1:55555/brewscribe/", handlers = new Map();
  let cached = [], installing;
  vm.runInNewContext(source, {
    URL, encodeURIComponent,
    self: {registration: {scope}, addEventListener: (name, handler) => handlers.set(name, handler), skipWaiting: async () => {}},
    caches: {open: async () => ({addAll: async list => { cached = list; }})},
  });
  handlers.get("install")({waitUntil: promise => { installing = promise; }});
  await installing;
  const urls = new Set(cached.map(path => new URL(path, scope).href));
  for (const name of ["icon.svg", "icon-32.png", "apple-touch-icon.png", "icon-192.png", "icon-512.png",
    "icon-maskable-512.png", "manifest.webmanifest"]) {
    assert.ok(urls.has(scope + name), name);
  }
});
