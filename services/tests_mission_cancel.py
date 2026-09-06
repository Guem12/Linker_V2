"""
Tests fonctionnels pour l'annulation d'une mission en cours :
  1. Annulation par le client → remboursement intégral de l'escrow
  2. Annulation par le prestataire → remboursement au client
  3. Gardes : utilisateur non impliqué, mission terminée, litige actif
  4. Mission non payée → annulation sans mouvement de fonds
  5. Vues : page de confirmation, POST client / prestataire, accès refusé
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, ProviderProfile
from services.models import (
    Transaction,
    ServiceRequest,
    Proposal,
    Wallet,
    Notification,
    ActivityLog,
    Delivery,
    CancellationRequest,
)
from services.cancel_logic import cancel_in_progress_mission, process_overdue_requests


# ─── Helpers ────────────────────────────────────────────────────────────────

def make_client_user(username=None, email=None, **kwargs):
    u = User.objects.create_user(
        username=username or 'cli_cancel',
        email=email or 'cli_cancel@linker.test',
        password='pass12345!', role=User.Role.CLIENT, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_provider_user(username=None, email=None, **kwargs):
    u = User.objects.create_user(
        username=username or 'prov_cancel',
        email=email or 'prov_cancel@linker.test',
        password='pass12345!', role=User.Role.PRESTATAIRE, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    ProviderProfile.objects.get_or_create(user=u)
    return u


def make_mission(client, title='Mission à annuler', amount=100_000, payment='escrow'):
    return ServiceRequest.objects.create(
        client=client,
        title=title,
        description='desc',
        status=ServiceRequest.Status.IN_PROGRESS,
        is_active=True,
        budget_fcfa=amount,
        payment_status=payment,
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


def make_escrow_txn(client, service_request, provider, amount=100_000):
    """Crée la transaction ESCROW et aligne les wallets comme dans le parcours réel."""
    txn = Transaction.objects.create(
        user=client,
        amount=Decimal(amount),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=service_request,
        payment_id=f'pay_cancel_{service_request.id}',
    )
    # Le client a déjà payé (débité) : son solde est à 0 par défaut.
    # Le prestataire détient le montant en pending_balance (séquestre).
    provider.wallet.pending_balance = Decimal(amount)
    provider.wallet.save()
    return txn


# ─── Logique métier ─────────────────────────────────────────────────────────

class MissionCancelLogicTest(TestCase):

    def setUp(self):
        self.client_user = make_client_user()
        self.provider = make_provider_user()
        self.mission = make_mission(self.client_user, amount=200_000)
        make_accepted_proposal(self.mission, self.provider)
        self.txn = make_escrow_txn(self.client_user, self.mission, self.provider, amount=200_000)

    def _wallets(self):
        self.client_user.wallet.refresh_from_db()
        self.provider.wallet.refresh_from_db()
        return self.client_user.wallet, self.provider.wallet

    def test_01_client_annule_et_escrow_rembourse_integralement(self):
        """Le client annule : mission 'annulee', escrow remboursé, transaction REFUND créée."""
        cancel_in_progress_mission(self.mission, self.client_user, reason='Changement de projet')

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(self.mission.payment_status, 'refunded')

        proposal = Proposal.objects.get(service_request=self.mission, provider=self.provider)
        self.assertEqual(proposal.status, Proposal.Status.CANCELLED)

        # Transaction escrow annulée
        self.txn.refresh_from_db()
        self.assertEqual(self.txn.status, Transaction.Status.CANCELLED)

        # Transaction REFUND créée pour l'audit
        refund = Transaction.objects.filter(
            service_request=self.mission,
            transaction_type=Transaction.Type.REFUND,
        ).first()
        self.assertIsNotNone(refund)
        self.assertEqual(refund.status, Transaction.Status.SUCCESS)
        self.assertEqual(refund.amount, Decimal('200000.00'))

        # Wallets : le client récupère l'intégralité, le prestataire n'a plus rien en séquestre
        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('200000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))

        # Notification à l'autre partie (le prestataire)
        notif = Notification.objects.filter(
            user=self.provider,
            type=Notification.NotificationType.MISSION_CANCELLED,
        ).first()
        self.assertIsNotNone(notif)
        self.assertIn('Changement de projet', notif.message)

        # Audit
        self.assertTrue(ActivityLog.objects.filter(action='Mission Annulée').exists())

        # Statistiques du prestataire mises à jour
        self.provider.provider_profile.refresh_from_db()
        self.assertEqual(self.provider.provider_profile.cancelled_missions, 1)

    def test_02_prestataire_annule_et_rembourse_le_client(self):
        """Le prestataire annule : la mission passe 'annulee' et le client est remboursé."""
        cancel_in_progress_mission(self.mission, self.provider, reason='Indisponible')

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(self.mission.payment_status, 'refunded')

        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('200000.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('0.00'))

        # Notification envoyée au client
        self.assertTrue(
            Notification.objects.filter(
                user=self.client_user,
                type=Notification.NotificationType.MISSION_CANCELLED,
            ).exists()
        )

    def test_03_utilisateur_non_implique_rejete(self):
        """Un prestataire tiers ne peut pas annuler la mission."""
        stranger = make_provider_user(username='stranger_cancel', email='stranger_cancel@linker.test')

        with self.assertRaises(ValidationError):
            cancel_in_progress_mission(self.mission, stranger)

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)
        self.assertEqual(self.mission.payment_status, 'escrow')
        client_wallet, provider_wallet = self._wallets()
        self.assertEqual(client_wallet.balance, Decimal('0.00'))
        self.assertEqual(provider_wallet.pending_balance, Decimal('200000.00'))

    def test_04_mission_terminee_non_annulable(self):
        """Une mission terminée / payée ne peut pas être annulée."""
        self.mission.status = ServiceRequest.Status.COMPLETED
        self.mission.payment_status = 'paid'
        self.mission.save()

        with self.assertRaises(ValidationError):
            cancel_in_progress_mission(self.mission, self.client_user)

    def test_05_mission_gele_litige_non_annulable(self):
        """Une mission gelée (litige en cours) ne peut pas être annulée directement."""
        self.mission.is_frozen = True
        self.mission.save()

        with self.assertRaises(ValidationError):
            cancel_in_progress_mission(self.mission, self.client_user)

    def test_06_mission_non_payee_annulee_sans_remboursement(self):
        """Mission jamais payée : annulation simple, aucun mouvement de fonds."""
        mission = make_mission(self.client_user, title='Mission non payée', amount=50_000, payment='pending')
        make_accepted_proposal(mission, self.provider)

        cancel_in_progress_mission(mission, self.client_user)

        mission.refresh_from_db()
        self.assertEqual(mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(mission.payment_status, 'pending')
        # Aucune transaction REFUND
        self.assertFalse(
            Transaction.objects.filter(
                service_request=mission,
                transaction_type=Transaction.Type.REFUND,
            ).exists()
        )

    def test_07_pas_de_double_remboursement(self):
        """Une seconde annulation est impossible (mission déjà 'annulee')."""
        cancel_in_progress_mission(self.mission, self.client_user)

        with self.assertRaises(ValidationError):
            cancel_in_progress_mission(self.mission, self.client_user)

        # Toujours une seule transaction REFUND
        self.assertEqual(
            Transaction.objects.filter(
                service_request=self.mission,
                transaction_type=Transaction.Type.REFUND,
            ).count(),
            1,
        )


# ─── Flux bilatéral (demande → acceptation / refus / auto-48h) ─────────────

class BilateralCancellationFlowTest(TestCase):

    def setUp(self):
        self.client_user = make_client_user()
        self.provider = make_provider_user()
        self.mission = make_mission(self.client_user, amount=150_000)
        make_accepted_proposal(self.mission, self.provider)
        make_escrow_txn(self.client_user, self.mission, self.provider, amount=150_000)
        self.url = reverse('mission_cancel', kwargs={'mission_id': self.mission.id})

    def test_01_page_demande_client(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.mission.title)
        self.assertContains(resp, 'Envoyer la demande')

    def test_02_post_client_cree_demande_sans_annuler(self):
        """Un POST crée une demande PENDING ; la mission reste en cours."""
        self.client.force_login(self.client_user)
        resp = self.client.post(self.url, {'reason': 'Changement de projet'})
        self.assertRedirects(resp, reverse('client_ongoing_missions'))

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)
        self.assertEqual(self.mission.payment_status, 'escrow')

        cancellation = CancellationRequest.objects.get(mission=self.mission)
        self.assertEqual(cancellation.status, CancellationRequest.Status.PENDING)
        self.assertEqual(cancellation.requested_by, self.client_user)
        self.assertGreater(cancellation.response_deadline, timezone.now())

        # Le prestataire est notifié
        self.assertTrue(
            Notification.objects.filter(
                user=self.provider,
                type=Notification.NotificationType.CANCELLATION_REQUESTED,
            ).exists()
        )

    def test_03_demande_en_attente_bloque_les_nouvelles(self):
        self.client.force_login(self.client_user)
        self.client.post(self.url, {'reason': 'Première'})

        # Le prestataire tente aussi d'en créer une → refus
        self.client.force_login(self.provider)
        resp = self.client.post(self.url, {'reason': 'Deuxième'})
        self.assertRedirects(resp, reverse('provider_ongoing_missions'))
        self.assertEqual(CancellationRequest.objects.filter(mission=self.mission).count(), 1)

    def test_04_prestataire_accepte_et_mission_annulee(self):
        self.client.force_login(self.client_user)
        self.client.post(self.url, {'reason': 'Changement de projet'})
        cancellation = CancellationRequest.objects.get(mission=self.mission)

        respond_url = reverse('cancellation_request_respond', kwargs={'pk': cancellation.id})
        self.client.force_login(self.provider)
        resp = self.client.post(respond_url, {'action': 'accept'})
        self.assertRedirects(resp, reverse('provider_ongoing_missions'))

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(self.mission.payment_status, 'refunded')

        cancellation.refresh_from_db()
        self.assertEqual(cancellation.status, CancellationRequest.Status.ACCEPTED)
        self.assertEqual(cancellation.responded_by, self.provider)

        # Escrow intégralement remboursé + notification au demandeur
        self.client_user.wallet.refresh_from_db()
        self.assertEqual(self.client_user.wallet.balance, Decimal('150000.00'))
        self.assertTrue(
            Notification.objects.filter(
                user=self.client_user,
                type=Notification.NotificationType.CANCELLATION_ACCEPTED,
            ).exists()
        )

    def test_05_refus_oriente_vers_litige(self):
        self.client.force_login(self.client_user)
        self.client.post(self.url, {'reason': 'Je veux annuler'})
        cancellation = CancellationRequest.objects.get(mission=self.mission)

        respond_url = reverse('cancellation_request_respond', kwargs={'pk': cancellation.id})
        self.client.force_login(self.provider)
        self.client.post(respond_url, {'action': 'decline'})

        cancellation.refresh_from_db()
        self.assertEqual(cancellation.status, CancellationRequest.Status.DECLINED)

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)

        # Le demandeur est notifié avec le lien vers le litige
        notif = Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.CANCELLATION_DECLINED,
        ).first()
        self.assertIsNotNone(notif)
        self.assertIn('dispute', notif.link)

    def test_06_auto_acceptation_apres_48h(self):
        """Sans réponse après l'échéance, la mission est automatiquement annulée."""
        cancellation = CancellationRequest.objects.create(
            mission=self.mission,
            requested_by=self.client_user,
            reason='Plus de budget',
            status=CancellationRequest.Status.PENDING,
            response_deadline=timezone.now() - timedelta(hours=1),
        )

        result = process_overdue_requests()
        self.assertEqual(result['auto_cancelled'], 1)

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.CANCELLED)
        self.assertEqual(self.mission.payment_status, 'refunded')

        cancellation.refresh_from_db()
        self.assertEqual(cancellation.status, CancellationRequest.Status.ACCEPTED)

        self.client_user.wallet.refresh_from_db()
        self.assertEqual(self.client_user.wallet.balance, Decimal('150000.00'))

    def test_07_le_demandeur_ne_peut_pas_repondre_a_sa_propre_demande(self):
        self.client.force_login(self.client_user)
        self.client.post(self.url, {'reason': 'Essai'})
        cancellation = CancellationRequest.objects.get(mission=self.mission)

        respond_url = reverse('cancellation_request_respond', kwargs={'pk': cancellation.id})
        resp = self.client.post(respond_url, {'action': 'accept'})
        self.assertEqual(resp.status_code, 302)

        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)
        cancellation.refresh_from_db()
        self.assertEqual(cancellation.status, CancellationRequest.Status.PENDING)

    def test_08_utilisateur_anonyme_redirige_vers_login(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/login', resp.url)

    def test_09_demande_possible_avec_livraison_soumise(self):
        """Une livraison soumise ne bloque pas la demande ; le prestataire peut refuser."""
        Delivery.objects.create(
            service_request=self.mission,
            provider=self.provider,
            description='Livraison en attente',
        )
        self.client.force_login(self.client_user)
        self.client.post(self.url, {'reason': 'Travail non conforme'})

        self.assertEqual(
            CancellationRequest.objects.filter(mission=self.mission).count(), 1
        )
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.IN_PROGRESS)
