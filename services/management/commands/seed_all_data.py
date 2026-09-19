"""
Commande Django : seed_all_data
Usage : python manage.py seed_all_data [--flush] [--users N]

Peuple toute la base de données avec des données réalistes
sans aucun fichier externe (fixture, CSV, JSON...).
"""

import random
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User, ProviderProfile, ClientProfile
from services.models import (
    Category, SubCategory, Competence, Quartier, Region,
    ServiceRequest, Proposal, Review, ClientReview,
    Conversation, Message, Notification, ActivityLog,
    Delivery, Report, IssueReport, ServiceOffer,
    SupportTicket, SupportMessage, SubscriptionPlan, Subscription,
    Transaction, Wallet, ensure_default_subscription_plans,
)

# ─────────────────────────────────────────────────────────────────────────────
# DONNÉES DE RÉFÉRENCE
# ─────────────────────────────────────────────────────────────────────────────

CATEGORIES_DATA = {
    'Développement Web': [
        'Frontend', 'Backend', 'Fullstack', 'WordPress', 'CMS',
    ],
    'Développement & IT': [
        'Développement Web Fullstack', 'Applications Mobiles', 'Sites Web',
        'E-commerce', 'Logiciels SaaS', 'Cybersécurité', 'Blockchain',
        'API & Intégrations', 'DevOps & Cloud',
    ],
    'Développement Mobile': [
        'Applications Android', 'Applications iOS', 'Flutter',
        'React Native', 'Applications hybrides',
    ],
    'Développement Logiciel': [
        'Applications de gestion', 'Logiciels métiers', 'ERP (Odoo, Sage)',
        'Automatisation des processus', 'Systèmes embarqués',
    ],
    'Cybersécurité': [
        "Audit & Test d'intrusion (Pentest)", 'Sécurité des systèmes & réseaux',
        'Analyse des menaces (Forensic)', 'Sensibilisation & Formation sécurité',
    ],
    'Base de données': [
        'Administration (DBA)', 'Modélisation & Conception',
        'SQL / NoSQL', 'Optimisation & Performance', 'Migration de données',
    ],
    'Data & Intelligence Artificielle': [
        'Data Analysis', 'Data Science', 'Machine Learning / Deep Learning',
        'Business Intelligence (Power BI, Tableau)', 'Chatbots & IA générative',
    ],
    'Business & Conseil IT': [
        'Conseil IT', 'Support Technique', 'CRM/ERP',
        'Maintenance Informatique', 'Formation IT',
    ],
    'Support & Maintenance Informatique': [
        'Support Helpdesk', 'Maintenance du parc informatique',
        'Installation & Configuration', 'Dépannage à distance',
    ],
    'UI/UX Design': [
        "Design d'interfaces (UI)", 'Expérience utilisateur (UX)',
        'Prototypage (Figma)', 'Design System',
    ],
    'Designer Graphique': [
        'Logo & Identité visuelle', 'Charte graphique & Branding',
        'Illustration numérique', 'Flyers, affiches & supports print',
        'Motion Design & Animation', 'Packaging & PLV',
    ],
    'Réseau Informatique': [
        'Administration Réseau', 'Télécoms', 'Sécurité Réseau',
    ],
    'Cloud & DevOps': [
        'Docker', 'Kubernetes', 'CI/CD', 'AWS/Azure/GCP',
    ],
}

COMPETENCES_DATA = [
    ('Python', 'developpement_tech'), ('Django', 'developpement_tech'),
    ('React', 'developpement_tech'), ('Vue.js', 'developpement_tech'),
    ('Node.js', 'developpement_tech'), ('Flutter', 'developpement_tech'),
    ('React Native', 'developpement_tech'), ('DevOps', 'developpement_tech'),
    ('Docker', 'developpement_tech'), ('Kubernetes', 'developpement_tech'),
    ('AWS', 'developpement_tech'), ('PostgreSQL', 'developpement_tech'),
    ('MongoDB', 'developpement_tech'), ('Blockchain', 'developpement_tech'),
    ('Cybersécurité', 'securite'), ('Penetration Testing', 'securite'),
    ('Data Science', 'data_ia'), ('Machine Learning', 'data_ia'),
    ('TensorFlow', 'data_ia'), ('Tableau', 'data_ia'),
    ('CRM (Salesforce/Odoo)', 'business_support'), ('ERP (SAP/Odoo)', 'business_support'),
    ('Help Desk / Support', 'business_support'), ('Maintenance Informatique', 'business_support'),
    ('Consulting IT', 'business_support'),
]

