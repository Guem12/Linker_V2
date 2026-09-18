"""
Modération du texte des messages de la messagerie interne : les messages
contenant des contenus interdits (contournement hors plateforme, paiement
direct, propos inappropriés, liens externes) ou des coordonnées de contact
doivent être BLOQUÉS avant enregistrement — sur les vues HTTP client et
prestataire comme sur l'utilitaire commun utilisé par le WebSocket.
"""
from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User
from services.models import Conversation, Message
from services.utils import message_moderation_error


class MessageModerationUtilTest(TestCase):
    """Tests unitaires de l'utilitaire commun (HTTP + WebSocket)."""

    def test_message_propre_est_autorise(self):
        self.assertIsNone(message_moderation_error(
            "Bonjour, je peux commencer la configuration du réseau lundi matin."
        ))

    def test_message_court_est_autorise(self):
        # Pas de contrôle de complétude sur la messagerie : un « OK ! » est légitime.
        self.assertIsNone(message_moderation_error("OK !"))
        self.assertIsNone(message_moderation_error(""))
        self.assertIsNone(message_moderation_error(None))

    def test_whatsapp_est_bloque(self):
        err = message_moderation_error(
            "Écrivez-moi sur whatsapp, je réponds plus vite là-bas."
        )
        self.assertIsNotNone(err)
        self.assertIn("hors plateforme", err)

    def test_paiement_direct_est_bloque(self):
        err = message_moderation_error(
            "Vous pouvez payer en espèces directement à la livraison."
        )
        self.assertIsNotNone(err)
        self.assertIn("paiement hors plateforme", err)

    def test_lien_externe_est_bloque(self):
        err = message_moderation_error(
            "La maquette est ici : https://demo.example.com/maquette"
        )
        self.assertIsNotNone(err)
        self.assertIn("lien externe", err)

    def test_insulte_est_bloquee(self):
        err = message_moderation_error("Espèce de connard, faites le travail.")
        self.assertIsNotNone(err)
        self.assertIn("langage inapproprié", err)

    def test_email_est_toujours_bloque(self):
        err = message_moderation_error("Contact : jean.dupont@gmail.com")
        self.assertIsNotNone(err)
        self.assertIn("adresse email", err)

    def test_faux_positifs_acceptes(self):
        # « cash-flow », « signal », « message » ne doivent pas bloquer.
        self.assertIsNone(message_moderation_error(
            "Le cash-flow prévisionnel figurera dans le tableau de bord ; un "
            "signal de confirmation sera envoyé après chaque étape."
        ))

    def test_categories_cumulees(self):
        err = message_moderation_error(
            "Contactez-moi sur telegram et payez en espèces."
        )
        self.assertIsNotNone(err)
        self.assertIn("hors plateforme", err)
        self.assertIn("paiement hors plateforme", err)


class ConversationModerationFlowTest(TestCase):
    """Intégration : les vues HTTP de messagerie bloquent le message non conforme."""

    @classmethod
    def setUpTestData(cls):
        cls.client_user = User.objects.create_user(
            username='modclient', email='modclient@t.co',
            password='TestPass123!', role='CLIENT', is_active=True,
        )
        cls.provider_user = User.objects.create_user(
            username='modprovider', email='modprovider@t.co',
            password='TestPass123!', role='PRESTATAIRE', is_active=True,
        )
        cls.conversation = Conversation.objects.create(
            client=cls.client_user, provider=cls.provider_user,
        )

    def setUp(self):
        self.http = Client()

    def _post_message(self, user, url_name, content):
        self.http.force_login(user)
        return self.http.post(
            reverse(url_name, args=[self.conversation.pk]),
            {'content': content},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

    def test_vue_client_bloque_whatsapp(self):
        resp = self._post_message(
            self.client_user, 'client_conversation_detail',
            "Ajoutez-moi sur whatsapp pour finir la discussion.",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Message.objects.exists())

    def test_vue_client_bloque_email(self):
        resp = self._post_message(
            self.client_user, 'client_conversation_detail',
            "Écrivez à contact@exemple.com pour la facturation.",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Message.objects.exists())

    def test_vue_client_accepte_message_propre(self):
        resp = self._post_message(
            self.client_user, 'client_conversation_detail',
            "Parfait, je valide le planning de lundi.",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(Message.objects.filter(
            conversation=self.conversation,
            content__icontains="je valide le planning",
        ).exists())

    def test_vue_prestataire_bloque_paiement_direct(self):
        resp = self._post_message(
            self.provider_user, 'provider_conversation_detail',
            "Réglez en espèces au technicien, sans passer par la plateforme.",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Message.objects.exists())

    def test_vue_prestataire_accepte_message_propre(self):
        resp = self._post_message(
            self.provider_user, 'provider_conversation_detail',
            "Je passe demain à 9h pour l'installation.",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(Message.objects.filter(
            conversation=self.conversation,
            content__icontains="9h pour l'installation",
        ).exists())
