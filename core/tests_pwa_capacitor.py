from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from services.models import Notification, PushDevice
from services.push_service import send_push_notification

User = get_user_model()


class PWACapacitorIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="cap_user",
            email="cap_user@example.com",
            password="StrongPassword123!",
        )
        self.other_user = User.objects.create_user(
            username="cap_user_2",
            email="cap_user_2@example.com",
            password="StrongPassword123!",
        )

    def test_manifest_and_sw_include_capacitor_bridge(self):
        manifest_resp = self.client.get(reverse("pwa-manifest"))
        self.assertEqual(manifest_resp.status_code, 200)
        self.assertEqual(manifest_resp["Content-Type"], "application/manifest+json")

        sw_resp = self.client.get(reverse("pwa-sw"))
        self.assertEqual(sw_resp.status_code, 200)
        self.assertIn("capacitor_bridge.js", sw_resp.content.decode("utf-8"))

    def test_base_template_loads_capacitor_bridge(self):
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "js/capacitor_bridge.js")
        self.assertContains(resp, 'id="pwa-install-btn"')

    def test_push_register_requires_authentication(self):
        resp = self.client.post(
            reverse("api-push-register"),
            data='{"token":"abc","platform":"android"}',
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 401)

    def test_push_register_persists_reassigns_and_unregisters_device(self):
        self.client.force_login(self.user)

        bad_resp = self.client.post(
            reverse("api-push-register"),
            data='{"token":"","platform":"android"}',
            content_type="application/json",
        )
        self.assertEqual(bad_resp.status_code, 400)

        ok_resp = self.client.post(
            reverse("api-push-register"),
            data='{"token":"fcm-token-123","platform":"android"}',
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json(), {"ok": True, "platform": "android"})

        device = PushDevice.objects.get(token="fcm-token-123")
        self.assertEqual(device.user, self.user)
        self.assertEqual(device.platform, "android")
        self.assertTrue(device.is_active)

        # Un autre utilisateur sur le même appareil récupère le token proprement
        self.client.force_login(self.other_user)
        reassign_resp = self.client.post(
            reverse("api-push-register"),
            data='{"token":"fcm-token-123","platform":"android"}',
            content_type="application/json",
        )
        self.assertEqual(reassign_resp.status_code, 200)
        device.refresh_from_db()
        self.assertEqual(device.user, self.other_user)
        self.assertEqual(PushDevice.objects.filter(token="fcm-token-123").count(), 1)

        # Désactivation à la déconnexion
        unreg_resp = self.client.post(
            reverse("api-push-unregister"),
            data='{"token":"fcm-token-123"}',
            content_type="application/json",
        )
        self.assertEqual(unreg_resp.status_code, 200)
        device.refresh_from_db()
        self.assertFalse(device.is_active)

    @patch("services.push_service._get_firebase_app", return_value=object())
    def test_send_push_notification_and_deactivate_unregistered(self, _mock_app):
        from firebase_admin import messaging

        d_valid = PushDevice.objects.create(user=self.user, token="valid-tok", platform="android")
        d_dead = PushDevice.objects.create(user=self.user, token="dead-tok", platform="ios")

        def fake_send(msg, app=None):
            responses = []
            for tok in msg.tokens:
                if tok == "valid-tok":
                    responses.append(SimpleNamespace(success=True, exception=None))
                else:
                    responses.append(
                        SimpleNamespace(success=False, exception=messaging.UnregisteredError("expired"))
                    )
            return SimpleNamespace(success_count=1, responses=responses)

        with patch.object(messaging, "send_each_for_multicast", side_effect=fake_send) as mock_send:
            sent = send_push_notification(
                self.user.pk,
                "Nouveau message",
                "Vous avez reçu un message.",
                link="/services/chat/1/",
                notif_type="message_recu",
            )

        self.assertEqual(sent, 1)
        mock_send.assert_called_once()
        d_valid.refresh_from_db()
        d_dead.refresh_from_db()
        self.assertTrue(d_valid.is_active)
        self.assertFalse(d_dead.is_active)

    def test_notification_created_triggers_push_signal(self):
        with self.captureOnCommitCallbacks(execute=True), patch(
            "services.push_service.send_push_notification_async"
        ) as mock_async:
            Notification.objects.create(
                user=self.user,
                type=Notification.NotificationType.MESSAGE_RECEIVED,
                title="Test notif",
                message="Contenu",
                link="/services/",
            )

        mock_async.assert_called_once_with(
            self.user.pk,
            "Test notif",
            "Contenu",
            link="/services/",
            notif_type=Notification.NotificationType.MESSAGE_RECEIVED,
        )
