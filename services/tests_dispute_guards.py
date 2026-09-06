# -*- coding: utf-8 -*-
"""
Garde-fous après résolution d'un litige :

1. Impossible de rouvrir un litige sur une mission déjà tranchée par
   l'administration (décision définitive, fonds réglés) — ni par la logique
   métier, ni via la vue HTTP.
2. Le bouton « Ouvrir un litige » disparaît des listes de missions concernées.
3. Impossible de demander l'annulation d'une mission financièrement soldée
   (``paid`` ou ``refunded``, notamment après une décision de litige).
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from services.models import (
    ServiceRequest, Wallet, Transaction, Proposal, Dispute,
)
from services.dispute_logic import open_dispute
from services.cancel_logic import request_mission_cancellation


def make_user(role, username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_escrow_mission(client, provider, title='Mission litige'):
    """Mission en cours, escrow actif, proposition acceptée, litige tranché."""
    mission = ServiceRequest.objects.create(
        client=client, title=title, description='desc',
        status=ServiceRequest.Status.IN_PROGRESS, is_active=True,
        budget_fcfa=100_000, payment_status='escrow',
    )
    Proposal.objects.create(
        service_request=mission, provider=provider,
        price_fcfa=Decimal('100000'), status='accepted',
        message='p', delivery_days=7,
    )
    Transaction.objects.create(
        user=client, amount=Decimal('100000'),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=mission, payment_id=f'pay_guard_{mission.id}',
    )
    dispute = Dispute.objects.create(
        mission=mission, opened_by=client,
        reason=Dispute.Reason.OTHER, description='litige initial',
        status=Dispute.Status.IN_ARBITRATION,
    )
    # Décision définitive (comme après arbitrage admin)
    dispute.status = Dispute.Status.RESOLVED_CLIENT
    dispute.resolution_notes = 'Décision admin'
    dispute.save(update_fields=['status', 'resolution_notes'])
    return mission, dispute


class ResolvedDisputeGuardsTest(TestCase):
    """Après un litige tranché : plus de litige, plus d'annulation."""

    def setUp(self):
        self.client_user = make_user(User.Role.CLIENT, 'cli_guard')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_guard')
        self.mission, self.dispute = make_escrow_mission(
            self.client_user, self.provider)

    def test_01_logique_refuse_nouveau_litige_apres_decision(self):
        with self.assertRaises(Exception) as ctx:
            open_dispute(
                mission=self.mission, user=self.client_user,
                reason=Dispute.Reason.OTHER, description='nouveau litige',
            )
        self.assertIn('définitive', str(ctx.exception))

    def test_02_vue_refuse_nouveau_litige_apres_decision(self):
        self.client.force_login(self.provider)
        resp = self.client.post(reverse('dispute_create', args=[self.mission.id]), {
            'reason': Dispute.Reason.OTHER,
            'description': 'tentative de réouverture',
        })
        # Aucun litige supplémentaire créé
        self.assertEqual(self.mission.disputes.count(), 1)

    def test_03_bouton_litige_masque_cote_prestataire(self):
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_ongoing_missions'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, reverse(
            'dispute_create', args=[self.mission.id]))

    def test_04_bouton_litige_masque_cote_client(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('client_ongoing_missions'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, reverse(
            'dispute_create', args=[self.mission.id]))

    def test_05_annulation_refusee_apres_remoursement_litige(self):
        # Simule l'effet d'une décision en faveur du client : fonds remboursés
        self.mission.payment_status = 'refunded'
        self.mission.save(update_fields=['payment_status'])
        with self.assertRaises(Exception) as ctx:
            request_mission_cancellation(
                self.mission, self.provider, reason='tentative')
        self.assertIn('réglés', str(ctx.exception))

    def test_06_annulation_refusee_apres_paiement(self):
        self.mission.payment_status = 'paid'
        self.mission.save(update_fields=['payment_status'])
        with self.assertRaises(Exception):
            request_mission_cancellation(
                self.mission, self.client_user, reason='tentative')

    def test_07_annulation_encore_possible_sur_mission_non_soldée(self):
        # Scénario sain : litige actif gelé… non — ici mission en cours,
        # escrow, aucun litige : l'annulation doit rester permise.
        mission = ServiceRequest.objects.create(
            client=self.client_user, title='Mission saine', description='d',
            status=ServiceRequest.Status.IN_PROGRESS, is_active=True,
            budget_fcfa=50_000, payment_status='escrow',
        )
        Proposal.objects.create(
            service_request=mission, provider=self.provider,
            price_fcfa=Decimal('50000'), status='accepted',
            message='p', delivery_days=5,
        )
        Transaction.objects.create(
            user=self.client_user, amount=Decimal('50000'),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.ESCROW,
            service_request=mission, payment_id=f'pay_ok_{mission.id}',
        )
        cr = request_mission_cancellation(
            mission, self.client_user, reason='accord mutuel')
        self.assertIsNotNone(cr)

    def test_08_bouton_annulation_masque_apres_litige_tranche(self):
        """
        Après une décision d'arbitrage (fonds réglés via split_escrow →
        payment_status 'paid' ou 'refunded'), le bouton « Demander
        l'annulation » doit disparaître des pages missions en cours.
        """
        # Effet de resolve_dispute() : dégel + règlement des fonds
        self.mission.is_frozen = False
        self.mission.payment_status = 'refunded'
        self.mission.save(update_fields=['is_frozen', 'payment_status'])

        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('client_ongoing_missions'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, reverse('mission_cancel', args=[self.mission.id]))

        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_ongoing_missions'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, reverse('mission_cancel', args=[self.mission.id]))

    def test_09_vue_annulation_refusee_si_fonds_regles(self):
        """Accès direct à l'URL d'annulation : rejet avant le formulaire."""
        self.mission.is_frozen = False
        self.mission.payment_status = 'paid'
        self.mission.save(update_fields=['is_frozen', 'payment_status'])

        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('mission_cancel', args=[self.mission.id]), follow=True)
        self.assertEqual(self.mission.disputes.count(), 1)  # inchangé
        messages = [str(m) for m in resp.context['messages']]
        self.assertTrue(any('réglés' in m for m in messages))
