"""
Tests du seuil d'auto-approbation des retraits configurable (PlatformConfig).

Couvre :
- le getter PlatformConfig.get_withdrawal_auto_approval_threshold() ;
- la création de retrait prestataire et client sous / au-dessus du seuil ;
- la mise à jour du seuil depuis les préférences admin (validation incluse) ;
- l'affichage et les actions admin sur les retraits auto-approuvés
  (statut visible + « marquer comme payé » / rejeter, ex-blocage Clôturé).
"""
from decimal import Decimal
from datetime import timedelta
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from .models import (
    PlatformConfig, Wallet, WithdrawalRequest,
    Transaction, Notification,
)
from .tasks import process_stuck_withdrawals


def _fcfa(value):
    return Decimal(str(value))


def _provider(**kw):
    defaults = dict(
        username=kw.pop('username', 'provider'),
        email=kw.pop('email', 'provider@linker.test'),
        password='Pass12345!',
        role=User.Role.PRESTATAIRE,
    )
    return User.objects.create_user(**{**defaults, **kw})


class ThresholdGetterTest(TestCase):
    def test_sans_config_le_seuil_par_defaut_est_50000(self):
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(50000),
        )

    def test_frontiere_exactement_au_seuil_attend_l_admin(self):
        """Strictement inférieur = auto ; au seuil inclus = approbation admin."""
        PlatformConfig.objects.create(id=1, withdrawal_auto_approval_threshold=_fcfa(50000))
        self.assertTrue(WithdrawalRequest(amount=_fcfa('49999.99')).can_auto_approve)
        self.assertFalse(WithdrawalRequest(amount=_fcfa(50000)).can_auto_approve)

    def test_config_personnalisee_est_lue(self):
        PlatformConfig.objects.create(id=1, withdrawal_auto_approval_threshold=_fcfa(25000))
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(25000),
        )

    def test_mode_full_manual_tout_passe_en_attente(self):
        """Seuil 0 : plus aucun retrait automatique, tout attend l'admin."""
        PlatformConfig.objects.create(id=1, withdrawal_auto_approval_threshold=Decimal('0'))
        w = WithdrawalRequest(amount=_fcfa(1000))
        self.assertFalse(w.can_auto_approve)


class ProviderWithdrawalThresholdTest(TestCase):
    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.user = _provider()
        wallet, _ = Wallet.objects.get_or_create(user=self.user)
        wallet.balance = _fcfa(300000)
        wallet.save(update_fields=['balance'])
        self.client.force_login(self.user)
        self.url = reverse('provider_withdrawal_create')

    def _post(self, amount):
        return self.client.post(self.url, {
            'amount': str(amount),
            'payment_method': 'orange_money',
            'payment_details': '+223 76 00 00 00',
        })

    def test_en_dessous_du_seuil_traite_sans_admin(self):
        """Sous le seuil : statut TRAITÉE + transaction de suivi, zéro admin."""
        resp = self._post(30000)
        self.assertEqual(resp.status_code, 302)
        w = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertTrue(w.is_auto_approved)
        self.assertIsNotNone(w.processed_at)
        # La transaction de suivi est créée automatiquement
        self.assertTrue(
            Transaction.objects.filter(
                user=self.user,
                transaction_type=Transaction.Type.WITHDRAWAL,
                payment_id=f'WDR-{w.id}',
            ).exists()
        )

    def test_au_dessus_du_seuil_attend_l_admin(self):
        resp = self._post(60000)
        self.assertEqual(resp.status_code, 302)
        w = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(w.status, WithdrawalRequest.Status.PENDING)
        self.assertFalse(w.is_auto_approved)

    def test_changement_de_seuil_change_le_comportement(self):
        # 30 000 passe automatiquement au seuil par défaut…
        self._post(30000)
        w1 = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(w1.status, WithdrawalRequest.Status.PROCESSED)

        # …puis le même montant attend l'admin une fois le seuil baissé.
        config = PlatformConfig.objects.get(id=1)
        config.withdrawal_auto_approval_threshold = _fcfa(20000)
        config.save()
        self.user.wallet.balance = _fcfa(300000)  # re-créditer pour un 2e retrait
        self.user.wallet.save()
        self._post(30000)
        w2 = WithdrawalRequest.objects.exclude(id=w1.id).get(provider=self.user)
        self.assertEqual(w2.status, WithdrawalRequest.Status.PENDING)


