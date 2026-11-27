/**
 * Linker — Intégration Capacitor
 *
 * Ce module détecte si l'app tourne dans un conteneur Capacitor (Android/iOS)
 * et active les fonctionnalités natives correspondantes :
 *   - Push notifications natives
 *   - Gestion du bouton retour Android
 *   - StatusBar stylée
 *   - Réseau natif (détection offline fiable)
 *   - SplashScreen
 *
 * Il est chargé après le DOM. Sur navigateur web classique (PWA),
 * toutes les APIs Capacitor se réplissent gracieusement vers les APIs web.
 */

(function () {
  'use strict';

  // ── Détection de l'environnement ──────────────────────────────────────────
  var IS_CAPACITOR = !!(window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());
  var IS_ANDROID   = IS_CAPACITOR && window.Capacitor.getPlatform() === 'android';
  var IS_IOS       = IS_CAPACITOR && window.Capacitor.getPlatform() === 'ios';

  if (IS_CAPACITOR) {
    document.documentElement.classList.add('is-capacitor');
    document.documentElement.classList.add(IS_ANDROID ? 'is-android' : 'is-ios');
    console.log('[Capacitor] Plateforme :', window.Capacitor.getPlatform());
  }

  // ── Utilitaire : import de plugin Capacitor (gestion d'erreur propre) ────
  function getPlugin(name) {
    try {
      return window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins[name];
    } catch (e) {
      return null;
    }
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 1. SPLASH SCREEN — cacher après chargement
  // ══════════════════════════════════════════════════════════════════════════
  if (IS_CAPACITOR) {
    document.addEventListener('DOMContentLoaded', function () {
      var SplashScreen = getPlugin('SplashScreen');
      if (SplashScreen) {
        setTimeout(function () {
          SplashScreen.hide({ fadeOutDuration: 300 });
        }, 500);
      }
    });
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 2. STATUS BAR — synchroniser avec le thème Linker
  // ══════════════════════════════════════════════════════════════════════════
  if (IS_CAPACITOR) {
    var StatusBar = getPlugin('StatusBar');
    if (StatusBar) {
      if (StatusBar.setOverlaysWebView) {
        StatusBar.setOverlaysWebView({ overlay: false }).catch(function () {});
      }
      StatusBar.setBackgroundColor({ color: '#2563eb' }).catch(function () {});
      // 'DARK' = texte blanc sur fond bleu (#2563eb)
      StatusBar.setStyle({ style: 'DARK' }).catch(function () {});
    }
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 3. PUSH NOTIFICATIONS
  // ══════════════════════════════════════════════════════════════════════════
  function syncPushToken(tokenValue) {
    if (!tokenValue) return;
    var userId = document.body && document.body.dataset ? document.body.dataset.userId : '';
    if (!userId) return;

    fetch('/api/push/register/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCSRFToken(),
      },
      body: JSON.stringify({
        token: tokenValue,
        platform: window.Capacitor.getPlatform(),
      }),
    }).catch(function (err) {
      console.warn('[Capacitor] Échec enregistrement token :', err);
    });
  }

  function setupPushNotifications() {
    var Push = getPlugin('PushNotifications');
    if (!Push) return;

    // Créer le canal Android (requis pour Android 8+ avec son et bannière)
    if (IS_ANDROID && Push.createChannel) {
      Push.createChannel({
        id: 'linker_default',
        name: 'Notifications Linker',
        description: 'Messages, propositions, livraisons et paiements Linker',
        importance: 4,
        visibility: 1,
        sound: 'default',
        vibration: true,
      }).catch(function () {});
    }

    // Si un token a déjà été reçu avant connexion, le synchroniser maintenant
    try {
      var cachedToken = localStorage.getItem('linker_push_token');
      if (cachedToken) syncPushToken(cachedToken);
    } catch (e) {}

    // Demander la permission
    Push.requestPermissions().then(function (result) {
      if (result.receive === 'granted') {
        return Push.register().catch(function (err) {
          console.warn('[Capacitor] Enregistrement push ignoré (Firebase non configuré ?) :', err);
        });
      } else {
        console.warn('[Capacitor] Push notifications refusées');
      }
    }).catch(function (err) {
      console.warn('[Capacitor] Permission push indisponible :', err);
    });

    // Enregistrement réussi → envoyer le token au backend Django (si connecté)
    Push.addListener('registration', function (token) {
      console.log('[Capacitor] Push token reçu');
      try {
        localStorage.setItem('linker_push_token', token.value);
      } catch (e) {}
      syncPushToken(token.value);
    });

    // Erreur d'enregistrement
    Push.addListener('registrationError', function (err) {
      console.error('[Capacitor] Erreur enregistrement push :', err);
    });

    // Notification reçue pendant que l'app est ouverte
    Push.addListener('pushNotificationReceived', function (notification) {
      console.log('[Capacitor] Notification reçue :', notification);
      // Afficher une notification dans l'UI de l'app si besoin
      showInAppNotification(notification.title, notification.body);
    });

    // Utilisateur a cliqué sur une notification
    Push.addListener('pushNotificationActionPerformed', function (action) {
      console.log('[Capacitor] Action notification :', action);
      var data = action.notification.data;
      if (data && data.url) {
        window.location.href = data.url; // naviguer vers l'URL cible
      }
    });
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 4. RÉSEAU NATIF — détection hors-ligne fiable
  // ══════════════════════════════════════════════════════════════════════════
  function setupNetwork() {
    var Network = getPlugin('Network');
    if (!Network) return;

    Network.addListener('networkStatusChange', function (status) {
      console.log('[Capacitor] Réseau :', status.connected ? 'connecté' : 'déconnecté', status.connectionType);
      window.dispatchEvent(new CustomEvent(status.connected ? 'online' : 'offline'));
    });
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 5. BOUTON RETOUR ANDROID — empêcher fermeture accidentelle
  // ══════════════════════════════════════════════════════════════════════════
  function setupBackButton() {
    if (!IS_ANDROID) return;
    var App = getPlugin('App');
    if (!App) return;

    App.addListener('backButton', function (data) {
      if (data.canGoBack) {
        window.history.back();
      } else {
        // Sur la page d'accueil : confirmer avant de fermer
        if (confirm('Quitter Linker ?')) {
          App.exitApp();
        }
      }
    });
  }

  // ══════════════════════════════════════════════════════════════════════════
  // 6. CAMÉRA — helper global pour photo de profil
  // ══════════════════════════════════════════════════════════════════════════
  window.LinkerCamera = {
    takePhoto: function (callback) {
      var Camera = getPlugin('Camera');
      if (!Camera) {
        // Fallback : input file natif
        var input = document.createElement('input');
        input.type = 'file';
        input.accept = 'image/*';
        input.onchange = function (e) { callback(null, e.target.files[0]); };
        input.click();
        return;
      }
      Camera.getPhoto({
        quality: 85,
        allowEditing: true,
        resultType: 'base64',  // 'base64' | 'uri' | 'dataUrl'
        source: 'PROMPT',      // laisser l'utilisateur choisir caméra ou galerie
      }).then(function (image) {
        callback(null, image);
      }).catch(function (err) {
        if (err !== 'User cancelled photos app') {
          callback(err, null);
        }
      });
    }
  };

  // ══════════════════════════════════════════════════════════════════════════
  // 7. HAPTICS — feedback tactile sur actions importantes
  // ══════════════════════════════════════════════════════════════════════════
  window.LinkerHaptics = {
    impact: function (style) {
      var Haptics = getPlugin('Haptics');
      if (!Haptics) return;
      Haptics.impact({ style: style || 'Medium' });
    },
    success: function () {
      var Haptics = getPlugin('Haptics');
      if (!Haptics) return;
      Haptics.notification({ type: 'SUCCESS' });
    },
    error: function () {
      var Haptics = getPlugin('Haptics');
      if (!Haptics) return;
      Haptics.notification({ type: 'ERROR' });
    }
  };

  // ══════════════════════════════════════════════════════════════════════════
  // UTILITAIRES PRIVÉS
  // ══════════════════════════════════════════════════════════════════════════

  function getCSRFToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) return meta.getAttribute('content');
    var cookie = document.cookie.match(/csrftoken=([^;]+)/);
    return cookie ? cookie[1] : '';
  }

  function showInAppNotification(title, body) {
    // Réutilise SweetAlert2 si disponible
    if (window.Swal) {
      window.Swal.fire({
        toast: true,
        position: 'top-end',
        icon: 'info',
        title: title,
        text: body,
        showConfirmButton: false,
        timer: 4000,
      });
    }
  }

  // ── Initialisation ────────────────────────────────────────────────────────
  document.addEventListener('DOMContentLoaded', function () {
    if (IS_CAPACITOR) {
      setupPushNotifications();
      setupNetwork();
      setupBackButton();
      console.log('[Capacitor] Initialisé sur', window.Capacitor.getPlatform());
    }
  });

})();
