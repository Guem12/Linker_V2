/**
 * Linker PWA : enregistrement du service worker, bouton « Installer »
 * et bandeau hors ligne.
 */
(function () {
  'use strict';

  // ── Service worker ──
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function (err) {
        console.warn('[PWA] Enregistrement du service worker impossible :', err);
      });
    });
  }

  function isStandalone() {
    return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
  }

  function store(key, value) {
    try { if (value === undefined) return localStorage.getItem(key); localStorage.setItem(key, value); } catch (e) { return null; }
  }

  // ── Bandeau hors ligne ──
  var banner;
  function showOffline(offline) {
    if (!banner) {
      banner = document.createElement('div');
      banner.setAttribute('role', 'status');
      banner.textContent = 'Vous êtes hors ligne. Certaines fonctions sont indisponibles.';
      banner.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2000;padding:8px 12px;' +
        'background:#1e293b;color:#fff;font:500 .85rem/1.3 Inter,system-ui,sans-serif;text-align:center;display:none;';
      document.body.appendChild(banner);
    }
    banner.style.display = offline ? 'block' : 'none';
  }
  window.addEventListener('offline', function () { showOffline(true); });
  window.addEventListener('online', function () { showOffline(false); });
  document.addEventListener('DOMContentLoaded', function () { if (!navigator.onLine) showOffline(true); });

  // ── Bouton « Installer l'application » (Chrome / Edge / Android) ──
  var deferredPrompt = null;
  var installBtn = null;

  function ensureButton() {
    if (installBtn) return installBtn;
    installBtn = document.createElement('button');
    installBtn.type = 'button';
    installBtn.innerHTML = '<i class="fa-solid fa-download me-1"></i> Installer l\u2019application';
    installBtn.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:1990;border:0;border-radius:999px;' +
      'padding:10px 16px;background:#2563eb;color:#fff;font:600 .85rem Inter,system-ui,sans-serif;' +
      'box-shadow:0 6px 18px rgba(0,0,0,.25);cursor:pointer;display:none;';
    installBtn.addEventListener('click', function () {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      deferredPrompt.userChoice.then(function (choice) {
        if (choice.outcome !== 'accepted') store('linker_pwa_install_dismissed', String(Date.now()));
        deferredPrompt = null;
        installBtn.style.display = 'none';
      });
    });
    document.body.appendChild(installBtn);
    return installBtn;
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    if (isStandalone()) return;
    var dismissed = parseInt(store('linker_pwa_install_dismissed') || '0', 10);
    if (dismissed && Date.now() - dismissed < 7 * 24 * 3600 * 1000) return; // pas de relance avant 7 jours
    var show = function () { ensureButton().style.display = 'inline-block'; };
    if (document.body) show(); else document.addEventListener('DOMContentLoaded', show);
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    if (installBtn) installBtn.style.display = 'none';
  });
})();
