"""
Tests unitaires de l'algorithme de scoring de pertinence.

`calculate_pertinence_score` (services/client_views.py) attribue à chaque
proposition un score sur 100 mesurant l'adéquation entre une demande de
service et le profil du prestataire candidat :

    - Compétences requises ........ 45 pts
    - Localisation ................ 25 pts (même région 15 pts, même
                                     quartier 10 pts, 15 pts neutres si
                                     une donnée de localisation manque)
    - Expérience .................. 20 pts (pleins si >= au requis,
                                     sinon proportionnels)
    - Réputation (taux de succès) . 10 pts (plancher garanti de 5 pts)

Les pondérations totalisent exactement 100 points : le score brut est
déjà sur l'échelle 0-100 et la fonction se contente d'arrondir à
l'entier le plus proche puis de borner défensivement dans [0, 100]
(`min(100, max(0, round(score)))`).

Ces tests couvrent chaque critère isolément (les autres critères étant
placés dans une configuration connue), les cas limites (profil absent,
données manquantes), l'absence d'effet de la compétence principale, le
candidat parfait à 100 exact, ainsi qu'un balayage exhaustif garantissant
qu'aucune combinaison de critères ne produit un score retourné hors de
l'intervalle [0, 100].
"""
from django.test import TestCase

from accounts.models import ProviderProfile, User
from services.client_views import calculate_pertinence_score
from services.models import Competence, Quartier, Region, ServiceRequest


class PertinenceScoreTestMixin:
    """Fabriques communes : demande de service et profil prestataire."""

    def setUp(self):
        self.client_user = User.objects.create_user(
            username='client_score',
            email='client_score@test.local',
        )
        self.provider_user = User.objects.create_user(
            username='provider_score',
            email='provider_score@test.local',
        )

    def _request(self, **kwargs):
        """Demande de service aux valeurs par défaut les plus neutres."""
        return ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission de test',
            **kwargs
        )

    def _profile(self, **kwargs):
        """Profil prestataire aux valeurs par défaut les plus neutres."""
        return ProviderProfile.objects.create(user=self.provider_user, **kwargs)

    @staticmethod
    def _competence(nom):
        return Competence.objects.create(nom=nom, categorie='developpement_tech')

    @staticmethod
    def _regions():
        """Deux régions distinctes (Bamako vs Sikasso)."""
        r1 = Region.objects.create(nom='Bamako', code='BKO')
        r2 = Region.objects.create(nom='Sikasso', code='SKS')
        return r1, r2

    @staticmethod
    def _quartiers():
        """Deux quartiers distincts de Bamako."""
        q1 = Quartier.objects.create(nom='Hamdallaye', commune='commune_3')
        q2 = Quartier.objects.create(nom='Badalabougou', commune='commune_3')
        return q1, q2


class ProfilInexistantTest(PertinenceScoreTestMixin, TestCase):
    """Cas limite : profil absent ou données manquantes."""

    def test_profil_absent_score_zero(self):
        request = self._request()
        self.assertEqual(calculate_pertinence_score(request, None), 0)

    def test_profil_et_demande_vides(self):
        """Configuration entièrement vide : 45 (sans compétences
        requises) + 15 (localisation neutre) + 20 (sans expérience
        requise) + 5 (plancher réputation) = 85."""
        score = calculate_pertinence_score(self._request(), self._profile())
        self.assertEqual(score, 85)


