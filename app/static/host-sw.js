// Service worker for the host page: lets /host open with no connection, e.g. if the
// tablet restarts during an internet outage. The page then shows the list it saved
// on the tablet (see SNAPSHOT_KEY in host.js).
//
// Network first: while online the tablet always gets the latest page and code, and
// each good response refreshes the cache. API calls are never cached here.
"use strict";

const CACHE = "elrocoto-host-v2";
const SHELL = ["/host", "/static/host.css", "/static/host.js"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function cacheKey(url) {
  // /host?location=gardena and /host share one cached page; the JS reads the query.
  return url.pathname === "/host" ? "/host" : url.pathname;
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (!SHELL.includes(cacheKey(url))) return; // API and everything else: straight to network

  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const resp = await fetch(event.request);
      // A redirect means "signed out" (to the PIN page): never cache that as /host.
      if (resp.ok && !resp.redirected) cache.put(cacheKey(url), resp.clone());
      return resp;
    } catch (err) {
      const cached = await cache.match(cacheKey(url));
      if (cached) return cached;
      throw err;
    }
  })());
});
