# -*- coding: utf-8 -*-
"""Tests de régression console admin :

1. Suppression d'une mission : page de confirmation (GET) + suppression (POST).
2. Dashboard : la répartition « En cours » doit refléter le vrai nombre de
   missions en cours (régression du template `inprogress_requests` → `0`).
3. Dashboard : le KPI « Litiges actifs » compte les litiges réels (Dispute)
   et non les simples signalements (IssueReport).
"""
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from services.models import (
    ServiceRequest, Wallet, Transaction, Proposal,
    Dispute,
)


def make_user(role, username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_admin():
    return User.objects.create_user(
        username='admin_regr', email='admin_regr@linker.test',
        password='pass12345!', role=User.Role.ADMIN,
        is_staff=True, is_superuser=True,
    )


def make_mission(client, title='Mission', amount=100_000,
                 status=ServiceRequest.Status.OPEN):
    return ServiceRequest.objects.create(
        client=client, title=title, description='desc', status=status,
        is_active=True, budget_fcfa=amount, payment_status='unpaid',
    )


class AdminMissionDeleteRegressionTest(TestCase):
    """La suppression d'une mission doit afficher une confirmation puis
    supprimer réellement l'objet (régression du 500 TemplateDoesNotExist)."""

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_del')
        self.mission = make_mission(self.client_user, title='Mission à supprimer')
        self.client.force_login(self.admin)

    def test_01_page_confirmation_suppression_mission(self):
        resp = self.client.get(reverse('admin_request_delete', args=[self.mission.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Confirmer la suppression')
        self.assertContains(resp, 'Mission à supprimer')
        # La mission existe toujours avant la confirmation
        self.assertTrue(ServiceRequest.objects.filter(id=self.mission.id).exists())
        # Le formulaire cible bien la même URL (POST)
        self.assertContains(resp, f'action="{reverse("admin_request_delete", args=[self.mission.id])}"')

    def test_02_post_supprime_la_mission_et_redirige(self):
        resp = self.client.post(reverse('admin_request_delete', args=[self.mission.id]), {})
        self.assertRedirects(resp, reverse('admin_requests'))
        self.assertFalse(ServiceRequest.objects.filter(id=self.mission.id).exists())


class AdminDashboardRegressionTest(TestCase):
    """Le dashboard doit afficher le vrai nombre de missions « En cours »."""

    def setUp(self):
        cache.clear()
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_dash')
        # 2 ouvertes, 3 en cours, 1 terminée, 1 annulée
        for i in range(2):
            make_mission(self.client_user, title=f'Ouverte {i}', status=ServiceRequest.Status.OPEN)
        for i in range(3):
            make_mission(self.client_user, title=f'En cours {i}', status=ServiceRequest.Status.IN_PROGRESS)
        make_mission(self.client_user, title='Terminée', status=ServiceRequest.Status.COMPLETED)
        make_mission(self.client_user, title='Annulée', status=ServiceRequest.Status.CANCELLED)
        self.client.force_login(self.admin)

    def tearDown(self):
        cache.clear()

    def test_01_dashboard_affiche_le_vrai_nombre_en_cours(self):
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        # La variable du contexte doit refléter les 3 missions en cours…
        self.assertEqual(resp.context['in_progress_requests'], 3)
        self.assertEqual(resp.context['open_requests'], 2)
        self.assertEqual(resp.context['completed_requests'], 1)
        # …et le rendu HTML ne doit plus afficher 0 (régression inprogress_requests)
        self.assertContains(resp, 'Répartition Statuts')
        self.assertContains(resp, 'chart-legend-value">3</span>')
        self.assertContains(resp, 'Number("3")')

    def test_02_dashboard_litiges_actifs_compte_les_disputes(self):
        # Un litige en arbitrage actif + un résolu
        mission = make_mission(self.client_user, title='Mission litige')
        provider = make_user(User.Role.PRESTATAIRE, 'prov_dash')
        Proposal.objects.create(
            service_request=mission, provider=provider,
            price_fcfa=Decimal('50000'), status='accepted',
            message='P', delivery_days=7,
        )
        Dispute.objects.create(
            mission=mission, opened_by=self.client_user,
            reason=Dispute.Reason.OTHER, description='litige actif',
            status=Dispute.Status.IN_ARBITRATION,
        )
        mission2 = make_mission(self.client_user, title='Mission litige 2')
        Dispute.objects.create(
            mission=mission2, opened_by=self.client_user,
            reason=Dispute.Reason.OTHER, description='litige résolu',
            status=Dispute.Status.RESOLVED_CLIENT,
        )
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        # 1 litige actif (l'autre est résolu) : le KPI ne compte plus les IssueReport
        self.assertEqual(resp.context['active_disputes_count'], 1)


class AdminDisputeResolveRegressionTest(TestCase):
    """Le bouton « Valider la décision » de la page de résolution de litige
    doit enregistrer la décision. Régression : le champ caché du partage
    soumettait une chaîne vide qui faisait lever ValueError lors de
    l'enregistrement du champ entier resolution_split_percentage ;
    l'exception étant avalée par la vue, le bouton semblait ne rien faire
    (statut inchangé, aucun message)."""

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_user(User.Role.CLIENT, 'cli_disp')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_disp')
        self.mission = make_mission(
            self.client_user, title='Mission litige resolve',
            status=ServiceRequest.Status.IN_PROGRESS)
        self.mission.payment_status = 'escrow'
        self.mission.save(update_fields=['payment_status'])
        Proposal.objects.create(
            service_request=self.mission, provider=self.provider,
            price_fcfa=Decimal('100000'), status='accepted',
            message='p', delivery_days=7,
        )
        Transaction.objects.create(
            user=self.client_user, amount=Decimal('100000'),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.ESCROW,
            service_request=self.mission, payment_id=f'pay_disp_{self.mission.id}',
        )
        self.dispute = Dispute.objects.create(
            mission=self.mission, opened_by=self.client_user,
            reason=Dispute.Reason.OTHER, description='litige de test',
            status=Dispute.Status.IN_ARBITRATION,
        )
        self.client.force_login(self.admin)

    def _post_decision(self, decision, split=''):
        return self.client.post(
            reverse('admin_dispute_resolve', args=[self.dispute.id]),
            {'decision': decision, 'notes': 'Décision de test',
             'split_percentage': split},
        )

    def test_01_faveur_client_avec_champ_partage_vide(self):
        # Le formulaire soumet split_percentage='' même pour les décisions
        # non-partage : c'est exactement le scénario du bug.
        resp = self._post_decision('resolu_client', split='')
        self.assertRedirects(resp, reverse('admin_dispute_list'))
        self.dispute.refresh_from_db()
        self.assertEqual(self.dispute.status, Dispute.Status.RESOLVED_CLIENT)
        self.assertEqual(self.dispute.resolved_by, self.admin)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.payment_status, 'refunded')
        self.assertFalse(self.mission.is_frozen)

    def test_02_faveur_prestataire_avec_champ_partage_vide(self):
        self._post_decision('resolu_prestataire', split='')
        self.dispute.refresh_from_db()
        self.assertEqual(self.dispute.status, Dispute.Status.RESOLVED_PROVIDER)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.payment_status, 'paid')

    def test_03_partage_sans_pourcentage_replie_sur_50(self):
        resp = self._post_decision('resolu_partage', split='')
        self.assertRedirects(resp, reverse('admin_dispute_list'))
        self.dispute.refresh_from_db()
        self.assertEqual(self.dispute.status, Dispute.Status.RESOLVED_SPLIT)
        self.assertEqual(self.dispute.resolution_split_percentage, 50)

    def test_04_partage_avec_pourcentage_valide(self):
        self._post_decision('resolu_partage', split='30')
        self.dispute.refresh_from_db()
        self.assertEqual(self.dispute.resolution_split_percentage, 30)

    def test_05_sans_decision_message_erreur_et_etat_intact(self):
        resp = self._post_decision('', split='')
        self.assertRedirects(resp, reverse('admin_dispute_resolve', args=[self.dispute.id]))
        self.dispute.refresh_from_db()
        self.assertEqual(self.dispute.status, Dispute.Status.IN_ARBITRATION)
