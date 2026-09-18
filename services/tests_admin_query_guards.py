# -*- coding: utf-8 -*-
"""Gardes anti-N+1 : plafonds de requêtes SQL des pages admin les plus lourdes.

Chaque test charge la page avec un jeu de données multi-lignes et plafonne le
nombre de requêtes SQL capturées (CaptureQueriesContext). Un N+1 réintroduit
dans la vue ou le template fait bondir le compteur d'autant de lignes que la
boucle itère — le plafond saute immédiatement.

Plafonds (mesurés après les fusions de requêtes, cf. scripts/profile_pages.py) :

    =========================  ==========  =========  =========================
    Page                       Avant prod  Plafond*   Régression couverte
    =========================  ==========  =========  =========================
    dashboard                          35     34       N+1 agrégats de croissance,
                                                      compteurs de modération x2
    user_detail (client)               51     25       N+1 provider_profile sur
                                                      contacted_providers,
                                                      historique admin x2 (x6)
    user_detail (prestataire)         ~35     30       complétude vérifiée x2,
                                                      offres de service
    deliveries                         22     17       N+1 service_request.client
    accounting                         29     28       10 agrégats GROUP BY x1
    logs                               14     17       requête users 1 294 lignes
                                                      inutilisée
    =========================  ==========  =========  =========================

    * Mesurés en environnement de test (QG_SHOW_COUNTS=1) : ils incluent un
    surcoût fixe de 3 à 6 requêtes par rapport à la production (création
    lazy de adminpreferences, sessions) ; +2 de marge au-delà. Un N+1 ajoute
    au moins 4 requêtes avec ces jeux de données, donc reste détecté.

Si un plafond doit bouger : re-profiler avec ``python scripts/profile_pages.py
admin``, justifier l'écart dans le message de commit, puis ajuster la
constante — jamais dépasser le plafond pour « faire passer » le test.
"""
import os
import sys
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import ProviderProfile, User
from services.models import (
    ActivityLog,
    ClientReview,
    Competence,
    Delivery,
    Dispute,
    Notification,
    Proposal,
    Review,
    ServiceRequest,
    Transaction,
    Wallet,
)

# Plafonds de requêtes par page (cf. docstring du module).
PLAFOND_DASHBOARD = 34
PLAFOND_USER_DETAIL_CLIENT = 25
PLAFOND_USER_DETAIL_PROVIDER = 30
PLAFOND_DELIVERIES = 17
PLAFOND_ACCOUNTING = 28
PLAFOND_LOGS = 17


