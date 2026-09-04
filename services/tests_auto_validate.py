"""
Tests pour la tâche Celery auto_validate_deliveries.
Vérifie que les livraisons en attente depuis plus de 7 jours
sont automatiquement validées et que les fonds ESCROW sont libérés.
"""
from decimal import Decimal
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from services.models import (
    Transaction, ServiceRequest, Proposal, Delivery, Wallet,
    PlatformConfig, PlatformWallet, IssueReport, ActivityLog, Notification,
)
from services.email_service import auto_validate_deliveries


# ─── Helpers ────────────────────────────────────────────────────────────────

def make_client_user(username='cli_auto'):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=User.Role.CLIENT,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_provider_user(username='prov_auto'):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=User.Role.PRESTATAIRE,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_mission(client, title='Mission Auto-Test', amount=100_000):
    return ServiceRequest.objects.create(
        client=client,
        title=title,
        description='desc',
        status=ServiceRequest.Status.IN_PROGRESS,
        is_active=True,
        budget_fcfa=amount,
        payment_status='escrow',
    )


def make_accepted_proposal(service_request, provider):
    return Proposal.objects.create(
        service_request=service_request,
        provider=provider,
        price_fcfa=service_request.budget_fcfa,
        status='accepted',
        message='Proposition de test',
        delivery_days=7,
    )


def make_escrow_txn(client, service_request, amount=100_000):
    return Transaction.objects.create(
        user=client,
        amount=Decimal(amount),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=service_request,
        payment_id=f'pay_{service_request.id}',
    )


def make_delivery(service_request, provider, days_ago=10):
    """Crée une livraison datant de `days_ago` jours."""
    delivery = Delivery.objects.create(
        service_request=service_request,
        provider=provider,
        description='Livraison de test',
    )
    # Reculer la date de création
    Delivery.objects.filter(id=delivery.id).update(
        created_at=timezone.now() - timedelta(days=days_ago)
    )
    return Delivery.objects.get(id=delivery.id)


# ─── Tests ──────────────────────────────────────────────────────────────────