class CritereCompetencesTest(PertinenceScoreTestMixin, TestCase):
    """Critère 1 — Compétences [45 pts].

    Les autres critères sont neutralisés : régions différentes (0 pt),
    aucune expérience requise (20 pts), taux de succès nul (5 pts).
    Score attendu = compétences + 25.
    """

    def _request_with_regions_diff(self, **kwargs):
        r1, r2 = self._regions()
        return self._request(region_obj=r1, **kwargs), r2

    def test_toutes_competences_requises_maitrisees(self):
        c1, c2, c3 = self._competence('Python'), self._competence('Django'), self._competence('React')
        request, r2 = self._request_with_regions_diff()
        request.competences_requises.set([c1, c2, c3])
        profile = self._profile(region_obj=r2)
        profile.competences.set([c1, c2, c3])
        # 45 + 0 + 20 + 5 = 70
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_competences_partielles_proportionnelles(self):
        c1, c2, c3 = self._competence('Python'), self._competence('Django'), self._competence('React')
        request, r2 = self._request_with_regions_diff()
        request.competences_requises.set([c1, c2, c3])
        profile = self._profile(region_obj=r2)
        profile.competences.set([c1, c2])
        # (2/3)*45 = 30 → 30 + 0 + 20 + 5 = 55
        self.assertEqual(calculate_pertinence_score(request, profile), 55)

    def test_aucune_competence_commune(self):
        c1, c2 = self._competence('Python'), self._competence('Comptabilité')
        request, r2 = self._request_with_regions_diff()
        request.competences_requises.set([c1])
        profile = self._profile(region_obj=r2)
        profile.competences.set([c2])
        # 0 + 0 + 20 + 5 = 25
        self.assertEqual(calculate_pertinence_score(request, profile), 25)

    def test_aucune_competence_requise_score_plein(self):
        """Aucune exigence ⇒ le critère n'exclut personne : 45 pts pleins."""
        c1, c2 = self._competence('Python'), self._competence('Django')
        request, r2 = self._request_with_regions_diff()
        profile = self._profile(region_obj=r2)
        profile.competences.set([c1, c2])
        # 45 + 0 + 20 + 5 = 70
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_competence_principale_sans_effet(self):
        """La compétence principale n'influence plus le score : deux
        profils identiques, l'un avec principale requise, l'autre sans,
        obtiennent exactement le même score."""
        c1, c2 = self._competence('Python'), self._competence('Django')
        request, r2 = self._request_with_regions_diff()
        request.competences_requises.set([c1, c2])

        profile_avec = self._profile(region_obj=r2, competence_principale=c1)
        profile_avec.competences.set([c1])
        other_user = User.objects.create_user(
            username='provider_score2',
            email='provider_score2@test.local',
        )
        profile_sans = ProviderProfile.objects.create(user=other_user, region_obj=r2)
        profile_sans.competences.set([c1])

        score_avec = calculate_pertinence_score(request, profile_avec)
        score_sans = calculate_pertinence_score(request, profile_sans)
        self.assertEqual(score_avec, score_sans)
        # (1/2)*45 = 22.5 → 22.5 + 0 + 20 + 5 = 47.5 → round(47.5) = 48
        # (arrondi bancaire de Python : 47.5 → 48 car 48 est pair)
        self.assertEqual(score_avec, 48)


class CritereLocalisationTest(PertinenceScoreTestMixin, TestCase):
    """Critère 2 — Localisation [25 pts].

    Les autres critères sont neutralisés : aucune compétence requise
    (45 pts), aucune expérience requise (20 pts), taux nul (5 pts).
    Score attendu = localisation + 70.
    """

    def test_meme_region_15_points(self):
        r1, _ = self._regions()
        request = self._request(region_obj=r1)
        profile = self._profile(region_obj=r1)
        # 45 + 15 + 20 + 5 = 85
        self.assertEqual(calculate_pertinence_score(request, profile), 85)

    def test_meme_region_meme_quartier_25_points(self):
        r1, _ = self._regions()
        q1, _ = self._quartiers()
        request = self._request(region_obj=r1, quartier_mission=q1)
        profile = self._profile(region_obj=r1, quartier=q1)
        # 45 + 25 + 20 + 5 = 95
        self.assertEqual(calculate_pertinence_score(request, profile), 95)

    def test_meme_region_quartiers_differents(self):
        r1, _ = self._regions()
        q1, q2 = self._quartiers()
        request = self._request(region_obj=r1, quartier_mission=q1)
        profile = self._profile(region_obj=r1, quartier=q2)
        # le bonus quartier exige une égalité stricte : 45 + 15 + 20 + 5 = 85
        self.assertEqual(calculate_pertinence_score(request, profile), 85)

    def test_quartier_profil_manquant(self):
        r1, _ = self._regions()
        q1, _ = self._quartiers()
        request = self._request(region_obj=r1, quartier_mission=q1)
        profile = self._profile(region_obj=r1)  # quartier null
        self.assertEqual(calculate_pertinence_score(request, profile), 85)

    def test_regions_differentes_0_point(self):
        r1, r2 = self._regions()
        request = self._request(region_obj=r1)
        profile = self._profile(region_obj=r2)
        # 45 + 0 + 20 + 5 = 70
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_region_manquante_cote_demande_points_neutres(self):
        """Comportement documenté : si une seule des deux localisations
        manque, le critère attribue les 15 pts « neutres » au lieu de 0."""
        _, r2 = self._regions()
        request = self._request()  # region_obj null
        profile = self._profile(region_obj=r2)
        self.assertEqual(calculate_pertinence_score(request, profile), 85)

    def test_region_manquante_cote_profil_points_neutres(self):
        r1, _ = self._regions()
        request = self._request(region_obj=r1)
        profile = self._profile()  # region_obj null
        self.assertEqual(calculate_pertinence_score(request, profile), 85)


