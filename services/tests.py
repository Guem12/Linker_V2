from django.test import TestCase
from services.utils import sanitize_message_content
from services.models import (
    Subscription, SubscriptionPlan,
    get_free_plan, merge_duplicate_free_plans, FREE_PLAN_DEFAULTS,
)

class SubscriptionPlanSeedTest(TestCase):

    def test_ensure_default_subscription_plans_creates_missing_plans(self):
        SubscriptionPlan.objects.all().delete()

        from services.models import ensure_default_subscription_plans

        plans = ensure_default_subscription_plans()

        self.assertGreaterEqual(len(plans), 3)
        plans_by_name = {plan.name: plan for plan in plans}
        self.assertIn('Gratuit', plans_by_name)
        self.assertIn('Premium', plans_by_name)
        self.assertIn('Business', plans_by_name)

        self.assertEqual(plans_by_name['Gratuit'].max_service_offers_per_month, 0)
        self.assertEqual(plans_by_name['Premium'].max_service_offers_per_month, 15)
        self.assertEqual(plans_by_name['Business'].max_service_offers_per_month, -1)

        # Source de vérité unique : le plan gratuit canonique fait 30 jours
        # et inclut la messagerie.
        gratuit = plans_by_name['Gratuit']
        self.assertEqual(gratuit.duration_days, 30)
        self.assertTrue(gratuit.has_messaging)
        self.assertEqual(gratuit.price_fcfa, 0)


class MessageSanitizationTest(TestCase):
    """
    Protection anti-contournement de la messagerie : aucun email, téléphone
    ou pseudo d'application externe ne doit survivre dans un message, quel
    que soit le format (normal ou obfusqué, y compris en français).
    """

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

    def test_sanitize_obfuscated_email_francais(self):
        """Obfuscations françaises courantes : arobase, point, chez, at/dot sans crochets."""
        textes = [
            "mon mail : user arobase gmail point com",
            "ecrivez a user point gmail point com",
            "mail: user CHEZ gmail POINT com",
            "contactez user at gmail dot com",
            "user@example dot com",
            "user{at}gmail{dot}com",
        ]
        for texte in textes:
            cleaned = sanitize_message_content(texte)
            self.assertNotEqual(
                cleaned, texte, f"L'email obfusqué n'a pas été masqué : {texte!r}"
            )
            self.assertIn("[coordonnée masquée par la plateforme]", cleaned, texte)

    def test_sanitize_phone_numbers(self):
        phones = [
            "Appelle au 0612345678 stp",
            "Mon num: +33 6 12 34 56 78",
            "WhatsApp: 002250708091011",
            "Joins moi au 07-08-09-10-11",
            "Appelez au +223 70 00 00 00",
            "tel 70 00 00 00",
            "70000000",
            "(70) 00 00 00",
        ]
        for phone_text in phones:
            cleaned = sanitize_message_content(phone_text)
            self.assertIn("[coordonnée masquée par la plateforme]", cleaned, f"Échec pour: {phone_text}")

    def test_regular_text_not_masked(self):
        textes = [
            "Bonjour, j'ai une question sur le projet 2026. Le budget est de 50000 FCFA.",
            "Je suis at home maintenant",
            "C est le point com de la reunion",
        ]
        for texte in textes:
            cleaned = sanitize_message_content(texte)
            self.assertEqual(texte, cleaned, f"Texte légitime modifié : {texte!r}")

    def test_no_contact_info_survives(self):
        import re
        messages = [
            "user@example.com", "user arobase gmail point com",
            "+223 70 00 00 00", "70-00-00-00", "whatsapp : 70000000",
        ]
        for texte in messages:
            cleaned = sanitize_message_content(texte)
            self.assertFalse(re.search(r'\d{8,}', cleaned), f"Chiffres restants : {cleaned!r}")
            self.assertFalse(
                re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', cleaned),
                f"Email restant : {cleaned!r}",
            )


