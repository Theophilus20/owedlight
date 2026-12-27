// Keeps the phone page itself on the phone, so it can reload while the internet is out.
const SHELL = "owedlight-9";
const FILES = ["/phone", "/static/phone.css", "/static/phone.js", "/static/phone-words.js", "/static/icon.svg"];
const FONTS = /^https:\/\/fonts\.(googleapis|gstatic)\.com$/;
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((names) => Promise.all(names.filter((n) => n !== SHELL).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});
const keep = (key, r) => { if (r.ok) { const copy = r.clone(); caches.open(SHELL).then((c) => c.put(key, copy)); } return r; };
self.addEventListener("fetch", (e) => {
  const at = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (FONTS.test(at.origin)) { // a font never changes, so the copy on the phone comes first
    e.respondWith(caches.match(e.request.url).then((had) => had || fetch(e.request).then((r) => keep(e.request.url, r))));
    return;
  }
  if (at.origin !== location.origin || !(FILES.includes(at.pathname) || at.pathname.startsWith("/clip/"))) return;
  e.respondWith(fetch(e.request).then((r) => keep(at.pathname, r))
    .catch(() => caches.match(at.pathname)).then((had) => had || new Response("", { status: 404 })));
});
