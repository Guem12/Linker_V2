# -*- coding: utf-8 -*-
"""Tests d'intégration pour les vues admin d'audit :
- Missions (ServiceRequest) : liste, détail, suppression
- Livraisons (Delivery) : liste, détail
- Conversations : liste, détail avec messages
- Contrôle d'accès (non-admin refusé)
"""
from datetime import timedelta

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.messages import get_messages

from accounts.models import User, ProviderProfile
from services.models import (
    ServiceRequest, Proposal, Delivery,
    Conversation, Message, Subscription,
    ensure_default_subscription_plans,
)


class AdminAuditBaseTest(TestCase):
    """Base commune : crée un admin, un client, un prestataire, et des objets métier."""

    def setUp(self):
        plans = {p.name: p for p in ensure_default_subscription_plans()}
        free = plans['Gratuit']

        self.admin = User.objects.create_superuser(
            username='audit_admin', email='audit_admin@test.com',
            password='Admin12345!',
        )
        self.client_user = User.objects.create_user(
            username='audit_client', email='audit_client@test.com',
            password='Pass12345!', role=User.Role.CLIENT,
        )
        self.provider = User.objects.create_user(
            username='audit_provider', email='audit_provider@test.com',
            password='Pass12345!', role=User.Role.PRESTATAIRE,
        )
        ProviderProfile.objects.get_or_create(user=self.provider)

        for u in (self.client_user, self.provider):
            Subscription.objects.create(
                user=u, plan=free, is_active=True,
                end_date=timezone.now() + timedelta(days=30),
            )

        self.service_request = ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission audit test',
            description='Description de test pour audit',
            budget_fcfa=200000,
            deadline=timezone.now() + timedelta(days=14),
            status=ServiceRequest.Status.OPEN,
            payment_status='pending',
        )

        self.proposal = Proposal.objects.create(
            provider=self.provider,
            service_request=self.service_request,
            price_fcfa=200000,
            message='Proposition test',
            delivery_days=7,
            status=Proposal.Status.ACCEPTED,
        )

        self.delivery = Delivery.objects.create(
            service_request=self.service_request,
            provider=self.provider,
            description='Livrable test',
        )

        self.conversation = Conversation.objects.create(
            client=self.client_user,
            provider=self.provider,
            service_request=self.service_request,
        )
        self.msg1 = Message.objects.create(
            conversation=self.conversation,
            sender=self.client_user,
            content='Bonjour, voici le brief.',
        )
        self.msg2 = Message.objects.create(
            conversation=self.conversation,
            sender=self.provider,
            content='Merci, je commence.',
            is_read=True,
        )

        self._admin_login()

    def _admin_login(self):
        self.client.force_login(self.admin)

    def _non_admin_login(self):
        self.client.force_login(self.client_user)


# ─── ADMIN REQUEST (MISSION) AUDIT ───────────────────────────────────────


class AdminRequestListViewTest(AdminAuditBaseTest):
    """Tests de la liste admin des missions."""

    def test_liste_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_requests'))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/request_list.html')

    def test_liste_affiche_la_mission(self):
        resp = self.client.get(reverse('admin_requests'))
        self.assertContains(resp, 'Mission audit test')
        self.assertContains(resp, self.client_user.display_name)

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_requests'))
        self.assertEqual(resp.status_code, 302)

    def test_anonyme_redirige(self):
        self.client.logout()
        resp = self.client.get(reverse('admin_requests'))
        self.assertEqual(resp.status_code, 302)


class AdminRequestDetailViewTest(AdminAuditBaseTest):
    """Tests du détail d'une mission pour audit admin."""

    def test_detail_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_request_detail', args=[self.service_request.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/request_detail.html')
        self.assertContains(resp, 'Mission audit test')
        self.assertContains(resp, '200')

    def test_detail_affiche_le_client(self):
        resp = self.client.get(reverse('admin_request_detail', args=[self.service_request.id]))
        self.assertContains(resp, self.client_user.display_name)

    def test_detail_affiche_prestataires_disponibles(self):
        resp = self.client.get(reverse('admin_request_detail', args=[self.service_request.id]))
        self.assertContains(resp, self.provider.display_name)

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_request_detail', args=[self.service_request.id]))
        self.assertEqual(resp.status_code, 302)


