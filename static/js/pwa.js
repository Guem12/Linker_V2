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
    var isCapacitor = !!(window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());
    return isCapacitor || window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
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

  // ── Bouton « Installer l'application » dans le footer (Chrome / Edge / Android) ──
  var deferredPrompt = null;

  function getInstallButton() {
    var btn = document.getElementById('pwa-install-btn') || document.querySelector('[data-pwa-install]');
    if (!btn) return null;
    if (!btn.dataset.pwaBound) {
      btn.dataset.pwaBound = 'true';
      btn.addEventListener('click', function () {
        if (!deferredPrompt) return;
        deferredPrompt.prompt();
        deferredPrompt.userChoice.then(function (choice) {
          if (choice.outcome !== 'accepted') store('linker_pwa_install_dismissed', String(Date.now()));
          deferredPrompt = null;
          hideInstallButton();
        });
      });
    }
    return btn;
  }

  function showInstallButton() {
    var btn = getInstallButton();
    if (!btn) return;
    btn.classList.remove('d-none');
    btn.classList.add('d-inline-flex');
  }

  function hideInstallButton() {
    var btn = document.getElementById('pwa-install-btn') || document.querySelector('[data-pwa-install]');
    if (!btn) return;
    btn.classList.add('d-none');
    btn.classList.remove('d-inline-flex');
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    if (isStandalone()) return;
    var dismissed = parseInt(store('linker_pwa_install_dismissed') || '0', 10);
    if (dismissed && Date.now() - dismissed < 7 * 24 * 3600 * 1000) return; // pas de relance avant 7 jours
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', showInstallButton, { once: true });
    } else {
      showInstallButton();
    }
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    hideInstallButton();
  });
})();
