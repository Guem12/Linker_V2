from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.cache import cache
import logging

User = get_user_model()

class PasswordResetTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.email = 'testuser@example.com'
        self.user = User.objects.create_user(
            username=self.email,
            email=self.email,
            password='oldpassword123',
            first_name='Test',
            last_name='User'
        )
        # Disable logging during tests to keep output clean
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)
        cache.clear()

    def test_password_reset_view_get(self):
        """Test que la page de demande de réinitialisation s'affiche correctement."""
        response = self.client.get(reverse('password_reset'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/password_reset_form.html')

    def test_password_reset_post_valid_email(self):
        """Test que le POST avec un email valide génère le code et redirige vers la vérification."""
        response = self.client.post(reverse('password_reset'), {
            'email': self.email
        })
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('password_reset_verify'))
        
        # Vérifier que le code est généré et stocké dans le cache
        cache_key = f'pwd_reset_code_{self.email}'
        stored_code = cache.get(cache_key)
        self.assertIsNotNone(stored_code)
        self.assertEqual(len(stored_code), 6)
        self.assertTrue(stored_code.isdigit())

        # Vérifier que l'email est stocké dans la session
        self.assertEqual(self.client.session.get('reset_email'), self.email)

    def test_password_reset_verify_get(self):
        """Test que la page de vérification du code s'affiche si l'email est en session."""
        # Sans email en session, redirige vers password_reset
        response = self.client.get(reverse('password_reset_verify'))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('password_reset'))

        # Avec email en session
        session = self.client.session
        session['reset_email'] = self.email
        session.save()

        response = self.client.get(reverse('password_reset_verify'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/password_reset_verify.html')

    def test_password_reset_verify_post_correct_code(self):
        """Test que la soumission du bon code redirige vers la confirmation du mot de passe."""
        # Simuler l'email en session et le code dans le cache
        session = self.client.session
        session['reset_email'] = self.email
        session.save()
        
        code = '123456'
        cache.set(f'pwd_reset_code_{self.email}', code, timeout=3600)

        response = self.client.post(reverse('password_reset_verify'), {
            'email': self.email,
            'code': code
        })
        if response.status_code != 302:
            print("Verify POST correct code failed. Form errors:", response.context['form'].errors)
            print("Cache stored code:", cache.get(f'pwd_reset_code_{self.email}'))
            print("Submitted code:", code)
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('password_reset_confirm_code'))
        self.assertTrue(self.client.session.get('reset_code_verified'))

    def test_password_reset_verify_post_incorrect_code(self):
        """Test que la soumission d'un code incorrect affiche une erreur."""
        session = self.client.session
        session['reset_email'] = self.email
        session.save()
        
        cache.set(f'pwd_reset_code_{self.email}', '123456', timeout=3600)

        response = self.client.post(reverse('password_reset_verify'), {
            'email': self.email,
            'code': '654321' # Incorrect code
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'code', "Code invalide ou expiré.")
        self.assertNotEqual(self.client.session.get('reset_code_verified'), True)

    def test_password_reset_confirm_get(self):
        """Test que la page de définition du nouveau mot de passe s'affiche si vérifié."""
        # Sans vérification préalable, redirige vers password_reset
        response = self.client.get(reverse('password_reset_confirm_code'))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('password_reset'))

        # Avec vérification préalable
        session = self.client.session
        session['reset_email'] = self.email
        session['reset_code_verified'] = True
        session.save()

        response = self.client.get(reverse('password_reset_confirm_code'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/password_reset_confirm.html')

    def test_password_reset_confirm_post_success(self):
        """Test que la saisie d'un nouveau mot de passe valide met à jour l'utilisateur."""
        session = self.client.session
        session['reset_email'] = self.email
        session['reset_code_verified'] = True
        session.save()
        
        cache.set(f'pwd_reset_code_{self.email}', '123456', timeout=3600)

        response = self.client.post(reverse('password_reset_confirm_code'), {
            'new_password1': 'NewSecurePassword123',
            'new_password2': 'NewSecurePassword123',
        })
        
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('password_reset_complete'))

        # Vérifier que le mot de passe a bien changé
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewSecurePassword123'))

        # Vérifier le nettoyage session et cache
        self.assertNotIn('reset_email', self.client.session)
        self.assertNotIn('reset_code_verified', self.client.session)
        self.assertIsNone(cache.get(f'pwd_reset_code_{self.email}'))
