# -*- coding: utf-8 -*-
"""
Tests de non-régression pour les trois améliorations console admin :

1. Tendances réelles des cartes KPI (utilisateurs, missions, volume d'affaires)
   comparées au mois calendaire précédent — plus aucune valeur codée en dur.
2. Affichage du taux de conversion (propositions acceptées / totales) sur le
   dashboard admin.
3. Emails de décision non bloquants : un SMTP injoignable ne doit jamais
   rollbacker l'action admin (décision appliquée + notification malgré l'échec).
"""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from services.models import (
    ServiceRequest, Wallet, Transaction, Proposal, Delivery,
    CancellationRequest, Dispute, Notification, PartialPaymentProposal,
)


def make_user(role, username, **extra):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role, **extra,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_admin():
    return User.objects.create_user(
        username='admin_trend', email='admin_trend@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True,
    )


def make_mission(client, title='Mission', amount=100_000,
                 status=ServiceRequest.Status.OPEN, payment_status='unpaid'):
    return ServiceRequest.objects.create(
        client=client, title=title, description='desc', status=status,
        is_active=True, budget_fcfa=amount, payment_status=payment_status,
    )


class AdminDashboardTrendsTest(TestCase):
    """Les tendances des cartes KPI doivent être calculées, jamais codées en
    dur (régression des libellés « +12.5% ce mois » / « Statut Stable » /
    « +8.2% croissance »)."""

    def setUp(self):
        cache.clear()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_trend')
        # Inscriptions des fixtures hors des deux mois comparés : le calcul de
        # croissance ne compte alors que les utilisateurs créés par le test.
        User.objects.filter(id__in=[self.admin.id, self.client_user.id]).update(
            date_joined=timezone.now() - timedelta(days=90))
        self.client.force_login(self.admin)

    def tearDown(self):
        cache.clear()

    def _get_dashboard(self):
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        return resp

    def test_01_aucune_tendance_codee_en_dur(self):
        html = self._get_dashboard().content.decode('utf-8')
        self.assertNotIn('+12.5% ce mois', html)
        self.assertNotIn('Statut Stable', html)
        self.assertNotIn('+8.2% croissance', html)

    def test_02_croissances_calculees_vs_mois_precedent(self):
        now = timezone.now()
        prev_start = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
        # Mois précédent : 4 inscriptions, 2 missions / Mois courant : 2, 6
        for i in range(4):
            User.objects.create(
                username=f'old_user_{i}', email=f'u{i}@t.test', password='x',
                role=User.Role.CLIENT, date_joined=prev_start + timedelta(days=3),
                last_login=prev_start + timedelta(days=3),
            )
        for i in range(2):
            User.objects.create(
                username=f'new_user_{i}', email=f'n{i}@t.test', password='x',
                role=User.Role.CLIENT, date_joined=now - timedelta(days=2),
                last_login=now - timedelta(days=2),
            )
        for i in range(2):
            m = make_mission(self.client_user, title=f'Old {i}')
            ServiceRequest.objects.filter(id=m.id).update(
                created_at=prev_start + timedelta(days=3))
        for i in range(6):
            make_mission(self.client_user, title=f'New {i}')

        resp = self._get_dashboard()
        self.assertEqual(resp.context['users_growth'], -50.0)     # 2 vs 4
        self.assertEqual(resp.context['requests_growth'], 200.0)  # 6 vs 2
        # Cohérence libellé / direction
        self.assertEqual(resp.context['users_trend_dir'], 'down')
        self.assertIn('-50.0', resp.context['users_trend_label'])
        self.assertEqual(resp.context['requests_trend_dir'], 'up')
        self.assertIn('+200.0', resp.context['requests_trend_label'])
        html = resp.content.decode('utf-8')
        self.assertIn('-50.0 % vs mois dernier', html)
        self.assertIn('+200.0 % vs mois dernier', html)

    def test_03_tendance_stable_sans_base_de_comparaison(self):
        # Aucune donnée le mois dernier → libellé « Stable », pas de pourcentage
        make_mission(self.client_user, title='Fresh')
        resp = self._get_dashboard()
        self.assertIsNone(resp.context['requests_growth'])
        self.assertEqual(resp.context['requests_trend_label'],
                         'Stable — pas de données le mois dernier')

    def test_04_tendance_volume_affaires(self):
        now = timezone.now()
        prev_start = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
        Transaction.objects.create(
            user=self.client_user, amount=Decimal('100000'),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.RELEASED,
        )
        Transaction.objects.filter(
            user=self.client_user, status=Transaction.Status.RELEASED,
        ).update(updated_at=prev_start + timedelta(days=5))

        resp = self._get_dashboard()
        # Rien libéré ce mois → croissance 100 % négative (0 vs 100000)
        self.assertEqual(resp.context['revenue_growth'], -100.0)
        self.assertEqual(resp.context['revenue_trend_dir'], 'down')


