"""
Tests du taux de complétion :
  terminées / (terminées + annulées) affiché sur les profils client et prestataire.
"""
from django.test import TestCase
from django.urls import reverse

from accounts.models import User, ProviderProfile
from services.models import ServiceRequest, Proposal, Wallet
from services.utils import get_completion_rate_stats


def make_user(role, username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def make_mission(client, status):
    return ServiceRequest.objects.create(
        client=client, title=f'Mission {status}', description='desc',
        status=status, is_active=True, budget_fcfa=100_000,
        payment_status='pending',
    )


class CompletionRateUtilTest(TestCase):

    def setUp(self):
        self.client_user = make_user(User.Role.CLIENT, 'cli_completion')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_completion')

    def test_01_client_terminees_sur_terminees_plus_annulees(self):
        make_mission(self.client_user, ServiceRequest.Status.COMPLETED)
        make_mission(self.client_user, ServiceRequest.Status.COMPLETED)
        make_mission(self.client_user, ServiceRequest.Status.CANCELLED)
        make_mission(self.client_user, ServiceRequest.Status.IN_PROGRESS)  # hors dénominateur

        stats = get_completion_rate_stats(self.client_user)
        self.assertEqual(stats['completed'], 2)
        self.assertEqual(stats['cancelled'], 1)
        self.assertEqual(stats['total'], 3)
        self.assertEqual(stats['rate'], round(2 / 3 * 100, 1))

    def test_02_prestataire_meme_formule(self):
        # 3 missions terminées + 1 annulée liées à ses propositions
        for status in [ServiceRequest.Status.COMPLETED] * 3 + [ServiceRequest.Status.CANCELLED]:
            mission = make_mission(self.client_user, status)
            Proposal.objects.create(
                service_request=mission, provider=self.provider,
                price_fcfa=100_000, status='accepted',
                message='P', delivery_days=7,
            )

        stats = get_completion_rate_stats(self.provider)
        self.assertEqual(stats['completed'], 3)
        self.assertEqual(stats['cancelled'], 1)
        self.assertEqual(stats['rate'], 75.0)

    def test_03_aucune_mission_cloturee(self):
        make_mission(self.client_user, ServiceRequest.Status.OPEN)
        stats = get_completion_rate_stats(self.client_user)
        self.assertEqual(stats['total'], 0)
        self.assertEqual(stats['rate'], 0.0)


class CompletionRateDisplayTest(TestCase):

    def setUp(self):
        self.client_user = make_user(User.Role.CLIENT, 'cli_display')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_display')
        ProviderProfile.objects.get_or_create(user=self.provider)

        # Prestataire : 1 mission terminée + 1 annulée → 50 %
        for status in [ServiceRequest.Status.COMPLETED, ServiceRequest.Status.CANCELLED]:
            mission = make_mission(self.client_user, status)
            Proposal.objects.create(
                service_request=mission, provider=self.provider,
                price_fcfa=100_000, status='accepted',
                message='P', delivery_days=7,
            )

        # Client : 1 terminée + 1 annulée + 1 ouverte → 50 %
        make_mission(self.client_user, ServiceRequest.Status.OPEN)

    def test_01_profil_prestataire_affiche_le_taux(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse(
            'client_provider_profile',
            kwargs={'provider_id': self.provider.id},
        ))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Complétion')
        self.assertContains(resp, '50')
        self.assertContains(resp, 'Annulées')
        self.assertEqual(resp.context['completion_stats']['rate'], 50.0)

    def test_02_dashboard_client_calcule_sur_terminees_annulees(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('client_dashboard'))
        self.assertEqual(resp.status_code, 200)
        # 1 terminée / (1 terminée + 1 annulée) → 50, et non 33 avec la mission ouverte
        self.assertEqual(resp.context['completion_percentage'], 50)