class ContactDetectionTest(TestCase):
    """Tests unitaires complets de la détection utilisée pour BLOQUER les envois."""

    # ── EMAIL ──

    def test_detect_email_standard(self):
        from services.utils import detect_contact_info
        self.assertIn('email', detect_contact_info("mon mail user@gmail.com"))

    def test_detect_email_arobase_verbal(self):
        from services.utils import detect_contact_info
        self.assertIn('email', detect_contact_info("user arobase gmail point com"))

    def test_detect_email_chez(self):
        from services.utils import detect_contact_info
        self.assertIn('email', detect_contact_info("contactez moi chez yahoo point fr"))

    def test_detect_email_dot_notation(self):
        from services.utils import detect_contact_info
        self.assertIn('email', detect_contact_info("envoyez a presta [at] outlook [dot] com"))

    def test_detect_email_complex(self):
        from services.utils import detect_contact_info
        self.assertIn('email', detect_contact_info("mon adresse : jean.dupont@entreprise.ml"))

    def test_detect_email_in_long_message(self):
        from services.utils import detect_contact_info
        msg = "Bonjour, je suis interesse par votre offre. Mon email est test@test.com pour plus de details."
        self.assertIn('email', detect_contact_info(msg))

    # ── TELEPHONE ──

    def test_detect_phone_international_format(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("appelez au +223 70 00 00 00"))

    def test_detect_phone_local_format(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("tel 70000000"))

    def test_detect_phone_with_dashes(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("70-00-00-00"))

    def test_detect_phone_with_dots(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("70.00.00.00"))

    def test_detect_phone_with_parentheses(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("(70) 00 00 00"))

    def test_detect_phone_french_format(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("+33 6 12 34 56 78"))

    def test_detect_phone_in_sentence(self):
        from services.utils import detect_contact_info
        self.assertIn('telephone', detect_contact_info("Tu peux m'appeler au 76 12 34 56 demain"))

    # ── SOCIAL ──

    def test_detect_whatsapp(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("mon whatsapp : monpseudo"))

    def test_detect_telegram(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("telegram @pseudo"))

    def test_detect_wa_me(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("contacte moi sur wa.me/22370000000"))

    def test_detect_viber(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("mon viber : +22370000000"))

    def test_detect_skype(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("skype : mon.compte"))

    def test_detect_telegram_t_me(self):
        from services.utils import detect_contact_info
        self.assertIn('social', detect_contact_info("t.me/monchannel"))

    # ── TYPES MULTIPLES ──

    def test_detect_email_and_phone(self):
        from services.utils import detect_contact_info
        found = detect_contact_info("mail user@gmail.com et tel +223 70 00 00 00")
        self.assertIn('email', found)
        self.assertIn('telephone', found)

    def test_detect_all_three_types(self):
        from services.utils import detect_contact_info
        found = detect_contact_info("email test@test.com, tel 70000000, whatsapp: monpseudo")
        self.assertIn('email', found)
        self.assertIn('telephone', found)
        self.assertIn('social', found)

    # ── FAUX POSITIFS (ne doivent PAS etre detectes) ──

    def test_no_detection_normal_text(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info("Voici le livrable de la mission."), [])

    def test_no_detection_budget(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info("Le budget est de 50000 FCFA en 2024"), [])

    def test_no_detection_short_number(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info("Le projet est prevu pour 2025"), [])

    def test_no_detection_empty_string(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info(""), [])

    def test_no_detection_none(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info(None), [])

    def test_no_detection_whitespace_only(self):
        from services.utils import detect_contact_info
        self.assertEqual(detect_contact_info("   "), [])

    # ── CONTACT BLOCKED MESSAGE ──

    def test_blocked_message_email(self):
        from services.utils import contact_blocked_message
        msg = contact_blocked_message(['email'])
        self.assertIn('Envoi bloqué', msg)
        self.assertIn('adresse email', msg)

    def test_blocked_message_phone(self):
        from services.utils import contact_blocked_message
        msg = contact_blocked_message(['telephone'])
        self.assertIn('Envoi bloqué', msg)
        self.assertIn('numéro de téléphone', msg)

    def test_blocked_message_social(self):
        from services.utils import contact_blocked_message
        msg = contact_blocked_message(['social'])
        self.assertIn('Envoi bloqué', msg)
        self.assertIn('application externe', msg)

    def test_blocked_message_multiple_types(self):
        from services.utils import contact_blocked_message
        msg = contact_blocked_message(['email', 'telephone'])
        self.assertIn('Envoi bloqué', msg)
        self.assertIn('adresse email', msg)
        self.assertIn('numéro de téléphone', msg)

    def test_blocked_message_mentions_linker(self):
        from services.utils import contact_blocked_message
        msg = contact_blocked_message(['email'])
        self.assertIn('Linker', msg)
        self.assertIn('messagerie sécurisée', msg)


