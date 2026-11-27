/**
 * Configuration Capacitor pour Linker (PWA + Conteneur Natif Android/iOS).
 *
 * Par défaut, la WebView charge le domaine de production https://linker.app.
 * Pour tester en développement local, définir CAPACITOR_SERVER_URL :
 *   - Émulateur Android : $env:CAPACITOR_SERVER_URL="http://10.0.2.2:8000"; npx cap sync
 */
const serverUrl = process.env.CAPACITOR_SERVER_URL || 'https://linker.app';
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