REGIONS_DATA = [
    ('Bamako', 'ML-BKO'), ('Kayes', 'ML-KAY'), ('Koulikoro', 'ML-KOU'),
    ('Sikasso', 'ML-SIK'), ('Ségou', 'ML-SEG'), ('Mopti', 'ML-MOP'),
    ('Tombouctou', 'ML-TOM'), ('Gao', 'ML-GAO'), ('Kidal', 'ML-KID'),
    ('Taoudénit', 'ML-TAO'), ('Ménaka', 'ML-MEN'),
]

QUARTIERS_DATA = {
    'commune_1': ['Banconi', 'Djélibougou', 'Doumanzana', 'Sikoroni', 'Korofina Nord'],
    'commune_2': ['Bozola', 'Hippodrome', 'Médina Coura', 'Niaréla', 'Zone industrielle'],
    'commune_3': ['Badalabougou', 'Hamdallaye', 'Koulouba', 'Magnambougou', 'Point G'],
    'commune_4': ['Lafiabougou', 'Niamakoro', 'Sabalibougou', 'Sébenikoro', 'Taliko'],
    'commune_5': ['Badialan', 'Banankabougou', 'Kalabancoro', 'Sogonafing', 'Yirimadjo'],
    'commune_6': ['Faladié', 'Missira', 'Samanko', 'Sénou', 'Sokorodji'],
}

# Le plan gratuit (canonique : « Gratuit », 30 jours, messagerie incluse) est
# créé par ensure_default_subscription_plans() — définir ici un second plan à
# 0 FCFA créerait un doublon ambigu à l'attribution. Seuls les écarts de prix
# premium/business de la démo sont gérés par ce seed.
SUBSCRIPTION_PLANS = [
    {
        'name': 'Premium',
        'price_fcfa': 10000,
        'duration_days': 30,
        'max_proposals_per_month': 10,
        'max_requests_per_month': -1,
        'max_service_offers_per_month': 15,
        'has_messaging': True,
        'has_real_time_notifications': True,
        'is_featured': True,
    },
    {
        'name': 'Business',
        'price_fcfa': 25000,
        'duration_days': 30,
        'max_proposals_per_month': -1,
        'max_requests_per_month': -1,
        'max_service_offers_per_month': -1,
        'has_messaging': True,
        'has_real_time_notifications': True,
        'is_featured': True,
    },
]

# Prénoms et noms maliens réalistes
PRENOMS_HOMMES = [
    'Moussa', 'Ibrahim', 'Amadou', 'Seydou', 'Boubacar',
    'Mamadou', 'Oumar', 'Abdoulaye', 'Bakary', 'Cheick',
    'Souleymane', 'Modibo', 'Adama', 'Fousseyni', 'Drissa',
]
PRENOMS_FEMMES = [
    'Fatoumata', 'Aminata', 'Mariam', 'Kadiatou', 'Salimata',
    'Aissata', 'Hawa', 'Oumou', 'Djeneba', 'Rokia',
    'Bintou', 'Nana', 'Diarra', 'Coumba', 'Saran',
]
NOMS_FAMILLE = [
    'Coulibaly', 'Diarra', 'Traoré', 'Koné', 'Keita',
    'Sanogo', 'Cissé', 'Sidibé', 'Sissoko', 'Dembélé',
    'Kouyaté', 'Bathily', 'Camara', 'Diabaté', 'Touré',
    'Diallo', 'Bah', 'Barry', 'Kourouma', 'Doumbia',
]

TITRES_PRESTATAIRES = [
    'Développeur Full Stack', 'Ingénieur DevOps', 'Expert Cybersécurité',
    'Designer UI/UX', 'Data Scientist', 'Développeur Mobile Flutter',
    'Consultant SEO', 'Community Manager', 'Graphiste Créatif',
    'Chef de Projet IT', 'Développeur React', 'Architecte Cloud',
    'Expert Blockchain', 'Consultant Marketing Digital', 'Rédacteur Web',
]

TITRES_MISSIONS = [
    'Développement d\'une application mobile e-commerce',
    'Création d\'un site web vitrine pour PME',
    'Mise en place d\'une infrastructure DevOps',
    'Conception UI/UX d\'une plateforme SaaS',
    'Audit de sécurité et tests d\'intrusion',
    'Développement d\'une API REST avec Django',
    'Création de logo et identité visuelle',
    'Community management réseaux sociaux',
    'Analyse de données et dashboards BI',
    'Rédaction de contenus SEO optimisés',
    'Migration de serveurs vers le cloud AWS',
    'Développement d\'un chatbot IA',
    'Formation en développement web',
    'Gestion de campagnes Google Ads',
    'Développement d\'une solution CRM sur mesure',
    'Intégration d\'un système de paiement mobile money',
    'Création d\'une boutique Shopify personnalisée',
    'Développement d\'un tableau de bord analytique',
    'Mise en place d\'un système ERP',
    'Développement d\'une application de gestion RH',
]

