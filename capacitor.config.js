/**
 * Configuration Capacitor pour Linker (PWA + Conteneur Natif Android/iOS).
 *
 * Par défaut en développement, la WebView charge le serveur Django local :
 *   - Émulateur Android : http://10.0.2.2:8000
 *   - Appareil physique / Prod : définir CAPACITOR_SERVER_URL
 *     ex. CAPACITOR_SERVER_URL=https://linker.app npx cap sync
 */
const serverUrl = process.env.CAPACITOR_SERVER_URL || 'http://10.0.2.2:8000';
const isHttpDev = serverUrl.startsWith('http://');

/** @type {import('@capacitor/cli').CapacitorConfig} */
const config = {
  appId: 'com.linker.app',
  appName: 'Linker',
  webDir: 'capacitor_web',

  server: {
    url: serverUrl,
    cleartext: isHttpDev,
    androidScheme: isHttpDev ? 'http' : 'https',
  },

  plugins: {
    SplashScreen: {
      launchShowDuration: 1500,
      backgroundColor: '#2563eb',
      showSpinner: false,
      androidSpinnerStyle: 'small',
      splashFullScreen: true,
      splashImmersive: true,
    },
    PushNotifications: {
      presentationOptions: ['badge', 'sound', 'alert'],
    },
    StatusBar: {
      overlaysWebView: false,
      style: 'DARK',
      backgroundColor: '#2563eb',
    },
  },

  android: {
    allowMixedContent: isHttpDev,
    captureInput: true,
    webContentsDebuggingEnabled: isHttpDev,
  },

  ios: {
    contentInset: 'automatic',
    scrollEnabled: true,
  },
};

module.exports = config;