class AdminThresholdSettingsTest(TestCase):
    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.admin = User.objects.create_superuser(
            username='admin', email='admin@linker.test', password='Admin12345!',
        )
        self.client.force_login(self.admin)
        self.url = reverse('admin_settings')

    def test_le_seuil_est_affiche_dans_les_preferences(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="withdrawal_threshold"')
        self.assertEqual(resp.context['withdrawal_threshold'], Decimal('50000'))

    def test_mise_a_jour_du_seuil(self):
        resp = self.client.post(self.url, {
            'action': 'update_withdrawal_threshold',
            'withdrawal_threshold': '100000',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(100000),
        )

    def test_virgule_decimale_acceptee(self):
        self.client.post(self.url, {
            'action': 'update_withdrawal_threshold',
            'withdrawal_threshold': '25 000,50',
        })
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            Decimal('25000.50'),
        )

    def test_valeur_invalide_rejetee(self):
        self.client.post(self.url, {
            'action': 'update_withdrawal_threshold',
            'withdrawal_threshold': 'abc',
        })
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(50000),
        )

    def test_valeur_negative_rejetee(self):
        self.client.post(self.url, {
            'action': 'update_withdrawal_threshold',
            'withdrawal_threshold': '-1000',
        })
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(50000),
        )

    def test_non_superadmin_ne_peut_pas_modifier(self):
        staff = User.objects.create_user(
            username='adminrole', email='adminrole@linker.test',
            password='Pass12345!', role=User.Role.ADMIN,
        )
        self.client.force_login(staff)
        self.client.post(self.url, {
            'action': 'update_withdrawal_threshold',
            'withdrawal_threshold': '0',
        })
        self.assertEqual(
            PlatformConfig.get_withdrawal_auto_approval_threshold(),
            _fcfa(50000),
        )


class AdminAutoApprovedVisibilityTest(TestCase):
    """Le statut auto-approuvé doit être visible et actionnable côté admin."""

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.admin = User.objects.create_superuser(
            username='admin', email='admin@linker.test', password='Admin12345!',
        )
        self.user = _provider(username='provider_auto', email='auto@linker.test')
        wallet, _ = Wallet.objects.get_or_create(user=self.user)
        wallet.balance = _fcfa(0)
        wallet.save(update_fields=['balance'])
        self.withdrawal = WithdrawalRequest.objects.create(
            provider=self.user,
            amount=_fcfa(20000),
            payment_method='orange_money',
            payment_details='+223 76 00 00 00',
            status=WithdrawalRequest.Status.AUTO_APPROVED,
            is_auto_approved=True,
            processed_at=None,
        )
        self.client.force_login(self.admin)

    def test_la_liste_admin_affiche_le_statut_auto_approuve(self):
        resp = self.client.get(reverse('admin_withdrawals'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'AUTO-APPROUVÉE')

    def test_le_filtre_auto_approved_existe(self):
        resp = self.client.get(reverse('admin_withdrawals') + '?status=auto_approved')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Auto-approuvées')

    def test_auto_approuve_peut_etre_marque_comme_paye(self):
        """Un retrait auto-approuvé ne doit pas rester bloqué en « Clôturé »."""
        resp = self.client.post(
            reverse('admin_withdrawal_action', args=[self.withdrawal.id, 'process'])
        )
        self.assertEqual(resp.status_code, 302)
        self.withdrawal.refresh_from_db()
        self.assertEqual(self.withdrawal.status, WithdrawalRequest.Status.PROCESSED)
        self.assertIsNotNone(self.withdrawal.processed_at)
        # La transaction de suivi est bien créée
        self.assertTrue(
            Transaction.objects.filter(
                user=self.user,
                transaction_type=Transaction.Type.WITHDRAWAL,
            ).exists()
        )

    def test_auto_approuve_peut_etre_rejete_avec_remboursement(self):
        resp = self.client.post(
            reverse('admin_withdrawal_action', args=[self.withdrawal.id, 'reject'])
        )
        self.assertEqual(resp.status_code, 302)
        self.withdrawal.refresh_from_db()
        self.assertEqual(self.withdrawal.status, WithdrawalRequest.Status.REJECTED)
        # Le montant est remboursé sur le portefeuille
        self.user.wallet.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, _fcfa(20000))
        # Le prestataire est notifié
        self.assertTrue(
            Notification.objects.filter(user=self.user, title='Retrait Rejeté').exists()
        )


