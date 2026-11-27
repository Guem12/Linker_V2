"""
Service d'envoi des notifications push Firebase Cloud Messaging (FCM)
pour les applications natives Capacitor (Android / iOS).

Configuration serveur requise pour l'envoi réel :
  - FIREBASE_CREDENTIALS_PATH : chemin vers la clé JSON de compte de service
    Firebase (téléchargée depuis Console Firebase > Paramètres du projet >
    Comptes de service > Générer une nouvelle clé privée), OU
  - FIREBASE_CREDENTIALS_JSON : contenu JSON brut de cette clé (pratique en prod).

Sans identifiants configurés, le service reste inactif sans lever d'erreur.
"""
import glob
import json
import logging
import os

from django.conf import settings

from .email_service import async_if_eager
from .models import PushDevice

logger = logging.getLogger('services')

_firebase_app = None
_firebase_init_attempted = False


def _get_firebase_app():
    """Initialise et met en cache l'instance Firebase Admin si configurée."""
    global _firebase_app, _firebase_init_attempted
    if _firebase_app is not None:
        return _firebase_app
    if _firebase_init_attempted:
        return None
    _firebase_init_attempted = True

    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        logger.warning("firebase-admin non installé : notifications push désactivées.")
        return None

    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    cred = None
    raw_json = getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '') or os.getenv('FIREBASE_CREDENTIALS_JSON', '')
    cred_path = getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '') or os.getenv('FIREBASE_CREDENTIALS_PATH', '')

    if cred_path and not os.path.isabs(cred_path):
        cred_path = os.path.join(settings.BASE_DIR, cred_path)

    try:
        if raw_json and raw_json.strip():
            cred = credentials.Certificate(json.loads(raw_json))
        elif cred_path and os.path.exists(cred_path):
            cred = credentials.Certificate(cred_path)
        else:
            candidates = [os.path.join(settings.BASE_DIR, 'firebase-service-account.json')]
            candidates.extend(sorted(glob.glob(os.path.join(settings.BASE_DIR, '*firebase-adminsdk*.json'))))
            for candidate in candidates:
                if os.path.exists(candidate):
                    cred = credentials.Certificate(candidate)
                    break
    except Exception as exc:
        logger.error("Identifiants Firebase invalides : %s", exc)
        return None

    if cred is None:
        logger.debug("Aucun compte de service Firebase configuré : push FCM ignoré.")
        return None

    try:
        _firebase_app = firebase_admin.initialize_app(cred)
        return _firebase_app
    except Exception as exc:
        logger.error("Initialisation Firebase Admin échouée : %s", exc)
        return None


def send_push_notification(user_id, title, body, link='', notif_type=''):
    """Envoie une notification push FCM à tous les appareils actifs d'un utilisateur."""
    devices = list(
        PushDevice.objects.filter(user_id=user_id, is_active=True).values_list('id', 'token')
    )
    if not devices:
        return 0

    app = _get_firebase_app()
    if app is None:
        return 0

    from firebase_admin import exceptions as fb_exceptions
    from firebase_admin import messaging

    tokens = [token for _, token in devices]
    data_payload = {
        'url': str(link or '/'),
        'type': str(notif_type or ''),
    }

    message = messaging.MulticastMessage(
        notification=messaging.Notification(
            title=str(title or 'Linker')[:200],
            body=str(body or '')[:500],
        ),
        data=data_payload,
        android=messaging.AndroidConfig(
            priority='high',
            notification=messaging.AndroidNotification(
                channel_id='linker_default',
                sound='default',
                color='#2563eb',
            ),
        ),
        apns=messaging.APNSConfig(
            payload=messaging.APNSPayload(
                aps=messaging.Aps(sound='default', badge=1),
            ),
        ),
        tokens=tokens,
    )

    try:
        response = messaging.send_each_for_multicast(message, app=app)
    except Exception as exc:
        logger.error("Erreur lors de l'envoi FCM à l'utilisateur %s : %s", user_id, exc)
        return 0

    invalid_tokens = []
    for idx, send_resp in enumerate(response.responses):
        if send_resp.success:
            continue
        exc = send_resp.exception
        if isinstance(exc, (messaging.UnregisteredError, messaging.SenderIdMismatchError, fb_exceptions.InvalidArgumentError)):
            invalid_tokens.append(tokens[idx])
        else:
            logger.warning("Échec push FCM (token %s…): %s", tokens[idx][:12], exc)

    if invalid_tokens:
        PushDevice.objects.filter(token__in=invalid_tokens).update(is_active=False)

    return response.success_count


@async_if_eager
def send_push_notification_async(user_id, title, body, link='', notif_type=''):
    """Version asynchrone (thread d'arrière-plan en mode eager) de send_push_notification."""
    return send_push_notification(user_id, title, body, link=link, notif_type=notif_type)