class CritereExperienceTest(PertinenceScoreTestMixin, TestCase):
    """Critère 3 — Expérience [20 pts].

    Les autres critères sont neutralisés : aucune compétence requise
    (45 pts), régions différentes (0 pt), taux nul (5 pts).
    Score attendu = expérience + 50.
    """

    def _config(self, req_exp, prov_exp):
        r1, r2 = self._regions()
        request = self._request(region_obj=r1, experience_years_required=req_exp)
        profile = self._profile(region_obj=r2, experience_years=prov_exp)
        return request, profile

    def test_experience_suffisante_20_points(self):
        request, profile = self._config(req_exp=5, prov_exp=8)
        # 45 + 0 + 20 + 5 = 70
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_experience_exactement_requise_20_points(self):
        request, profile = self._config(req_exp=5, prov_exp=5)
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_experience_partielle_proportionnelle(self):
        request, profile = self._config(req_exp=10, prov_exp=5)
        # (5/10)*20 = 10 → 45 + 0 + 10 + 5 = 60
        self.assertEqual(calculate_pertinence_score(request, profile), 60)

    def test_experience_profil_nulle_avec_exigence(self):
        request, profile = self._config(req_exp=3, prov_exp=0)
        # 0 → 45 + 0 + 0 + 5 = 50
        self.assertEqual(calculate_pertinence_score(request, profile), 50)

    def test_aucune_experience_requise_20_points(self):
        request, profile = self._config(req_exp=0, prov_exp=0)
        self.assertEqual(calculate_pertinence_score(request, profile), 70)


class CritereReputationTest(PertinenceScoreTestMixin, TestCase):
    """Critère 4 — Réputation / taux de succès [10 pts, plancher 5 pts].

    Les autres critères sont neutralisés : aucune compétence requise
    (45 pts), régions différentes (0 pt), aucune expérience requise
    (20 pts). Score attendu = réputation + 65.
    """

    def _config(self, taux_succes):
        r1, r2 = self._regions()
        request = self._request(region_obj=r1)
        profile = self._profile(region_obj=r2, taux_succes=taux_succes)
        return request, profile

    def test_taux_succes_maximal_10_points(self):
        request, profile = self._config(100.0)
        # 45 + 0 + 20 + 10 = 75
        self.assertEqual(calculate_pertinence_score(request, profile), 75)

    def test_taux_succes_proportionnel(self):
        request, profile = self._config(80.0)
        # (80/100)*10 = 8 → 45 + 0 + 20 + 8 = 73
        self.assertEqual(calculate_pertinence_score(request, profile), 73)

    def test_taux_succes_faible_plancher_5_points(self):
        """max(5, ...) joue comme plancher : 20 % de succès donne
        2 pts « proportionnels » mais 5 pts sont garantis."""
        request, profile = self._config(20.0)
        # 45 + 0 + 20 + 5 = 70
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_taux_succes_nul_plancher_5_points(self):
        request, profile = self._config(0.0)
        self.assertEqual(calculate_pertinence_score(request, profile), 70)

    def test_taux_succes_inconnu_repli_zero(self):
        """`profile.taux_succes or 0.0` : valeur manquante ⇒ plancher 5 pts."""
        request, profile = self._config(0.0)
        profile.taux_succes = None  # simulation en mémoire
        self.assertEqual(calculate_pertinence_score(request, profile), 70)


class BornageScoreTest(PertinenceScoreTestMixin, TestCase):
    """Les pondérations totalisent exactement 100 : le candidat parfait
    obtient 100 sans normalisation, et le bornage défensif garantit
    l'appartenance à [0, 100]."""

    def test_candidat_parfait_score_100_exact(self):
        """Configuration maximale : compétences pleines (45), même région
        et même quartier (25), expérience pleines (20), taux de succès
        100 % (10) ⇒ 100 exactement."""
        c1, c2 = self._competence('Python'), self._competence('Django')
        r1, _ = self._regions()
        q1, _ = self._quartiers()
        request = self._request(
            region_obj=r1, quartier_mission=q1, experience_years_required=0,
        )
        request.competences_requises.set([c1, c2])
        profile = self._profile(
            region_obj=r1, quartier=q1, taux_succes=100.0,
        )
        profile.competences.set([c1, c2])
        self.assertEqual(calculate_pertinence_score(request, profile), 100)

    def test_score_toujours_entier_arrondi(self):
        """Les contributions fractionnaires sont arrondies à l'entier le
        plus proche : 15 (compétences 1/3) + 0 + 6.67 (expérience 1/3 de
        3 ans requis) + 5 = 26.67 → round(26.67) = 27."""
        c1, c2, c3 = (
            self._competence('Python'),
            self._competence('Django'),
            self._competence('React'),
        )
        r1, r2 = self._regions()
        request = self._request(
            region_obj=r1, experience_years_required=3,
        )
        request.competences_requises.set([c1, c2, c3])
        profile = self._profile(region_obj=r2, experience_years=1)
        profile.competences.set([c1])
        score = calculate_pertinence_score(request, profile)
        self.assertIsInstance(score, int)
        self.assertEqual(score, 27)