DESCRIPTIONS_MISSIONS = [
    "Nous recherchons un développeur expérimenté pour créer une application complète. "
    "Le projet comprend le backend API, le frontend et l'intégration des paiements mobile money. "
    "Une expérience avec les technologies modernes est requise.",

    "Notre entreprise a besoin d'un expert pour moderniser notre infrastructure technique. "
    "Le candidat idéal maîtrise les outils DevOps et a une expérience prouvée en automatisation. "
    "Le travail peut se faire à distance.",

    "Nous cherchons un designer talentueux pour repenser l'expérience utilisateur de notre produit. "
    "Vous travaillerez en étroite collaboration avec notre équipe de développement. "
    "Maîtrise du design UI/UX indispensable.",

    "Projet de refonte complète de notre site web. Nous voulons une interface moderne, "
    "responsive et performante. Le prestataire devra assurer aussi le référencement SEO. "
    "Délai serré, budget négociable.",

    "Nous avons besoin d'un expert en sécurité informatique pour auditer nos systèmes "
    "et identifier les vulnérabilités. Un rapport détaillé et des recommandations sont attendus.",
]

MESSAGES_PROPOSITION = [
    "Bonjour ! Je suis très intéressé par votre projet. Avec mes {exp} ans d'expérience "
    "dans ce domaine, je suis certain de pouvoir vous livrer un travail de qualité dans les délais. "
    "Je vous propose mes services pour {price} FCFA.",

    "Après lecture attentive de votre demande, je vous propose ma candidature. "
    "J'ai réalisé plus de {missions} projets similaires avec succès. "
    "Mon approche est méthodique et orientée résultats.",

    "Votre projet m'intéresse particulièrement car il correspond à mon cœur de métier. "
    "Je dispose de toutes les compétences requises et peux commencer immédiatement. "
    "Contactez-moi pour discuter des détails.",
]

COMMENTAIRES_AVIS = [
    "Excellent travail ! Le prestataire a livré dans les délais et la qualité est au rendez-vous.",
    "Très professionnel, communication impeccable tout au long du projet.",
    "Travail de qualité mais quelques retards dans la livraison.",
    "Prestataire réactif et compétent. Je recommande vivement ses services.",
    "Bonne expérience globale. Le résultat final répond bien à nos attentes.",
    "Très satisfait du travail fourni. Prestataire sérieux et à l'écoute.",
    "Collaboration agréable. Quelques ajustements ont été nécessaires mais résultat final bon.",
    "Excellent prestataire ! Dépasse les attentes, force de proposition.",
]

MESSAGES_CONVERSATION = [
    "Bonjour, j'ai quelques questions concernant votre demande.",
    "Pouvez-vous me donner plus de détails sur le cahier des charges ?",
    "Je peux commencer le projet dès cette semaine.",
    "Voici mes premières maquettes pour validation.",
    "Avez-vous des retours sur les livrables envoyés ?",
    "Le projet avance bien, je ferai un point complet demain.",
    "J'ai besoin de clarifications sur certains points techniques.",
    "Tout est prêt, je vous envoie les fichiers finaux.",
    "Merci pour votre confiance, ce fut un plaisir de travailler avec vous !",
    "Pouvez-vous vérifier l'accès au serveur de staging ?",
]


