from django.urls import path, include, re_path
from django.views.static import serve
from services.views import HomeView
from django.conf import settings
from django.contrib import admin
from django.views.generic import RedirectView
from core import pwa

urlpatterns = [
    # ── PWA & Capacitor ──
    path('manifest.webmanifest', pwa.manifest, name='pwa-manifest'),
    path('sw.js', pwa.service_worker, name='pwa-sw'),
    path('offline/', pwa.offline, name='pwa-offline'),
    path('api/push/register/', pwa.push_register, name='api-push-register'),
    path('api/push/unregister/', pwa.push_unregister, name='api-push-unregister'),
    path('admin/', admin.site.urls),
    path('', HomeView.as_view(), name='home'),
    path('accounts/', include('accounts.urls')),
    path('services/', include('services.urls')),
    # Redirection explicite pour éviter les 404 sur /services
    path('services', RedirectView.as_view(url='/services/', permanent=True)),
]
if settings.DEBUG:
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    ]