class _FakeManager:
    """Sousstitut de manager M2M : expose uniquement .all()."""

    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)


class _StubRequest:
    """Objet minimal présentant l'interface de ServiceRequest utilisée
    par calculate_pertinence_score (aucun accès base de données)."""

    def __init__(self, competences, region, quartier, exp):
        self.competences_requises = _FakeManager(competences)
        self.region_obj = region
        self.quartier_mission = quartier
        self.experience_years_required = exp


class _StubProfile:
    """Objet minimal présentant l'interface de ProviderProfile utilisée
    par calculate_pertinence_score (aucun accès base de données)."""

    def __init__(self, competences, principale, region, quartier, exp, taux):
        self.competences = _FakeManager(competences)
        self.competence_principale = principale
        self.region_obj = region
        self.quartier = quartier
        self.experience_years = exp
        self.taux_succes = taux


class BalayageBornesScoreTest(TestCase):
    """Balayage exhaustif des combinaisons de critères : le score
    retourné doit toujours rester dans l'intervalle [0, 100].

    Utilise des objets factices (stubs) plutôt que la base : le balayage
    couvre plus de 10 000 combinaisons sans coût de persistance, et
    n'exerce que l'interface réellement consommée par la fonction.
    """

    # (expérience requise, expérience du prestataire)
    EXPERIENCE_PAIRS = [
        (0, 0), (0, 12),          # aucune exigence → 20 pts
        (1, 0), (1, 1),           # nulle / exacte
        (2, 1), (3, 2),           # partielles
        (5, 5), (10, 3), (5, 10), # limite et dépassement
    ]

    def test_aucun_score_hors_bornes_sur_toutes_combinaisons(self):
        competences_pool = [object() for _ in range(4)]
        region_a, region_b = object(), object()
        quartier_a = object()

        count = 0
        for n_req in range(0, 5):                      # 0 à 4 compétences requises
            for n_match in range(0, n_req + 1):        # 0 à n_req maîtrisées
                for loc in ('diff', 'region', 'quartier', 'manquante'):
                    for req_exp, prov_exp in self.EXPERIENCE_PAIRS:
                        for taux in range(0, 101, 5):  # 21 valeurs, plancher inclus
                            req_comps = competences_pool[:n_req]
                            prov_comps = req_comps[:n_match]

                            if loc == 'diff':
                                s_region, p_region, s_q, p_q = region_a, region_b, None, None
                            elif loc == 'region':
                                s_region, p_region, s_q, p_q = region_a, region_a, None, None
                            elif loc == 'quartier':
                                s_region, p_region, s_q, p_q = region_a, region_a, quartier_a, quartier_a
                            else:  # manquante : une seule localisation renseignée
                                s_region, p_region, s_q, p_q = None, region_a, None, None

                            request = _StubRequest(req_comps, s_region, s_q, req_exp)
                            profile = _StubProfile(prov_comps, None, p_region, p_q, prov_exp, taux)

                            score = calculate_pertinence_score(request, profile)
                            self.assertIsInstance(
                                score, int,
                                f"Score non entier pour req={n_req}, match={n_match}, "
                                f"loc={loc}, exp=({req_exp},{prov_exp}), taux={taux}"
                            )
                            self.assertGreaterEqual(
                                score, 0,
                                f"Score négatif : req={n_req}, match={n_match}, "
                                f"loc={loc}, exp=({req_exp},{prov_exp}), taux={taux}"
                            )
                            self.assertLessEqual(
                                score, 100,
                                f"Score > 100 : req={n_req}, match={n_match}, "
                                f"loc={loc}, exp=({req_exp},{prov_exp}), taux={taux}"
                            )
                            count += 1
        # Garde-fou : le balayage doit avoir réellement tourné.
        self.assertGreater(count, 10000)

    def test_candidat_parfait_atteint_exactement_100(self):
        """Dans le balayage, la combinaison maximale (4/4 compétences,
        même quartier, expérience couverte, taux 100 %) donne
        45 + 25 + 20 + 10 = 100 exactement."""
        comps = [object() for _ in range(4)]
        region = object()
        quartier = object()
        request = _StubRequest(comps, region, quartier, 0)
        profile = _StubProfile(comps, None, region, quartier, 12, 100.0)
        self.assertEqual(calculate_pertinence_score(request, profile), 100)