def make_user(role, username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_admin():
    return User.objects.create_user(
        username='admin_qguard', email='admin_qguard@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True,
    )


def make_mission(client_user, title='Mission', amount=100_000,
                 status=ServiceRequest.Status.OPEN):
    return ServiceRequest.objects.create(
        client=client_user, title=title, description='desc', status=status,
        is_active=True, budget_fcfa=amount, payment_status='unpaid',
    )


def capture_page(testcase, url):
    """Charge ``url`` et retourne (réponse, requêtes capturées).

    Avec QG_SHOW_COUNTS=1, affiche le nombre réel de requêtes sur stderr —
    pratique pour re-étalonner les plafonds après une optimisation.
    """
    with CaptureQueriesContext(connection) as ctx:
        resp = testcase.client.get(url)
    if os.environ.get('QG_SHOW_COUNTS'):
        sys.stderr.write(f'QG {url} -> {len(ctx.captured_queries)} requêtes\n')
    return resp, ctx.captured_queries


def sql_failure_message(queries):
    """Message d'échec : les N premières requêtes pour diagnostiquer le N+1."""
    lines = [f'{i + 1}. {q["sql"][:150]}' for i, q in enumerate(queries[:8])]
    return 'Requêtes capturées (8 premières) :\n' + '\n'.join(lines)


class AdminQueryGuardBase(TestCase):
    """Commun : curseur debug forcé (sinon connection.queries reste vide)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._forced_cursor = connection.force_debug_cursor
        connection.force_debug_cursor = True

    @classmethod
    def tearDownClass(cls):
        connection.force_debug_cursor = cls._forced_cursor
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        self.admin = make_admin()
        self.client.force_login(self.admin)


class AdminDashboardQueryGuardTest(AdminQueryGuardBase):
    """Dashboard : agrégats de croissance + compteurs de modération."""

    def setUp(self):
        super().setUp()
        # Volume réel : 6 clients, 6 prestataires, 8 missions, propositions,
        # transactions, avis, notifications et logs d'activité.
        self.clients = [make_user(User.Role.CLIENT, f'cli_qg{i}') for i in range(6)]
        self.providers = [make_user(User.Role.PRESTATAIRE, f'prov_qg{i}') for i in range(6)]
        for p in self.providers:
            # get_or_create : le signal post_save de User crée déjà le profil
            profile, _ = ProviderProfile.objects.get_or_create(
                user=p, defaults={'title': f'Title {p.username}'})
            profile.competences.add(Competence.objects.create(
                nom=f'Comp {p.username}', categorie='design_graphique'))
        statuses = [
            ServiceRequest.Status.OPEN, ServiceRequest.Status.OPEN,
            ServiceRequest.Status.IN_PROGRESS, ServiceRequest.Status.IN_PROGRESS,
            ServiceRequest.Status.COMPLETED, ServiceRequest.Status.COMPLETED,
            ServiceRequest.Status.CANCELLED, ServiceRequest.Status.CANCELLED,
        ]
        self.missions = [
            make_mission(self.clients[i % 6], title=f'Mission {i}', status=s)
            for i, s in enumerate(statuses)
        ]
        for i, m in enumerate(self.missions[:4]):
            Proposal.objects.create(
                provider=self.providers[i % 6], service_request=m,
                price_fcfa=90_000, message='ok', delivery_days=5,
                status=Proposal.Status.PENDING,
            )
            Transaction.objects.create(
                user=self.clients[i % 6], amount=Decimal('100000'),
                transaction_type=Transaction.Type.PROJECT_PAYMENT,
                status=Transaction.Status.ESCROW,
                service_request=m, payment_id=f'pay_qg_{m.id}',
            )
        for m in self.missions[4:6]:
            Transaction.objects.create(
                user=m.client, amount=Decimal('100000'),
                transaction_type=Transaction.Type.PROJECT_PAYMENT,
                status=Transaction.Status.RELEASED,
                service_request=m, payment_id=f'pay_qgr_{m.id}',
            )
            Review.objects.create(
                client=m.client, provider=self.providers[0],
                service_request=m, rating=5, comment='Parfait',
            )
        Notification.objects.create(
            user=self.admin, type='nouvelle_proposition',
            title='Nouvelle proposition', message='Une proposition attend décision.',
        )
        ActivityLog.objects.bulk_create([
            ActivityLog(user=self.admin, action='qguard.seed',
                        description=f'Action {i}')
            for i in range(20)
        ])

    def test_01_dashboard_plafond_requetes(self):
        resp, queries = capture_page(self, reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_DASHBOARD,
            f'Dashboard : {len(queries)} requêtes > plafond {PLAFOND_DASHBOARD} '
            f'(N+1 réintroduit ?). {sql_failure_message(queries)}',
        )


class AdminUserDetailQueryGuardTest(AdminQueryGuardBase):
    """Fiche utilisateur : boucles contacted_providers, historique admin,
    complétude de vérification — les N+1 les plus coûteux du panel."""

    def setUp(self):
        super().setUp()
        self.client_user = make_user(User.Role.CLIENT, 'cli_detail_qg')
        self.providers = [make_user(User.Role.PRESTATAIRE, f'prov_det_qg{i}')
                          for i in range(4)]
        for i, p in enumerate(self.providers):
            # get_or_create : le signal post_save de User crée déjà le profil
            profile, _ = ProviderProfile.objects.get_or_create(
                user=p, defaults={'title': f'Pro {i}'})
            profile.competences.add(Competence.objects.create(
                nom=f'CompDet {i}', categorie='design_graphique'))
        # 5 missions pour le client : 3 ouvertes (→ propositions en attente),
        # 1 en cours, 1 terminée (→ avis croisés).
        self.open_missions = [make_mission(self.client_user, title=f'Open {i}')
                              for i in range(3)]
        self.in_progress = make_mission(
            self.client_user, title='En cours',
            status=ServiceRequest.Status.IN_PROGRESS)
        self.completed = make_mission(
            self.client_user, title='Terminée',
            status=ServiceRequest.Status.COMPLETED)
        for i, m in enumerate(self.open_missions + [self.in_progress]):
            Proposal.objects.create(
                provider=self.providers[i % 4], service_request=m,
                price_fcfa=80_000, message='ok', delivery_days=4,
                status=Proposal.Status.PENDING,
            )
        Proposal.objects.create(
            provider=self.providers[0], service_request=self.completed,
            price_fcfa=80_000, message='ok', delivery_days=4,
            status=Proposal.Status.ACCEPTED,
        )
        ClientReview.objects.create(
            client=self.client_user, provider=self.providers[0],
            service_request=self.completed, rating=4, comment='Bon client',
        )
        Review.objects.create(
            client=self.client_user, provider=self.providers[0],
            service_request=self.completed, rating=5, comment='Super',
        )
        Delivery.objects.create(
            service_request=self.completed, provider=self.providers[0],
            description='Livrable final',
        )
        # Historique admin : un litige sur la mission terminée (prestataire
        # impliqué via proposition acceptée).
        Dispute.objects.create(
            mission=self.completed, opened_by=self.client_user,
            reason=Dispute.Reason.LIVRAISON_NON_CONFORME,
            description='Litige test', status=Dispute.Status.OPEN,
        )
        # Volume : notifications et logs pour l'admin connecté.
        Notification.objects.bulk_create([
            Notification(user=self.admin, type='nouvelle_proposition',
                         title=f'Notif {i}', message='m')
            for i in range(5)
        ])
        ActivityLog.objects.bulk_create([
            ActivityLog(user=self.admin, action='qguard.seed',
                        description=f'Action {i}')
            for i in range(30)
        ])

    def test_01_fiche_client_plafond_requetes(self):
        resp, queries = capture_page(
            self, reverse('admin_user_detail', args=[self.client_user.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_USER_DETAIL_CLIENT,
            f'Fiche client : {len(queries)} requêtes > plafond '
            f'{PLAFOND_USER_DETAIL_CLIENT} (N+1 provider_profile ?). '
            f'{sql_failure_message(queries)}',
        )

    def test_02_fiche_prestataire_plafond_requetes(self):
        resp, queries = capture_page(
            self, reverse('admin_user_detail', args=[self.providers[0].id]))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_USER_DETAIL_PROVIDER,
            f'Fiche prestataire : {len(queries)} requêtes > plafond '
            f'{PLAFOND_USER_DETAIL_PROVIDER} (complétude doublée ?). '
            f'{sql_failure_message(queries)}',
        )


class AdminDeliveryListQueryGuardTest(AdminQueryGuardBase):
    """Liste des livraisons : le tableau affiche
    delivery.service_request.client par ligne (N+1 historique)."""

    def setUp(self):
        super().setUp()
        clients = [make_user(User.Role.CLIENT, f'cli_del_qg{i}') for i in range(4)]
        providers = [make_user(User.Role.PRESTATAIRE, f'prov_del_qg{i}')
                     for i in range(3)]
        missions = []
        for c in clients:
            for s in (ServiceRequest.Status.IN_PROGRESS,
                      ServiceRequest.Status.COMPLETED):
                missions.append(make_mission(c, status=s))
        # 24 livraisons : au-delà de paginate_by=20, la page 1 est pleine.
        n = 0
        for m in missions:
            for p in providers:
                Delivery.objects.create(
                    service_request=m, provider=p,
                    description=f'Livrable {n}')
                n += 1

    def test_01_liste_livraisons_plafond_requetes(self):
        resp, queries = capture_page(self, reverse('admin_deliveries'))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_DELIVERIES,
            f'Liste livraisons : {len(queries)} requêtes > plafond '
            f'{PLAFOND_DELIVERIES} (N+1 service_request.client ?). '
            f'{sql_failure_message(queries)}',
        )


class AdminAccountingQueryGuardTest(AdminQueryGuardBase):
    """Comptabilité : les 10 agrégats GROUP BY doivent rester fusionnés."""

    def setUp(self):
        super().setUp()
        self.client_user = make_user(User.Role.CLIENT, 'cli_compta_qg')
        self.provider_user = make_user(User.Role.PRESTATAIRE, 'prov_compta_qg')
        mission = make_mission(self.client_user, status=ServiceRequest.Status.COMPLETED)
        combos = [
            (Transaction.Type.PROJECT_PAYMENT, Transaction.Status.ESCROW),
            (Transaction.Type.PROJECT_PAYMENT, Transaction.Status.RELEASED),
            (Transaction.Type.WITHDRAWAL, Transaction.Status.PENDING),
            (Transaction.Type.WITHDRAWAL, Transaction.Status.SUCCESS),
            (Transaction.Type.REFUND, Transaction.Status.SUCCESS),
            (Transaction.Type.DEPOSIT, Transaction.Status.SUCCESS),
            (Transaction.Type.SUBSCRIPTION, Transaction.Status.SUCCESS),
            (Transaction.Type.PROJECT_PAYMENT, Transaction.Status.CANCELLED),
        ]
        for i, (ttype, status) in enumerate(combos):
            Transaction.objects.create(
                user=self.client_user if i % 2 == 0 else self.provider_user,
                amount=Decimal('50000'),
                transaction_type=ttype, status=status,
                service_request=mission if ttype == Transaction.Type.PROJECT_PAYMENT else None,
                payment_id=f'pay_qga_{i}',
            )

    def test_01_comptabilite_plafond_requetes(self):
        resp, queries = capture_page(self, reverse('admin_accounting'))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_ACCOUNTING,
            f'Comptabilité : {len(queries)} requêtes > plafond '
            f'{PLAFOND_ACCOUNTING} (agrégats éclatés ?). '
            f'{sql_failure_message(queries)}',
        )


class AdminLogsQueryGuardTest(AdminQueryGuardBase):
    """Journal d'activité : la requête users inutilisée (1 294 lignes) ne
    doit pas revenir."""

    def setUp(self):
        super().setUp()
        users = [make_user(User.Role.CLIENT, f'cli_log_qg{i}') for i in range(10)]
        ActivityLog.objects.bulk_create([
            ActivityLog(user=users[i % 10], action='qguard.seed',
                        description=f'Action {i}', ip_address='127.0.0.1')
            for i in range(60)
        ])

    def test_01_journal_activite_plafond_requetes(self):
        resp, queries = capture_page(self, reverse('admin_logs'))
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(
            len(queries), PLAFOND_LOGS,
            f'Journal d\'activité : {len(queries)} requêtes > plafond '
            f'{PLAFOND_LOGS} (requête users inutilisée réintroduite ?). '
            f'{sql_failure_message(queries)}',
        )
