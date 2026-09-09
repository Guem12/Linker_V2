"""
═══════════════════════════════════════════════════════════════════════════════
  AUDIT FONCTIONNEL — Missions Recommandées (Dashboard Prestataire)
═══════════════════════════════════════════════════════════════════════════════

Vérifie que le système de recommandation fonctionne correctement :
1. Affichage des missions ouvertes
2. Exclusion des missions où le prestataire a déjà postulé
3. Tri par pertinence (compétences correspondantes)
4. Tri par budget
5. Tri par date récente
6. Limite à 6 missions
"""
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from accounts.models import User, ProviderProfile
from services.models import (
    ServiceRequest, Category, Competence, Proposal, Wallet,
    PlatformConfig, PlatformWallet,
)


def make_provider(username='provider_test', competences=None):
    """Crée un prestataire avec des compétences"""
    user = User.objects.create_user(
        username=username,
        email=f'{username}@linker.test',
        password='TestPass123!',
        role='PRESTATAIRE',
        is_active=True,
    )
    profile, _ = ProviderProfile.objects.get_or_create(user=user)
    
    if competences:
        profile.competences.set(competences)
        if competences:
            profile.competence_principale = competences[0]
            profile.save(update_fields=['competence_principale'])
    
    return user


def make_client_user(username='client_test'):
    """Crée un client"""
    return User.objects.create_user(
        username=username,
        email=f'{username}@linker.test',
        password='TestPass123!',
        role='CLIENT',
        is_active=True,
    )


def make_competence(name='Python', category='developpement_tech'):
    """Crée une compétence"""
    comp, _ = Competence.objects.get_or_create(
        nom=name,
        categorie=category,
        defaults={'icone': 'fa-solid fa-code'}
    )
    return comp


def make_mission(client_user, title='Mission Test', budget=100000, 
                 competences=None, status='ouverte'):
    """Crée une mission"""
    cat, _ = Category.objects.get_or_create(name='Informatique')
    mission = ServiceRequest.objects.create(
        client=client_user,
        title=title,
        description='Description de test',
        category=cat,
        status=status,
        is_active=True,
        budget_fcfa=budget,
    )
    if competences:
        mission.competences_requises.set(competences)
    return mission


