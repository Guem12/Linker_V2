#!/usr/bin/env python3
"""
Applique la PWA à Linker (idempotent : peut être relancé sans danger).

Usage, depuis la racine du projet (là où se trouve manage.py) :
    python apply_pwa.py

Ce que fait le script :
  1. remplace tous les CDN (Bootstrap, Font Awesome, Google Fonts, Chart.js,
     SweetAlert2, Choices.js) par les copies locales de static/vendor/ ;
  2. ajoute dans templates/base.html le manifest, theme-color et pwa.js ;
  3. branche les routes /manifest.webmanifest, /sw.js et /offline/ dans core/urls.py.
Les nouveaux fichiers (static/, templates/, core/pwa.py) doivent déjà être copiés.
"""
import re
import sys
from pathlib import Path

ROOT = Path.cwd()
if not (ROOT / "manage.py").exists():
    sys.exit("Lance ce script depuis la racine du projet (là où se trouve manage.py).")

# 1) CDN -> fichiers locaux ---------------------------------------------------
S = lambda p: "{% static '" + p + "' %}"
REPLACEMENTS = [
    (r"https://cdn\.jsdelivr\.net/npm/bootstrap@5\.3\.0/dist/css/bootstrap\.min\.css", S("vendor/bootstrap/css/bootstrap.min.css")),
    (r"https://cdn\.jsdelivr\.net/npm/bootstrap@5\.3\.0/dist/js/bootstrap\.bundle\.min\.js", S("vendor/bootstrap/js/bootstrap.bundle.min.js")),
    (r"https://cdnjs\.cloudflare\.com/ajax/libs/font-awesome/6\.4\.0/css/all\.min\.css", S("vendor/fontawesome/css/all.min.css")),
    (r"https://fonts\.googleapis\.com/css2\?[^\"']*", S("vendor/fonts/fonts.css")),
    (r"https://cdn\.jsdelivr\.net/npm/chart\.js(?=[\"'])", S("vendor/chartjs/chart.umd.min.js")),
    (r"https://cdn\.jsdelivr\.net/npm/sweetalert2@11(?=[\"'])", S("vendor/sweetalert2/sweetalert2.all.min.js")),
    (r"https://cdn\.jsdelivr\.net/npm/choices\.js/public/assets/styles/choices\.min\.css", S("vendor/choices/choices.min.css")),
    (r"https://cdn\.jsdelivr\.net/npm/choices\.js/public/assets/scripts/choices\.min\.js", S("vendor/choices/choices.min.js")),
]
# <link rel="preconnect|dns-prefetch"> vers les anciens CDN : devenus inutiles
PRECONNECT = re.compile(
    r"[ \t]*<link rel=\"(?:preconnect|dns-prefetch)\" href=\"https://(?:fonts\.googleapis\.com|fonts\.gstatic\.com|cdnjs\.cloudflare\.com|cdn\.jsdelivr\.net)\"[^>]*>[ \t]*\r?\n"
)

def ensure_load_static(text):
    if re.search(r"{%\s*load\s+[^%]*\bstatic\b", text):
        return text
    m = re.match(r"\s*{%\s*extends\s[^%]*%}\s*\r?\n?", text)   # {% extends %} doit rester en premier
    if m:
        return text[:m.end()] + "{% load static %}\n" + text[m.end():]
    return "{% load static %}\n" + text

changed = []
for path in sorted((ROOT / "templates").rglob("*.html")):
    raw = path.read_bytes().decode("utf-8")
    text = raw
    for pattern, new in REPLACEMENTS:
        text = re.sub(pattern, new, text)
    text = PRECONNECT.sub("", text)
    if text != raw:
        text = ensure_load_static(text)
        path.write_bytes(text.encode("utf-8"))
        changed.append(path.relative_to(ROOT).as_posix())

# 2) base.html : manifest + theme-color + pwa.js ------------------------------
base = ROOT / "templates" / "base.html"
text = base.read_bytes().decode("utf-8")
original_base = text
if "pwa-manifest" not in text:
    head = (
        "    <!-- PWA -->\n"
        "    <link rel=\"manifest\" href=\"{% url 'pwa-manifest' %}\">\n"
        "    <meta name=\"theme-color\" content=\"#2563eb\">\n"
        "    <meta name=\"mobile-web-app-capable\" content=\"yes\">\n"
        "    <meta name=\"apple-mobile-web-app-capable\" content=\"yes\">\n"
        "    <meta name=\"apple-mobile-web-app-title\" content=\"Linker\">\n"
        "    <meta name=\"apple-mobile-web-app-status-bar-style\" content=\"default\">\n"
    )
    nl = "\r\n" if "\r\n" in text else "\n"
    head = head.replace("\n", nl)
    anchor = re.search(r"[ \t]*<link rel=\"apple-touch-icon\"[^>]*>\r?\n", text)
    if not anchor:
        sys.exit("base.html : balise apple-touch-icon introuvable, ajoute le bloc PWA à la main.")
    text = text[:anchor.end()] + head + text[anchor.end():]
if "js/pwa.js" not in text:
    nl = "\r\n" if "\r\n" in text else "\n"
    tag = "<script src=\"{% static 'js/pwa.js' %}\" defer></script>" + nl
    idx = text.rfind("</body>")
    if idx == -1:
        sys.exit("base.html : </body> introuvable, ajoute pwa.js à la main.")
    text = text[:idx] + tag + text[idx:]
if text != original_base or "templates/base.html" in changed:
    base.write_bytes(text.encode("utf-8"))
    if "templates/base.html" not in changed:
        changed.append("templates/base.html")

# 3) core/urls.py ------------------------------------------------------------
urls = ROOT / "core" / "urls.py"
text = urls.read_bytes().decode("utf-8")
if "pwa-manifest" not in text:
    nl = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("from django.views.generic import RedirectView",
                        "from django.views.generic import RedirectView" + nl + "from core import pwa", 1)
    routes = (
        "    # ── PWA ──" + nl +
        "    path('manifest.webmanifest', pwa.manifest, name='pwa-manifest')," + nl +
        "    path('sw.js', pwa.service_worker, name='pwa-sw')," + nl +
        "    path('offline/', pwa.offline, name='pwa-offline')," + nl
    )
    text = text.replace("urlpatterns = [" + nl, "urlpatterns = [" + nl + routes, 1)
    urls.write_bytes(text.encode("utf-8"))
    changed.append("core/urls.py")

print("Fichiers modifiés :")
for c in changed:
    print("  -", c)
print("\nEnsuite : python manage.py collectstatic --noinput  (en production)")