class AutoValidateDeliveriesTest(TestCase):
    """Tests de la tâche Celery auto_validate_deliveries."""

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()
        self.client_user = make_client_user()
        self.provider = make_provider_user()

    def _create_full_scenario(self, amount=200_000, delivery_days_ago=10):
        """Crée une mission complète avec livraison vieille de X jours."""
        mission = make_mission(self.client_user, amount=amount)
        make_accepted_proposal(mission, self.provider)
        txn = make_escrow_txn(self.client_user, mission, amount=amount)
        self.provider.wallet.pending_balance = Decimal(str(amount))
        self.provider.wallet.save()
        delivery = make_delivery(mission, self.provider, days_ago=delivery_days_ago)
        return mission, txn, delivery

    # ── Cas nominal ──────────────────────────────────────────────────────

    def test_valide_livraison_apres_7_jours(self):
        """Une livraison de 10 jours est validée automatiquement."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)

        count = auto_validate_deliveries()

        self.assertEqual(count, 1)
        delivery.refresh_from_db()
        self.assertTrue(delivery.is_accepted)
        mission.refresh_from_db()
        self.assertEqual(mission.status, ServiceRequest.Status.COMPLETED)
        self.assertEqual(mission.payment_status, 'paid')

    def test_libere_fonds_escrow(self):
        """Les fonds ESCROW sont libérés avec commission déduite."""
        mission, txn, delivery = self._create_full_scenario(amount=200_000, delivery_days_ago=10)

        auto_validate_deliveries()

        txn.refresh_from_db()
        self.assertEqual(txn.status, Transaction.Status.RELEASED)
        self.assertEqual(txn.commission_rate, Decimal('0.10'))
        self.assertEqual(txn.commission_fcfa, Decimal('20000.00'))

    def test_credite_wallet_prestataire(self):
        """Le wallet du prestataire reçoit le montant net (sans commission)."""
        mission, txn, delivery = self._create_full_scenario(amount=200_000, delivery_days_ago=10)

        auto_validate_deliveries()

        self.provider.wallet.refresh_from_db()
        # Net = 200000 - 10% = 180000
        self.assertEqual(self.provider.wallet.balance, Decimal('180000.00'))

    def test_credite_wallet_plateforme(self):
        """Le wallet de la plateforme reçoit la commission."""
        mission, txn, delivery = self._create_full_scenario(amount=200_000, delivery_days_ago=10)

        auto_validate_deliveries()

        platform_wallet = PlatformWallet.get_wallet()
        self.assertEqual(platform_wallet.balance, Decimal('20000.00'))
        self.assertEqual(platform_wallet.total_earned, Decimal('20000.00'))

    def test_envoie_notifications_prestataire_et_client(self):
        """Deux notifications sont créées : une pour le prestataire, une pour le client."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)

        auto_validate_deliveries()

        notifs = Notification.objects.filter(type=Notification.NotificationType.MISSION_ENDED)
        users_notified = set(notifs.values_list('user', flat=True))
        self.assertIn(self.provider.id, users_notified)
        self.assertIn(self.client_user.id, users_notified)

    def test_enregistre_activity_log(self):
        """Un ActivityLog est créé pour la validation automatique."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)

        auto_validate_deliveries()

        log = ActivityLog.objects.filter(
            action="Validation Automatique",
            description__contains=f"mission #{mission.id}",
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.user, self.client_user)

    # ── Cas limites ──────────────────────────────────────────────────────

    def test_ignore_livraison_recente(self):
        """Une livraison de 3 jours n'est PAS validée."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=3)

        count = auto_validate_deliveries()

        self.assertEqual(count, 0)
        delivery.refresh_from_db()
        self.assertFalse(delivery.is_accepted)
        txn.refresh_from_db()
        self.assertEqual(txn.status, Transaction.Status.ESCROW)

    def test_ignore_livraison_exactement_7_jours(self):
        """Une livraison de exactement 7 jours est validée (lte = ≤)."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=7)

        count = auto_validate_deliveries()

        self.assertEqual(count, 1)
        delivery.refresh_from_db()
        self.assertTrue(delivery.is_accepted)

    def test_ignore_mission_avec_litige_actif(self):
        """Une mission avec un litige non résolu est ignorée."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)
        IssueReport.objects.create(
            service_request=mission,
            reporter=self.client_user,
            title='Litige test',
            description='Problème de qualité',
            issue_type='qualite',
            status='ouvert',
        )

        count = auto_validate_deliveries()

        self.assertEqual(count, 0)
        delivery.refresh_from_db()
        self.assertFalse(delivery.is_accepted)

    def test_valide_si_litige_resolu(self):
        """Une mission avec un litige résolu est validée normalement."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)
        IssueReport.objects.create(
            service_request=mission,
            reporter=self.client_user,
            title='Litige résolu',
            description='Résolu',
            issue_type='qualite',
            status='resolu',
        )

        count = auto_validate_deliveries()

        self.assertEqual(count, 1)
        delivery.refresh_from_db()
        self.assertTrue(delivery.is_accepted)

    def test_ignore_si_pas_escrow(self):
        """Une livraison sans paiement ESCROW est ignorée."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)
        mission.payment_status = 'pending'
        mission.save(update_fields=['payment_status'])

        count = auto_validate_deliveries()

        # La livraison est acceptée mais les fonds ne sont pas libérés
        delivery.refresh_from_db()
        self.assertTrue(delivery.is_accepted)
        txn.refresh_from_db()
        self.assertEqual(txn.status, Transaction.Status.ESCROW)

    def test_retourne_zero_si_rien_a_valider(self):
        """Retourne 0 quand il n'y a rien à valider."""
        count = auto_validate_deliveries()
        self.assertEqual(count, 0)

    def test_plusieurs_livraisons_validées(self):
        """Plusieurs livraisons éligibles sont toutes validées."""
        # Mission 1
        m1, t1, d1 = self._create_full_scenario(amount=100_000, delivery_days_ago=10)
        # Mission 2
        m2, t2, d2 = self._create_full_scenario(amount=50_000, delivery_days_ago=8)

        count = auto_validate_deliveries()

        self.assertEqual(count, 2)
        d1.refresh_from_db()
        d2.refresh_from_db()
        self.assertTrue(d1.is_accepted)
        self.assertTrue(d2.is_accepted)

    def test_double_appel_idempotent(self):
        """Deux appels consécutifs ne valident qu'une seule fois."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)

        count1 = auto_validate_deliveries()
        count2 = auto_validate_deliveries()

        self.assertEqual(count1, 1)
        self.assertEqual(count2, 0)

    def test_ignore_si_delivery_deja_acceptee(self):
        """Une livraison déjà acceptée manuellement est ignorée."""
        mission, txn, delivery = self._create_full_scenario(delivery_days_ago=10)
        delivery.is_accepted = True
        delivery.save(update_fields=['is_accepted'])

        count = auto_validate_deliveries()

        self.assertEqual(count, 0)