class Command(BaseCommand):
    help = (
        "Peuple toute la base de données avec des données réalistes "
        "sans fichiers externes. Options : --flush, --users N"
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--flush',
            action='store_true',
            help='Vide les tables avant de peupler (ATTENTION : supprime tout !)',
        )
        parser.add_argument(
            '--users',
            type=int,
            default=20,
            help='Nombre d\'utilisateurs à créer (défaut : 20)',
        )

    # ─────────────────────────────────────────────────────────────────────
    def handle(self, *args, **options):
        self.stdout.write(self.style.HTTP_INFO('=' * 60))
        self.stdout.write(self.style.HTTP_INFO('   SEED ALL DATA -- Linker Mali Platform'))
        self.stdout.write(self.style.HTTP_INFO('=' * 60))

        if options['flush']:
            self._flush_data()

        nb_users = options['users']

        # Étape 1 – Données de référence
        self._seed_regions()
        self._seed_quartiers()
        self._seed_competences()
        self._seed_categories()
        self._seed_subscription_plans()

        # Étape 2 – Utilisateurs
        self._seed_admin()
        clients = self._seed_clients(nb_users // 2)
        providers = self._seed_providers(nb_users // 2)

        # Étape 3 – Contenu métier
        missions = self._seed_missions(clients, providers)
        self._seed_proposals(providers, missions)
        self._seed_completed_missions(clients, providers, missions)
        self._seed_conversations(clients, providers, missions)
        self._seed_notifications(clients + providers)
        self._seed_service_offers(providers)
        self._seed_support_tickets(clients + providers, missions)
        self._seed_reports(clients, providers)
        self._seed_activity_logs(clients + providers)

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write(self.style.SUCCESS('[OK] Peuplement termine avec succes !'))
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write('   Admin       : admin@linker.ml  /  admin1234')
        self.stdout.write(f'   Clients     : {len(clients)} crees')
        self.stdout.write(f'   Prestataires: {len(providers)} crees')
        self.stdout.write(f'   Missions    : {len(missions)} creees')
        self.stdout.write('')

    # ─────────────────────────────────────────────────────────────────────
    # UTILITAIRES
    # ─────────────────────────────────────────────────────────────────────

    def _ok(self, msg):
        self.stdout.write('  ' + self.style.SUCCESS(f'[OK] {msg}'))

    def _skip(self, msg):
        self.stdout.write('  ' + self.style.WARNING(f'[--] {msg}'))

    def _random_name(self):
        genre = random.choice(['m', 'f'])
        prenom = random.choice(PRENOMS_HOMMES if genre == 'm' else PRENOMS_FEMMES)
        nom = random.choice(NOMS_FAMILLE)
        return prenom, nom

    def _random_past(self, days_max=365):
        return timezone.now() - timedelta(days=random.randint(1, days_max))

    # ─────────────────────────────────────────────────────────────────────
    # FLUSH
    # ─────────────────────────────────────────────────────────────────────

    def _flush_data(self):
        self.stdout.write(self.style.WARNING('\n[!] Suppression des donnees existantes...'))
        models_to_flush = [
            SupportMessage, SupportTicket, Report, IssueReport,
            ActivityLog, Notification, Message, Conversation,
            ClientReview, Review, Delivery,
            Proposal, ServiceRequest, ServiceOffer,
            Subscription, Transaction, Wallet,
            ProviderProfile, ClientProfile,
        ]
        for model in models_to_flush:
            count, _ = model.objects.all().delete()
            if count:
                self.stdout.write(f'   Supprimé {count} {model.__name__}')
        User.objects.filter(is_superuser=False).delete()
        self._ok('Donnees utilisateurs supprimees')

    # ─────────────────────────────────────────────────────────────────────
    # DONNÉES DE RÉFÉRENCE
    # ─────────────────────────────────────────────────────────────────────

    def _seed_regions(self):
        self.stdout.write('\n[1/9] Régions du Mali...')
        count = 0
        for nom, code in REGIONS_DATA:
            _, created = Region.objects.get_or_create(nom=nom, defaults={'code': code})
            if created:
                count += 1
        self._ok(f'{count} régions créées (total : {Region.objects.count()})')

    def _seed_quartiers(self):
        self.stdout.write('\n[2/9] Quartiers de Bamako...')
        count = 0
        for commune, noms in QUARTIERS_DATA.items():
            for nom in noms:
                _, created = Quartier.objects.get_or_create(
                    nom=nom, commune=commune
                )
                if created:
                    count += 1
        self._ok(f'{count} quartiers créés (total : {Quartier.objects.count()})')

    def _seed_competences(self):
        self.stdout.write('\n[3/9] Compétences...')
        count = 0
        for nom, categorie in COMPETENCES_DATA:
            _, created = Competence.objects.get_or_create(
                nom=nom, categorie=categorie,
                defaults={'icone': 'fa-solid fa-code', 'description': f'Expert en {nom}'}
            )
            if created:
                count += 1
        self._ok(f'{count} compétences créées (total : {Competence.objects.count()})')

    def _seed_categories(self):
        self.stdout.write('\n[4/9] Catégories & sous-catégories...')
        count_cat, count_sub = 0, 0
        for cat_name, subcats in CATEGORIES_DATA.items():
            cat, created = Category.objects.get_or_create(
                name=cat_name,
                defaults={'description': f'Services de {cat_name}'}
            )
            if created:
                count_cat += 1
            for sub_name in subcats:
                _, created = SubCategory.objects.get_or_create(category=cat, name=sub_name)
                if created:
                    count_sub += 1
        self._ok(f'{count_cat} catégories, {count_sub} sous-catégories créées')

    def _seed_subscription_plans(self):
        self.stdout.write('\n[5/9] Plans d\'abonnement...')
        # Source de vérité unique : plans de base (dont le gratuit canonique)
        # + fusion des doublons à 0 FCFA hérités d'anciens seeds.
        ensure_default_subscription_plans()
        for plan_data in SUBSCRIPTION_PLANS:
            SubscriptionPlan.objects.update_or_create(
                name=plan_data['name'],
                defaults={k: v for k, v in plan_data.items() if k != 'name'}
            )
        self._ok(f'Plans en place (total : {SubscriptionPlan.objects.count()})')

    # ─────────────────────────────────────────────────────────────────────
    # UTILISATEURS
    # ─────────────────────────────────────────────────────────────────────

    def _seed_admin(self):
        self.stdout.write('\n[6/9] Compte administrateur...')
        admin, created = User.objects.get_or_create(
            email='admin@linker.ml',
            defaults={
                'username': 'admin_linker',
                'first_name': 'Admin',
                'last_name': 'Linker',
                'role': User.Role.ADMIN,
                'is_staff': True,
                'is_superuser': True,
                'is_active': True,
                'email_verified': True,
                'is_verified_profile': True,
                'password': make_password('admin1234'),
            }
        )
        if created:
            self._ok('Compte admin créé : admin@linker.ml / admin1234')
        else:
            self._skip('Compte admin déjà existant')
        return admin

    def _seed_clients(self, n):
        self.stdout.write(f'\n[7/9] {n} clients...')
        clients = []
        quartiers = list(Quartier.objects.all())
        regions = list(Region.objects.all())
        plans = list(SubscriptionPlan.objects.all())

        for i in range(1, n + 1):
            prenom, nom = self._random_name()
            username = f'client_{prenom.lower()}_{i}'
            email = f'{username}@example.ml'

            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    'username': username,
                    'first_name': prenom,
                    'last_name': nom,
                    'role': User.Role.CLIENT,
                    'phone_number': f'+2236{random.randint(10000000, 99999999)}',
                    'city': 'Bamako',
                    'country': 'Mali',
                    'is_active': True,
                    'email_verified': True,
                    'is_verified_profile': False,  # Les clients doivent faire une demande de vérification
                    'password': make_password('password123'),
                    'bio': 'Client actif sur la plateforme Linker Mali.',
                }
            )
            if created:
                # Profil client
                quartier = random.choice(quartiers) if quartiers else None
                region = random.choice(regions) if regions else None
                ClientProfile.objects.get_or_create(
                    user=user,
                    defaults={
                        'budget_avg': random.choice([50000, 100000, 200000, 500000]),
                        'quartier': quartier,
                        'region_obj': region,
                    }
                )
                # Wallet
                Wallet.objects.get_or_create(
                    user=user,
                    defaults={'balance': random.randint(0, 500000)}
                )
                # Abonnement aléatoire
                plan = random.choice(plans)
                Subscription.objects.create(
                    user=user,
                    plan=plan,
                    end_date=timezone.now() + timedelta(days=plan.duration_days),
                    is_active=True,
                )
                clients.append(user)

        self._ok(f'{len(clients)} clients créés')
        return clients or list(User.objects.filter(role=User.Role.CLIENT)[:n])

    def _seed_providers(self, n):
        self.stdout.write(f'\n[8/9] {n} prestataires...')
        providers = []
        quartiers = list(Quartier.objects.all())
        regions = list(Region.objects.all())
        competences = list(Competence.objects.all())
        plans = list(SubscriptionPlan.objects.all())

        for i in range(1, n + 1):
            prenom, nom = self._random_name()
            username = f'prestataire_{prenom.lower()}_{i}'
            email = f'{username}@example.ml'

            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    'username': username,
                    'first_name': prenom,
                    'last_name': nom,
                    'role': User.Role.PRESTATAIRE,
                    'phone_number': f'+2236{random.randint(10000000, 99999999)}',
                    'city': 'Bamako',
                    'country': 'Mali',
                    'is_active': True,
                    'email_verified': True,
                    'is_verified_profile': False,  # Les prestataires doivent faire une demande de vérification
                    'password': make_password('password123'),
                    'bio': f'{random.choice(TITRES_PRESTATAIRES)} passionné basé à Bamako. '
                           f'Disponible pour vos projets.',
                }
            )
            if created:
                quartier = random.choice(quartiers) if quartiers else None
                region = random.choice(regions) if regions else None
                competences_user = random.sample(competences, min(random.randint(2, 5), len(competences)))
                comp_principale = random.choice(competences_user) if competences_user else None
                exp_years = random.randint(1, 15)

                # Le profil est déjà créé par le signal lors de la création du User.
                # On le récupère et on le peuple avec les données seed.
                profile, _ = ProviderProfile.objects.get_or_create(user=user)
                profile.title = random.choice(TITRES_PRESTATAIRES)
                profile.competence_principale = comp_principale
                profile.niveau_competence = random.choice(['debutant', 'intermediaire', 'confirme', 'expert'])
                profile.experience_years = exp_years
                profile.flat_rate_fcfa = random.choice([50000, 75000, 100000, 150000, 200000, 500000])
                profile.quartier = quartier
                profile.region_obj = region
                profile.localisation_type = 'bamako'
                profile.disponibilite = random.choice(['immediate', '3jours', '1semaine', 'devis'])
                profile.horaires_preferes = random.choice(['matin', 'apresmidi', 'soir', 'journee', '247'])
                profile.categorie_experience = (
                    'junior' if exp_years <= 2
                    else 'intermediaire' if exp_years <= 5
                    else 'senior' if exp_years <= 10
                    else 'expert'
                )
                profile.nombre_missions_realisees = random.randint(0, 50)
                profile.taux_succes = round(random.uniform(70, 100), 1)
                profile.temps_reponse_moyen = random.randint(1, 48)
                profile.reputation_score = round(random.uniform(3.0, 5.0), 2)
                profile.completed_missions = random.randint(0, 30)
                profile.total_earned_fcfa = random.randint(0, 5000000)
                profile.save()
                profile.competences.set(competences_user)

                # Wallet
                Wallet.objects.get_or_create(
                    user=user,
                    defaults={'balance': random.randint(0, 1000000)}
                )
                # Abonnement
                plan = random.choices(plans, weights=[3, 2, 1])[0]
                Subscription.objects.create(
                    user=user,
                    plan=plan,
                    end_date=timezone.now() + timedelta(days=plan.duration_days),
                    is_active=True,
                )
                providers.append(user)

        self._ok(f'{len(providers)} prestataires créés')
        return providers or list(User.objects.filter(role=User.Role.PRESTATAIRE)[:n])

    # ─────────────────────────────────────────────────────────────────────
    # MISSIONS
    # ─────────────────────────────────────────────────────────────────────

    def _seed_missions(self, clients, providers):
        self.stdout.write('\n[9/9] Missions, propositions, avis...')
        categories = list(Category.objects.all())
        subcategories = list(SubCategory.objects.all())
        competences = list(Competence.objects.all())
        quartiers = list(Quartier.objects.all())
        regions = list(Region.objects.all())
        missions = []

        nb_missions = max(len(clients) * 2, 10)
        statuses = ['ouverte', 'ouverte', 'ouverte', 'en_cours', 'en_cours', 'terminee', 'annulee']

        for i in range(nb_missions):
            client = random.choice(clients)
            cat = random.choice(categories) if categories else None
            sub = random.choice([s for s in subcategories if s.category == cat]) if cat and subcategories else None
            status = random.choice(statuses)
            budget = random.choice([50000, 75000, 100000, 150000, 200000, 300000, 500000, 750000, 1000000])
            deadline_days = random.randint(7, 90)
            comps = random.sample(competences, min(random.randint(1, 3), len(competences)))

            mission = ServiceRequest.objects.create(
                client=client,
                title=random.choice(TITRES_MISSIONS),
                description=random.choice(DESCRIPTIONS_MISSIONS),
                category=cat,
                subcategory=sub,
                budget_fcfa=budget,
                status=status,
                deadline=(timezone.now() + timedelta(days=deadline_days)).date(),
                city='Bamako',
                region_obj=random.choice(regions) if regions else None,
                quartier_mission=random.choice(quartiers) if quartiers else None,
                country='Mali',
                is_active=status != 'annulee',
                payment_status='pending' if status in ['ouverte', 'annulee'] else
                               'escrow' if status == 'en_cours' else
                               'paid' if status == 'terminee' else 'pending',
                completed_at=timezone.now() - timedelta(days=random.randint(1, 30))
                             if status == 'terminee' else None,
            )
            mission.competences_requises.set(comps)
            missions.append(mission)

        self._ok(f'{len(missions)} missions créées')
        return missions

    # ─────────────────────────────────────────────────────────────────────
    # PROPOSITIONS
    # ─────────────────────────────────────────────────────────────────────

    def _seed_proposals(self, providers, missions):
        open_missions = [m for m in missions if m.status in ['ouverte', 'en_cours']]
        count = 0
        used = set()

        for mission in open_missions:
            nb_props = random.randint(1, min(4, len(providers)))
            candidats = random.sample(providers, nb_props)
            for provider in candidats:
                key = (provider.id, mission.id)
                if key in used:
                    continue
                used.add(key)

                exp = getattr(getattr(provider, 'provider_profile', None), 'experience_years', 3)
                msg_template = random.choice(MESSAGES_PROPOSITION)
                msg = msg_template.format(
                    exp=exp,
                    price=f"{random.randint(40, 95) * (mission.budget_fcfa // 100):,}",
                    missions=random.randint(5, 30),
                )

                status = 'pending'
                if mission.status == 'en_cours':
                    status = random.choice(['accepted', 'rejected', 'pending'])

                Proposal.objects.get_or_create(
                    provider=provider,
                    service_request=mission,
                    defaults={
                        'price_fcfa': int(mission.budget_fcfa * random.uniform(0.7, 1.2)),
                        'message': msg,
                        'delivery_days': random.randint(3, 60),
                        'status': status,
                    }
                )
                count += 1

        self._ok(f'{count} propositions créées')

    # ─────────────────────────────────────────────────────────────────────
    # MISSIONS TERMINÉES + AVIS + FACTURES
    # ─────────────────────────────────────────────────────────────────────

    def _seed_completed_missions(self, clients, providers, missions):
        completed = [m for m in missions if m.status == 'terminee']
        review_count = 0
        used_review = set()
        used_client_review = set()

        for mission in completed:
            provider = random.choice(providers)

            # Avis client → prestataire
            key = (mission.client.id, provider.id, mission.id)
            if key not in used_review:
                used_review.add(key)
                try:
                    Review.objects.get_or_create(
                        client=mission.client,
                        provider=provider,
                        service_request=mission,
                        defaults={
                            'rating': random.randint(3, 5),
                            'comment': random.choice(COMMENTAIRES_AVIS),
                            'is_verified': True,
                            'is_public': True,
                        }
                    )
                    review_count += 1
                except Exception:
                    pass

            # Avis prestataire → client
            key2 = (provider.id, mission.client.id, mission.id)
            if key2 not in used_client_review:
                used_client_review.add(key2)
                try:
                    ClientReview.objects.get_or_create(
                        provider=provider,
                        client=mission.client,
                        service_request=mission,
                        defaults={
                            'rating': random.randint(3, 5),
                            'comment': random.choice(COMMENTAIRES_AVIS),
                            'clarity_rating': random.randint(3, 5),
                            'communication_rating': random.randint(3, 5),
                            'is_public': True,
                        }
                    )
                except Exception:
                    pass

        self._ok(f'{review_count} avis créés')

    # ─────────────────────────────────────────────────────────────────────
    # CONVERSATIONS & MESSAGES
    # ─────────────────────────────────────────────────────────────────────

    def _seed_conversations(self, clients, providers, missions):
        count_conv = count_msg = 0
        used = set()

        pairs = [(random.choice(clients), random.choice(providers)) for _ in range(min(15, len(clients) * len(providers)))]

        for client, provider in pairs:
            if client.id == provider.id:
                continue
            key = (client.id, provider.id)
            if key in used:
                continue
            used.add(key)

            mission = random.choice(missions) if random.random() > 0.3 else None

            try:
                conv, created = Conversation.objects.get_or_create(
                    client=client,
                    provider=provider,
                    service_request=mission,
                    defaults={'is_active': True}
                )
                if created:
                    count_conv += 1

                nb_messages = random.randint(3, 10)
                for j in range(nb_messages):
                    sender = client if j % 2 == 0 else provider
                    Message.objects.create(
                        conversation=conv,
                        sender=sender,
                        content=random.choice(MESSAGES_CONVERSATION),
                        is_read=random.random() > 0.3,
                    )
                    count_msg += 1
            except Exception:
                pass

        self._ok(f'{count_conv} conversations, {count_msg} messages créés')

    # ─────────────────────────────────────────────────────────────────────
    # NOTIFICATIONS
    # ─────────────────────────────────────────────────────────────────────

    def _seed_notifications(self, users):
        types = [
            ('nouvelle_proposition', 'Nouvelle proposition', 'Un prestataire a soumis une offre pour votre mission.'),
            ('proposition_acceptee', 'Proposition acceptée', 'Votre proposition a été acceptée ! Vous pouvez commencer.'),
            ('message_recu', 'Nouveau message', 'Vous avez reçu un nouveau message.'),
            ('fin_mission', 'Mission terminée', 'La mission a été marquée comme terminée.'),
            ('facture_payee', 'Paiement reçu', 'Le paiement a été effectué avec succès.'),
            ('profil_verifie', 'Profil vérifié', 'Votre profil a été vérifié par notre équipe.'),
            ('nouvelle_mission_correspondante', 'Nouvelle mission', 'Une mission correspond à vos compétences.'),
        ]
        count = 0
        for user in random.sample(users, min(len(users), 15)):
            for _ in range(random.randint(2, 6)):
                ntype, title, message = random.choice(types)
                Notification.objects.create(
                    user=user,
                    type=ntype,
                    title=title,
                    message=message,
                    is_read=random.random() > 0.5,
                )
                count += 1
        self._ok(f'{count} notifications créées')

    # ─────────────────────────────────────────────────────────────────────
    # OFFRES DE SERVICE
    # ─────────────────────────────────────────────────────────────────────

    def _seed_service_offers(self, providers):
        categories = list(Category.objects.all())
        count = 0
        offres = [
            'Création site web vitrine', 'Application mobile iOS/Android',
            'Design logo professionnel', 'Audit SEO complet',
            'Formation développement web', 'Gestion réseaux sociaux',
            'Rédaction articles de blog', 'Conseil en stratégie digitale',
        ]
        for provider in random.sample(providers, min(len(providers), 8)):
            nb = random.randint(1, 3)
            for _ in range(nb):
                ServiceOffer.objects.create(
                    provider=provider,
                    title=random.choice(offres),
                    description='Service de qualité professionnelle, livraison dans les délais convenus.',
                    category=random.choice(categories) if categories else None,
                    price_fcfa=random.choice([25000, 50000, 75000, 100000, 150000]),
                    delivery_days=random.randint(3, 30),
                    is_active=True,
                )
                count += 1
        self._ok(f'{count} offres de service créées')

    # ─────────────────────────────────────────────────────────────────────
    # TICKETS DE SUPPORT
    # ─────────────────────────────────────────────────────────────────────

    def _seed_support_tickets(self, users, missions):
        count = 0
        sujets = [
            'Problème de connexion à mon compte',
            'Paiement non crédité',
            'Comment publier une mission ?',
            'Litige avec un prestataire',
            'Modification de mon profil impossible',
            'Question sur les abonnements',
        ]
        cats = ['technique', 'facturation', 'compte', 'general', 'autre']
        statuses = ['nouveau', 'en_cours', 'resolu', 'ferme']

        for _ in range(min(10, len(users))):
            user = random.choice(users)
            status = random.choice(statuses)
            ticket = SupportTicket.objects.create(
                user=user,
                category=random.choice(cats),
                subject=random.choice(sujets),
                status=status,
                priority=random.choice(['faible', 'moyen', 'eleve', 'urgent']),
                service_request=random.choice(missions) if random.random() > 0.5 else None,
                resolved_at=timezone.now() if status in ['resolu', 'ferme'] else None,
            )
            # Message initial
            SupportMessage.objects.create(
                ticket=ticket,
                sender=user,
                message='Bonjour, j\'ai besoin d\'aide concernant : ' + ticket.subject,
                is_admin_reply=False,
            )
            count += 1

        self._ok(f'{count} tickets de support créés')

    # ─────────────────────────────────────────────────────────────────────
    # SIGNALEMENTS
    # ─────────────────────────────────────────────────────────────────────

    def _seed_reports(self, clients, providers):
        count = 0
        reasons = ['spam', 'fraud', 'inappropriate', 'harassment', 'fake_review', 'other']
        descriptions = [
            'Cet utilisateur ne répond jamais aux messages.',
            'Contenu inapproprié dans le profil.',
            'Faux avis sur sa prestation.',
            'Demande de paiement hors plateforme.',
        ]
        for _ in range(5):
            reporter = random.choice(clients)
            reported = random.choice(providers)
            if reporter.id != reported.id:
                Report.objects.create(
                    reporter=reporter,
                    reported_user=reported,
                    reason=random.choice(reasons),
                    description=random.choice(descriptions),
                    status='resolu' if random.random() > 0.7 else 'en_attente',
                )
                count += 1
        self._ok(f'{count} signalements créés')

    # ─────────────────────────────────────────────────────────────────────
    # LOGS D'ACTIVITÉ
    # ─────────────────────────────────────────────────────────────────────

    def _seed_activity_logs(self, users):
        count = 0
        actions = [
            ('login', 'Connexion réussie depuis Bamako'),
            ('profile_update', 'Mise à jour du profil'),
            ('mission_created', 'Nouvelle mission publiée'),
            ('proposal_sent', 'Proposition envoyée'),
            ('payment_made', 'Paiement effectué via mobile money'),
            ('message_sent', 'Message envoyé dans une conversation'),
        ]
        for user in random.sample(users, min(len(users), 10)):
            for _ in range(random.randint(1, 4)):
                action, desc = random.choice(actions)
                ActivityLog.objects.create(
                    user=user,
                    action=action,
                    description=desc,
                    ip_address=f'197.{random.randint(1,255)}.{random.randint(1,255)}.{random.randint(1,255)}',
                )
                count += 1
        self._ok(f'{count} logs d\'activité créés')
