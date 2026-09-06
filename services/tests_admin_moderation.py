# -*- coding: utf-8 -*-
"""Tests du back-office admin mis à jour :

1. Pages de modération : demandes d'annulation & paiements partiels
   (accès super-admin, décisions accept/refus → mouvements réels des fonds).
2. Fiches utilisateur / mission : taux de complétion, états financiers.
"""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, ProviderProfile
from services.models import (
    Transaction, ServiceRequest, Proposal, Wallet,
    CancellationRequest, PartialPaymentProposal, Delivery,
    PlatformConfig, PlatformWallet, Notification, Dispute,
)
from services.cancel_logic import request_mission_cancellation
from services.partial_settlement_logic import propose_partial_payment


def make_user(role, username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role,
    )
    Wallet.objects.get_or_create(user=u)
    if role == User.Role.PRESTATAIRE:
        ProviderProfile.objects.get_or_create(user=u)
    return u


def make_admin():
    return User.objects.create_user(
        username='admin_modo', email='admin_modo@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True,
    )


def make_mission(client, provider, amount=200_000, status=ServiceRequest.Status.IN_PROGRESS):
    mission = ServiceRequest.objects.create(
        client=client, title='Mission admin', description='desc',
        status=status, is_active=True, budget_fcfa=amount,
        payment_status='escrow',
    )
    Proposal.objects.create(
        service_request=mission, provider=provider,
        price_fcfa=amount, status='accepted',
        message='P', delivery_days=7,
    )
    Transaction.objects.create(
        user=client, amount=Decimal(amount),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=mission, payment_id=f'pay_{mission.id}',
    )
    provider.wallet.pending_balance = Decimal(amount)
    provider.wallet.save()
    return mission


class AdminModerationAccessTest(TestCase):

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_modo')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_modo')
        self.mission = make_mission(self.client_user, self.provider)
        self.cr = request_mission_cancellation(self.mission, self.client_user, reason='Test admin')

    def test_01_superadmin_liste_demandes_annulation(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_cancellation_requests'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Demandes d\'annulation')
        self.assertContains(resp, 'Test admin')

    def test_02_superadmin_refuse_demande_annulation(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_cancellation_decision', args=[self.cr.id, 'refusee']), {}
        )
        self.assertRedirects(resp, reverse('admin_cancellation_requests'))
        self.cr.refresh_from_db()
        self.assertEqual(self.cr.status, CancellationRequest.Status.DECLINED)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)

    def test_03_superadmin_accepte_demande_et_rembourse(self):
        self.client.force_login(self.admin)
        wallet_before = Decimal(str(self.client_user.wallet.balance))
        resp = self.client.post(
            reverse('admin_cancellation_decision', args=[self.cr.id, 'acceptee']), {}
        )
        self.assertRedirects(resp, reverse('admin_cancellation_requests'))
        self.cr.refresh_from_db()
        self.assertEqual(self.cr.status, CancellationRequest.Status.ACCEPTED)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(self.mission.payment_status, 'refunded')
        self.client_user.wallet.refresh_from_db()
        self.assertEqual(
            Decimal(str(self.client_user.wallet.balance)),
            wallet_before + Decimal('200000'),
        )

    def test_04_non_admin_redirige(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('admin_cancellation_requests'))
        self.assertNotEqual(resp.status_code, 200)
        self.cr.refresh_from_db()
        self.assertEqual(self.cr.status, CancellationRequest.Status.PENDING)

    def test_05_admin_refus_notifie_les_deux_parties(self):
        """Un refus forcé par l'admin notifie le demandeur ET la partie adverse."""
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_cancellation_decision', args=[self.cr.id, 'refusee']), {}
        )
        # Le demandeur (client) reçoit la notification de refus…
        self.assertTrue(Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.CANCELLATION_DECLINED,
        ).exists())
        # …et la partie adverse (prestataire) aussi
        self.assertTrue(Notification.objects.filter(
            user=self.provider,
            type=Notification.NotificationType.CANCELLATION_DECLINED,
        ).exists())

    def test_06_admin_accepte_notifie_les_deux_parties(self):
        """Une acceptation forcée par l'admin notifie le demandeur ET la partie adverse."""
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_cancellation_decision', args=[self.cr.id, 'acceptee']), {}
        )
        self.assertTrue(Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.CANCELLATION_ACCEPTED,
        ).exists())
        self.assertTrue(Notification.objects.filter(
            user=self.provider,
            type=Notification.NotificationType.MISSION_CANCELLED,
        ).exists())


