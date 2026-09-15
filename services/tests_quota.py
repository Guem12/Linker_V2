# -*- coding: utf-8 -*-
"""
Tests des quotas d'abonnement réellement bloquants :
candidatures (proposals), missions publiées (requests), offres de service.
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from services.models import (
    Proposal,
    ServiceOffer,
    ServiceRequest,
    Subscription,
    ensure_default_subscription_plans,
)
from services.utils import check_user_subscription_limits


class QuotaBaseTest(TestCase):
    def setUp(self):
        self.plans = {p.name: p for p in ensure_default_subscription_plans()}
        self.free = self.plans['Gratuit']
        self.pro = self.plans['Premium']
        self.ent = self.plans['Business']

    _seq = 0

    def _user(self, role):
        QuotaBaseTest._seq += 1
        suffix = f'{role.lower()}{QuotaBaseTest._seq}'
        return User.objects.create_user(
            username=f'u{suffix}',
            email=f'u{suffix}@test.ml',
            password='Testpass123!',
            role=role,
        )

    def _subscribe(self, user, plan):
        return Subscription.objects.create(
            user=user,
            plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            is_active=True,
        )

    def _make_requests(self, client, n):
        for i in range(n):
            ServiceRequest.objects.create(
                client=client,
                title=f'Mission {i}',
                description='test',
                status=ServiceRequest.Status.OPEN,
            )

    def _make_proposals(self, provider, n):
        for i in range(n):
            sr = ServiceRequest.objects.create(
                client=self._user('CLIENT'),
                title=f'Mission pour proposition {i}',
                description='test',
                status=ServiceRequest.Status.OPEN,
            )
            Proposal.objects.create(
                provider=provider,
                service_request=sr,
                price_fcfa=1000,
                message='test',
                delivery_days=3,
            )

    def _make_offers(self, provider, n):
        for i in range(n):
            ServiceOffer.objects.create(
                provider=provider,
                title=f'Offre {i}',
                description='test',
                price_fcfa=1000,
                delivery_days=3,
            )


class QuotaEnforcementTest(QuotaBaseTest):
    """Les limites configurées sont réellement bloquantes (plus de bypass payant)."""

    def test_free_plan_requests_blocked_at_3(self):
        client = self._user('CLIENT')
        self._subscribe(client, self.free)
        self._make_requests(client, 3)
        allowed, _ = check_user_subscription_limits(client, 'requests')
        self.assertFalse(allowed)

    def test_pro_plan_requests_blocked_at_15(self):
        """Régression : Pro (payant) était illimité via le bypass is_premium."""
        client = self._user('CLIENT')
        self._subscribe(client, self.pro)
        self._make_requests(client, 15)
        allowed, _ = check_user_subscription_limits(client, 'requests')
        self.assertFalse(allowed)

    def test_pro_plan_requests_allowed_below_limit(self):
        client = self._user('CLIENT')
        self._subscribe(client, self.pro)
        self._make_requests(client, 14)
        allowed, _ = check_user_subscription_limits(client, 'requests')
        self.assertTrue(allowed)

    def test_pro_plan_proposals_blocked_at_20(self):
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.pro)
        self._make_proposals(provider, 20)
        allowed, _ = check_user_subscription_limits(provider, 'proposals')
        self.assertFalse(allowed)

    def test_free_plan_proposals_blocked_at_5(self):
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.free)
        self._make_proposals(provider, 5)
        allowed, _ = check_user_subscription_limits(provider, 'proposals')
        self.assertFalse(allowed)

    def test_pro_plan_service_offers_blocked_at_15(self):
        """Régression : Pro (payant) était illimité via le bypass is_premium."""
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.pro)
        self._make_offers(provider, 15)
        allowed, _ = check_user_subscription_limits(provider, 'service_offers')
        self.assertFalse(allowed)

    def test_free_plan_service_offers_never_allowed(self):
        """Gratuit : quota de 0 offre de service => toujours bloqué."""
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.free)
        allowed, _ = check_user_subscription_limits(provider, 'service_offers')
        self.assertFalse(allowed)

    def test_enterprise_unlimited_for_all(self):
        client = self._user('CLIENT')
        provider = self._user('PRESTATAIRE')
        self._subscribe(client, self.ent)
        self._subscribe(provider, self.ent)
        self._make_requests(client, 40)
        self._make_proposals(provider, 40)
        self._make_offers(provider, 40)
        self.assertTrue(check_user_subscription_limits(client, 'requests')[0])
        self.assertTrue(check_user_subscription_limits(provider, 'proposals')[0])
        self.assertTrue(check_user_subscription_limits(provider, 'service_offers')[0])

    def test_no_active_subscription_falls_back_to_free_plan(self):
        client = self._user('CLIENT')
        self._make_requests(client, 3)
        allowed, _ = check_user_subscription_limits(client, 'requests')
        self.assertFalse(allowed)


class QuotaUpgradeMessageTest(QuotaBaseTest):
    """Le message bloquant invite à passer au plan supérieur avec un lien."""

    def test_message_mentions_next_plan_and_upgrade_link(self):
        client = self._user('CLIENT')
        self._subscribe(client, self.free)
        self._make_requests(client, 3)
        allowed, message = check_user_subscription_limits(client, 'requests')
        self.assertFalse(allowed)
        self.assertIn('Premium', message)
        self.assertIn(reverse('subscription_upgrade'), message)
        self.assertIn('alert-link', message)

    def test_message_for_pro_suggests_enterprise(self):
        client = self._user('CLIENT')
        self._subscribe(client, self.pro)
        self._make_requests(client, 15)
        allowed, message = check_user_subscription_limits(client, 'requests')
        self.assertFalse(allowed)
        self.assertIn('Business', message)

    def test_message_for_service_offers_suggests_next_plan(self):
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.free)
        allowed, message = check_user_subscription_limits(provider, 'service_offers')
        self.assertFalse(allowed)
        self.assertIn('Premium', message)
        self.assertIn(reverse('subscription_upgrade'), message)


class QuotaBypassViewsTest(QuotaBaseTest):
    """Les vues de création respectent les quotas (aucun contournement)."""

    def test_checkout_service_offer_respects_requests_quota(self):
        from django.test import Client
        client_user = self._user('CLIENT')
        self._subscribe(client_user, self.free)
        self._make_requests(client_user, 3)  # quota atteint

        provider = self._user('PRESTATAIRE')
        offer = ServiceOffer.objects.create(
            provider=provider,
            title='Offre de test',
            description='test',
            price_fcfa=1000,
            delivery_days=3,
        )
        from services.models import Wallet
        wallet, _ = Wallet.objects.get_or_create(user=client_user)
        wallet.balance = 5000
        wallet.save()

        c = Client()
        c.force_login(client_user)
        # Brief conforme à la modération (>= 50 caractères) : ce test vise le
        # quota, pas la complétude du brief.
        resp = c.post(reverse('client_service_offer_checkout', args=[offer.id]), {
            'brief': 'Installation et configuration complete du logiciel de '
                     'comptabilite sur le poste du bureau.',
        })

        self.assertEqual(resp.status_code, 302)
        self.assertIn('upgrade', resp.url)
        self.assertFalse(
            ServiceRequest.objects.filter(client=client_user, service_offer=offer).exists(),
            'Aucune mission ne doit être créée quand le quota est atteint',
        )

    def test_proposal_create_view_blocked_at_quota(self):
        from django.test import Client
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.free)
        self._make_proposals(provider, 5)  # quota atteint

        target = ServiceRequest.objects.create(
            client=self._user('CLIENT'),
            title='Mission ouverte',
            description='test',
            status=ServiceRequest.Status.OPEN,
        )
        c = Client()
        c.force_login(provider)
        resp = c.post(reverse('provider_propose', args=[target.id]), {
            'price_fcfa': 5000,
            'message': 'Je propose mes services',
            'delivery_days': 5,
        })

        self.assertEqual(resp.status_code, 302)
        self.assertFalse(
            Proposal.objects.filter(provider=provider, service_request=target).exists(),
            'Aucune proposition ne doit être créée quand le quota est atteint',
        )

    def test_service_offer_create_view_blocked_for_free_user(self):
        from django.test import Client
        provider = self._user('PRESTATAIRE')
        self._subscribe(provider, self.free)
        c = Client()
        c.force_login(provider)
        resp = c.post(reverse('provider_service_new'), {
            'title': 'Nouvelle offre',
            'description': 'test',
            'price_fcfa': 1000,
            'delivery_days': 3,
            'category_name': 'Développement Web',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(
            ServiceOffer.objects.filter(provider=provider, title='Nouvelle offre').exists()
        )
