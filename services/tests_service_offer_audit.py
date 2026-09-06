# -*- coding: utf-8 -*-
"""
Correctifs issus de l'audit fonctionnel de la page « Créer une Offre de Service »
(/services/provider/services/new/) :

1. Validateurs min côté modèle : delivery_days >= 1, price_fcfa >= 0
   (un POST artisanal ne doit plus pouvoir enregistrer -5 jours ni un prix négatif).
2. Les erreurs de formulaire sont visibles par l'utilisateur
   (bannière + invalid-feedback dans le template).
3. Le quota d'abonnement est vérifié AVANT d'afficher le formulaire :
   un plan Gratuit (0 offre/mois) est redirigé vers l'upgrade sans remplir
   le formulaire, au lieu d'un message post-saisie avec perte des données.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User, ProviderProfile
from services.models import (
    ServiceOffer, Subscription, SubscriptionPlan,
    ensure_default_subscription_plans,
)


def make_provider(username):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=User.Role.PRESTATAIRE,
    )
    ProviderProfile.objects.get_or_create(user=u)
    return u


class ServiceOfferModelValidatorsTest(TestCase):
    """Les validateurs du modèle rejettent les valeurs absurdes."""

    def setUp(self):
        self.provider = make_provider('prov_valid')

    def _offer(self, **kwargs):
        defaults = dict(
            provider=self.provider, title='Offre test',
            description='desc', price_fcfa=50_000, delivery_days=7,
        )
        defaults.update(kwargs)
        return ServiceOffer(**defaults)

    def test_delivery_days_negative_rejected(self):
        offer = self._offer(delivery_days=-5)
        with self.assertRaises(ValidationError) as ctx:
            offer.full_clean()
        self.assertIn('delivery_days', ctx.exception.message_dict)

    def test_delivery_days_zero_rejected(self):
        offer = self._offer(delivery_days=0)
        with self.assertRaises(ValidationError) as ctx:
            offer.full_clean()
        self.assertIn('delivery_days', ctx.exception.message_dict)

    def test_delivery_days_one_accepted(self):
        offer = self._offer(delivery_days=1)
        offer.full_clean()  # ne lève pas
        offer.save()
        self.assertTrue(ServiceOffer.objects.filter(pk=offer.pk).exists())

    def test_negative_price_rejected(self):
        offer = self._offer(price_fcfa=-1000)
        with self.assertRaises(ValidationError) as ctx:
            offer.full_clean()
        self.assertIn('price_fcfa', ctx.exception.message_dict)

    def test_zero_price_accepted(self):
        """0 FCFA reste permis (offre découverte gratuite)."""
        offer = self._offer(price_fcfa=0)
        offer.full_clean()
        offer.save()
        self.assertTrue(ServiceOffer.objects.filter(pk=offer.pk).exists())


class ServiceOfferFormErrorDisplayTest(TestCase):
    """Les erreurs de validation sont rendues dans le HTML, pas avalées."""

    def setUp(self):
        self.provider = make_provider('prov_errors')
        self.client.force_login(self.provider)
        self.url = reverse('provider_service_new')

    def _post_invalid(self):
        return self.client.post(self.url, {
            'title': 'Site web vitrine',
            'category_name': 'Jardinage',  # hors whitelist IT
            'description': 'Une description suffisamment longue.',
            'price_fcfa': '50000',
            'delivery_days': '7',
            'is_active': 'on',
        })

    def test_form_error_visible_in_html(self):
        resp = self._post_invalid()
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode('utf-8')
        # Bannière globale présente
        self.assertIn('Le formulaire contient des erreurs', content)
        # Le motif du refus est affiché à l'utilisateur
        self.assertIn('n&#x27;est pas autoris', content.replace('’', '&#x27;'))
        # invalid-feedback présent (bloc d'erreur par champ)
        self.assertIn('invalid-feedback', content)

    def test_invalid_field_marked_is_invalid(self):
        resp = self._post_invalid()
        content = resp.content.decode('utf-8')
        self.assertIn('category_name', content)
        self.assertIn('is-invalid', content)


class ServiceOfferQuotaUpfrontTest(TestCase):
    """Le quota est contrôlé avant l'affichage du formulaire (GET)."""

    def setUp(self):
        self.plans = {p.name: p for p in ensure_default_subscription_plans()}
        self.provider = make_provider('prov_quota')
        self.client.force_login(self.provider)
        self.url = reverse('provider_service_new')

    def _subscribe(self, plan):
        return Subscription.objects.create(
            user=self.provider, plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            is_active=True,
        )

    def test_free_plan_blocked_before_form_display(self):
        """Gratuit (0 offre/mois) : GET redirige vers l'upgrade, pas le formulaire."""
        self._subscribe(self.plans['Gratuit'])
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, reverse('subscription_upgrade'))
        # Aucune offre créée
        self.assertEqual(ServiceOffer.objects.filter(provider=self.provider).count(), 0)

    def test_premium_plan_displays_form(self):
        """Premium : quota disponible → le formulaire s'affiche normalement."""
        self._subscribe(self.plans['Premium'])
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Créer une Offre de Service')

    def test_post_still_guarded_when_quota_reached_between_get_and_post(self):
        """Défense en profondeur : un POST direct reste bloqué au-delà du quota."""
        self._subscribe(self.plans['Premium'])
        self.assertEqual(self.plans['Premium'].max_service_offers_per_month, 15)
        for i in range(self.plans['Premium'].max_service_offers_per_month):
            ServiceOffer.objects.create(
                provider=self.provider, title=f'Offre {i}', description='d',
                price_fcfa=1000, delivery_days=3,
            )
        resp = self.client.post(self.url, {
            'title': 'Une offre de trop',
            'category_name': 'Développement & IT',
            'description': 'desc',
            'price_fcfa': '50000',
            'delivery_days': '7',
            'is_active': 'on',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ServiceOffer.objects.filter(provider=self.provider).count(),
            self.plans['Premium'].max_service_offers_per_month,
        )
