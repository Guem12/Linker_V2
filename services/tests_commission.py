"""
Tests fonctionnels pour la fonctionnalité de commission de la plateforme :
  1. Configuration du taux de commission (PlatformConfig)
  2. Déduction de commission lors de la libération de fonds (escrow)
  3. Crédit du wallet plateforme
  4. Vue comptabilité admin (KPIs, liste des transactions)
  5. Modification du taux de commission depuis l'admin
  6. Export CSV
  7. Flux de retrait (payout)
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from services.models import (
    Transaction, ServiceRequest, Proposal, Wallet,
    PlatformConfig, PlatformWallet,
    Delivery,
)


# ─── Helpers ────────────────────────────────────────────────────────────────

def make_admin(**kwargs):
    return User.objects.create_user(
        username='admin_comm', email='admin_comm@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True, **kwargs,
    )


def make_client(**kwargs):
    u = User.objects.create_user(
        username='cli_comm', email='cli_comm@linker.test',
        password='pass12345!', role=User.Role.CLIENT, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_provider(**kwargs):
    u = User.objects.create_user(
        username='prov_comm', email='prov_comm@linker.test',
        password='pass12345!', role=User.Role.PRESTATAIRE, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_mission(client, title='Mission Test', amount=100_000):
    """Crée une ServiceRequest avec une Transaction ESCROW et une proposition acceptée."""
    request = ServiceRequest.objects.create(
        client=client,
        title=title,
        description='desc',
        status=ServiceRequest.Status.IN_PROGRESS,
        is_active=True,
        budget_fcfa=amount,
        payment_status='escrow',
    )
    return request


def make_accepted_proposal(service_request, provider):
    proposal = Proposal.objects.create(
        service_request=service_request,
        provider=provider,
        price_fcfa=service_request.budget_fcfa,
        status='accepted',
        message='Proposition de test',
        delivery_days=7,
    )
    return proposal


def make_escrow_txn(client, service_request, amount=100_000):
    txn = Transaction.objects.create(
        user=client,
        amount=Decimal(amount),
        transaction_type=Transaction.Type.PROJECT_PAYMENT,
        status=Transaction.Status.ESCROW,
        service_request=service_request,
        payment_id=f'pay_{service_request.id}',
    )
    # Alimenter le pending_balance du wallet du client en cohérence
    wallet = client.wallet
    wallet.pending_balance = Decimal(amount)
    wallet.save()
    return txn


# ─── 1. Configuration du taux de commission ─────────────────────────────────

class PlatformConfigTest(TestCase):

    def test_taux_par_defaut_est_10_pourcent(self):
        """Sans config en base, le taux par défaut est 10 %."""
        rate = PlatformConfig.get_commission_rate()
        self.assertEqual(rate, Decimal('0.1000'))

    def test_taux_personnalise_retourne_valeur_correcte(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.0750'))
        rate = PlatformConfig.get_commission_rate()
        self.assertEqual(rate, Decimal('0.0750'))

    def test_str_represente_taux_en_pourcentage(self):
        cfg = PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.1500'))
        self.assertIn('15.0 %', str(cfg))


# ─── 2. Libération des fonds — déduction de commission ──────────────────────

class EscrowReleaseCommissionTest(TestCase):

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.client_user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.client_user, amount=200_000)
        make_accepted_proposal(self.mission, self.provider)
        self.txn = make_escrow_txn(self.client_user, self.mission, amount=200_000)
        # Le wallet du prestataire doit avoir un pending_balance correspondant à l'escrow
        self.provider.wallet.pending_balance = Decimal('200000')
        self.provider.wallet.save()
        # Créer le wallet plateforme à l'avance
        PlatformWallet.get_wallet()

    def test_liberation_deduit_commission_du_wallet_prestataire(self):
        self.client.force_login(self.client_user)
        resp = self.client.post(
            reverse('payment_project_release', kwargs={'request_id': self.mission.id})
        )

        self.provider.wallet.refresh_from_db()
        self.txn.refresh_from_db()

        # Commission attendue : 10 % × 200 000 = 20 000 FCFA
        expected_commission = Decimal('20000.00')
        expected_net = Decimal('180000.00')

        self.assertEqual(self.txn.commission_fcfa, expected_commission)
        self.assertEqual(self.txn.commission_rate, Decimal('0.10'))
        self.assertEqual(self.provider.wallet.balance, expected_net)

    def test_liberation_credite_wallet_plateforme(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('payment_project_release', kwargs={'request_id': self.mission.id})
        )

        wallet = PlatformWallet.get_wallet()
        self.assertEqual(wallet.balance, Decimal('20000.00'))
        self.assertEqual(wallet.total_earned, Decimal('20000.00'))

    def test_liberation_marque_transaction_released(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('payment_project_release', kwargs={'request_id': self.mission.id})
        )
        self.txn.refresh_from_db()
        self.assertEqual(self.txn.status, Transaction.Status.RELEASED)

    def test_liberation_mission_passe_en_completed(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('payment_project_release', kwargs={'request_id': self.mission.id})
        )
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.COMPLETED)
        self.assertEqual(self.mission.payment_status, 'paid')


# ─── 3. Vue comptabilité admin ───────────────────────────────────────────────

class AdminAccountingViewTest(TestCase):

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_client()
        self.provider = make_provider()
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))

    def _make_released_txn(self, amount, commission):
        request = ServiceRequest.objects.create(
            client=self.client_user, title='Mission', description='d',
            status=ServiceRequest.Status.COMPLETED, is_active=True,
            budget_fcfa=amount, payment_status='paid',
        )
        return Transaction.objects.create(
            user=self.client_user,
            amount=Decimal(amount),
            commission_rate=Decimal('0.10'),
            commission_fcfa=Decimal(commission),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.RELEASED,
            service_request=request,
            payment_id=f'pay_{request.id}',
        )

    def test_page_accessible_par_admin(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.status_code, 200)

    def test_page_inaccessible_par_client(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('admin_accounting'))
        # Redirect vers login ou 403
        self.assertNotEqual(resp.status_code, 200)

    def test_kpis_total_commissions_corrects(self):
        self._make_released_txn(100_000, 10_000)
        self._make_released_txn(50_000, 5_000)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.context['total_commissions'], Decimal('15000'))
        self.assertEqual(resp.context['total_released'], Decimal('150000'))

    def test_taux_commission_affiche_dans_contexte(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.context['commission_rate'], Decimal('0.10'))


# ─── 4. Modification du taux de commission ──────────────────────────────────

class AdminUpdateCommissionRateTest(TestCase):

    def setUp(self):
        self.admin = make_admin()

    def test_admin_peut_modifier_le_taux(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_update_commission_rate'),
            {'commission_rate': '0.15'},
        )
        self.assertRedirects(resp, reverse('admin_accounting'))
        self.assertEqual(PlatformConfig.get_commission_rate(), Decimal('0.15'))

    def test_taux_invalide_ne_modifie_pas_la_config(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_update_commission_rate'),
            {'commission_rate': '1.5'},  # > 1 → invalide
        )
        self.assertEqual(PlatformConfig.get_commission_rate(), Decimal('0.10'))

    def test_client_ne_peut_pas_modifier_le_taux(self):
        client_user = make_client()
        self.client.force_login(client_user)
        resp = self.client.post(
            reverse('admin_update_commission_rate'),
            {'commission_rate': '0.05'},
        )
        self.assertNotEqual(resp.status_code, 200)


# ─── 5. Export CSV ───────────────────────────────────────────────────────────

class AdminAccountingExportTest(TestCase):

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_client()

    def test_export_csv_accessible_par_admin(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting_export'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')
        self.assertIn('attachment', resp['Content-Disposition'])

    def test_export_csv_contient_colonnes_commission(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting_export'))
        content = resp.content.decode('utf-8')
        self.assertIn('Commission (FCFA)', content)
        self.assertIn('Taux commission', content)

    def test_export_csv_inaccessible_par_client(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('admin_accounting_export'))
        self.assertNotEqual(resp.status_code, 200)


# ─── 6. PlatformWallet ──────────────────────────────────────────────────────

class PlatformWalletTest(TestCase):

    def test_get_wallet_cree_unique_wallet(self):
        w1 = PlatformWallet.get_wallet()
        w2 = PlatformWallet.get_wallet()
        self.assertEqual(w1.id, w2.id)
        self.assertEqual(PlatformWallet.objects.count(), 1)

    def test_solde_initial_est_zero(self):
        wallet = PlatformWallet.get_wallet()
        self.assertEqual(wallet.balance, Decimal('0'))
        self.assertEqual(wallet.total_earned, Decimal('0'))


# ─── 7. Acceptation de livraison — déduction de commission ──────────────────

class DeliveryAcceptCommissionTest(TestCase):
    """Vérifie que l'acceptation d'une livraison déduit bien la
    commission et crédite le wallet plateforme."""

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.client_user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.client_user, amount=200_000)
        make_accepted_proposal(self.mission, self.provider)
        self.txn = make_escrow_txn(self.client_user, self.mission, amount=200_000)
        self.provider.wallet.pending_balance = Decimal('200000')
        self.provider.wallet.save()
        PlatformWallet.get_wallet()

        # Créer une livraison
        self.delivery = Delivery.objects.create(
            service_request=self.mission,
            provider=self.provider,
            description='Livraison de test',
        )

    def test_accept_delivery_deduit_commission(self):
        self.client.force_login(self.client_user)
        resp = self.client.post(
            reverse('client_delivery_accept', kwargs={'delivery_id': self.delivery.id})
        )

        self.txn.refresh_from_db()
        self.provider.wallet.refresh_from_db()

        expected_commission = Decimal('20000.00')
        expected_net = Decimal('180000.00')

        self.assertEqual(self.txn.commission_fcfa, expected_commission)
        self.assertEqual(self.txn.commission_rate, Decimal('0.10'))
        self.assertEqual(self.provider.wallet.balance, expected_net)

    def test_accept_delivery_credite_wallet_plateforme(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('client_delivery_accept', kwargs={'delivery_id': self.delivery.id})
        )

        wallet = PlatformWallet.get_wallet()
        self.assertEqual(wallet.balance, Decimal('20000.00'))
        self.assertEqual(wallet.total_earned, Decimal('20000.00'))

    def test_accept_delivery_marque_transaction_released(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('client_delivery_accept', kwargs={'delivery_id': self.delivery.id})
        )
        self.txn.refresh_from_db()
        self.assertEqual(self.txn.status, Transaction.Status.RELEASED)

    def test_accept_delivery_mission_passe_en_completed(self):
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('client_delivery_accept', kwargs={'delivery_id': self.delivery.id})
        )
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, ServiceRequest.Status.COMPLETED)
        self.assertEqual(self.mission.payment_status, 'paid')


# ─── 8. Test fonctionnel complet : flux E2E client → prestataire ──────────

class FullTransactionFlowTest(TestCase):
    """
    Simule le flux complet d'une mission :
      1. Client crée une demande de service
      2. Prestataire soumet une proposition
      3. Client accepte la proposition
      4. Client paie (séquestre / escrow)
      5. Prestataire livre
      6. Client accepte la livraison OU libère les fonds
      7. Vérifier la page admin comptabilité
    """

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.admin = make_admin()
        self.client_user = make_client()
        self.provider = make_provider()

    def _create_mission(self, amount=300_000, title='Site web e-commerce'):
        """Crée une demande + proposition acceptée + crédit le wallet client."""
        service_request = ServiceRequest.objects.create(
            client=self.client_user,
            title=title,
            description='Description test',
            status=ServiceRequest.Status.IN_PROGRESS,
            is_active=True,
            budget_fcfa=amount,
            payment_status='pending',
        )
        Proposal.objects.create(
            service_request=service_request,
            provider=self.provider,
            price_fcfa=amount,
            status='accepted',
            message='Proposition acceptée',
            delivery_days=7,
        )
        # Créditer le wallet du client pour qu'il puisse payer
        self.client_user.wallet.balance = Decimal(str(amount))
        self.client_user.wallet.save()
        return service_request

    def test_flux_complet_avec_accept_delivery(self):
        """Flux complet via acceptation de livraison (commission visible admin)."""
        # --- Étape 1-3 : Créer la mission avec proposition acceptée ---
        service_request = self._create_mission(amount=300_000)

        # --- Étape 4 : Client paie (séquestre) ---
        self.client.force_login(self.client_user)
        resp = self.client.post(
            reverse('payment_project_initiate', kwargs={'request_id': service_request.id})
        )
        # Vérifier que la transaction ESCROW a été créée
        txn = Transaction.objects.get(
            service_request=service_request,
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
        )
        self.assertEqual(txn.status, Transaction.Status.ESCROW)
        self.assertEqual(txn.amount, Decimal('300000'))

        # Vérifier que le wallet du client a été débité
        self.client_user.wallet.refresh_from_db()
        self.assertEqual(self.client_user.wallet.balance, Decimal('0'))

        # Vérifier que le wallet du prestataire a reçu le pending_balance
        self.provider.wallet.refresh_from_db()
        self.assertEqual(self.provider.wallet.pending_balance, Decimal('300000'))

        # --- Étape 5 : Prestataire livre ---
        delivery = Delivery.objects.create(
            service_request=service_request,
            provider=self.provider,
            description='Site terminé, voici les fichiers',
        )
        self.assertFalse(delivery.is_accepted)

        # --- Étape 6 : Client accepte la livraison → commission déduite ---
        resp = self.client.post(
            reverse('client_delivery_accept', kwargs={'delivery_id': delivery.id})
        )

        # Vérifier la transaction
        txn.refresh_from_db()
        self.assertEqual(txn.status, Transaction.Status.RELEASED)
        expected_commission = Decimal('300000') * Decimal('0.10')  # 30 000
        self.assertEqual(txn.commission_fcfa, expected_commission)
        self.assertEqual(txn.commission_rate, Decimal('0.10'))

        # Vérifier le wallet du prestataire : net = 300 000 - 30 000 = 270 000
        self.provider.wallet.refresh_from_db()
        self.assertEqual(self.provider.wallet.pending_balance, Decimal('0'))
        self.assertEqual(self.provider.wallet.balance, Decimal('270000'))

        # Vérifier le wallet de la plateforme : commission = 30 000
        platform_wallet = PlatformWallet.get_wallet()
        self.assertEqual(platform_wallet.balance, Decimal('30000'))
        self.assertEqual(platform_wallet.total_earned, Decimal('30000'))

        # Vérifier la mission
        service_request.refresh_from_db()
        self.assertEqual(service_request.status, ServiceRequest.Status.COMPLETED)
        self.assertEqual(service_request.payment_status, 'paid')

        # --- Étape 7 : Vérifier la page admin comptabilité ---
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.status_code, 200)

        # KPIs
        self.assertEqual(resp.context['total_commissions'], Decimal('30000'))
        self.assertEqual(resp.context['total_released'], Decimal('300000'))
        self.assertEqual(resp.context['total_net_paid'], Decimal('270000'))
        self.assertEqual(resp.context['transaction_count'], 1)

        # Wallet plateforme dans le contexte
        ctx_wallet = resp.context['wallet']
        self.assertEqual(ctx_wallet.balance, Decimal('30000'))
        self.assertEqual(ctx_wallet.total_earned, Decimal('30000'))

        # Taux de commission
        self.assertEqual(resp.context['commission_rate'], Decimal('0.10'))

        # Transaction dans la liste
        recent = list(resp.context['recent_transactions'])
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0].id, txn.id)
        self.assertEqual(recent[0].commission_fcfa, Decimal('30000'))

    def test_flux_complet_avec_release_funds(self):
        """Flux complet via libération de fonds manuelle."""
        service_request = self._create_mission(amount=500_000, title='Application mobile')

        # Payer
        self.client.force_login(self.client_user)
        self.client.post(
            reverse('payment_project_initiate', kwargs={'request_id': service_request.id})
        )
        txn = Transaction.objects.get(
            service_request=service_request,
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
        )
        self.assertEqual(txn.status, Transaction.Status.ESCROW)

        # Livrer + libérer manuellement
        Delivery.objects.create(
            service_request=service_request,
            provider=self.provider,
            description='App livrée',
        )
        resp = self.client.post(
            reverse('payment_project_release', kwargs={'request_id': service_request.id})
        )

        # Vérifications
        txn.refresh_from_db()
        self.assertEqual(txn.status, Transaction.Status.RELEASED)
        self.assertEqual(txn.commission_fcfa, Decimal('50000'))  # 10% de 500 000

        self.provider.wallet.refresh_from_db()
        self.assertEqual(self.provider.wallet.balance, Decimal('450000'))

        platform_wallet = PlatformWallet.get_wallet()
        self.assertEqual(platform_wallet.balance, Decimal('50000'))

        # Admin page
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.context['total_commissions'], Decimal('50000'))
        self.assertEqual(resp.context['total_released'], Decimal('500000'))
        self.assertEqual(resp.context['transaction_count'], 1)

    def test_flux_deux_missions_commissions_cumulees(self):
        """Deux missions complétées : les commissions se cumulent dans la page admin."""
        # --- Mission 1 : 200 000 FCFA ---
        sr1 = self._create_mission(amount=200_000, title='Mission 1')
        self.client.force_login(self.client_user)
        self.client.post(reverse('payment_project_initiate', kwargs={'request_id': sr1.id}))
        d1 = Delivery.objects.create(service_request=sr1, provider=self.provider, description='d1')
        self.client.post(reverse('client_delivery_accept', kwargs={'delivery_id': d1.id}))

        # --- Mission 2 : 150 000 FCFA ---
        sr2 = self._create_mission(amount=150_000, title='Mission 2')
        self.client.force_login(self.client_user)
        self.client.post(reverse('payment_project_initiate', kwargs={'request_id': sr2.id}))
        d2 = Delivery.objects.create(service_request=sr2, provider=self.provider, description='d2')
        self.client.post(reverse('client_delivery_accept', kwargs={'delivery_id': d2.id}))

        # Vérifier les wallets individuels
        self.provider.wallet.refresh_from_db()
        # Net : (200000 - 20000) + (150000 - 15000) = 180000 + 135000 = 315000
        self.assertEqual(self.provider.wallet.balance, Decimal('315000'))

        # Vérifier le wallet plateforme cumulé
        platform_wallet = PlatformWallet.get_wallet()
        self.assertEqual(platform_wallet.balance, Decimal('35000'))  # 20000 + 15000

        # Vérifier la page admin avec les cumuls
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_accounting'))
        self.assertEqual(resp.context['total_commissions'], Decimal('35000'))
        self.assertEqual(resp.context['total_released'], Decimal('350000'))
        self.assertEqual(resp.context['transaction_count'], 2)
        self.assertEqual(resp.context['total_net_paid'], Decimal('315000'))

        # Vérifier que les 2 transactions apparaissent dans la liste
        recent = list(resp.context['recent_transactions'])
        self.assertEqual(len(recent), 2)

    def test_second_paiement_ne_debite_pas_deux_fois(self):
        """Un second POST sur la même mission ne débite pas le wallet une deuxième fois."""
        service_request = self._create_mission(amount=100_000)
        # Solde suffisant pour deux débits si le verrou / le statut n'était pas relu.
        self.client_user.wallet.balance = Decimal('250000')
        self.client_user.wallet.save(update_fields=['balance'])

        self.client.force_login(self.client_user)
        url = reverse('payment_project_initiate', kwargs={'request_id': service_request.id})
        self.client.post(url)
        self.client.post(url)

        self.client_user.wallet.refresh_from_db()
        self.provider.wallet.refresh_from_db()
        self.assertEqual(self.client_user.wallet.balance, Decimal('150000'))
        self.assertEqual(self.provider.wallet.pending_balance, Decimal('100000'))
        self.assertEqual(
            Transaction.objects.filter(
                service_request=service_request,
                transaction_type=Transaction.Type.PROJECT_PAYMENT,
                status=Transaction.Status.ESCROW,
            ).count(),
            1,
        )
