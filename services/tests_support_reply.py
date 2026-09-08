"""
Reproduction du bug signalé : « quand l'admin essaie de répondre par message
à propos d'un ticket de support, ça ne passe pas ».
"""
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from services.models import SupportTicket, SupportMessage


class AdminSupportReplyTests(TestCase):

    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_sup', email='admin_sup@example.com',
            password='pass12345!', role=User.Role.ADMIN,
            is_staff=True, is_superuser=True,
        )
        self.user = User.objects.create_user(
            username='user_sup', email='user_sup@example.com',
            password='pass12345!', role=User.Role.CLIENT,
        )
        self.ticket = SupportTicket.objects.create(
            user=self.user, subject='Problème de paiement',
        )

    def test_admin_reply_is_saved(self):
        from django.utils import timezone
        self.client.force_login(self.admin)
        url = reverse('admin_support_ticket_detail', args=[self.ticket.pk])
        resp = self.client.post(url, {
            'message': 'Nous avons vérifié, votre paiement est en cours de traitement.',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            SupportMessage.objects.filter(ticket=self.ticket, is_admin_reply=True).count(),
            1,
            "La réponse admin doit être enregistrée.",
        )
        ticket = SupportTicket.objects.get(pk=self.ticket.pk)
        self.assertIsNotNone(ticket.first_response_at, "La 1re réponse doit horodater le SLA.")
        # Le ticket ne reste pas bloqué sur « nouveau » après une réponse.
        self.assertEqual(ticket.status, SupportTicket.Status.IN_PROGRESS)
        # L'utilisateur est notifié de la réponse.
        from services.models import Notification
        notif = Notification.objects.filter(user=self.user, type='message_recu').first()
        self.assertIsNotNone(notif, "L'utilisateur doit être notifié de la réponse.")
        self.assertIn(str(self.ticket.pk), notif.link)
        self.assertFalse(ticket.resolved_at)

    def test_user_sees_admin_reply_on_own_ticket(self):
        self.client.force_login(self.admin)
        url = reverse('admin_support_ticket_detail', args=[self.ticket.pk])
        self.client.post(url, {'message': 'Réponse de test.'})

        self.client.force_login(self.user)
        resp = self.client.get(reverse('support_ticket_detail', args=[self.ticket.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Réponse de test.')

    def test_status_change_to_resolved_stamps_resolved_at(self):
        """Passer le ticket en « résolu » horodate resolved_at."""
        self.client.force_login(self.admin)
        url = reverse('admin_support_ticket_detail', args=[self.ticket.pk])
        self.client.post(url, {'status': 'resolu'})
        ticket = SupportTicket.objects.get(pk=self.ticket.pk)
        self.assertEqual(ticket.status, SupportTicket.Status.RESOLVED)
        self.assertIsNotNone(ticket.resolved_at)

        # Réouverture : l'horodatage est retiré.
        self.client.post(url, {'status': 'en_cours'})
        ticket.refresh_from_db()
        self.assertIsNone(ticket.resolved_at)
