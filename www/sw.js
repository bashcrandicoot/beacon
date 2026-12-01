// Keep the server's document response intact, including its CSP.
const V = 'beacon-v23';
const SHELL = '/index.html';
const MANIFEST = '/manifest.webmanifest';
const ASSETS = ['/tokens.css?v=23', '/style.css?v=23', '/i18n.js?v=23', '/app.js?v=23',
  '/icons/background.png', '/icons/app-icon.svg', '/icons/icon-192.png',
  '/icons/icon-maskable-192.png', '/icons/icon-maskable-512.png'];
const DATA = /^\/api\/(config|snippets)(?:\/(import|restore))?$/;
const BRAND_LIST = '/api/branding';
const BRAND_ICON = '/brand/icon.svg';

self.addEventListener('install', e => e.waitUntil((async () => {
  const cache = await caches.open(V);
  await cache.addAll([SHELL, ...ASSETS].map(url => new Request(url, {cache:'reload'})));
  await Promise.all([
    networkFirst(new Request(MANIFEST), MANIFEST, true, 'application/manifest+json'),
    ...[BRAND_ICON, '/brand/icon-192.png', '/brand/icon-512.png'].map(
      path => networkFirst(new Request(path), path, true, 'image/'))
  ]);
  await self.skipWaiting();
})()));

self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const key of await caches.keys()){
    if (key.startsWith('beacon-') && key !== V) await caches.delete(key);
  }
  await self.clients.claim();
})()));

async function remember(key, response){
  try {
    const cache = await caches.open(V);
    await cache.put(key, response.clone());
  } catch {} // A storage failure must not turn a successful request into an error.
}

async function networkFirst(request, key, fallback, mediaType, markCached = false){
  let response;
  const isImage = mediaType === 'image/';
  const controller = fallback ? new AbortController() : null;
  const timer = controller && setTimeout(() => controller.abort(), 4000);
  try {
    response = controller ? await fetch(request, {
      signal:controller.signal, ...(isImage ? {cache:'no-store'} : {})
    }) : await fetch(request);
    const type = response.headers.get('Content-Type') || '';
    if ((response.ok && type.startsWith(mediaType)) || (isImage && response.type === 'opaque'))
      await remember(key, response);
    if (isImage && (response.status === 404 || response.status === 410)){
      try { await (await caches.open(V)).delete(key); } catch {}
    }
    if (!fallback || response.status < 500) return response;
  } catch (error) {
    if (!fallback) throw error;
  } finally {
    clearTimeout(timer);
  }
  const cached = await (await caches.open(V)).match(key);
  if (!cached) return response || Response.error();
  if (!markCached) return cached;
  const headers = new Headers(cached.headers);
  headers.set('X-Beacon-Cached', '1');
  return new Response(cached.body, {headers});
}

async function lookupWordmark(request, url){
  let logo;
  try {
    const cached = await (await caches.open(V)).match('/api/config');
    logo = cached && (await cached.json()).branding?.logo;
  } catch {} // A cache read failure must not prevent the image from loading online.
  if (logo){
    url.hash = '';
    for (const source of [logo.light, logo.dark]){
      if (!source || !/^(?:icons\/|https:\/\/)/.test(source)) continue;
      const candidate = new URL(source.startsWith('icons/')
        ? '/icons/' + encodeURIComponent(source.slice(6)) : source, location.origin);
      candidate.hash = '';
      if (url.href === candidate.href) return networkFirst(request, url.href, true, 'image/');
    }
  }
  return fetch(request);
}

self.addEventListener('fetch', e => {
  const {request} = e;
  const url = new URL(request.url);
  if (request.method === 'GET'){
    if (url.origin === location.origin && url.pathname.startsWith('/brand/')){
      // Branding URLs get a cache-busting query after uploads.
      e.respondWith(networkFirst(request, url.pathname, true, 'image/'));
      return;
    }
    if (request.destination === 'image' && (url.origin !== location.origin
        || url.pathname.startsWith('/icons/') && !ASSETS.includes(url.pathname + url.search))){
      e.respondWith(lookupWordmark(request, url));
      return;
    }
  }
  if (url.origin !== location.origin) return;
  if (request.mode === 'navigate' && request.method === 'GET' && ['/', SHELL].includes(url.pathname)){
    e.respondWith(networkFirst(request, SHELL, true, 'text/html'));
    return;
  }
  if (request.method === 'GET' && url.pathname === MANIFEST){
    e.respondWith(networkFirst(request, MANIFEST, true, 'application/manifest+json'));
    return;
  }
  if (request.method === 'GET' && !url.search && url.pathname === BRAND_LIST){
    e.respondWith(networkFirst(request, BRAND_LIST, true, 'application/json'));
    return;
  }
  const data = !url.search && DATA.exec(url.pathname);
  if (data){
    const read = request.method === 'GET' && !data[2];
    const write = request.method === 'PUT' && !data[2] || request.method === 'POST' && data[2];
    if (read || write) e.respondWith(networkFirst(request, '/api/' + data[1], read, 'application/json', read));
    return;
  }
  if (request.method !== 'GET' || !ASSETS.includes(url.pathname + url.search)) return;
  e.respondWith((async () => {
    const cache = await caches.open(V);
    return await cache.match(request) || fetch(request);
  })());
});