class MessageSanitizationIntegrationTest(TestCase):
    """
    Le blocage anti-contournement s'applique sur les vrais canaux d'envoi,
    pour les DEUX parties : le message n'est PAS créé et un avertissement est
    renvoyé à l'expéditeur.
    """

    def setUp(self):
        from django.utils import timezone
        from accounts.models import User
        from services.models import Conversation, Subscription, ensure_default_subscription_plans

        plans = {p.name: p for p in ensure_default_subscription_plans()}
        free = plans['Gratuit']
        self.client_user = User.objects.create_user(
            username='client_msg_test', email='client_msg_test@example.com',
            password='pass12345!', first_name='Client', last_name='Test',
            role=User.Role.CLIENT,
        )
        self.provider_user = User.objects.create_user(
            username='provider_msg_test', email='provider_msg_test@example.com',
            password='pass12345!', first_name='Presta', last_name='Test',
            role=User.Role.PRESTATAIRE,
        )
        for user in (self.client_user, self.provider_user):
            Subscription.objects.create(
                user=user, plan=free, is_active=True,
                end_date=timezone.now() + timezone.timedelta(days=30),
            )
        self.conversation = Conversation.objects.create(
            client=self.client_user, provider=self.provider_user,
        )

    def _post(self, user, path, content):
        from django.test import Client
        c = Client()
        c.force_login(user)
        return c.post(path, {'content': content})

    def _messages(self, resp):
        from django.contrib.messages import get_messages
        return [str(m) for m in get_messages(resp.wsgi_request)]

    def test_envoi_client_avec_coordonnees_bloque(self):
        from services.models import Message
        url = f'/services/client/conversation/{self.conversation.pk}/'
        resp = self._post(self.client_user, url, "Mon tel : +223 70 00 00 00, mail user@gmail.com")
        self.assertEqual(resp.status_code, 302)
        # Aucun message créé : l'envoi est bloqué
        self.assertFalse(Message.objects.filter(conversation=self.conversation, sender=self.client_user).exists())
        self.assertTrue(any('Envoi bloqué' in m for m in self._messages(resp)), self._messages(resp))

    def test_envoi_prestataire_avec_coordonnees_bloque(self):
        from services.models import Message
        url = f'/services/provider/conversation/{self.conversation.pk}/'
        resp = self._post(self.provider_user, url, "Ma boîte mail : presta arobase outlook point fr")
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(Message.objects.filter(conversation=self.conversation, sender=self.provider_user).exists())
        self.assertTrue(any('Envoi bloqué' in m for m in self._messages(resp)), self._messages(resp))

    def test_envoi_ajax_avec_coordonnees_bloque(self):
        from django.test import Client
        from services.models import Message
        c = Client()
        c.force_login(self.client_user)
        url = f'/services/client/conversation/{self.conversation.pk}/'
        resp = c.post(url, {'content': 'contactez user@gmail.com'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 403)
        data = resp.json()
        self.assertEqual(data['status'], 'error')
        self.assertIn('Envoi bloqué', data['message'])
        self.assertFalse(Message.objects.filter(conversation=self.conversation, sender=self.client_user).exists())

    def test_message_legitime_envoye(self):
        from services.models import Message
        url = f'/services/client/conversation/{self.conversation.pk}/'
        texte = "Voici le livrable de la mission, bonne réception !"
        self._post(self.client_user, url, texte)
        msg = Message.objects.filter(conversation=self.conversation, sender=self.client_user).first()
        self.assertIsNotNone(msg)
        self.assertEqual(msg.content, texte)


class SignupDefaultFreePlanTest(TestCase):
    """
    À l'inscription (client ou prestataire), un abonnement Gratuit actif est
    créé par défaut — sauf si l'utilisateur s'inscrit via un plan payant
    (Premium / Business), auquel cas il est redirigé vers l'upgrade.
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
        client, resp = self._signup('CLIENT', plan_id=self.plans['Premium'].id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('subscription/upgrade', resp.url)
        self.assertIn(f'auto_plan={self.plans["Premium"].id}', resp.url)
        user = User.objects.get(email='signuptest@example.com')
        self.assertIsNone(self._active_sub(user))

    def test_signup_with_enterprise_plan_redirects_to_upgrade_without_free_sub(self):
        from accounts.models import User
        client, resp = self._signup('PRESTATAIRE', plan_id=self.plans['Business'].id)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f'auto_plan={self.plans["Business"].id}', resp.url)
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
        url = reverse('signup') + f'?plan={self.plans["Premium"].id}'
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
        self.assertIn(f'auto_plan={self.plans["Premium"].id}', resp.url)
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


class FreePlanUniquenessTest(TestCase):
    """
    Source de vérité unique du plan gratuit : un seul plan à 0 FCFA, 30 jours,
    messagerie incluse. Les doublons hérités d'anciens seeds (« Offre Gratuite »
    à 36500 jours, sans messagerie) sont fusionnés sans perdre les abonnements.
    """

    @staticmethod
    def _create_legacy_free_plan(name='Offre Gratuite', duration_days=36500):
        return SubscriptionPlan.objects.create(
            name=name,
            price_fcfa=0,
            duration_days=duration_days,
            max_proposals_per_month=5,
            max_requests_per_month=3,
            max_service_offers_per_month=0,
            has_messaging=False,
            has_real_time_notifications=False,
            is_featured=False,
        )

    def test_get_free_plan_prefers_canonical_name(self):
        # Ancien plan (alias) et plan canonique coexistent : le nom canonique
        # « Gratuit » est toujours prioritaire dans la recherche.
        legacy = self._create_legacy_free_plan()
        canonical = SubscriptionPlan.objects.create(name='Gratuit', **FREE_PLAN_DEFAULTS)
        self.assertEqual(get_free_plan(create=True).pk, canonical.pk)
        self.assertNotEqual(canonical.pk, legacy.pk)

    def test_get_free_plan_recognizes_legacy_alias(self):
        # Seul l'ancien plan existe : get_free_plan le reconnait via l'alias
        # plutôt que d'en créer un troisième.
        legacy = self._create_legacy_free_plan()
        self.assertEqual(get_free_plan(create=True).pk, legacy.pk)

    def test_get_free_plan_without_any_plan(self):
        SubscriptionPlan.objects.all().delete()
        plan = get_free_plan(create=True)
        self.assertEqual(plan.name, 'Gratuit')
        self.assertEqual(plan.duration_days, 30)
        self.assertTrue(plan.has_messaging)

    def test_merge_duplicate_free_plans_repoints_subscriptions(self):
        canonical = get_free_plan(create=True)
        legacy = self._create_legacy_free_plan()

        from datetime import timedelta
        from django.utils import timezone
        from accounts.models import User
        user = User.objects.create_user(
            email='subdup@example.com', username='subdup',
            password='Testpass123!', role='CLIENT',
        )
        Subscription.objects.create(
            user=user, plan=legacy,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=legacy.duration_days),
            is_active=True,
        )

        merged = merge_duplicate_free_plans()

        self.assertEqual(merged.pk, canonical.pk)
        # L'abonnement survit, repointé vers le plan canonique.
        self.assertTrue(Subscription.objects.filter(user=user, plan=canonical).exists())
        self.assertFalse(SubscriptionPlan.objects.filter(pk=legacy.pk).exists())
        # Un seul plan gratuit désormais.
        self.assertEqual(SubscriptionPlan.objects.filter(price_fcfa=0).count(), 1)

    def test_ensure_default_subscription_plans_merges_duplicates(self):
        # L'ancien seed avait créé « Offre Gratuite » à 36500 jours : un appel
        # à ensure_default_subscription_plans() suffit à rétablir un plan
        # gratuit unique et canonique.
        from services.models import ensure_default_subscription_plans
        self._create_legacy_free_plan()
        plans = ensure_default_subscription_plans()
        names = [p.name for p in plans]
        self.assertIn('Gratuit', names)
        self.assertNotIn('Offre Gratuite', names)
        self.assertEqual(SubscriptionPlan.objects.filter(price_fcfa=0).count(), 1)
        gratuit = SubscriptionPlan.objects.get(name='Gratuit')
        self.assertEqual(gratuit.duration_days, 30)
        self.assertTrue(gratuit.has_messaging)

    def test_check_w001_fires_with_duplicate_free_plans(self):
        # Deux plans à 0 FCFA (canonique + héritage d'ancien seed) : le check
        # doit alerter.
        self._create_legacy_free_plan()
        SubscriptionPlan.objects.create(name='Gratuit', **FREE_PLAN_DEFAULTS)
        from services.checks import check_single_free_plan
        errors = check_single_free_plan()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].id, 'services.W001')

    def test_check_w001_silent_with_single_free_plan(self):
        get_free_plan(create=True)
        from services.checks import check_single_free_plan
        self.assertEqual(check_single_free_plan(), [])


class YearlyPlanTest(TestCase):
    """
    Offre annuelle : variantes « <Plan> Annuel » à -20 % (12 mois), affichées
    sur la page tarifs, activées 365 jours après paiement — avec garde
    serveur anti-double-remise pour les variantes déjà remisées.
    """

    @classmethod
    def setUpTestData(cls):
        from services.models import ensure_default_subscription_plans
        ensure_default_subscription_plans()
        from accounts.models import User
        cls.user = User.objects.create_user(
            email='yearly@example.com', username='yearly',
            password='Testpass123!', role='CLIENT',
        )

    def test_yearly_variants_created_with_20_percent_discount(self):
        from services.models import SubscriptionPlan
        premium = SubscriptionPlan.objects.get(name='Premium')
        yearly = SubscriptionPlan.objects.get(name='Premium Annuel')

        self.assertEqual(yearly.duration_days, 365)
        self.assertEqual(yearly.price_fcfa, int(premium.price_fcfa * 12 * 0.8))
        self.assertTrue(yearly.is_yearly)
        # Mêmes privilèges que le plan mensuel.
        self.assertEqual(yearly.max_proposals_per_month, premium.max_proposals_per_month)
        self.assertEqual(yearly.has_messaging, premium.has_messaging)
        # Pas de variante annuelle du plan gratuit.
        self.assertFalse(SubscriptionPlan.objects.filter(name='Gratuit Annuel').exists())

    def test_yearly_plan_properties(self):
        from services.models import SubscriptionPlan
        yearly = SubscriptionPlan.objects.get(name='Premium Annuel')

        self.assertEqual(yearly.discount_percent, 20)
        self.assertEqual(yearly.annual_regular_price, yearly.monthly_equivalent_price * 12)
        self.assertEqual(
            yearly.annual_savings_fcfa,
            yearly.annual_regular_price - yearly.price_fcfa,
        )
        monthly = SubscriptionPlan.objects.get(name='Premium')
        self.assertIsNone(monthly.discount_percent)
        self.assertIsNone(monthly.annual_regular_price)
        self.assertFalse(monthly.is_yearly)

    def test_upgrade_post_yearly_cycle_activates_365_days(self):
        from datetime import timedelta
        from django.utils import timezone
        from services.models import Subscription, SubscriptionPlan, Transaction

        self.client.force_login(self.user)
        premium = SubscriptionPlan.objects.get(name='Premium')
        resp = self.client.post('/services/subscription/upgrade/', {
            'plan_id': premium.id,
            'billing_cycle': 'yearly',
            'payment_method': 'orange_money',
            'phone_number': '70000000',
        })
        self.assertEqual(resp.status_code, 302)

        sub = Subscription.objects.filter(user=self.user, is_active=True).first()
        self.assertIsNotNone(sub)
        delta = sub.end_date - sub.start_date
        self.assertAlmostEqual(delta.days, 365, delta=1)

        # Transaction au prix remisé : 12 mois × 0,8.
        txn = Transaction.objects.filter(
            user=self.user, transaction_type=Transaction.Type.SUBSCRIPTION
        ).order_by('-created_at').first()
        self.assertEqual(txn.amount, int(premium.price_fcfa * 12 * 0.8))

    def test_upgrade_post_yearly_variant_not_double_discounted(self):
        from django.utils import timezone
        from services.models import Subscription, SubscriptionPlan, Transaction

        self.client.force_login(self.user)
        yearly = SubscriptionPlan.objects.get(name='Premium Annuel')
        resp = self.client.post('/services/subscription/upgrade/', {
            'plan_id': yearly.id,
            'billing_cycle': 'monthly',  # ignoré : la variante impose l'annuel
        })
        self.assertEqual(resp.status_code, 302)

        sub = Subscription.objects.filter(user=self.user, is_active=True).first()
        self.assertIsNotNone(sub)
        delta = sub.end_date - sub.start_date
        self.assertAlmostEqual(delta.days, 365, delta=1)

        # Prix unique, déjà remisé : jamais base × 12 × 0,8 en plus.
        txn = Transaction.objects.filter(
            user=self.user, transaction_type=Transaction.Type.SUBSCRIPTION
        ).order_by('-created_at').first()
        self.assertEqual(txn.amount, yearly.price_fcfa)


class PaidPlanFamilyTest(TestCase):
    """
    Familles de plans payants : les anciens seeds créaient « Offre Premium »
    à 10 000 FCFA en doublon du « Premium » canonique à 5 000. Le canonique
    reprend la main par alias, et le check services.W002 signale les doublons
    de famille restants.
    """

    def test_plan_family_detection(self):
        from services.models import plan_family
        self.assertEqual(plan_family('Gratuit'), 'free')
        self.assertEqual(plan_family('Offre Gratuite'), 'free')
        self.assertEqual(plan_family('Free'), 'free')
        self.assertEqual(plan_family('Premium'), 'premium')
        self.assertEqual(plan_family('Premium Annuel'), 'premium')
        self.assertEqual(plan_family('Offre Premium'), 'premium')
        self.assertEqual(plan_family('Business'), 'business')
        self.assertEqual(plan_family('Offre Business'), 'business')
        self.assertIsNone(plan_family('Support 24/7'))
        self.assertIsNone(plan_family(''))

    def test_ensure_converts_offre_premium_alias_to_canonical(self):
        # Une base seedée par l'ancien seed_mali_data : « Offre Premium » à
        # 10 000 FCFA. Un appel au canonique doit le renommer « Premium » et
        # rétablir le prix de 5 000 — pas de doublon de famille.
        from services.models import ensure_default_subscription_plans, SubscriptionPlan
        legacy = SubscriptionPlan.objects.create(
            name='Offre Premium', price_fcfa=10000, duration_days=30,
            max_proposals_per_month=10, max_requests_per_month=-1,
            max_service_offers_per_month=15, has_messaging=True,
            has_real_time_notifications=True, is_featured=True,
        )

        ensure_default_subscription_plans()

        legacy.refresh_from_db()
        self.assertEqual(legacy.name, 'Premium')
        self.assertEqual(legacy.price_fcfa, 5000)
        self.assertFalse(
            SubscriptionPlan.objects.filter(name='Offre Premium').exists()
        )
        # Un seul plan mensuel de la famille premium, + sa variante annuelle.
        premium_plans = [p for p in SubscriptionPlan.objects.all()
                         if 'premium' in p.name.lower() and not p.is_yearly]
        self.assertEqual(len(premium_plans), 1)
        self.assertTrue(
            SubscriptionPlan.objects.filter(name='Premium Annuel', price_fcfa=48000).exists()
        )

    def test_check_w002_fires_with_duplicate_paid_family(self):
        from services.models import ensure_default_subscription_plans, SubscriptionPlan
        from services.checks import check_duplicate_paid_plans

        ensure_default_subscription_plans()
        # Héritage d'un ancien seed : doublon de la famille premium.
        SubscriptionPlan.objects.create(
            name='Offre Premium', price_fcfa=10000, duration_days=30,
            max_proposals_per_month=10, max_requests_per_month=-1,
            max_service_offers_per_month=15, has_messaging=True,
            has_real_time_notifications=True, is_featured=True,
        )

        errors = check_duplicate_paid_plans()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].id, 'services.W002')
        self.assertIn('Offre Premium', errors[0].hint)
        self.assertIn('Premium', errors[0].hint)

    def test_check_w002_silent_with_canonical_plans_and_yearly_variant(self):
        from services.models import ensure_default_subscription_plans
        from services.checks import check_duplicate_paid_plans

        ensure_default_subscription_plans()
        # Premium + Premium Annuel (même famille) ne sont PAS un doublon :
        # la variante annuelle canonique est exclue de la détection.
        self.assertEqual(check_duplicate_paid_plans(), [])