class WithdrawalPipelineEndToEndTest(TestCase):
    """Parcours complet du pipeline de retrait, prestataire puis admin."""

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.admin = User.objects.create_superuser(
            username='admin', email='admin@linker.test', password='Admin12345!',
        )
        self.user = _provider(username='e2e_provider', email='e2e@linker.test')
        wallet, _ = Wallet.objects.get_or_create(user=self.user)
        wallet.balance = _fcfa(500000)
        wallet.save(update_fields=['balance'])

    def _post_withdrawal(self, amount):
        self.client.force_login(self.user)
        return self.client.post(reverse('provider_withdrawal_create'), {
            'amount': str(amount),
            'payment_method': 'wave',
            'payment_details': '+223 76 11 22 33',
        })

    def _tracking_txn(self, withdrawal):
        return Transaction.objects.filter(
            user=self.user,
            transaction_type=Transaction.Type.WITHDRAWAL,
            payment_id=f'WDR-{withdrawal.id}',
        )

    def test_e2e_retrait_sous_le_seuil_sans_admin(self):
        """Sous le seuil : création → TRAITÉE + transaction, l'admin n'intervient jamais."""
        resp = self._post_withdrawal(25000)
        self.assertEqual(resp.status_code, 302)

        # Le wallet a été débité d'une seule fois
        self.user.wallet.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, _fcfa(475000))

        w = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertTrue(w.is_auto_approved)
        self.assertIsNotNone(w.processed_at)

        # L'admin ne voit aucune demande en attente : rien à faire de son côté.
        self.client.force_login(self.admin)
        resp_list = self.client.get(reverse('admin_withdrawals') + '?status=pending')
        self.assertNotContains(resp_list, '#WDR-')

        # La transaction finale de suivi existe, avec le bon montant.
        txns = self._tracking_txn(w)
        self.assertEqual(txns.count(), 1)
        self.assertEqual(txns.first().amount, _fcfa(25000))
        self.assertEqual(txns.first().status, Transaction.Status.SUCCESS)

    def test_e2e_retrait_au_dessus_du_seuil_jusqu_au_paiement_admin(self):
        """Au-dessus du seuil : création → attente → approbation → paiement → transaction."""
        resp = self._post_withdrawal(150000)
        self.assertEqual(resp.status_code, 302)

        self.user.wallet.refresh_from_db()
        self.assertEqual(self.user.wallet.balance, _fcfa(350000))

        w = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(w.status, WithdrawalRequest.Status.PENDING)
        self.assertFalse(
            self._tracking_txn(w).exists(),
            "Aucune transaction de suivi tant que l'admin n'a pas payé."
        )

        # L'admin voit la demande dans le filtre « En attente » puis approuve.
        self.client.force_login(self.admin)
        resp_list = self.client.get(reverse('admin_withdrawals') + '?status=pending')
        self.assertContains(resp_list, f'#WDR-{w.id}')
        self.assertEqual(
            self.client.post(
                reverse('admin_withdrawal_action', args=[w.id, 'approve'])
            ).status_code, 302)
        w.refresh_from_db()
        self.assertEqual(w.status, WithdrawalRequest.Status.APPROVED)

        # Marquage payé : statut final TRAITÉE + transaction de suivi unique.
        self.assertEqual(
            self.client.post(
                reverse('admin_withdrawal_action', args=[w.id, 'process'])
            ).status_code, 302)
        w.refresh_from_db()
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertIsNotNone(w.processed_at)
        txns = self._tracking_txn(w)
        self.assertEqual(txns.count(), 1)
        self.assertEqual(txns.first().amount, _fcfa(150000))
        self.assertEqual(txns.first().status, Transaction.Status.SUCCESS)

        # Le prestataire voit le statut final dans son historique.
        self.client.force_login(self.user)
        resp_history = self.client.get(reverse('provider_transaction_history'))
        self.assertEqual(resp_history.status_code, 200)

    def test_apply_auto_processing_est_idempotent(self):
        """Réappliquer le traitement automatique ne duplique pas la transaction."""
        self._post_withdrawal(10000)
        w = WithdrawalRequest.objects.get(provider=self.user)
        self.assertEqual(self._tracking_txn(w).count(), 1)

        # Rejouer le traitement en simulant un statut resté en AUTO_APPROVED :
        # la transaction existante ne doit pas être dupliquée.
        w.status = WithdrawalRequest.Status.AUTO_APPROVED
        w.save(update_fields=['status'])
        self.assertTrue(w.apply_auto_processing())
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertEqual(self._tracking_txn(w).count(), 1)

        # Sur un statut déjà final, la méthode ne fait rien.
        self.assertFalse(w.apply_auto_processing())
        self.assertEqual(self._tracking_txn(w).count(), 1)


