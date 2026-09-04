"""
Test fonctionnel pour MAMADOU TRAORÉ - Designer UI/UX
Vérifie que les missions recommandées fonctionnent pour ce prestataire
"""
from django.test import TestCase, Client
from django.urls import reverse
from accounts.models import User


from services.models import Competence, Category, ServiceRequest, Proposal, Wallet
from decimal import Decimal


class TestMamadouRecommandations(TestCase):
    """Test pour un prestataire Designer comme MAMADOU TRAORÉ"""

    def setUp(self):
        self.client = Client()
        
        # Créer un prestataire Designer (similaire à MAMADOU TRAORÉ)
        self.user = User.objects.create_user(
            username='mamadou_test',
            email='mamadou_test@linker.test',
            password='TestPass123!',
            first_name='MAMADOU',
            last_name='TRAORÉ',
            role='PRESTATAIRE',
            is_active=True,
        )
        
        # Créer le profil
        from accounts.models import ProviderProfile
        self.profile, _ = ProviderProfile.objects.get_or_create(user=self.user)
        self.profile.title = 'Designer UI/UX & Graphiste'
        self.profile.experience_years = 5
        
        # Créer des compétences Design
        cat, _ = Category.objects.get_or_create(name='Design')
        self.figma, _ = Competence.objects.get_or_create(nom='Figma', categorie='ui_ux')
        self.photoshop, _ = Competence.objects.get_or_create(nom='Adobe Photoshop', categorie='design_graphique')
        self.illustrator, _ = Competence.objects.get_or_create(nom='Illustrator', categorie='design_graphique')
        
        self.profile.competences.set([self.figma, self.photoshop, self.illustrator])
        self.profile.competence_principale = self.figma
        self.profile.save()
        
        # Créer le wallet
        Wallet.objects.get_or_create(user=self.user)
        
        # Créer des missions
        self.client_user = User.objects.create_user(
            username='client_test',
            email='client_test@linker.test',
            password='TestPass123!',
            role='CLIENT',
        )
        
        # Mission Design (pertinente)
        self.mission_design = ServiceRequest.objects.create(
            client=self.client_user,
            title='Refonte UI/UX d\'une application mobile',
            description='Besoin d\'un designer Figma',
            category=cat,
            status='ouverte',
            is_active=True,
            budget_fcfa=500000,
        )
        self.mission_design.competences_requises.set([self.figma])
        
        # Mission non-pertinente
        self.mission_dev = ServiceRequest.objects.create(
            client=self.client_user,
            title='Développement API Python',
            description='Backend Django',
            category=cat,
            status='ouverte',
            is_active=True,
            budget_fcfa=300000,
        )
        
        self.client.force_login(self.user)

    def test_01_dashboard_accessible(self):
        """Le dashboard est accessible"""
        resp = self.client.get(reverse('provider_dashboard'))
        self.assertEqual(resp.status_code, 200)

    def test_02_missions_recommandees_affichees(self):
        """Les missions recommandées sont affichées"""
        resp = self.client.get(reverse('provider_dashboard'))
        context = resp.context
        
        missions = context.get('available_missions', [])
        self.assertGreater(len(missions), 0, "Aucune mission recommandée affichée")
        self.assertLessEqual(len(missions), 6, "Trop de missions affichées (>6)")

    def test_03_tri_pertinence(self):
        """Le tri par pertinence fonctionne"""
        resp = self.client.get(reverse('provider_dashboard') + '?sort=relevant')
        context = resp.context
        
        self.assertEqual(context.get('current_sort'), 'relevant')
        missions = list(context.get('available_missions', []))
        
        # Vérifier que les missions avec plus de compétences correspondantes sont en premier
        profile = self.user.provider_profile
        provider_comps = set(c.nom for c in profile.competences.all())
        
        if len(missions) >= 2:
            # La première mission devrait avoir plus de correspondances
            m1_comps = set(c.nom for c in missions[0].competences_requises.all())
            m2_comps = set(c.nom for c in missions[1].competences_requises.all())
            
            m1_matching = len(provider_comps.intersection(m1_comps))
            m2_matching = len(provider_comps.intersection(m2_comps))
            
            # La première devrait avoir au moins autant de correspondances
            self.assertGreaterEqual(m1_matching, m2_matching)

    def test_04_tri_budget(self):
        """Le tri par budget fonctionne"""
        resp = self.client.get(reverse('provider_dashboard') + '?sort=budget')
        context = resp.context
        
        self.assertEqual(context.get('current_sort'), 'budget')
        missions = list(context.get('available_missions', []))
        
        # Vérifier que le budget est décroissant
        budgets = [m.budget_fcfa for m in missions]
        self.assertEqual(budgets, sorted(budgets, reverse=True))

    def test_05_tri_recent(self):
        """Le tri par date récente fonctionne"""
        resp = self.client.get(reverse('provider_dashboard') + '?sort=recent')
        context = resp.context
        
        self.assertEqual(context.get('current_sort'), 'recent')
        missions = list(context.get('available_missions', []))
        
        # Vérifier que les dates sont décroissantes
        dates = [m.created_at for m in missions]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_06_profil_complet(self):
        """Le profil de MAMADOU est complet"""
        resp = self.client.get(reverse('provider_dashboard'))
        context = resp.context
        
        completeness = context.get('profile_completeness', 0)
        self.assertGreater(completeness, 0, "Le profil n'est pas complet")

    def test_07_wallet_present(self):
        """Le wallet est présent dans le contexte"""
        resp = self.client.get(reverse('provider_dashboard'))
        context = resp.context
        
        self.assertIn('wallet', context)
        wallet = context['wallet']
        self.assertIsNotNone(wallet)

    def test_08_quota_proposals(self):
        """Le quota de candidatures est calculé"""
        resp = self.client.get(reverse('provider_dashboard'))
        context = resp.context
        
        quota = context.get('quota_proposals', {})
        self.assertIn('used', quota)
        self.assertIn('total', quota)
        self.assertIn('percentage', quota)
