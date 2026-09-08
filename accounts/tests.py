from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.messages import get_messages

from accounts.models import User, ClientProfile, ProviderProfile
from services.models import ensure_default_subscription_plans, Subscription
from django.utils import timezone
from datetime import timedelta


class PreventPrestataireToClientSwitchTest(TestCase):
    """
    Un compte prestataire (PRESTATAIRE) ne doit JAMAIS pouvoir être basculé
    en compte client (CLIENT), que ce soit via :
      - Le formulaire d'édition admin (AdminUserEditView)
      - La vue de basculement de rôle (SwitchRoleView)
    """

    def setUp(self):
        plans = ensure_default_subscription_plans()
        free_plan = plans[0] if plans else None

        # Compte prestataire
        self.presta = User.objects.create_user(
            username='presta_test',
            email='presta@test.com',
            password='Pass12345!',
            first_name='Presta',
            last_name='Test',
            role=User.Role.PRESTATAIRE,
        )
        ProviderProfile.objects.get_or_create(user=self.presta)
        if free_plan:
            Subscription.objects.create(
                user=self.presta, plan=free_plan, is_active=True,
                end_date=timezone.now() + timedelta(days=30),
            )

        # Superadmin pour les tests admin
        self.admin = User.objects.create_superuser(
            username='admin_test',
            email='admin@test.com',
            password='Admin12345!',
            first_name='Admin',
            last_name='Test',
        )

        # Compte client normal
        self.client_user = User.objects.create_user(
            username='client_test',
            email='client@test.com',
            password='Pass12345!',
            first_name='Client',
            last_name='Test',
            role=User.Role.CLIENT,
        )
        ClientProfile.objects.get_or_create(user=self.client_user)

    # ── AdminUserEditView ──────────────────────────────────────────────

    def test_admin_cannot_switch_prestataire_to_client(self):
        """Admin edit : blocage de la bascule PRESTATAIRE → CLIENT."""
        self.client.force_login(self.admin)
        url = reverse('admin_user_edit', kwargs={'user_id': self.presta.id})
        resp = self.client.post(url, {
            'first_name': 'Presta',
            'last_name': 'Test',
            'email': 'presta@test.com',
            'phone_number': '+22370000000',
            'city': 'Bamako',
            'country': 'Mali',
            'role': 'CLIENT',
            'is_active': 'true',
        })
        self.presta.refresh_from_db()
        self.assertEqual(self.presta.role, User.Role.PRESTATAIRE,
                         "Le rôle du prestataire ne doit pas changer en CLIENT.")
        msgs = list(get_messages(resp.wsgi_request))
        self.assertTrue(any('ne peut pas être basculé' in str(m) for m in msgs))

    def test_admin_cannot_promote_prestataire_to_admin(self):
        """Admin edit : la promotion PRESTATAIRE → ADMIN est bloquée (sécurité).

        Aligné sur la politique de la vue (AdminUserEditView) : la création de
        comptes administrateur est désactivée — un prestataire ne peut pas
        devenir superuser via le formulaire d'édition.
        """
        self.client.force_login(self.admin)
        url = reverse('admin_user_edit', kwargs={'user_id': self.presta.id})
        resp = self.client.post(url, {
            'first_name': 'Presta',
            'last_name': 'Test',
            'email': 'presta@test.com',
            'phone_number': '+22370000000',
            'city': 'Bamako',
            'country': 'Mali',
            'role': 'ADMIN',
            'is_active': 'true',
        })
        self.presta.refresh_from_db()
        self.assertEqual(self.presta.role, User.Role.PRESTATAIRE,
                         "La promotion vers ADMIN doit être bloquée.")
        self.assertFalse(self.presta.is_superuser)
        msgs = list(get_messages(resp.wsgi_request))
        self.assertTrue(any('comptes administrateur' in str(m) for m in msgs))

    def test_admin_can_edit_prestataire_fields(self):
        """Admin edit : la modification de champs reste possible."""
        self.client.force_login(self.admin)
        url = reverse('admin_user_edit', kwargs={'user_id': self.presta.id})
        self.client.post(url, {
            'first_name': 'Nouveau',
            'last_name': 'Nom',
            'email': 'presta@test.com',
            'phone_number': '+22370000001',
            'city': 'Sikasso',
            'country': 'Mali',
            'role': 'PRESTATAIRE',
            'is_active': 'true',
        })
        self.presta.refresh_from_db()
        self.assertEqual(self.presta.first_name, 'Nouveau')
        self.assertEqual(self.presta.city, 'Sikasso')

    # ── SwitchRoleView ─────────────────────────────────────────────────

    def test_switch_role_prestataire_to_client_blocked(self):
        """SwitchRoleView : un prestataire ne peut pas basculer en client."""
        self.client.force_login(self.presta)
        url = reverse('switch_role') + '?role=CLIENT'
        resp = self.client.get(url, follow=True)
        self.presta.refresh_from_db()
        self.assertEqual(self.presta.role, User.Role.PRESTATAIRE,
                         "Le rôle du prestataire ne doit pas changer en CLIENT.")
        msgs = [str(m) for m in get_messages(resp.wsgi_request)]
        self.assertTrue(
            any('bascul' in m.lower() for m in msgs),
            f"Message d'erreur attendu absent. Messages: {msgs}",
        )

    def test_switch_role_prestataire_to_prestataire_allowed(self):
        """SwitchRoleView : un prestataire qui reclique sur PRESTATAIRE est redirigé."""
        self.client.force_login(self.presta)
        url = reverse('switch_role') + '?role=PRESTATAIRE'
        resp = self.client.get(url, follow=True)
        self.presta.refresh_from_db()
        self.assertEqual(self.presta.role, User.Role.PRESTATAIRE)

    def test_switch_role_client_blocked(self):
        """SwitchRoleView : un client sans profil prestataire ne peut pas basculer."""
        self.client.force_login(self.client_user)
        url = reverse('switch_role') + '?role=PRESTATAIRE'
        resp = self.client.get(url, follow=True)
        self.client_user.refresh_from_db()
        self.assertEqual(self.client_user.role, User.Role.CLIENT)
        msgs = [str(m) for m in get_messages(resp.wsgi_request)]
        self.assertTrue(
            any('refus' in m.lower() or 'prestataire' in m.lower() for m in msgs),
            f"Message d'erreur attendu absent. Messages: {msgs}",
        )


class PreventPrestataireSignupAsClientTest(TestCase):
    """
    Le formulaire d'inscription (CustomUserCreationForm) doit toujours
    attribuer le rôle choisi par l'utilisateur. On vérifie que la validation
    côté serveur respecte le choix ROLE sans ambiguïté.
    """

    def setUp(self):
        ensure_default_subscription_plans()

    def _signup(self, role):
        data = {
            'first_name': 'Test',
            'last_name': 'User',
            'email': f'{role.lower()}@test.com',
            'phone_number': '+22370000000',
            'password1': 'Testpass123!',
            'password2': 'Testpass123!',
            'role': role,
        }
        return self.client.post(reverse('signup'), data)

    def test_signup_prestataire_creates_prestataire(self):
        """L'inscription en tant que PRESTATAIRE crée bien un compte PRESTATAIRE."""
        resp = self._signup('PRESTATAIRE')
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(email='prestataire@test.com')
        self.assertEqual(user.role, User.Role.PRESTATAIRE)

    def test_signup_client_creates_client(self):
        """L'inscription en tant que CLIENT crée bien un compte CLIENT."""
        resp = self._signup('CLIENT')
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(email='client@test.com')
        self.assertEqual(user.role, User.Role.CLIENT)
