"""
Commande de démonstration : crée (idempotemment) une mission et un
profil prestataire dont la correspondance atteint exactement 100/100
de pertinence, afin d'illustrer le badge « Match parfait ».

    python manage.py demo_match_parfait

Comptes : demo_perfect_client (client) / demo_perfect_pro (prestataire),
mot de passe commun « password123 » (données de démonstration).

Configuration visée (total exactement 100, sans bonus) :
    - Mission : 2 compétences requises (Python, Django), aucune exigence
      d'expérience, localisée à Bamako (commune III, Hamdallaye).
    - Prestataire : maîtrise les 2 compétences (45 pts), même région ET
      même quartier (25 pts), aucune expérience exigée (20 pts), taux de
      succès 100 % (10 pts).

Les statistiques du prestataire sont dérivées (update_provider_stats)
à partir d'un historique réel — mission passée terminée + avis 5★ —
de sorte que les deux indicateurs affichés soient cohérents :
    - reputation_score = 5,0/5  (moyenne des avis clients, Review.rating)
    - taux_succes      = 100 %  (missions terminées / missions clôturées)

Ne pas confondre ces deux champs : reputation_score note la qualité
perçue (étoiles), taux_succes mesure la fiabilité opérationnelle.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import ProviderProfile
from services.models import (
    Competence, Proposal, Quartier, Region, Review, ServiceRequest,
)
from services.utils import update_provider_stats

User = get_user_model()

DEMO_PASSWORD = 'password123'
CLIENT_USERNAME = 'demo_perfect_client'
PRO_USERNAME = 'demo_perfect_pro'


class Command(BaseCommand):
    help = (
        "Crée une mission et un prestataire de démonstration dont la "
        "pertinence calculée vaut exactement 100/100 (badge Match parfait)."
    )

    def handle(self, *args, **options):
        # --- Compétences (issues du catalogue prédéfini) ---
        comp_python, _ = Competence.objects.get_or_create(
            nom='Python', categorie='developpement_tech',
            defaults={'icone': 'fa-solid fa-code'},
        )
        comp_django, _ = Competence.objects.get_or_create(
            nom='Django', categorie='developpement_tech',
            defaults={'icone': 'fa-solid fa-code'},
        )

        # --- Localisation : Bamako / Hamdallaye ---
        region_bamako, _ = Region.objects.get_or_create(
            nom='Bamako', defaults={'code': 'BKO'},
        )
        quartier, _ = Quartier.objects.get_or_create(
            nom='Hamdallaye', commune='commune_3',
        )

        # --- Client ---
        client, created = User.objects.get_or_create(
            username=CLIENT_USERNAME,
            defaults={
                'email': f'{CLIENT_USERNAME}@example.ml',
                'role': User.Role.CLIENT,
                'first_name': 'Fatoumata',
                'last_name': 'Dembélé',
            },
        )
        if created:
            client.set_password(DEMO_PASSWORD)
            client.save()

        # --- Prestataire parfait ---
        pro, created = User.objects.get_or_create(
            username=PRO_USERNAME,
            defaults={
                'email': f'{PRO_USERNAME}@example.ml',
                'role': User.Role.PRESTATAIRE,
                'first_name': 'Ibrahim',
                'last_name': 'Traoré',
            },
        )
        if created:
            pro.set_password(DEMO_PASSWORD)
            pro.save()

        profile, _ = ProviderProfile.objects.get_or_create(user=pro)
        profile.title = 'Développeur Python/Django Senior'
        profile.region_obj = region_bamako
        profile.quartier = quartier
        profile.experience_years = 8
        profile.flat_rate_fcfa = 450000
        profile.save()
        profile.competences.set([comp_python, comp_django])

        # --- Mission de démonstration ---
        request, created = ServiceRequest.objects.get_or_create(
            client=client,
            title='Développement d une plateforme de gestion scolaire (Django)',
            defaults={
                'description': (
                    'Mission de démonstration : conception et développement '
                    'd une application Django de gestion scolaire '
                    '(inscriptions, notes, emplois du temps).'
                ),
                'budget_fcfa': 750000,
                'experience_years_required': 0,
                'region_obj': region_bamako,
                'quartier_mission': quartier,
                'status': 'ouverte',
            },
        )
        request.competences_requises.set([comp_python, comp_django])

        # --- Proposition du prestataire (support du badge) ---
        proposal, created = Proposal.objects.get_or_create(
            provider=pro,
            service_request=request,
            defaults={
                'price_fcfa': 750000,
                'delivery_days': 21,
                'message': (
                    "Bonjour ! Développeur Python/Django senior basé à "
                    "Hamdallaye, je maîtrise précisément votre besoin : "
                    "plateforme de gestion scolaire avec inscriptions, notes "
                    "et emplois du temps. Disponible immédiatement, livraison "
                    "en 3 semaines avec points d'avancement hebdomadaires."
                ),
            },
        )

        # --- Historique : mission terminée + avis 5★ ---
        # Alimente les statistiques réelles du prestataire :
        #   - avis 5★            → reputation_score = 5,0 (qualité perçue)
        #   - mission terminée   → taux_succes = 100 % (fiabilité)
        past_request, _ = ServiceRequest.objects.get_or_create(
            client=client,
            title='Refonte du site vitrine de l école (Django)',
            defaults={
                'description': (
                    'Mission historique de démonstration : refonte du site '
                    'vitrine de l école avec Django, livrée puis payée.'
                ),
                'budget_fcfa': 400000,
                'experience_years_required': 0,
                'region_obj': region_bamako,
                'quartier_mission': quartier,
                'status': ServiceRequest.Status.COMPLETED,
            },
        )
        past_request.competences_requises.set([comp_python, comp_django])
        # Antidate la mission pour un historique crédible (~3 mois).
        ServiceRequest.objects.filter(pk=past_request.pk).update(
            created_at=timezone.now() - timedelta(days=90),
        )

        Proposal.objects.get_or_create(
            provider=pro,
            service_request=past_request,
            defaults={
                'price_fcfa': 400000,
                'delivery_days': 14,
                'message': (
                    "Bonjour, je propose mes services pour la refonte du "
                    "site vitrine : Django, design responsive et hébergement "
                    "inclus. Livraison en deux semaines."
                ),
                'status': Proposal.Status.ACCEPTED,
            },
        )

        Review.objects.get_or_create(
            service_request=past_request,
            defaults={
                'client': client,
                'provider': pro,
                'rating': 5,
                'comment': (
                    'Livraison conforme et dans les délais, code propre et '
                    'documenté, communication excellente. Je recommande !'
                ),
            },
        )

        # --- Statistiques dérivées, comme en production ---
        update_provider_stats(pro)
        profile.refresh_from_db()

        # --- Contrôles : score exactement 100 + stats cohérentes ---
        from services.client_views import calculate_pertinence_score
        score = calculate_pertinence_score(request, profile)
        if score != 100:
            self.stderr.write(
                self.style.ERROR(
                    f'Score inattendu : {score}/100 (45+25+20+10 attendu). '
                    'Vérifier calculate_pertinence_score.'
                )
            )
            raise SystemExit(1)

        stats_ok = (
            abs((profile.taux_succes or 0.0) - 100.0) < 0.01
            and abs((profile.reputation_score or 0.0) - 5.0) < 0.01
        )
        if not stats_ok:
            self.stderr.write(
                self.style.ERROR(
                    f'Statistiques incohérentes : taux_succes='
                    f'{profile.taux_succes} %, reputation_score='
                    f'{profile.reputation_score}/5 (attendu : 100 %, 5,0).'
                )
            )
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            f'Démo prête — score vérifié : {score}/100 (Match parfait).\n'
            f'  Client       : {CLIENT_USERNAME} / {DEMO_PASSWORD}\n'
            f'  Prestataire  : {PRO_USERNAME} / {DEMO_PASSWORD}\n'
            f'  Mission id   : {request.id} — {request.title}\n'
            f'  Proposition  : #{proposal.id} ({"créée" if created else "existante"})\n'
            f'  Réputation   : {profile.reputation_score}/5 (étoiles) — '
            f'{profile.taux_succes} % de succès\n'
            f'  Page badges  : /services/client/request/{request.id}/proposals/'
        ))