class AutoWithdrawalWidgetTest(TestCase):
    """Widget du dashboard admin : retraits auto-traités sur les 7 derniers jours."""

    def setUp(self):
        cache.delete('admin_dashboard_metrics')
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.admin = User.objects.create_superuser(
            username='admin', email='admin@linker.test', password='Admin12345!',
        )
        self.user = _provider(username='widget_provider', email='widget@linker.test')
        wallet, _ = Wallet.objects.get_or_create(user=self.user)
        wallet.balance = _fcfa(500000)
        wallet.save(update_fields=['balance'])
        self.client.force_login(self.admin)

    def _create_auto_withdrawal(self, amount, age_days=0):
        """Crée un retrait auto-traité (statut PROCESSED) il y a `age_days` jours."""
        return WithdrawalRequest.objects.create(
            provider=self.user,
            amount=_fcfa(amount),
            payment_method='wave',
            payment_details='+223 76 44 55 66',
            status=WithdrawalRequest.Status.PROCESSED,
            is_auto_approved=True,
            processed_at=timezone.now() - timedelta(days=age_days),
        )

    def test_le_widget_affiche_nombre_et_montant_de_la_semaine(self):
        self._create_auto_withdrawal(20000)
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Retraits Auto-Traités')
        self.assertEqual(resp.context['auto_withdrawals_week_count'], 1)
        self.assertEqual(resp.context['auto_withdrawals_week_total'], _fcfa(20000))

    def test_les_retraits_de_plus_de_7_jours_ne_sont_pas_comptes(self):
        self._create_auto_withdrawal(20000, age_days=10)
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.context['auto_withdrawals_week_count'], 0)
        self.assertEqual(resp.context['auto_withdrawals_week_total'], 0)

    def test_seuls_les_retraits_auto_sont_comptes(self):
        """Un retrait payé par l'admin (non auto) n'entre pas dans le widget."""
        WithdrawalRequest.objects.create(
            provider=self.user,
            amount=_fcfa(90000),
            payment_method='wave',
            payment_details='+223 76 44 55 66',
            status=WithdrawalRequest.Status.PROCESSED,
            is_auto_approved=False,
            processed_at=timezone.now(),
        )
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.context['auto_withdrawals_week_count'], 0)

    def test_admin_non_superadmin_voit_le_sans_le_montant(self):
        """Comme le volume d'affaires, le montant est réservé au super admin."""
        self._create_auto_withdrawal(20000)
        simple_admin = User.objects.create_user(
            username='adminrole', email='adminrole@linker.test',
            password='Pass12345!', role=User.Role.ADMIN,
        )
        self.client.force_login(simple_admin)
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['auto_withdrawals_week_count'], 1)
        # Le montant est masqué (None, même convention que total_revenue)
        self.assertIsNone(resp.context['auto_withdrawals_week_total'])
        self.assertContains(resp, 'retraits auto-traités (7 derniers jours)')