class AdminRequestDeleteViewTest(AdminAuditBaseTest):
    """Tests de suppression d'une mission par l'admin."""

    def test_suppression_mission_reussie(self):
        new_sr = ServiceRequest.objects.create(
            client=self.client_user, title='À supprimer',
            description='test', status=ServiceRequest.Status.OPEN,
        )
        resp = self.client.post(reverse('admin_request_delete', args=[new_sr.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(ServiceRequest.objects.filter(id=new_sr.id).exists())

    def test_suppression_reduit_le_nombre_de_missions(self):
        count_before = ServiceRequest.objects.count()
        new_sr = ServiceRequest.objects.create(
            client=self.client_user, title='À supprimer 2',
            description='test', status=ServiceRequest.Status.OPEN,
        )
        self.assertEqual(ServiceRequest.objects.count(), count_before + 1)
        resp = self.client.post(reverse('admin_request_delete', args=[new_sr.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(ServiceRequest.objects.count(), count_before)


class AdminRequestAssignProviderViewTest(AdminAuditBaseTest):
    """Tests de l'assignation manuelle d'un prestataire à une mission."""

    def test_assignation_reussie(self):
        resp = self.client.post(
            reverse('admin_assign_provider', args=[self.service_request.id]),
            {'provider_id': self.provider.id},
        )
        self.assertEqual(resp.status_code, 302)
        self.service_request.refresh_from_db()
        self.assertEqual(self.service_request.status, ServiceRequest.Status.IN_PROGRESS)

    def test_proposition_creee_apres_assignation(self):
        # Supprimer la proposition existante pour tester la création
        Proposal.objects.filter(
            service_request=self.service_request, provider=self.provider
        ).delete()
        resp = self.client.post(
            reverse('admin_assign_provider', args=[self.service_request.id]),
            {'provider_id': self.provider.id},
        )
        self.assertTrue(
            Proposal.objects.filter(
                service_request=self.service_request, provider=self.provider,
                status='accepted',
            ).exists()
        )


# ─── ADMIN DELIVERY AUDIT ────────────────────────────────────────────────


class AdminDeliveryListViewTest(AdminAuditBaseTest):
    """Tests de la liste admin des livraisons."""

    def test_liste_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_deliveries'))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/delivery_list.html')

    def test_liste_affiche_la_livraison(self):
        resp = self.client.get(reverse('admin_deliveries'))
        self.assertContains(resp, 'Mission audit test')
        self.assertContains(resp, self.provider.display_name)

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_deliveries'))
        self.assertEqual(resp.status_code, 302)


class AdminDeliveryDetailViewTest(AdminAuditBaseTest):
    """Tests du détail d'une livraison pour audit admin."""

    def test_detail_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_delivery_detail', args=[self.delivery.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/delivery_detail.html')
        self.assertContains(resp, 'Livrable test')

    def test_detail_affiche_le_prestataire(self):
        resp = self.client.get(reverse('admin_delivery_detail', args=[self.delivery.id]))
        self.assertContains(resp, self.provider.display_name)

    def test_detail_affiche_la_mission(self):
        resp = self.client.get(reverse('admin_delivery_detail', args=[self.delivery.id]))
        self.assertContains(resp, 'Mission audit test')

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_delivery_detail', args=[self.delivery.id]))
        self.assertEqual(resp.status_code, 302)


# ─── ADMIN CONVERSATION AUDIT ────────────────────────────────────────────


class AdminConversationListViewTest(AdminAuditBaseTest):
    """Tests de la liste admin des conversations."""

    def test_liste_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_conversations'))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/conversation_list.html')

    def test_liste_affiche_la_conversation(self):
        resp = self.client.get(reverse('admin_conversations'))
        self.assertContains(resp, self.client_user.display_name)
        self.assertContains(resp, self.provider.display_name)

    def test_dernier_message_annotation_fonctionne(self):
        resp = self.client.get(reverse('admin_conversations'))
        convs = resp.context['conversations']
        self.assertTrue(convs.exists(), 'Au moins une conversation doit apparaître')
        conv = convs.first()
        self.assertIsNotNone(conv.last_message, "L'annotation last_message doit être peuplée")
        self.assertIsNotNone(conv.last_message_at, "L'annotation last_message_at doit être peuplée")

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_conversations'))
        self.assertEqual(resp.status_code, 302)


class AdminConversationDetailViewTest(AdminAuditBaseTest):
    """Tests du détail d'une conversation pour audit admin."""

    def test_detail_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_conversation_detail', args=[self.conversation.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'services/admin/conversation_detail.html')

    def test_detail_affiche_tous_les_messages(self):
        resp = self.client.get(reverse('admin_conversation_detail', args=[self.conversation.id]))
        self.assertContains(resp, 'Bonjour, voici le brief.')
        self.assertContains(resp, 'Merci, je commence.')

    def test_detail_affiche_le_client(self):
        resp = self.client.get(reverse('admin_conversation_detail', args=[self.conversation.id]))
        self.assertContains(resp, self.client_user.display_name)

    def test_detail_affiche_le_prestataire(self):
        resp = self.client.get(reverse('admin_conversation_detail', args=[self.conversation.id]))
        self.assertContains(resp, self.provider.display_name)

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_conversation_detail', args=[self.conversation.id]))
        self.assertEqual(resp.status_code, 302)


# ─── ACCÈS GÉNÉRAL / SÉCURITÉ ───────────────────────────────────────────


class AdminAccessControlTest(AdminAuditBaseTest):
    """Vérifie que toutes les vues d'audit bloquent les non-admins."""

    def setUp(self):
        super().setUp()
        self._non_admin_login()
        self.urls = [
            ('admin_requests', []),
            ('admin_request_detail', [self.service_request.id]),
            ('admin_deliveries', []),
            ('admin_delivery_detail', [self.delivery.id]),
            ('admin_conversations', []),
            ('admin_conversation_detail', [self.conversation.id]),
        ]

    def test_toutes_les_vues_audit_redirigent_non_admin(self):
        for url_name, args in self.urls:
            with self.subTest(url=url_name):
                resp = self.client.get(reverse(url_name, args=args))
                self.assertEqual(
                    resp.status_code, 302,
                    f"{url_name} devrait rediriger un non-admin"
                )


class AdminExportProvidersCSVTest(AdminAuditBaseTest):
    """Test de l'export CSV des prestataires."""

    def test_csv_accessible_par_admin(self):
        resp = self.client.get(reverse('admin_export_providers'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')

    def test_csv_contient_le_prestataire(self):
        resp = self.client.get(reverse('admin_export_providers'))
        content = resp.content.decode('utf-8')
        self.assertIn(self.provider.username, content)

    def test_non_admin_redirige(self):
        self._non_admin_login()
        resp = self.client.get(reverse('admin_export_providers'))
        self.assertEqual(resp.status_code, 302)
