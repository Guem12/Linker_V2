"""
Test unitaire : chaque URL générée par le widget « Actions en attente » du
dashboard client doit résoudre contre l'URLconf (garde anti-régression du
bug des liens /services/client/proposals/<id>/ inexistantes).
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse, resolve, NoReverseMatch
from django.utils import timezone

from accounts.models import User
from services.models import ServiceRequest


class PendingActionsWidgetTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.client_user = User.objects.create_user(
            username='client_widget', password='x', role='CLIENT',
            email='cw@t.io',
        )

    def _get_pending_action_urls(self):
        """Rend le dashboard et extrait les URLs du widget Actions en attente."""
        self.client.force_login(self.client_user)
        response = self.client.get(reverse('client_dashboard'))
        self.assertEqual(response.status_code, 200)
        return [item['url'] for item in response.context['pending_actions']]

    def test_chaque_url_resout_contre_l_urlconf(self):
        # 1. Mission ouverte sans proposition -> action "Aucune proposition"
        ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission ouverte sans proposition',
            description='Test.',
            budget_fcfa=50000,
            status=ServiceRequest.Status.OPEN,
        )
        # 2. Mission terminée sans avis -> action "Laisser un avis"
        ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission terminee sans avis',
            description='Test.',
            budget_fcfa=50000,
            status=ServiceRequest.Status.COMPLETED,
        )

        urls = self._get_pending_action_urls()
        self.assertTrue(urls, "Le widget doit contenir au moins une action")

        for url in urls:
            with self.subTest(url=url):
                match = resolve(url)  # lève Resolver404 si l'URL n'existe pas
                self.assertTrue(match.view_name)

    def test_aucun_lien_vers_l_ancienne_route_cassee(self):
        ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission ouverte sans proposition',
            description='Test.',
            budget_fcfa=50000,
            status=ServiceRequest.Status.OPEN,
        )
        urls = self._get_pending_action_urls()
        for url in urls:
            with self.subTest(url=url):
                # L'ancienne route /services/client/proposals/<id>/ n'existe plus
                self.assertFalse(url.startswith('/services/client/proposals/'))

    def test_action_avis_pointe_vers_le_formulaire_d_avis(self):
        ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission terminee sans avis',
            description='Test.',
            budget_fcfa=50000,
            status=ServiceRequest.Status.COMPLETED,
        )
        urls = self._get_pending_action_urls()
        self.assertTrue(urls)
        expected = reverse('client_review_create',
                           args=[ServiceRequest.objects.first().id])
        self.assertIn(expected, urls)

    def test_widget_vide_ne_produit_aucun_lien(self):
        # Aucune mission : le widget ne doit générer aucune URL invalide
        urls = self._get_pending_action_urls()
        for url in urls:
            with self.subTest(url=url):
                resolve(url)

    def test_reverse_echoue_bruyamment_si_la_route_disparait(self):
        # Garde conceptuelle : si quelqu'un renomme client_proposals, le
        # dashboard ne doit plus générer de lien mort mais lever au build.
        try:
            reverse('client_proposals', args=[1])
        except NoReverseMatch:
            self.fail("La route client_proposals a disparu de l'URLconf")
