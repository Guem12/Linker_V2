"""
Vues PWA de Linker : manifest, service worker et page hors ligne.

Le service worker et le manifest sont servis par des vues Django (et non comme
simples fichiers statiques) pour deux raisons :
  1. un service worker n'a pour portée que le dossier d'où il est servi :
     pour contrôler tout le site il doit l'être depuis /sw.js, pas /static/ ;
  2. avec WhiteNoise « Manifest » les fichiers statiques ont un nom hashé
     (base.abc123.css) : la liste de pré-cache doit donc être générée par
     {% static %} / static(), jamais écrite en dur.
"""
import hashlib
import json

from django.conf import settings
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_GET

THEME_COLOR = "#2563eb"
BACKGROUND_COLOR = "#f4f5f7"

# Fichiers indispensables pour afficher l'interface sans connexion.
# Les gros fichiers (logo, Chart.js, SweetAlert, CSS spécifiques à chaque page)
# sont mis en cache automatiquement à leur première utilisation.
PRECACHE_STATIC = [
    "vendor/bootstrap/css/bootstrap.min.css",
    "vendor/bootstrap/js/bootstrap.bundle.min.js",
    "vendor/fontawesome/css/all.min.css",
    "vendor/fontawesome/webfonts/fa-solid-900.woff2",
    "vendor/fontawesome/webfonts/fa-regular-400.woff2",
    "vendor/fonts/fonts.css",
    "vendor/fonts/inter-latin-wght-normal.woff2",
    "vendor/fonts/outfit-latin-wght-normal.woff2",
    "css/linker_design_system.css",
    "css/base.css",
    "css/mobile_base.css",
    "js/pwa.js",
    "js/realtime.js",
    "images/favicon.png",
    "images/icons/icon-192.png",
]


def _safe_static(path):
    """static() sans planter si un fichier est absent du manifest collectstatic."""
    try:
        return static(path)
    except ValueError:
        return None


def _precache_urls():
    urls = [_safe_static(p) for p in PRECACHE_STATIC]
    return [u for u in urls if u]


@require_GET
def manifest(request):
    data = {
        "id": "/",
        "name": "Linker",
        "short_name": "Linker",
        "description": "Linker connecte les entreprises aux meilleurs talents "
                       "indépendants. Simple, rapide et sécurisé.",
        "lang": "fr",
        "dir": "ltr",
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": BACKGROUND_COLOR,
        "theme_color": THEME_COLOR,
        "categories": ["business", "productivity"],
        "icons": [
            {"src": static("images/icons/icon-192.png"), "sizes": "192x192",
             "type": "image/png", "purpose": "any"},
            {"src": static("images/icons/icon-512.png"), "sizes": "512x512",
             "type": "image/png", "purpose": "any"},
            {"src": static("images/icons/icon-maskable-512.png"), "sizes": "512x512",
             "type": "image/png", "purpose": "maskable"},
        ],
    }
    response = JsonResponse(data, json_dumps_params={"ensure_ascii": False})
    response["Content-Type"] = "application/manifest+json"
    response["Cache-Control"] = "public, max-age=3600"
    return response


@require_GET
def service_worker(request):
    urls = _precache_urls()
    offline_url = reverse("pwa-offline")
    # Le nom du cache dépend du contenu de la liste : si un fichier statique
    # change (nouveau hash), sw.js change et le navigateur met à jour le worker.
    # PWA_CACHE_VERSION (settings) permet de forcer une mise à jour à la main.
    seed = "|".join(urls) + getattr(settings, "PWA_CACHE_VERSION", "v1")
    version = hashlib.md5(seed.encode("utf-8")).hexdigest()[:10]
    body = render_to_string("pwa/sw.js", {
        "version": version,
        "precache_json": json.dumps(urls + [offline_url]),
        "offline_url": offline_url,
        "static_url": settings.STATIC_URL,
    }, request=request)
    response = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    # Le navigateur doit toujours revérifier sw.js ; portée = tout le site.
    response["Cache-Control"] = "no-cache, max-age=0"
    response["Service-Worker-Allowed"] = "/"
    return response


@require_GET
def offline(request):
    return render(request, "offline.html")