class AdminPartialPaymentModerationTest(TestCase):

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_pp')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_pp')
        self.mission = make_mission(self.client_user, self.provider)
        self.delivery = Delivery.objects.create(
            service_request=self.mission, provider=self.provider,
            description='Livraison partielle',
        )
        self.pp = propose_partial_payment(
            self.mission, self.client_user, Decimal('80000'),
            delivery=self.delivery, note='Travail partiel',
        )

    def test_01_superadmin_liste_paiements_partiels(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_partial_payments'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Paiements partiels')
        self.assertContains(resp, 'Travail partiel')

    def test_02_superadmin_refuse_proposition(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_partial_payment_decision', args=[self.pp.id, 'refusee']), {}
        )
        self.assertRedirects(resp, reverse('admin_partial_payments'))
        self.pp.refresh_from_db()
        self.assertEqual(self.pp.status, PartialPaymentProposal.Status.DECLINED)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)

    def test_03_superadmin_accepte_proposition_et_regle(self):
        self.client.force_login(self.admin)
        client_balance = Decimal(str(self.client_user.wallet.balance))
        provider_balance = Decimal(str(self.provider.wallet.balance))
        resp = self.client.post(
            reverse('admin_partial_payment_decision', args=[self.pp.id, 'acceptee']), {}
        )
        self.assertRedirects(resp, reverse('admin_partial_payments'))
        self.pp.refresh_from_db()
        self.assertEqual(self.pp.status, PartialPaymentProposal.Status.ACCEPTED)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.COMPLETED)
        # Commission 10 % : prestataire reçoit 80 000 − 8 000 = 72 000
        self.provider.wallet.refresh_from_db()
        self.client_user.wallet.refresh_from_db()
        self.assertEqual(
            Decimal(str(self.provider.wallet.balance)),
            provider_balance + Decimal('72000'),
        )
        self.assertEqual(
            Decimal(str(self.client_user.wallet.balance)),
            client_balance + Decimal('120000'),
        )

    def test_04_admin_refus_notifie_les_deux_parties(self):
        """Un refus forcé par l'admin notifie le client demandeur ET le prestataire."""
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_partial_payment_decision', args=[self.pp.id, 'refusee']), {}
        )
        # Le client (proposed_by) reçoit la notification de refus…
        self.assertTrue(Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
        ).exists())
        # …et le prestataire aussi
        self.assertTrue(Notification.objects.filter(
            user=self.provider,
            type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
        ).exists())

    def test_05_admin_accepte_notifie_les_deux_parties(self):
        """Une acceptation forcée par l'admin notifie le client ET le prestataire."""
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_partial_payment_decision', args=[self.pp.id, 'acceptee']), {}
        )
        self.assertTrue(Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.PARTIAL_PAYMENT_ACCEPTED,
        ).exists())
        self.assertTrue(Notification.objects.filter(
            user=self.provider,
            type=Notification.NotificationType.PARTIAL_PAYMENT_ACCEPTED,
        ).exists())