class ProcessStuckWithdrawalsTest(TestCase):
    """Filets de sécurité : tâche Celery + commande de management."""

    def setUp(self):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.user = _provider(username='stuck_provider', email='stuck@linker.test')
        wallet, _ = Wallet.objects.get_or_create(user=self.user)
        wallet.balance = _fcfa(100000)
        wallet.save(update_fields=['balance'])

    def _create_stuck(self, amount=30000):
        """Retrait resté bloqué en AUTO_APPROVED (ex : ligne pré-automatisation)."""
        return WithdrawalRequest.objects.create(
            provider=self.user,
            amount=_fcfa(amount),
            payment_method='orange_money',
            payment_details='+223 76 00 00 00',
            status=WithdrawalRequest.Status.AUTO_APPROVED,
            is_auto_approved=True,
            processed_at=timezone.now(),
        )

    def test_la_tache_finalise_les_retraits_bloques(self):
        w = self._create_stuck()
        processed = process_stuck_withdrawals()
        self.assertEqual(processed, 1)
        w.refresh_from_db()
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertTrue(
            Transaction.objects.filter(
                user=self.user,
                transaction_type=Transaction.Type.WITHDRAWAL,
                payment_id=f'WDR-{w.id}',
            ).exists()
        )

    def test_la_tache_est_idempotent(self):
        self._create_stuck()
        self.assertEqual(process_stuck_withdrawals(), 1)
        # Deuxième passe : plus rien à traiter, aucune transaction dupliquée.
        self.assertEqual(process_stuck_withdrawals(), 0)
        self.assertEqual(Transaction.objects.filter(
            transaction_type=Transaction.Type.WITHDRAWAL).count(), 1)

    def test_la_tache_ne_touche_pas_les_retraits_en_attente(self):
        WithdrawalRequest.objects.create(
            provider=self.user,
            amount=_fcfa(90000),
            payment_method='wave',
            payment_details='+223 76 00 00 00',
            status=WithdrawalRequest.Status.PENDING,
        )
        self.assertEqual(process_stuck_withdrawals(), 0)
        self.assertTrue(WithdrawalRequest.objects.filter(
            status=WithdrawalRequest.Status.PENDING).exists())

    def test_commande_dry_run_ne_modifie_rien(self):
        w = self._create_stuck()
        out = StringIO()
        call_command('auto_process_withdrawals', dry_run=True, stdout=out)
        w.refresh_from_db()
        self.assertEqual(w.status, WithdrawalRequest.Status.AUTO_APPROVED)
        self.assertFalse(Transaction.objects.filter(
            transaction_type=Transaction.Type.WITHDRAWAL).exists())
        self.assertIn('DRY-RUN', out.getvalue())

    def test_commande_traite_les_retraits_bloques(self):
        w = self._create_stuck()
        out = StringIO()
        call_command('auto_process_withdrawals', stdout=out)
        w.refresh_from_db()
        self.assertEqual(w.status, WithdrawalRequest.Status.PROCESSED)
        self.assertTrue(
            Transaction.objects.filter(
                user=self.user,
                transaction_type=Transaction.Type.WITHDRAWAL,
                payment_id=f'WDR-{w.id}',
            ).exists()
        )
        self.assertIn('marqué(s)', out.getvalue())

    def test_commande_sans_retrait_bloque(self):
        out = StringIO()
        call_command('auto_process_withdrawals', stdout=out)
        self.assertIn('Rien à faire', out.getvalue())