class TestRecommendedMissions(TestCase):
    """Tests fonctionnels pour les missions recommandées"""

    def setUp(self):
        self.client = Client()
        
        # Créer les compétences
        self.python = make_competence('Python', 'Informatique')
        self.django = make_competence('Django', 'Informatique')
        self.javascript = make_competence('JavaScript', 'Informatique')
        
        # Créer un client
        self.client_user = make_client_user()
        
        # Créer un prestataire avec des compétences
        self.provider = make_provider(
            'provider_reco', 
            competences=[self.python, self.django]
        )
        
        # Créer des missions
        self.mission1 = make_mission(
            self.client_user, 
            title='Mission Python/Django', 
            budget=200000,
            competences=[self.python, self.django]
        )
        self.mission2 = make_mission(
            self.client_user, 
            title='Mission JavaScript', 
            budget=150000,
            competences=[self.javascript]
        )
        self.mission3 = make_mission(
            self.client_user, 
            title='Mission Python seul', 
            budget=100000,
            competences=[self.python]
        )

    def test_01_dashboard_accessible(self):
        """Le dashboard est accessible par le prestataire"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        self.assertEqual(resp.status_code, 200)

    def test_02_available_missions_in_context(self):
        """Les missions disponibles sont triées par pertinence (matching)"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        self.assertIn('available_missions', resp.context)
        # Toutes les missions ouvertes sont proposées, triées par nombre de
        # correspondances décroissant (depuis la refonte UI/UX 492d8da) :
        # mission1 a [python, django] = 2 correspondances
        # mission3 a [python] = 1 correspondance
        # mission2 a [javascript] = 0 correspondance (dernière)
        missions = list(resp.context['available_missions'])
        self.assertEqual(len(missions), 3)
        self.assertEqual([m.id for m in missions], [self.mission1.id, self.mission3.id, self.mission2.id])
        # Un flag signale qu'au moins une mission correspond aux compétences
        self.assertTrue(resp.context['has_matching_missions'])

    def test_03_exclude_applied_missions(self):
        """Les missions où le prestataire a déjà postulé sont exclues"""
        # Le prestataire postule sur la mission1
        Proposal.objects.create(
            service_request=self.mission1,
            provider=self.provider,
            price_fcfa=180000,
            message='Je peux le faire',
            delivery_days=7,
            status='pending'
        )
        
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        
        # La mission1 (déjà postulée) ne doit plus apparaître
        missions = list(resp.context['available_missions'])
        mission_ids = [m.id for m in missions]
        self.assertNotIn(self.mission1.id, mission_ids)
        # mission3 (1 correspondance) avant mission2 (0 correspondance)
        self.assertEqual([m.id for m in missions], [self.mission3.id, self.mission2.id])
        self.assertTrue(resp.context['has_matching_missions'])

    def test_04_sort_by_budget(self):
        """Le tri par budget fonctionne"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard') + '?sort=budget')
        
        missions = list(resp.context['available_missions'])
        # Vérifier que le budget est décroissant
        budgets = [m.budget_fcfa for m in missions]
        self.assertEqual(budgets, sorted(budgets, reverse=True))
        self.assertEqual(resp.context['current_sort'], 'budget')

    def test_05_sort_by_recent(self):
        """Le tri par date récente fonctionne"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard') + '?sort=recent')
        
        missions = list(resp.context['available_missions'])
        # Vérifier que les dates sont décroissantes
        dates = [m.created_at for m in missions]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(resp.context['current_sort'], 'recent')

    def test_06_sort_by_relevance(self):
        """Le tri par pertinence fonctionne"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard') + '?sort=relevant')
        
        missions = list(resp.context['available_missions'])
        # La mission avec le plus de compétences correspondantes devrait être en premier
        # mission1 a [python, django] = 2 compétences
        # mission3 a [python] = 1 compétence
        # mission2 a [javascript] = 0 compétences
        self.assertEqual(resp.context['current_sort'], 'relevant')
        
        # Vérifier que mission1 est avant mission3 (plus de compétences)
        if len(missions) >= 2:
            mission_ids = [m.id for m in missions]
            idx_mission1 = mission_ids.index(self.mission1.id)
            idx_mission3 = mission_ids.index(self.mission3.id)
            self.assertLess(idx_mission1, idx_mission3)

    def test_07_limit_to_6_missions(self):
        """Maximum 6 missions affichées"""
        # Créer 10 missions supplémentaires
        for i in range(10):
            make_mission(
                self.client_user,
                title=f'Mission {i+4}',
                budget=50000 + i * 10000,
            )
        
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        
        self.assertLessEqual(len(resp.context['available_missions']), 6)

    def test_08_only_open_missions(self):
        """Seules les missions ouvertes sont affichées"""
        # Créer une mission terminée
        mission_terminee = make_mission(
            self.client_user,
            title='Mission Terminée',
            budget=100000,
            status='terminee'
        )
        
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        
        mission_ids = [m.id for m in resp.context['available_missions']]
        self.assertNotIn(mission_terminee.id, mission_ids)

    def test_09_default_sort_is_relevant(self):
        """Le tri par défaut est 'relevant'"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        
        self.assertEqual(resp.context['current_sort'], 'relevant')

    def test_10_context_has_all_required_data(self):
        """Le contexte contient toutes les données nécessaires"""
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        
        # Vérifier les clés importantes
        self.assertIn('available_missions', resp.context)
        self.assertIn('current_sort', resp.context)
        self.assertIn('wallet', resp.context)
        self.assertIn('quota_proposals', resp.context)
        self.assertIn('profile_completeness', resp.context)
