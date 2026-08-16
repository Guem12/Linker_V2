from django.test import TestCase
from services.utils import sanitize_message_content
from services.models import Subscription, SubscriptionPlan

class SubscriptionPlanSeedTest(TestCase):

    def test_ensure_default_subscription_plans_creates_missing_plans(self):
        SubscriptionPlan.objects.all().delete()

        from services.models import ensure_default_subscription_plans

        plans = ensure_default_subscription_plans()

        self.assertGreaterEqual(len(plans), 3)
        plans_by_name = {plan.name: plan for plan in plans}
        self.assertIn('Gratuit', plans_by_name)
        self.assertIn('Pro', plans_by_name)
        self.assertIn('Entreprise', plans_by_name)

        self.assertEqual(plans_by_name['Gratuit'].max_service_offers_per_month, 0)
        self.assertEqual(plans_by_name['Pro'].max_service_offers_per_month, 15)
        self.assertEqual(plans_by_name['Entreprise'].max_service_offers_per_month, -1)
        self.assertIn('Créer une Offre de Service', plans_by_name['Pro'].service_offers[0])


class MessageSanitizationTest(TestCase):

    def test_sanitize_email(self):
        text = "Contacte-moi à test@example.com pour la suite."
        cleaned = sanitize_message_content(text)
        self.assertNotIn("test@example.com", cleaned)
        self.assertIn("[coordonnée masquée par la plateforme]", cleaned)

    def test_sanitize_obfuscated_email(self):
        text = "Mon mail est mon.nom [at] gmail [dot] com !"
        cleaned = sanitize_message_content(text)
        self.assertNotIn("mon.nom", cleaned)
        self.assertIn("[coordonnée masquée par la plateforme]", cleaned)

    def test_sanitize_phone_numbers(self):
        phones = [
            "Appelle au 0612345678 stp",
            "Mon num: +33 6 12 34 56 78",
            "WhatsApp: 002250708091011",
            "Joins moi au 07-08-09-10-11"
        ]
        for phone_text in phones:
            cleaned = sanitize_message_content(phone_text)
            self.assertIn("[coordonnée masquée par la plateforme]", cleaned, f"Échec pour: {phone_text}")

    def test_regular_text_not_masked(self):
        text = "Bonjour, j'ai une question sur le projet 2026. Le budget est de 50000 FCFA."
        cleaned = sanitize_message_content(text)
        self.assertEqual(text, cleaned)


class SignupDefaultFreePlanTest(TestCase):
    """
    À l'inscription (client ou prestataire), un abonnement Gratuit actif est
    créé par défaut — sauf si l'utilisateur s'inscrit via un plan payant
    (Pro / Entreprise), auquel cas il est redirigé vers l'upgrade.
    """

    def setUp(self):
        from services.models import ensure_default_subscription_plans
        self.plans = {p.name: p for p in ensure_default_subscription_plans()}

    def _signup(self, role='CLIENT', plan_id=None):
        from django.test import Client
        from django.urls import reverse
        client = Client()
        url = reverse('signup')
        if plan_id is not None:
            url += f'?plan={plan_id}'
            # Le GET stocke le plan en session, comme dans un usage réel.
            client.get(url)
        data = {
            'first_name': 'Test',
            'last_name': 'User',
            'email': 'signuptest@example.com',
            'phone_number': '+22370000000',
            'password1': 'Testpass123!',
            'password2': 'Testpass123!',
            'role': role,
        }
        return client, client.post(url, data)

    def _active_sub(self, user):
        from django.utils import timezone
        return Subscription.objects.filter(
            user=user, is_active=True, end_date__gt=timezone.now()
        ).first()

    def test_client_signup_gets_free_plan_by_default(self):
        from accounts.models import User
        client, resp = self._signup('CLIENT')
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(email='signuptest@example.com')
        sub = self._active_sub(user)
        self.assertIsNotNone(sub)
        self.assertEqual(sub.plan.name, 'Gratuit')

    def test_provider_signup_gets_free_plan_by_default(self):
        from accounts.models import User
        client, resp = self._signup('PRESTATAIRE')
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(email='signuptest@example.com')
        self.assertEqual(user.role, 'PRESTATAIRE')
        sub = self._active_sub(user)
        self.assertIsNotNone(sub)
        self.assertEqual(sub.plan.name, 'Gratuit')

    def test_signup_with_pro_plan_redirects_to_upgrade_without_free_sub(self):
        from accounts.models import User
        client, resp = self._signup('CLIENT', plan_id=self.plans['Pro'].id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('subscription/upgrade', resp.url)
        self.assertIn(f'auto_plan={self.plans["Pro"].id}', resp.url)
        user = User.objects.get(email='signuptest@example.com')
        self.assertIsNone(self._active_sub(user))

    def test_signup_with_enterprise_plan_redirects_to_upgrade_without_free_sub(self):
        from accounts.models import User
        client, resp = self._signup('PRESTATAIRE', plan_id=self.plans['Entreprise'].id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f'auto_plan={self.plans["Entreprise"].id}', resp.url)
        user = User.objects.get(email='signuptest@example.com')
        self.assertIsNone(self._active_sub(user))

    def test_signup_with_free_plan_link_still_gets_free_sub(self):
        from accounts.models import User
        client, resp = self._signup('CLIENT', plan_id=self.plans['Gratuit'].id)
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('auto_plan', resp.url)
        user = User.objects.get(email='signuptest@example.com')
        sub = self._active_sub(user)
        self.assertIsNotNone(sub)
        self.assertEqual(sub.plan.name, 'Gratuit')

    def test_signup_post_with_plan_param_works_without_prior_get(self):
        """Le paramètre ?plan= dans le POST suffit même si la session a été perdue."""
        from django.test import Client
        from django.urls import reverse
        from accounts.models import User
        client = Client()
        url = reverse('signup') + f'?plan={self.plans["Pro"].id}'
        data = {
            'first_name': 'Test',
            'last_name': 'User',
            'email': 'signuptest@example.com',
            'phone_number': '+22370000000',
            'password1': 'Testpass123!',
            'password2': 'Testpass123!',
            'role': 'CLIENT',
        }
        resp = client.post(url, data)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f'auto_plan={self.plans["Pro"].id}', resp.url)
        user = User.objects.get(email='signuptest@example.com')
        self.assertIsNone(self._active_sub(user))

    def test_no_duplicate_free_subscription_when_one_exists(self):
        from accounts.models import User
        from django.utils import timezone
        from services.views import SignupView
        client, resp = self._signup('CLIENT')
        user = User.objects.get(email='signuptest@example.com')
        # Appel direct du helper : un abonnement actif existe déjà, aucun doublon.
        view = SignupView()
        view._assign_default_free_plan(user)
        active_count = Subscription.objects.filter(user=user, is_active=True, end_date__gt=timezone.now()).count()
        self.assertEqual(active_count, 1)