class AdminUserDetailHistoryTest(TestCase):
    """Onglet « Historique admin » : décisions d'arbitrage sur la fiche utilisateur."""

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_hist')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_hist')
        self.mission = make_mission(self.client_user, self.provider)

        self.cr = request_mission_cancellation(
            self.mission, self.client_user, reason='Historique test'
        )
        self.pp = propose_partial_payment(
            self.mission, self.client_user, Decimal('80000'),
            delivery=Delivery.objects.create(
                service_request=self.mission, provider=self.provider,
                description='Livraison partielle hist',
            ),
            note='Historique test',
        )
        self.dispute = Dispute.objects.create(
            mission=self.mission,
            opened_by=self.client_user,
            reason=Dispute.Reason.OTHER,
            description='Litige historique test',
            status=Dispute.Status.RESOLVED_CLIENT,
            resolved_by=self.admin,
            resolved_at=timezone.now(),
        )

    def test_01_onglet_historique_admin_affiche_toutes_les_decisions(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[self.client_user.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Historique admin')
        self.assertEqual(resp.context['admin_history_total'], 3)
        self.assertEqual(resp.context['admin_history_cancellations'].count(), 1)
        self.assertEqual(resp.context['admin_history_partial_payments'].count(), 1)
        self.assertEqual(resp.context['admin_history_disputes'].count(), 1)

    def test_02_onglet_visible_cote_prestataire(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[self.provider.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Historique admin')
        self.assertEqual(resp.context['admin_history_total'], 3)

    def test_03_utilisateur_sans_arbitrage_aucune_decision(self):
        other = make_user(User.Role.CLIENT, 'cli_neutre')
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[other.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['admin_history_total'], 0)


class AdminUserDetailStatsTest(TestCase):

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_stats')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_stats')
        # 1 terminée + 1 annulée + 1 en cours → taux 50 % pour les deux rôles
        self.mission_done = make_mission(self.client_user, self.provider)
        self.mission_done.status = ServiceRequest.Status.COMPLETED
        self.mission_done.save(update_fields=['status'])
        self.mission_cancelled = make_mission(self.client_user, self.provider)
        self.mission_cancelled.status = ServiceRequest.Status.CANCELLED
        self.mission_cancelled.payment_status = 'refunded'
        self.mission_cancelled.save(update_fields=['status', 'payment_status'])
        self.mission_in_progress = make_mission(self.client_user, self.provider)

    def test_01_fiche_client_affiche_completion(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[self.client_user.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['completion_stats']['rate'], 50.0)
        self.assertContains(resp, 'Taux de complétion')

    def test_02_fiche_prestataire_affiche_completion(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[self.provider.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Taux de complétion')

    def test_03_fiche_mission_affiche_finances(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_request_detail', args=[self.mission_in_progress.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['escrow_amount'], Decimal('200000'))
        self.assertContains(resp, 'Finance &amp; Arbitrage')


class AdminModerationEmailTest(TestCase):
    """
    Les décisions forcées de l'admin (annulation & paiement partiel)
    déclenchent aussi un email pour chaque partie, en plus des notifications.
    """

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_email')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_email')
        self.mission = make_mission(self.client_user, self.provider)
        self.cr = request_mission_cancellation(
            self.mission, self.client_user, reason='Test email admin'
        )
        self.delivery = Delivery.objects.create(
            service_request=self.mission, provider=self.provider,
            description='Livraison email admin',
        )
        self.pp = propose_partial_payment(
            self.mission, self.client_user, Decimal('80000'),
            delivery=self.delivery, note='Test email admin',
        )

    def _assert_deux_emails_aux_deux_parties(self, mission_title):
        self.assertEqual(len(mail.outbox), 2, "Un email par partie doit être envoyé")
        recipients = {addr for email in mail.outbox for addr in email.to}
        self.assertEqual(
            recipients,
            {'cli_email@linker.test', 'prov_email@linker.test'},
        )
        # Aucune adresse email d'une partie ne doit apparaître dans le corps
        for email in mail.outbox:
            self.assertNotIn('cli_email@linker.test', email.body)
            self.assertNotIn('prov_email@linker.test', email.body)
            self.assertIn(mission_title, email.body)

    def test_01_admin_refuse_annulation_envoie_emails(self):
        self.client.force_login(self.admin)
        # Les emails sont planifiés après commit (transaction.on_commit) :
        # le client de test exécute les callbacks pour les observer dans mail.outbox.
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse('admin_cancellation_decision', args=[self.cr.id, 'refusee']), {}
            )
        self._assert_deux_emails_aux_deux_parties('Mission admin')

    def test_02_admin_accepte_annulation_envoie_emails(self):
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse('admin_cancellation_decision', args=[self.cr.id, 'acceptee']), {}
            )
        self._assert_deux_emails_aux_deux_parties('Mission admin')

    def test_03_admin_refuse_paiement_partiel_envoie_emails(self):
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse('admin_partial_payment_decision', args=[self.pp.id, 'refusee']), {}
            )
        self._assert_deux_emails_aux_deux_parties('Mission admin')

    def test_04_admin_accepte_paiement_partiel_envoie_emails(self):
        self.client.force_login(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse('admin_partial_payment_decision', args=[self.pp.id, 'acceptee']), {}
            )
        self._assert_deux_emails_aux_deux_parties('Mission admin')
