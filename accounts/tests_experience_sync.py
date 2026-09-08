"""
Tests de la synchronisation expérience ↔ catégorie d'expérience :

- `ProviderProfile.save()` dérive automatiquement `categorie_experience` depuis
  `experience_years` (junior 0-2, intermédiaire 2-5, senior 5-10, expert 10+),
  pour que le badge affiché côté admin corresponde toujours au nombre d'années
  saisi par le prestataire.

- La page admin de détail utilisateur affiche à la fois les années saisies et
  la catégorie (jamais « Junior » pour un profil à 12 ans).
"""
from django.test import TestCase
from django.urls import reverse

from accounts.models import ProviderProfile, User


def make_provider(**kwargs):
    username = kwargs.pop('username', 'exp_sync_prov')
    defaults = dict(
        username=username, email=f'{username}@example.com',
        password='pass12345!', role=User.Role.PRESTATAIRE,
        email_verified=True,
    )
    defaults.update(kwargs)
    user = User.objects.create_user(**defaults)
    # Le signal post_save de accounts/signals.py n'est pas connecté
    # (accounts.apps.ready est vide) : le profil est créé paresseusement
    # via get_or_create, comme dans services.views.ProfileUpdateView.
    ProviderProfile.objects.get_or_create(user=user)
    return user


class ExperienceCategoryDerivationTest(TestCase):
    """categorie_experience est recalculée à chaque sauvegarde du profil."""

    CASES = [
        (0, 'junior'),
        (2, 'junior'),
        (3, 'intermediaire'),
        (5, 'intermediaire'),
        (6, 'senior'),
        (10, 'senior'),
        (11, 'expert'),
        (25, 'expert'),
    ]

    def test_categorie_derivee_des_annees(self):
        for years, expected in self.CASES:
            with self.subTest(years=years):
                user = make_provider(username=f'exp_sync_{years}')
                profile = user.provider_profile
                profile.experience_years = years
                profile.save()
                self.assertEqual(profile.categorie_experience, expected)

    def test_categorie_recalculee_apres_mise_a_jour(self):
        """Modifier les années met à jour la catégorie (cas du bug initial)."""
        user = make_provider()
        profile = user.provider_profile
        profile.experience_years = 12
        profile.save()
        self.assertEqual(profile.categorie_experience, 'expert')

        profile.experience_years = 1
        profile.save()
        self.assertEqual(profile.categorie_experience, 'junior')

    def test_explicit_value_overridden(self):
        """Même une valeur explicite (ex: seed) est réalignée sur les années."""
        user = make_provider()
        profile = user.provider_profile
        profile.experience_years = 7
        profile.categorie_experience = 'junior'  # incohérent volontairement
        profile.save()
        self.assertEqual(profile.categorie_experience, 'senior')


class AdminExperienceDisplayTest(TestCase):
    """La page admin reflète les années saisies par le prestataire."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_exp', email='admin_exp@example.com',
            password='pass12345!', role=User.Role.ADMIN,
            is_staff=True, is_superuser=True,
        )

    def test_admin_sees_years_and_matching_category(self):
        user = make_provider()
        profile = user.provider_profile
        profile.experience_years = 12
        profile.save()

        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_user_detail', args=[user.id]))
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode('utf-8')

        # Les années saisies sont visibles…
        self.assertIn('12', content)
        # …et la catégorie correspond (Expert 10+ ans), pas « Junior ».
        self.assertIn('Expert (10+ ans)', content)
        self.assertNotIn('Junior (0-2 ans)', content)
