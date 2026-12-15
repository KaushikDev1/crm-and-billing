const root = self.registration.scope;
const prefix = "pos-shell:" + root + ":";
const cacheName = prefix + "v1";
const shell = new URL("shell/", root).href;
self.addEventListener("install", event => event.waitUntil((async () => {
  const response = await fetch(shell, {credentials:"omit", cache:"no-store"});
  if (!response.ok || response.redirected || !(await response.clone().text()).includes('id="locked-shell"'))
    throw Error("Could not prepare offline POS");
  await (await caches.open(cacheName)).put(shell, response);
  await self.skipWaiting();
})()));
self.addEventListener("activate", event => event.waitUntil((async () => {
  for (const key of await caches.keys())
    if (key.startsWith(prefix) && key !== cacheName) await caches.delete(key);
  await self.clients.claim();
})()));
self.addEventListener("fetch", event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.mode !== "navigate" || req.method !== "GET" || url.origin + url.pathname !== root) return;
  event.respondWith(fetch(req).catch(async () => (await caches.open(cacheName)).match(shell)));
});