class AdminDashboardConversionTest(TestCase):
    """Le taux de conversion calculé par la vue doit être visible sur le
    dashboard admin."""

    def setUp(self):
        cache.clear()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_conv')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_conv')
        self.client.force_login(self.admin)

    def tearDown(self):
        cache.clear()

    def test_conversion_rate_affiche_et_correct(self):
        # 4 propositions sur missions distinctes (unicité provider/mission) :
        # 1 acceptée sur 4 → 25 %
        for i in range(4):
            mission = make_mission(self.client_user, title=f'M conv {i}')
            Proposal.objects.create(
                service_request=mission, provider=self.provider,
                price_fcfa=Decimal('10000'),
                status='accepted' if i == 0 else 'pending',
                message='p', delivery_days=5,
            )
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['conversion_rate'], 25.0)
        # Badge affiché (le séparateur décimal suit la locale FR : « 25,0 »)
        self.assertContains(resp, 'Conversion :')


SMTP_DOWN = dict(
    EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
    EMAIL_HOST='127.0.0.1',
    EMAIL_PORT=1,  # port fermé : connexion refusée immédiate
    EMAIL_TIMEOUT=1,
    CELERY_TASK_ALWAYS_EAGER=True,
)


class AdminDecisionEmailNonBlockingTest(TestCase):
    """Un SMTP injoignable ne doit pas empêcher une décision admin : la
    décision est enregistrée, les notifications créées, aucune exception ne
    remonte (le rollback historique en cas d'échec SMTP est éliminé)."""

    def setUp(self):
        cache.clear()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_mail')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_mail')

    def tearDown(self):
        cache.clear()

    def _make_cancellation_request(self):
        mission = make_mission(
            self.client_user, status=ServiceRequest.Status.IN_PROGRESS)
        return CancellationRequest.objects.create(
            mission=mission,
            requested_by=self.client_user,
            reason='Délai non respecté',
            response_deadline=timezone.now() + timedelta(hours=48),
        )

    @override_settings(**SMTP_DOWN)
    def test_refus_annulation_applique_malgre_smtp_hors_service(self):
        from services.cancel_logic import respond_to_cancellation_request
        cr = self._make_cancellation_request()
        # Un litige préexistant fait connaître la partie adverse → branche email
        Dispute.objects.create(
            mission=cr.mission, opened_by=self.client_user,
            reason=Dispute.Reason.OTHER, description='d',
            status=Dispute.Status.OPEN,
        )

        # Ne doit lever aucune exception malgré le SMTP injoignable
        locked = respond_to_cancellation_request(
            cr, self.admin, accept=False, admin_user=self.admin,
        )
        cr.refresh_from_db()
        self.assertEqual(cr.status, CancellationRequest.Status.DECLINED)
        self.assertEqual(cr.responded_by, self.admin)
        # La mission n'est pas annulée par un refus
        cr.mission.refresh_from_db()
        self.assertEqual(cr.mission.status, ServiceRequest.Status.IN_PROGRESS)

    @override_settings(**SMTP_DOWN)
    def test_acceptation_paiement_partiel_appliquee_malgre_smtp_hors_service(self):
        from services.partial_settlement_logic import respond_to_partial_payment
        mission = make_mission(
            self.client_user, status=ServiceRequest.Status.IN_PROGRESS,
            payment_status='escrow')
        Proposal.objects.create(
            service_request=mission, provider=self.provider,
            price_fcfa=Decimal('80000'), status='accepted',
            message='p', delivery_days=7,
        )
        Transaction.objects.create(
            user=self.client_user, amount=Decimal('80000'),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.ESCROW,
            service_request=mission, payment_id=f'pay_ppp_{mission.id}',
        )
        self.provider.wallet.pending_balance = Decimal('80000')
        self.provider.wallet.save()
        delivery = Delivery.objects.create(
            service_request=mission, provider=self.provider,
            description='Livraison partielle en attente',
        )
        pp = PartialPaymentProposal.objects.create(
            mission=mission, delivery=delivery,
            proposed_by=self.client_user,
            proposed_amount=Decimal('50000'),
            note='Avance pour matériel',
            response_deadline=timezone.now() + timedelta(hours=72),
        )
        # Ne doit lever aucune exception malgré le SMTP injoignable
        locked = respond_to_partial_payment(
            pp, self.admin, accept=True, admin_user=self.admin,
        )
        self.assertEqual(locked.status, PartialPaymentProposal.Status.ACCEPTED)
        # La décision est effective : mission terminée + notification client
        mission.refresh_from_db()
        self.assertEqual(mission.status, ServiceRequest.Status.COMPLETED)
        self.assertTrue(Notification.objects.filter(
            user=self.client_user,
            type=Notification.NotificationType.PARTIAL_PAYMENT_ACCEPTED,
        ).exists())
