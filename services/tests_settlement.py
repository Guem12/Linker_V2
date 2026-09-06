"""
Tests des règlements partiels :
  1. Proposition de paiement partiel du client (livraison soumise) → acceptation
     par le prestataire = versement net + remboursement du solde + mission terminée.
  2. Refus / auto-refus (échéance dépassée) → orientation vers le litige.
  3. Résolution admin d'un litige : paiement total, remboursement total ou
     partage (split) avec mouvements réels des fonds.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import User, ProviderProfile
from services.dispute_logic import open_dispute, respond_to_dispute, resolve_dispute
from services.models import (
    Transaction,
    ServiceRequest,
    Proposal,
    Wallet,
    PlatformConfig,
    PlatformWallet,
    Notification,
    Delivery,
    PartialPaymentProposal,
)
from services.partial_settlement_logic import (
    propose_partial_payment,
    respond_to_partial_payment,
    auto_decline_overdue_partial_proposals,
)


def make_client(**kwargs):
    u = User.objects.create_user(
        username=kwargs.pop('username', 'cli_settle'), email=kwargs.pop('email', 'cli_settle@linker.test'),
        password='pass12345!', role=User.Role.CLIENT, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_provider(**kwargs):
    u = User.objects.create_user(
        username=kwargs.pop('username', 'prov_settle'), email=kwargs.pop('email', 'prov_settle@linker.test'),
        password='pass12345!', role=User.Role.PRESTATAIRE, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    ProviderProfile.objects.get_or_create(user=u)
    return u


def make_admin(**kwargs):
    return User.objects.create_user(
        username='admin_settle', email='admin_settle@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True, **kwargs,
    )


def make_mission(client, amount=200_000):
    return ServiceRequest.objects.create(
        client=client, title='Mission règlement', description='desc',
        status=ServiceRequest.Status.IN_PROGRESS, is_active=True,
        budget_fcfa=amount, payment_status='escrow',
    )


def make_proposal(mission, provider):
    return Proposal.objects.create(
        service_request=mission, provider=provider,
        price_fcfa=mission.budget_fcfa, status='accepted',
        message='Proposition', delivery_days=7,
    )


def make_escrow(client, mission, provider, amount=200_000):
    txn = Transaction.objects.create(
        user=client, amount=Decimal(amount),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=mission, payment_id=f'pay_settle_{mission.id}',
    )
    provider.wallet.pending_balance = Decimal(amount)
    provider.wallet.save()
    return txn


def make_delivery(mission, provider):
    return Delivery.objects.create(
        service_request=mission, provider=provider,
        description='Livraison partielle en attente',
    )


# ─── Paiement partiel (livraison soumise) ──────────────────────────────────

class PartialPaymentProposalTest(TestCase):

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.client_user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.client_user)
        make_proposal(self.mission, self.provider)
        make_escrow(self.client_user, self.mission, self.provider)
        self.delivery = make_delivery(self.mission, self.provider)

    def test_01_client_propose_un_montant_partiel(self):
        proposal = propose_partial_payment(
            self.mission, self.client_user, Decimal('80000'), note='Travail partiel',
        )
        self.assertEqual(proposal.proposed_amount, Decimal('80000'))
        self.assertEqual(proposal.status, PartialPaymentProposal.Status.PENDING)
        # Le prestataire est notifié
        self.assertTrue(
            Notification.objects.filter(
                user=self.provider,
                type=Notification.NotificationType.PARTIAL_PAYMENT_PROPOSED,
            ).exists()
        )

    def test_02_prestataire_accepte_reglement_effectif(self):
        proposal = propose_partial_payment(
            self.mission, self.client_user, Decimal('120000'),
        )

        respond_to_partial_payment(proposal, self.provider, accept=True)

        proposal.refresh_from_db()
        self.assertEqual(proposal.status, PartialPaymentProposal.Status.ACCEPTED)
        self.assertEqual(proposal.responded_by, self.provider)

        # Livraison validée + mission terminée
        self.delivery.refresh_from_db()
        self.assertTrue(self.delivery.is_accepted)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.COMPLETED)

        # 120 000 versés au prestataire (commission 10 % = 12 000, net 108 000),
        # 80 000 remboursés au client.
        self.provider.wallet.refresh_from_db()
        self.client_user.wallet.refresh_from_db()
        self.assertEqual(self.provider.wallet.pending_balance, Decimal('0.00'))
        self.assertEqual(self.provider.wallet.balance, Decimal('108000.00'))
        self.assertEqual(self.client_user.wallet.balance, Decimal('80000.00'))

        platform = PlatformWallet.get_wallet()
        self.assertEqual(platform.balance, Decimal('12000.00'))

        # Transaction escrow libérée avec la commission enregistrée
        self.assertTrue(
            Transaction.objects.filter(
                service_request=self.mission,
                status=Transaction.Status.RELEASED,
                commission_fcfa=Decimal('12000.00'),
            ).exists()
        )
        # Remboursement tracé
        self.assertTrue(
            Transaction.objects.filter(
                service_request=self.mission,
                transaction_type=Transaction.Type.REFUND,
                amount=Decimal('80000.00'),
            ).exists()
        )

    def test_03_prestataire_refuse_et_orientation_litige(self):
        proposal = propose_partial_payment(self.mission, self.client_user, Decimal('50000'))

        respond_to_partial_payment(proposal, self.provider, accept=False)

        proposal.refresh_from_db()
        self.assertEqual(proposal.status, PartialPaymentProposal.Status.DECLINED)
        notif = Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
        ).first()
        self.assertIsNotNone(notif)
        self.assertIn('dispute', notif.link)

        # Mission toujours en cours, escrow intact
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)
        self.provider.wallet.refresh_from_db()
        self.assertEqual(self.provider.wallet.pending_balance, Decimal('200000.00'))

    def test_04_montant_invalide_rejete(self):
        with self.assertRaises(ValidationError):
            propose_partial_payment(self.mission, self.client_user, Decimal('200000'))
        with self.assertRaises(ValidationError):
            propose_partial_payment(self.mission, self.client_user, Decimal('0'))

    def test_05_sans_livraison_en_attente_refuse(self):
        self.delivery.is_accepted = True
        self.delivery.save()
        with self.assertRaises(ValidationError):
            propose_partial_payment(self.mission, self.client_user, Decimal('50000'))

    def test_06_auto_refus_apres_echeance(self):
        proposal = propose_partial_payment(self.mission, self.client_user, Decimal('60000'))
        PartialPaymentProposal.objects.filter(id=proposal.id).update(
            response_deadline=timezone.now() - timedelta(hours=1),
        )

        count = auto_decline_overdue_partial_proposals()
        self.assertEqual(count, 1)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, PartialPaymentProposal.Status.DECLINED)


# ─── Résolution admin des litiges : mouvements réels des fonds ─────────────

class DisputeResolutionSettlementTest(TestCase):

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.client_user = make_client()
        self.provider = make_provider()
        self.admin = make_admin()
        self.mission = make_mission(self.client_user, amount=200_000)
        make_proposal(self.mission, self.provider)
        make_escrow(self.client_user, self.mission, self.provider, amount=200_000)

        # Litige ouvert par le client puis passé en arbitrage
        self.dispute = open_dispute(
            self.mission, self.client_user,
            reason='autre', description='Livraison non conforme',
        )
        respond_to_dispute(self.dispute, self.provider, 'Le travail a été livré.')

    def _wallets(self):
        self.client_user.wallet.refresh_from_db()
        self.provider.wallet.refresh_from_db()
        return self.client_user.wallet, self.provider.wallet

    def test_01_partage_50_50_execute_les_fonds(self):
        resolve_dispute(
            self.dispute, self.admin,
            decision='resolu_partage', split_percentage=50,
            notes='Partage équitable.',
        )

        # 100 000 au prestataire (net 90 000) ; 100 000 remboursés au client
        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('100000.00'))
        self.assertEqual(provider_wallet.balance, Decimal('90000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))

        platform = PlatformWallet.get_wallet()
        self.assertEqual(platform.balance, Decimal('10000.00'))

        self.dispute.refresh_from_db()
        self.mission.refresh_from_db()
        self.assertEqual(self.dispute.status, 'resolu_partage')
        self.assertEqual(self.dispute.resolution_split_percentage, 50)
        self.assertEqual(self.mission.payment_status, 'refunded')
        self.assertFalse(self.mission.is_frozen)

    def test_02_partage_40_client_60_prestataire(self):
        resolve_dispute(
            self.dispute, self.admin,
            decision='resolu_partage', split_percentage=40,
            notes='40 % au client.',
        )

        # Client : 80 000 ; Prestataire : 120 000 - 12 000 commission = 108 000
        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('80000.00'))
        self.assertEqual(provider_wallet.balance, Decimal('108000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))

    def test_03_faveur_prestataire_paiement_total(self):
        resolve_dispute(
            self.dispute, self.admin,
            decision='resolu_prestataire',
            notes='Prestataire dans son droit.',
        )

        # 200 000 - 20 000 commission = 180 000 au prestataire
        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(provider_wallet.balance, Decimal('180000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))
        self.assertEqual(client_wallet.balance, Decimal('0.00'))
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.payment_status, 'paid')

    def test_04_faveur_client_remboursement_total(self):
        resolve_dispute(
            self.dispute, self.admin,
            decision='resolu_client',
            notes='Client intégralement remboursé.',
        )

        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('200000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.payment_status, 'refunded')

        # Remboursement tracé
        self.assertTrue(
            Transaction.objects.filter(
                service_request=self.mission,
                transaction_type=Transaction.Type.REFUND,
                amount=Decimal('200000.00'),
            ).exists()
        )

    def test_05_transaction_escrow_released_apres_resolution(self):
        resolve_dispute(
            self.dispute, self.admin,
            decision='resolu_partage', split_percentage=30,
            notes='Partage 30/70.',
        )
        txn = Transaction.objects.get(
            service_request=self.mission,
            status=Transaction.Status.RELEASED,
        )
        self.assertEqual(txn.commission_fcfa, Decimal('14000.00'))  # 70 % → 140 000 × 10 %
