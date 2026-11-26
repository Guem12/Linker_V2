/* Linker – Service Worker (généré par Django, version {{ version }}) */
'use strict';

const VERSION = '{{ version }}';
const PRECACHE = 'linker-precache-' + VERSION;
const RUNTIME = 'linker-runtime';
const OFFLINE_URL = '{{ offline_url }}';
const STATIC_PREFIX = '{{ static_url }}';
const PRECACHE_URLS = {{ precache_json|safe }};
const RUNTIME_MAX_ENTRIES = 150;

// ── Installation : pré-cache de l'interface (Bootstrap, polices, icônes…) ──
self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(PRECACHE);
    // allSettled : un fichier manquant ne bloque pas toute l'installation.
    const results = await Promise.allSettled(
      PRECACHE_URLS.map((url) => cache.add(new Request(url, { cache: 'reload' })))
    );
    // La page hors ligne est, elle, indispensable.
    const offlineIndex = PRECACHE_URLS.indexOf(OFFLINE_URL);
    if (offlineIndex !== -1 && results[offlineIndex].status === 'rejected') {
      throw new Error('Page hors ligne introuvable : installation annulée');
    }
    await self.skipWaiting();
  })());
});

// ── Activation : suppression des anciens caches ──
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter((k) => k.startsWith('linker-') && k !== PRECACHE && k !== RUNTIME)
        .map((k) => caches.delete(k))
    );
    await self.clients.claim();
  })());
});

async function trimRuntimeCache(cache) {
  const keys = await cache.keys();
  if (keys.length > RUNTIME_MAX_ENTRIES) {
    await Promise.all(keys.slice(0, keys.length - RUNTIME_MAX_ENTRIES).map((k) => cache.delete(k)));
  }
}

// Fichiers statiques : on sert le cache tout de suite, puis on le met à jour.
async function staticStaleWhileRevalidate(event) {
  const request = event.request;
  const cached = await caches.match(request);
  const refresh = fetch(request)
    .then(async (response) => {
      if (response && response.ok && response.type === 'basic') {
        const cache = await caches.open(RUNTIME);
        await cache.put(request, response.clone());
        await trimRuntimeCache(cache);
      }
      return response;
    })
    .catch(() => null);
  if (cached) {
    event.waitUntil(refresh);
    return cached;
  }
  return (await refresh) || Response.error();
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;            // POST (paiements, formulaires) : jamais touchés

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;  // ressources externes : laissées au navigateur

  // Navigation (pages HTML) : toujours le réseau — ces pages sont dynamiques et
  // propres à l'utilisateur connecté, on ne les met donc JAMAIS en cache.
  // Hors ligne : page de secours.
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(async () => {
        const cached = await caches.match(OFFLINE_URL);
        return cached || new Response('Hors ligne', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
      })
    );
    return;
  }

  // Fichiers statiques (CSS, JS, polices, images)
  if (url.pathname.startsWith(STATIC_PREFIX)) {
    event.respondWith(staticStaleWhileRevalidate(event));
    return;
  }

  // Tout le reste (API, notifications, AJAX…) : réseau uniquement.
});
