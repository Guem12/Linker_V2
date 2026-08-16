# -*- coding: utf-8 -*-
"""
Commande Django : seed_experts
Usage : python manage.py seed_experts [--count 1200]

Crée (jusqu'à) N profils de prestataires « experts IT » réalistes selon le
contexte malien :
  - prénoms et noms issus des principales ethnies du Mali (Bambara, Peul,
    Soninké, Songhaï, Dogon, Touareg, Sonrhaï, Sarakolé, Malinké...) ;
  - répartition pondérée sur les 11+ régions administratives, avec les villes
    principales et les quartiers de Bamako ;
  - métiers IT, compétences, tarifs en FCFA, téléphones +223, abonnements,
    portefeuilles et offres de service.

La commande est idempotente : elle ne crée que les profils manquants
(identifiés par e-mail) pour atteindre le total demandé.
"""

import random
from datetime import date, timedelta

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import ClientProfile, Education, Experience, ProviderProfile, User
from services.models import (
    Category,
    ClientReview,
    Competence,
    Invoice,
    PortfolioItem,
    Proposal,
    Quartier,
    Region,
    Review,
    ServiceOffer,
    ServiceRequest,
    Subscription,
    SubscriptionPlan,
    Wallet,
    ensure_default_subscription_plans,
)

# ─────────────────────────────────────────────────────────────────────────────
# PRÉNOMS & NOMS MALIENS (multi-ethnies)
# ─────────────────────────────────────────────────────────────────────────────

PRENOMS_HOMMES = [
    # Bambara / Mandingue / Malinké
    'Moussa', 'Mamadou', 'Sékou', 'Bakary', 'Demba', 'Makan', 'Zoumana',
    'Namory', 'Balla', 'Tiemoko', 'Gaoussou', 'Yacouba', 'Mamourou',
    'Lassana', 'Drissa', 'Souleymane', 'Adama', 'Fousseyni', 'Modibo',
    'Salif', 'Sidi', 'Karamoko', 'Naman', 'Brehima', 'Harouna', 'Karim',
    'Sidiki', 'Kassoum', 'Mandiou', 'Kélétigui', 'Djigui', 'Niankoro',
    # Peul / Fulani
    'Amadou', 'Oumar', 'Ibrahim', 'Abdoulaye', 'Mahamadou', 'Alassane',
    'Ibrahima', 'Tierno', 'Hamidou', 'Boubacar', 'Soumaïla', 'Ousmane',
    'Thierno', 'Alpha', 'Abdoul', 'Bocary', 'Mamadou', 'Samba', 'Mody',
    # Soninké / Sarakolé
    'Fadiala', 'Djibril', 'Hady', 'Cheick', 'Seydou', 'Moussa', 'Bakary',
    'Galy', 'Ansoumane', 'Fodé', 'Mansour', 'Lamine', 'Kader',
    # Songhaï
    'Alhousseini', 'Mahamane', 'Bourema', 'Abdrahamane', 'Moulaye',
    'Youssouf', 'Aboubacar', 'Issa', 'Mahmoud', 'Baba',
    # Dogon
    'Arouna', 'Amadou', 'Bamoussa', 'Dolo', 'Gangaly', 'Noumou',
    # Touareg / Arabo-berbère
    'Mohamed', 'Ag Mohamed', 'Ag Alhassane', 'Ag Attaher', 'El Moctar',
    'Ould Sidi', 'Maouloud', 'Intalla', 'Bey', 'Khalil',
]

PRENOMS_FEMMES = [
    # Bambara / Mandingue / Malinké
    'Fatoumata', 'Aminata', 'Mariam', 'Kadiatou', 'Salimata', 'Aissata',
    'Hawa', 'Oumou', 'Djeneba', 'Rokia', 'Bintou', 'Nana', 'Diarra',
    'Coumba', 'Saran', 'Assitan', 'Fanta', 'Sitan', 'Adiaratou',
    'Korotoumou', 'Awa', 'Kadidia', 'Safiatou', 'Maimouna', 'Doussou',
    'Sokona', 'Dianké', 'Makadji', 'Kankou', 'Djenaba', 'Mama',
    # Peul / Fulani
    'Ramatoulaye', 'Balkissa', 'Halima', 'Mariama', 'Aicha', 'Fatim',
    'Bineta', 'Sokhna', 'Khady', 'Fily', 'Yacine', 'Adama', 'Astou',
    'Nafissa', 'Hadja', 'Kadé',
    # Soninké / Sarakolé
    'Nassira', 'Astan', 'Mariata', 'Aminta', 'Sira', 'Sata',
    # Songhaï
    'Mariam', 'Awa', 'Hawa', 'Oumou', 'Djeneba', 'Zara', 'Fadimata',
    # Dogon / Touareg
    'Astan', 'Takout', 'Tidjani', 'Almaha', 'Salma',
]

NOMS_FAMILLE = [
    # Bambara / Mandingue
    'Coulibaly', 'Diarra', 'Traoré', 'Koné', 'Keita', 'Sanogo', 'Cissé',
    'Sidibé', 'Sissoko', 'Dembélé', 'Kouyaté', 'Diabaté', 'Touré',
    'Doumbia', 'Togo', 'Sacko', 'Sangaré', 'Diakité', 'Fofana', 'Tangara',
    'Berthé', 'Samaké', 'Niaré', 'Dabo', 'Kamissoko', 'Somé', 'Guindo',
    'Cissoko', 'Sylla', 'Kaba', 'Mara', 'Konaté', 'Tounkara', 'Kanté',
    'Simpara', 'Diawara', 'Doucoure', 'Bamba', 'Kone', 'Dembele',
    # Peul / Fulani
    'Diallo', 'Bah', 'Barry', 'Kourouma', 'Sow', 'Baldé', 'Bâ', 'Sidibe',
    'Ba', 'Dia', 'Ndiaye', 'Diop', 'Fall', 'Gassama', 'Tamba',
    # Soninké / Sarakolé
    'Bathily', 'Camara', 'Soumaré', 'Kaba', 'Sakho', 'Sagna', 'Diaw',
    # Songhaï
    'Maïga', 'Dicko', 'Cissé', 'Touré', 'Ag', 'Moussa', 'Sidi',
    # Dogon
    'Dolo', 'Tembely', 'Guindo', 'Amadou', 'Bamoussa', 'Noumou',
    # Touareg / Arabo-berbère
    'Ag Mohamed', 'Ag Alhassane', 'Ag Attaher', 'Haïdara', 'Haidara',
    'El Moctar', 'Ould', 'Walett', 'Kounta', 'Intalla',
]

# ─────────────────────────────────────────────────────────────────────────────
# GÉOGRAPHIE DU MALI
# ─────────────────────────────────────────────────────────────────────────────

# Région -> (poids de répartition, [villes principales])
REGIONS_DATA = {
    'Bamako': (55, []),
    'Koulikoro': (9, ['Koulikoro', 'Kati', 'Banamba', 'Nara', 'Dioïla', 'Kangaba', 'Kolokani']),
    'Sikasso': (8, ['Sikasso', 'Koutiala', 'Bougouni', 'Yorosso', 'Kolondiéba', 'Kadiolo', 'Niena']),
    'Ségou': (8, ['Ségou', 'San', 'Niono', 'Markala', 'Tominian', 'Bla', 'Barouéli']),
    'Kayes': (7, ['Kayes', 'Nioro du Sahel', 'Kita', 'Bafoulabé', 'Yélimané', 'Kéniéba', 'Diéma']),
    'Mopti': (5, ['Mopti', 'Bandiagara', 'Djenné', 'Koro', 'Douentza', 'Bankass', 'Ténenkou']),
    'Gao': (3, ['Gao', 'Bourem', 'Ansongo']),
    'Tombouctou': (2, ['Tombouctou', 'Goundam', 'Diré', 'Gourma-Rharous', 'Niafunké']),
    'Nioro du Sahel': (1, ['Nioro du Sahel', 'Diéma', 'Troungoumbé']),
    'Kita': (1, ['Kita', 'Séféto', 'Bamafélé']),
    'Dioïla': (1, ['Dioïla', 'Banco', 'N\'Dlondougou']),
    'Kidal': (0.7, ['Kidal', 'Tessalit', 'Aguelhok']),
    'Ménaka': (0.6, ['Ménaka', 'Andéramboukane', 'Inékar']),
    'Taoudénit': (0.5, ['Taoudénit', 'Araouane', 'Al-Ourche']),
}

# ─────────────────────────────────────────────────────────────────────────────
# MÉTIERS IT & COMPÉTENCES
# ─────────────────────────────────────────────────────────────────────────────

# (titre, catégorie, [compétences], tarif min FCFA, tarif max FCFA)
PROFESSIONS = [
    ('Développeur Full Stack', 'Développement & IT', ['Développement Web', 'Base de Données (SQL/NoSQL)'], 75000, 300000),
    ('Développeur Back-End', 'Développement & IT', ['Développement Web', 'Base de Données (SQL/NoSQL)'], 75000, 250000),
    ('Développeur Front-End', 'Développement & IT', ['Développement Web'], 50000, 200000),
    ('Développeur Mobile Flutter', 'Développement & IT', ['Applications Mobiles', 'Développement Web'], 75000, 350000),
    ('Développeur Mobile React Native', 'Développement & IT', ['Applications Mobiles'], 75000, 300000),
    ('Développeur Web & E-commerce', 'Développement & IT', ['Développement Web', 'E-commerce'], 50000, 250000),
    ('Développeur E-commerce', 'Développement & IT', ['E-commerce', 'Développement Web'], 50000, 250000),
    ('Ingénieur DevOps', 'Développement & IT', ['DevOps', 'Cloud Computing (AWS/Azure/GCP)'], 100000, 400000),
    ('Architecte Cloud', 'Développement & IT', ['Cloud Computing (AWS/Azure/GCP)', 'DevOps'], 150000, 500000),
    ('Expert Cybersécurité', 'Développement & IT', ['Cybersécurité', 'Réseaux et Télécoms'], 100000, 450000),
    ('Pentester / Audit Sécurité', 'Développement & IT', ['Cybersécurité'], 100000, 400000),
    ('Administrateur Réseaux & Télécoms', 'Développement & IT', ['Réseaux et Télécoms', 'Maintenance Informatique'], 75000, 250000),
    ('Technicien Maintenance Informatique', 'Développement & IT', ['Maintenance Informatique', 'Help Desk / Support'], 25000, 100000),
    ('Help Desk / Support IT', 'Développement & IT', ['Help Desk / Support', 'Maintenance Informatique'], 25000, 75000),
    ('Data Scientist', 'Développement & IT', ['Data Science', 'Machine Learning'], 150000, 500000),
    ('Analyste de Données / BI', 'Développement & IT', ['Data Science', 'Base de Données (SQL/NoSQL)'], 100000, 300000),
    ('Ingénieur Machine Learning', 'Développement & IT', ['Machine Learning', 'Data Science'], 150000, 500000),
    ('Expert Blockchain', 'Développement & IT', ['Blockchain', 'Développement Web'], 150000, 600000),
    ('Designer UI/UX', 'Design & Création', ['Design UI/UX', 'Design Graphique'], 50000, 200000),
    ('Graphiste / Identité Visuelle', 'Design & Création', ['Design Graphique', 'Design UI/UX'], 35000, 150000),
    ('Motion Designer / Vidéo', 'Design & Création', ['Vidéo Montage', 'Design Graphique'], 50000, 200000),
    ('Monteur Vidéo', 'Design & Création', ['Vidéo Montage', 'Photographie'], 35000, 150000),
    ('Photographe', 'Design & Création', ['Photographie'], 25000, 100000),
    ('Community Manager', 'Marketing & Vente', ['Community Management', 'Marketing Digital'], 35000, 150000),
    ('Consultant SEO', 'Marketing & Vente', ['Référencement SEO', 'Rédaction Web'], 50000, 200000),
    ('Consultant Marketing Digital', 'Marketing & Vente', ['Marketing Digital', 'Référencement SEO'], 75000, 250000),
    ('Rédacteur Web / Copywriter', 'Rédaction & Langues', ['Rédaction Web', 'Référencement SEO'], 25000, 100000),
    ('Traducteur Professionnel', 'Rédaction & Langues', ['Traduction', 'Rédaction Web'], 25000, 100000),
    ('Chef de Projet IT', 'Business & Conseil', ['Gestion de Projet', 'Consulting IT'], 100000, 350000),
    ('Consultant IT', 'Business & Conseil', ['Consulting IT', 'Gestion de Projet'], 100000, 350000),
    ('Comptable / Expert Finance', 'Business & Conseil', ['Comptabilité'], 50000, 200000),
    ('Expert CRM / Odoo', 'Business & Conseil', ['CRM (Salesforce/Odoo)', 'ERP (SAP/Odoo)'], 100000, 350000),
    ('Intégrateur ERP', 'Business & Conseil', ['ERP (SAP/Odoo)', 'CRM (Salesforce/Odoo)'], 100000, 350000),
    ('Assistant Virtuel', 'Business & Conseil', ['Assistance Virtuelle'], 25000, 75000),
    ('Formateur IT', 'Business & Conseil', ['Formation / Coaching', 'Développement Web'], 50000, 200000),
]

# Compétences supplémentaires à garantir (au-delà des prédéfinies)
COMPETENCES_EXTRA = [
    ('Python', 'developpement_tech'),
    ('Django', 'developpement_tech'),
    ('React', 'developpement_tech'),
    ('Node.js', 'developpement_tech'),
    ('Flutter', 'developpement_tech'),
    ('Data Science', 'data_ia'),
    ('Machine Learning', 'data_ia'),
    ('Tableau', 'data_ia'),
    ('Blockchain', 'developpement_tech'),
]

CATEGORIES_DATA = [
    'Développement & IT',
    'Design & Création',
    'Marketing & Vente',
    'Rédaction & Langues',
    'Business & Conseil',
]

OFFRES_PAR_CATEGORIE = {
    'Développement & IT': [
        'Création de site web professionnel',
        'Développement d\'application mobile',
        'Refonte et optimisation de plateforme',
        'Développement d\'API et intégrations',
        'Audit de sécurité informatique',
        'Mise en place d\'infrastructure cloud',
        'Maintenance et support informatique',
        'Développement de solution e-commerce',
        'Création de tableau de bord analytique',
        'Développement d\'application de gestion',
    ],
    'Design & Création': [
        'Création de logo et identité visuelle',
        'Design UI/UX d\'application',
        'Montage et captation vidéo',
        'Création de supports de communication',
        'Photographie professionnelle',
    ],
    'Marketing & Vente': [
        'Stratégie de marketing digital',
        'Community management des réseaux sociaux',
        'Référencement SEO de site web',
        'Campagnes publicitaires en ligne',
        'Stratégie de contenu',
    ],
    'Rédaction & Langues': [
        'Rédaction de contenu web SEO',
        'Traduction professionnelle',
        'Rédaction d\'articles de blog',
    ],
    'Business & Conseil': [
        'Accompagnement de gestion de projet',
        'Conseil en stratégie IT',
        'Gestion comptable et financière',
        'Formation aux outils numériques',
        'Implémentation CRM / ERP',
    ],
}

# ─────────────────────────────────────────────────────────────────────────────
# PARCOURS : EXPÉRIENCES, FORMATIONS, PORTFOLIO (contexte malien)
# ─────────────────────────────────────────────────────────────────────────────

# Postes par catégorie de métier (le premier = le plus récent, proche du métier)
EXPERIENCE_TITLES = {
    'Développement & IT': [
        'Développeur Web', 'Développeur Full Stack', 'Ingénieur Logiciel',
        'Lead Développeur', 'Consultant Technique', 'Administrateur Systèmes',
    ],
    'Design & Création': [
        'Graphiste', 'Designer UI/UX', 'Directeur Artistique',
        'Motion Designer', 'Photographe', 'Illustrateur',
    ],
    'Marketing & Vente': [
        'Chargé de Communication Digitale', 'Community Manager',
        'Consultant Marketing', 'Chef de Projet Digital', 'Growth Hacker',
    ],
    'Rédaction & Langues': [
        'Rédacteur Web', 'Copywriter', 'Traducteur',
        'Rédacteur en chef adjoint', 'Journaliste web',
    ],
    'Business & Conseil': [
        'Chef de Projet', 'Consultant', 'Analyste Financier',
        'Formateur', 'Responsable Comptable', 'Chargé d\'études',
    ],
}

# Employeurs : entreprises du Mali / régionales + institutions
ENTREPRISES = [
    'Orange Mali', 'Moov Africa Malitel', 'Ecobank Mali', 'BNDA', 'Bank of Africa Mali',
    'Coris Bank International', 'NSIA Banque Mali', 'EDM-SA', 'Sotelma', 'Aéroports du Mali',
    'Postes du Mali', 'ORTM', 'Comatex', 'Oryx Energies', 'TotalEnergies Mali',
    'Ciments de l\'Afrique (CIMAF)', 'Société Ciment du Mali (SCM)', 'BTP Sonatam',
    'Compagnie Malienne pour le Développement des Textiles (CMDT)', 'ATTM', 'Niger-Hydelec',
]
AGENCES_DIGITALES = [
    'Agence Digitale Bamako', 'Yiridigital Studio', 'Sanko Digital',
    'Afrikwity', 'MaliDev Agency', 'Bamanan Labs', 'Kene Digital',
    'Labasetu Consulting', 'Donia Innovation', 'Kayes Tech Hub',
]
ONG_INSTITUTIONS = [
    'UNICEF Mali', 'PNUD Mali', 'Oxfam Mali', 'GIZ Mali', 'USAID Mali',
    'Save the Children Mali', 'Croix-Rouge Malienne', 'Banque Mondiale (Bamako)',
    'Ministère de la Transition Numérique', 'AGETIC', 'AMRTP',
]

# Formations par catégorie de métier : (diplôme, établissements probables)
EDUCATION_DATA = {
    'Développement & IT': [
        ('Licence en Génie Informatique', ['ENI-ABT Bamako', 'FST (USTTB)', 'ESGIS Bamako']),
        ('Master en Génie Logiciel', ['ENI-ABT Bamako', 'UCAO-UUT Bamako']),
        ('Licence Informatique de Gestion', ['ISFOP', 'ISM Bamako', 'Sup\'Management']),
        ('Certification Développeur Web', ['Simplon.co Mali', 'Orange Digital Center Bamako']),
        ('Master en Informatique & Réseaux', ['FST (USTTB)', 'IPR/IFRA de Katibougou']),
    ],
    'Design & Création': [
        ('DSG Graphisme & Communication Visuelle', ['Institut National des Arts (INA)', 'ESGIS Bamako']),
        ('Licence Design Graphique', ['UCAO-UUT Bamako', 'Institut National des Arts (INA)']),
        ('Formation UI/UX Design', ['Orange Digital Center Bamako', 'CNAM Paris (à distance)']),
        ('Certificat Adobe Creative Suite', ['Simplon.co Mali', 'Cours en ligne certifiants']),
    ],
    'Marketing & Vente': [
        ('Licence Marketing & Communication', ['ISM Bamako', 'UCAO-UUT Bamako', 'Sup\'Management']),
        ('Master Communication Digitale', ['UCAO-UUT Bamako', 'ISM Bamako']),
        ('Certification Google Ads / Analytics', ['Google Digital Workshop', 'Cours en ligne']),
        ('Licence Gestion Commerciale', ['IAK (Institut Ahmed Baba)', 'FAST (USTTB)']),
    ],
    'Rédaction & Langues': [
        ('Licence Lettres Modernes', ['FLSL (USTTB)', 'UCAO-UUT Bamako']),
        ('Master Journalisme & Médias', ['FLSL (USTTB)', 'Institut de Journalisme (INJS)']),
        ('Certification Copywriting', ['Simplon.co Mali', 'Cours en ligne']),
        ('Licence Traduction (FR-EN-BM)', ['FLSL (USTTB)', 'Cours de langues']),
    ],
    'Business & Conseil': [
        ('Master Gestion de Projet', ['ISM Bamako', 'Sup\'Management', 'UCAO-UUT Bamako']),
        ('Licence Comptabilité & Finance', ['FAST (USTTB)', 'IPR/IFRA de Katibougou', 'CNAM Paris (à distance)']),
        ('MBA Management', ['ISM Bamako', 'UCAO-UUT Bamako']),
        ('DUT Gestion des Entreprises', ['IPR/IFRA de Katibougou', 'ESGIS Bamako']),
    ],
}
MENTIONS = ['', '', '', 'Très bien', 'Bien', 'Assez bien']

# Projets de portfolio par catégorie : (titre, description, tags)
PORTFOLIO_DATA = {
    'Développement & IT': [
        ('Application de gestion de stock pour une PME de Bamako',
         'Développement complet (backend API + interface web) pour la gestion des stocks, des commandes et de la facturation en FCFA.',
         'Python, Django, React, SQL'),
        ('Plateforme e-commerce de produits locaux',
         'Boutique en ligne avec paiement mobile money (Orange Money, Moov Money) intégré, tableau de bord vendeur et suivi des commandes.',
         'E-commerce, API, Mobile Money'),
        ('Application mobile de livraison à Bamako',
         'Application de commande et de suivi de livraison en temps réel, avec géolocalisation et notifications push.',
         'Flutter, Firebase, Geolocation'),
        ('Système de gestion des candidatures (ATS)',
         'Plateforme de recrutement avec CVthèque, filtres par compétence et entretiens planifiés.',
         'Django, PostgreSQL, Docker'),
        ('Portail de téléservices pour une collectivité',
         'Guichet numérique avec dépôt de dossiers, suivi en ligne et signature électronique.',
         'Web, Sécurité, UX'),
        ('Application de suivi de projets agricoles',
         'Outil de collecte et de visualisation de données terrain pour une ONG opérant au Mali.',
         'Data, Cartographie, Mobile'),
        ('Audit de sécurité d\'un système bancaire',
         'Test d\'intrusion et durcissement de l\'infrastructure, rapport de conformité et recommandations.',
         'Cybersécurité, Pentest'),
        ('Dashboard de pilotage pour une banque',
         'Tableau de bord BI consolidant les indicateurs financiers et l\'activité des agences.',
         'Data Science, BI, Tableau'),
    ],
    'Design & Création': [
        ('Identité visuelle complète d\'une marque de textile',
         'Logo, charte graphique, déclinaisons pour les réseaux sociaux et l\'emballage.',
         'Logo, Branding, Print'),
        ('Design UI/UX d\'application mobile bancaire',
         'Maquettes, prototype interactif et design system pour une application de mobile money.',
         'UI/UX, Prototype, Mobile'),
        ('Campagne de communication visuelle',
         'Création des visuels print et digitaux pour une campagne nationale de sensibilisation.',
         'Print, Digital, Direction Artistique'),
        ('Motion design pour une émission TV',
         'Habillage animé et génériques pour une émission diffusée sur l\'ORTM.',
         'Motion Design, After Effects'),
        ('Photographie produit pour une agence hôtelière',
         'Séries de clichés professionnels pour le site et les supports marketing.',
         'Photographie, Retouche'),
    ],
    'Marketing & Vente': [
        ('Stratégie de marketing digital pour une banque',
         'Plan d\'acquisition multi-canaux, campagnes social ads et reporting mensuel.',
         'Ads, SEO, Analytics'),
        ('Community management d\'une marque agroalimentaire',
         'Animation des réseaux sociaux, calendrier éditorial et développement de la communauté.',
         'Community, Contenu, Réseaux Sociaux'),
        ('Campagne d\'influence pour un opérateur télécom',
         'Coordination de créateurs de contenu et lancement d\'une campagne virale.',
         'Influence, Campagne, Vidéo'),
        ('Refonte SEO d\'un portail d\'actualités',
         'Audit, optimisation technique et stratégie de contenu pour doubler le trafic organique.',
         'SEO, Contenu, Analyse'),
    ],
    'Rédaction & Langues': [
        ('Refonte éditoriale d\'un site institutionnel',
         'Réécriture de l\'ensemble des contenus en français clair, optimisation SEO et ton de la marque.',
         'Rédaction, SEO, Web'),
        ('Traduction FR-BM de supports de formation',
         'Traduction de modules de formation en bambara pour une ONG, validation avec les formateurs.',
         'Traduction, Bambara, Pédagogie'),
        ('Lancement éditorial d\'un magazine digital',
         'Direction de la rédaction, ligne éditoriale et coordination des contributeurs.',
         'Éditorial, Coordination, Contenu'),
        ('Kit de copywriting pour une campagne produit',
         'Emails, landing pages et scripts publicitaires convertissant pour un lancement.',
         'Copywriting, Conversion'),
    ],
    'Business & Conseil': [
        ('Accompagnement PME : digitalisation de la comptabilité',
         'Mise en place d\'un outil de gestion comptable et formation de l\'équipe.',
         'Comptabilité, Formation, PME'),
        ('Chef de projet pour la migration d\'un ERP',
         'Pilotage du déploiement Odoo sur 3 agences : planning, formation et conduite du changement.',
         'Gestion de Projet, ERP, Odoo'),
        ('Étude de faisabilité d\'une plateforme de services',
         'Business plan, étude de marché et modèle économique pour une startup de services à domicile.',
         'Conseil, Business Plan, Étude'),
        ('Programme de formation aux outils numériques',
         'Conception et animation de sessions pour 40 collaborateurs d\'une administration.',
         'Formation, Outils Numériques'),
    ],
}

PREFIXES_TEL = ['65', '66', '70', '71', '74', '76', '79', '90', '91']

# ─────────────────────────────────────────────────────────────────────────────
# ACTIVITÉ : CLIENTS, MISSIONS, PROPOSITIONS, AVIS
# ─────────────────────────────────────────────────────────────────────────────

# Entreprises mallenues qui publient des missions
CLIENTS_ENTREPRISES = [
    'SARL Bamako Digital', 'Hôtel Salam Bamako', 'Restaurant Le Fleuve',
    'Cabinet Audit & Conseil SA', 'Clinique Pasteur Bamako', 'École Privée Les Palmiers',
    'Transport Express Mali', 'Société Agro-Tex', 'Brasserie du Mali', 'Ferme de Siby',
    'Société Minière de Kéniéba', 'Labo Bio Analyses', 'Galerie d\'art Château',
    'ONG Solidarité Mali', 'Agence Immobilière du Niger', 'Boutique Yirima',
    'Studio Photo Kankou', 'Microfinance Kafo Jiginew', 'Imprimerie du Sahel',
    'Société de Télécom Soudan', 'Agence de Voyage Ségou Tour', 'Café Digital Bamako',
]

# (catégorie) -> (titres, budget min, budget max, descriptions)
MISSION_DATA = {
    'Développement & IT': ([
        "Création d'un site web vitrine pour PME",
        "Développement d'une application mobile de commande",
        "Refonte de la plateforme e-commerce",
        "Mise en place d'un ERP Odoo pour une PME",
        "Audit de sécurité informatique",
        "Développement d'une application de gestion de stock",
        "Migration de l'infrastructure vers le cloud",
        "Développement d'une API de paiement mobile money",
        "Création d'un tableau de bord de gestion",
        "Développement d'une application de gestion RH",
        "Développement d'un site de réservation en ligne",
        "Mise en place d'un système de facturation électronique",
    ], 75000, 1500000, [
        "Nous recherchons un prestataire expérimenté à Bamako pour mener ce projet à bien. "
        "Le travail se fait en lien étroit avec notre équipe technique.",
        "Projet prioritaire pour notre entreprise : qualité, délais et communication "
        "transparente sont essentiels. Paiement via la plateforme Linker.",
        "Besoin d'un accompagnement de bout en bout, de l'analyse des besoins à la mise "
        "en production. Des références sur des projets similaires sont appréciées.",
    ]),
    'Design & Création': ([
        "Création de logo et identité visuelle",
        "Design UI/UX d'une application mobile",
        "Montage vidéo publicitaire",
        "Photographie pour un événement d'entreprise",
        "Création de supports de communication",
        "Motion design pour une campagne de sensibilisation",
    ], 25000, 350000, [
        "Nous voulons une identité moderne et professionnelle qui reflète nos valeurs. "
        "Livraison des sources finales exigée.",
        "Réalisation attendue sous 2 à 4 semaines, avec validation des maquettes avant production.",
        "Besoin d'un créatif basé au Mali, sensible à la culture et aux couleurs locales.",
    ]),
    'Marketing & Vente': ([
        "Stratégie de marketing digital",
        "Community management des réseaux sociaux",
        "Campagne publicitaire Google Ads",
        "Référencement SEO du site web",
        "Stratégie de contenu et copywriting",
        "Campagne d'influence pour le lancement d'un produit",
    ], 50000, 500000, [
        "Notre objectif : accroître notre visibilité en ligne et générer des leads qualifiés "
        "auprès de la clientèle malienne.",
        "Un reporting mensuel clair (portée, engagement, conversions) est attendu.",
        "Expérience dans le contexte ouest-africain et maîtrise des plateformes locales appréciées.",
    ]),
    'Rédaction & Langues': ([
        "Rédaction de contenus web SEO",
        "Traduction de documents professionnels",
        "Relecture et correction de manuscrit",
        "Rédaction d'articles de blog",
        "Traduction français-bambara de supports de formation",
    ], 20000, 150000, [
        "Nous cherchons un rédacteur soigné, respectueux des délais et capable de s'adapter "
        "à notre ton éditorial.",
        "Livraison en fichiers Word/PDF, avec un glossaire si nécessaire.",
        "Maîtrise du français exigée ; la connaissance d'une langue nationale (bambara, peul) "
        "est un plus.",
    ]),
    'Business & Conseil': ([
        "Élaboration d'un business plan",
        "Accompagnement comptable et fiscal",
        "Gestion de projet informatique",
        "Formation des équipes aux outils numériques",
        "Étude de faisabilité d'un projet",
        "Accompagnement à la digitalisation d'une PME",
    ], 50000, 600000, [
        "Nous avons besoin d'un expert rigoureux pour structurer notre projet et sécuriser "
        "son financement.",
        "Livrables attendus : documents structurés, recommandations actionnables et "
        "accompagnement sur quelques semaines.",
        "Bonne connaissance du tissu économique malien et des bailleurs de fonds.",
    ]),
}

MESSAGES_PROPOSITION = [
    "Bonjour ! Je suis très intéressé par votre projet. Avec mes {exp} ans d'expérience "
    "dans ce domaine, je suis certain de pouvoir livrer un travail de qualité dans les délais. "
    "Je vous propose mes services pour {price} FCFA.",
    "Après lecture attentive de votre demande, je vous propose ma candidature. "
    "J'ai réalisé plus de {missions} projets similaires avec succès. "
    "Mon approche est méthodique et orientée résultats.",
    "Votre projet correspond exactement à mon cœur de métier. "
    "Je dispose de toutes les compétences requises et peux commencer rapidement. "
    "Contactez-moi pour discuter des détails et du cahier des charges.",
    "Je vous propose une solution complète : conception, réalisation et suivi. "
    "Tarif compétitif, livraison garantie sous {duree} jours, et un point d'avancement chaque semaine.",
]

COMMENTAIRES_AVIS = [
    "Excellent travail ! Le prestataire a livré dans les délais et la qualité est au rendez-vous.",
    "Très professionnel, communication impeccable tout au long du projet.",
    "Travail de qualité, quelques ajustements en cours de route mais résultat final excellent.",
    "Prestataire réactif et compétent. Je recommande vivement ses services.",
    "Bonne expérience globale. Le résultat répond parfaitement à nos attentes.",
    "Très satisfait du travail fourni. Sérieux et à l'écoute.",
    "Collaboration agréable et livraison dans les temps. Je referai appel à lui.",
    "Professionnel exemplaire, dépasse les attentes. Un vrai partenaire.",
]

COMMENTAIRES_CLIENTS = [
    "Client très clair dans ses attentes et réactif dans ses retours.",
    "Excellent échange, cahier des charges précis et paiement rapide.",
    "Bonne collaboration, disponibilité et confiance au rendez-vous.",
    "Client sérieux, qui facilite le travail grâce à des instructions précises.",
]

PREFIXES_TEL = ['65', '66', '70', '71', '74', '76', '79', '90', '91']

BIO_TEMPLATES = [
    "{title} basé à {ville}, passionné par les technologies numériques. "
    "Plus de {exp} ans d'expérience, {missions} missions réalisées avec succès "
    "sur Linker.",
    "Expert en {titre} avec {exp} ans d'expérience à {ville}. "
    "Je mets mon expertise au service de vos projets avec un engagement total "
    "sur la qualité et les délais.",
    "{title} certifié, disponible pour vos projets à {ville} et partout au Mali. "
    "Portfolio solide et plus de {missions} missions réussies.",
    "Professionnel rigoureux basé à {ville}. Spécialiste en {titre}, "
    "je garantis un travail soigné, livré dans les temps.",
]


class Command(BaseCommand):
    help = (
        "Génère jusqu'à N profils d'experts IT maliens réalistes "
        "(défaut : 1200). Options : --count N, --password P."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--count',
            type=int,
            default=1200,
            help="Nombre total de prestataires visé (défaut : 1200)",
        )
        parser.add_argument(
            '--password',
            default='password123',
            help="Mot de passe commun des comptes créés (défaut : password123)",
        )
        parser.add_argument(
            '--missions',
            type=int,
            default=700,
            help="Nombre total de missions visé (défaut : 700)",
        )
        parser.add_argument(
            '--clients',
            type=int,
            default=80,
            help="Nombre total de clients visé (défaut : 80)",
        )

    # ─────────────────────────────────────────────────────────────────────
    def handle(self, *args, **options):
        target = options['count']
        password = options['password']

        self.stdout.write(self.style.HTTP_INFO('=' * 60))
        self.stdout.write(self.style.HTTP_INFO('   SEED EXPERTS -- 1 200 experts IT maliens'))
        self.stdout.write(self.style.HTTP_INFO('=' * 60))

        self._seed_reference_data()

        existing = User.objects.filter(role=User.Role.PRESTATAIRE).count()
        to_create = max(0, target - existing)
        self.stdout.write(
            f'  Prestataires existants : {existing} / visés : {target} '
            f'=> {to_create} à créer.'
        )
        if to_create > 0:
            created, skipped = self._seed_providers(to_create, password)
            self.stdout.write(self.style.SUCCESS(f'[OK] {created} experts créés, {skipped} existants ignorés'))

        # Parcours des experts : expériences, formations, portfolios (idempotent)
        self._enrich_profiles()

        # Activité : clients, missions, propositions, avis (idempotent)
        self._seed_clients(options['clients'], password)
        self._seed_activity(options['missions'])

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write(f'  Total prestataires : {User.objects.filter(role=User.Role.PRESTATAIRE).count()}')
        self._print_regional_summary()
        self.stdout.write(self.style.SUCCESS('=' * 60))

    # ─────────────────────────────────────────────────────────────────────
    # RÉFÉRENTIEL
    # ─────────────────────────────────────────────────────────────────────

    def _seed_reference_data(self):
        count = Region.seed_regions()
        self.stdout.write(f'  [ref] Régions : {Region.objects.count()} ({count} nouvelles)')
        count = Region.create_quartiers_bamako()
        self.stdout.write(f'  [ref] Quartiers Bamako : {Quartier.objects.count()} ({count} nouvelles)')
        count = Competence.create_competences_predeterminees()
        for nom, categorie in COMPETENCES_EXTRA:
            _, c = Competence.objects.get_or_create(nom=nom, categorie=categorie)
            count += int(c)
        self.stdout.write(f'  [ref] Compétences : {Competence.objects.count()} ({count} nouvelles)')
        for cat_name in CATEGORIES_DATA:
            Category.objects.get_or_create(name=cat_name, defaults={'description': f'Services de {cat_name}'})
        ensure_default_subscription_plans()
        self.stdout.write(f'  [ref] Plans : {SubscriptionPlan.objects.count()}')

    # ─────────────────────────────────────────────────────────────────────
    # GÉNÉRATION
    # ─────────────────────────────────────────────────────────────────────

    def _random_name(self):
        if random.random() < 0.55:
            return random.choice(PRENOMS_HOMMES), random.choice(NOMS_FAMILLE), 'm'
        return random.choice(PRENOMS_FEMMES), random.choice(NOMS_FAMILLE), 'f'

    def _pick_region(self):
        names = list(REGIONS_DATA.keys())
        weights = [REGIONS_DATA[n][0] for n in names]
        return random.choices(names, weights=weights, k=1)[0]

    def _seed_providers(self, n, password):
        regions = {r.nom: r for r in Region.objects.all()}
        quartiers = list(Quartier.objects.all())
        competences = {c.nom: c for c in Competence.objects.all()}
        categories = {c.name: c for c in Category.objects.all()}

        # Pondération des plans selon la liste triée par prix (Gratuit, Pro, Entreprise)
        plan_names = [p.name for p in SubscriptionPlan.objects.order_by('price_fcfa')][:3]
        plans_by_name = {p.name: p for p in SubscriptionPlan.objects.all()}
        plan_weights = [0.6, 0.28, 0.12]

        # Emails déjà pris (idempotence globale, tous rôles confondus)
        existing_emails = set(User.objects.values_list('email', flat=True))

        users, profiles, wallets, subscriptions = [], [], [], []
        competences_m2m = []
        service_offers = []
        # Un seul hash partagé par tous les comptes de démonstration (calculé une fois)
        pwd = make_password(password)
        now = timezone.now()
        skipped = 0

        for i in range(1, n + 1):
            prenom, nom, genre = self._random_name()
            email = f'expert_{prenom.lower()}_{i}@example.ml'
            if email in existing_emails:
                skipped += 1
                continue
            existing_emails.add(email)

            profession = random.choice(PROFESSIONS)
            titre, cat_name, comp_noms, rate_min, rate_max = profession
            exp_years = random.randint(1, 18)

            region_name = self._pick_region()
            region = regions.get(region_name)
            quartier = random.choice(quartiers) if (region_name == 'Bamako' and quartiers) else None
            ville = region_name if region_name == 'Bamako' else random.choice(REGIONS_DATA[region_name][1])

            comps = [competences[c] for c in comp_noms if c in competences]
            if not comps:
                comps = [random.choice(list(competences.values()))]
            comp_principale = comps[0]

            prefix = random.choice(PREFIXES_TEL)
            user = User(
                username=f'expert_{prenom.lower()}_{i}',
                email=email,
                first_name=prenom,
                last_name=nom,
                role=User.Role.PRESTATAIRE,
                phone_number=f'+223{prefix}{random.randint(1000000, 9999999)}',
                phone_verified=random.random() > 0.3,
                whatsapp_available=random.random() > 0.35,
                country='Mali',
                is_active=True,
                email_verified=True,
                is_verified_profile=random.random() > 0.2,
                password=pwd,
            )
            users.append(user)

            profile = ProviderProfile(
                user=user,
                title=titre,
                competence_principale=comp_principale,
                niveau_competence=random.choice(['debutant', 'intermediaire', 'confirme', 'expert']),
                experience_years=exp_years,
                flat_rate_fcfa=random.randint(rate_min, rate_max),
                quartier=quartier,
                region_obj=region,
                localisation_type='mali, bamako' if region and region.nom == 'Bamako' else 'autre',
                disponibilite=random.choice(['immediate', '3jours', '1semaine', 'devis']),
                horaires_preferes=random.choice(['matin', 'apresmidi', 'soir', 'journee', 'weekend', '247']),
                **self._profile_stats(exp_years, titre, ville),
            )
            profiles.append(profile)

            wallets.append(Wallet(user=user, balance=random.randint(0, 800000)))

            plan = plans_by_name.get(plan_names[random.choices(range(3), weights=plan_weights, k=1)[0]]) if len(plan_names) >= 3 else None
            plan = plan or random.choice(list(plans_by_name.values()))
            subscriptions.append(Subscription(
                user=user,
                plan=plan,
                end_date=now + timedelta(days=plan.duration_days or 30),
                is_active=True,
            ))

            for comp in comps:
                competences_m2m.append((user, comp))

            if random.random() < 0.22:
                service_offers.extend(self._build_service_offers(user, titre, cat_name, categories, rate_min, rate_max))

        # Insertions groupées
        User.objects.bulk_create(users, batch_size=500)
        # Les instances User ont maintenant leur PK : on renseigne les FK des profils
        for p in profiles:
            p.user_id = p.user.pk
        ProviderProfile.objects.bulk_create(profiles, batch_size=500)
        Wallet.objects.bulk_create(wallets, batch_size=500)
        Subscription.objects.bulk_create(subscriptions, batch_size=500)

        # Liens M2M compétences <-> profils (mapping en mémoire, sans requête par user)
        if competences_m2m:
            profile_by_user = {p.user_id: p for p in profiles}
            through = ProviderProfile.competences.through
            through.objects.bulk_create([
                through(providerprofile_id=profile_by_user[u.pk].pk, competence_id=c.pk)
                for u, c in competences_m2m
            ], batch_size=500)

        ServiceOffer.objects.bulk_create(service_offers, batch_size=500)

        self.stdout.write(f'  ... {len(users)} experts insérés en masse')
        return len(users), skipped

    @staticmethod
    def _profile_stats(exp_years, titre, ville):
        missions = random.randint(2, 120)
        categorie_exp = (
            'junior' if exp_years <= 2
            else 'intermediaire' if exp_years <= 5
            else 'senior' if exp_years <= 10
            else 'expert'
        )
        bio = random.choice(BIO_TEMPLATES).format(
            title=titre,
            ville=ville,
            exp=exp_years,
            missions=missions,
            titre=titre.lower(),
        )
        return {
            'adresse_complete': '',
            'categorie_experience': categorie_exp,
            'nombre_missions_realisees': missions,
            'taux_succes': round(random.uniform(88, 100), 1),
            'temps_reponse_moyen': round(random.uniform(0.5, 36), 1),
            'reputation_score': round(random.uniform(3.2, 5.0), 2),
            'completed_missions': missions,
            'cancelled_missions': random.randint(0, max(0, missions // 20)),
            'total_earned_fcfa': random.randint(200000, 15000000),
        }

    @staticmethod
    def _build_service_offers(user, titre, cat_name, categories, rate_min, rate_max):
        category = categories.get(cat_name)
        templates = OFFRES_PAR_CATEGORIE.get(cat_name, ['Prestation de services professionnels'])
        nb = random.randint(1, 2)
        offers = []
        for name in random.sample(templates, min(nb, len(templates))):
            offers.append(ServiceOffer(
                provider=user,
                title=name,
                description=(
                    f"Service de {titre.lower()} : {name}. "
                    "Devis gratuit, délais respectés et qualité garantie."
                ),
                category=category,
                price_fcfa=random.randint(rate_min, rate_max),
                delivery_days=random.choice([3, 5, 7, 10, 14, 21, 30]),
                is_active=True,
            ))
        return offers

    # ─────────────────────────────────────────────────────────────────────
    # PARCOURS (EXPÉRIENCES / FORMATIONS / PORTFOLIO)
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _category_for_title(title):
        """Catégorie de métier à partir du titre du profil."""
        for titre, cat, _comps, _min, _max in PROFESSIONS:
            if titre == title:
                return cat
        return 'Développement & IT'

    def _enrich_profiles(self):
        """
        Ajoute des expériences, formations et portfolios réalistes aux profils
        seedés qui n'en ont pas encore (idempotent, re-exécutable).
        """
        profiles = list(
            ProviderProfile.objects
            .filter(user__email__startswith='expert_')
            .select_related('user')
        )
        if not profiles:
            return

        with_exp = set(
            Experience.objects.filter(provider_profile__in=profiles)
            .values_list('provider_profile_id', flat=True)
        )
        with_edu = set(
            Education.objects.filter(provider_profile__in=profiles)
            .values_list('provider_profile_id', flat=True)
        )
        with_port = set(
            PortfolioItem.objects.filter(provider__in=[p.user for p in profiles])
            .values_list('provider_id', flat=True)
        )

        experiences, educations, portfolios = [], [], []
        today = date.today()
        descriptions = [
            "Développement et maintenance des outils internes de l'organisation.",
            "Participation à l'ensemble du cycle de vie des projets, de l'analyse au déploiement.",
            "Encadrement d'une petite équipe et reporting régulier à la direction.",
            "Automatisation des processus et amélioration continue de la qualité.",
            "Relation client, suivi des livraisons et respect des délais.",
            "Veille technologique et montée en compétence de l'équipe.",
        ]

        for p in profiles:
            cat = self._category_for_title(p.title)
            exp_titles = EXPERIENCE_TITLES.get(cat, EXPERIENCE_TITLES['Développement & IT'])
            exp_years = max(1, p.experience_years)

            # ── Expériences (2 à 4) ──
            if p.id not in with_exp:
                nb_exp = random.randint(2, min(4, max(2, exp_years // 3 + 1)))
                # Le poste le plus récent se termine récemment (ou est en cours)
                fin = today - timedelta(days=random.randint(30, 240))
                for k in range(nb_exp):
                    if k == 0:
                        poste = p.title
                        est_actuel = random.random() < 0.7
                    else:
                        poste = random.choice(exp_titles)
                        est_actuel = False

                    if est_actuel:
                        date_fin = None
                        debut = today - timedelta(days=random.randint(365, 1460))
                    else:
                        date_fin = fin
                        debut = fin - timedelta(days=random.randint(365, 1460))
                        debut = max(debut, date(1996, 1, 1))

                    roll = random.random()
                    if roll < 0.55:
                        entreprise = random.choice(ENTREPRISES)
                    elif roll < 0.75:
                        entreprise = random.choice(AGENCES_DIGITALES)
                    elif roll < 0.9:
                        entreprise = random.choice(ONG_INSTITUTIONS)
                    else:
                        entreprise = 'Freelance / Indépendant'

                    lieu = 'Bamako' if random.random() < 0.75 else 'Télétravail'
                    experiences.append(Experience(
                        provider_profile=p,
                        poste=poste,
                        entreprise=entreprise,
                        lieu=lieu,
                        date_debut=debut,
                        date_fin=date_fin,
                        est_actuel=est_actuel,
                        description=random.choice(descriptions),
                    ))
                    # L'expérience précédente se termine peu avant le début de celle-ci
                    fin = debut - timedelta(days=random.randint(30, 180))
                    fin = max(fin, date(1995, 1, 1))

            # ── Formations (1 à 3) ──
            if p.id not in with_edu:
                edu_pool = EDUCATION_DATA.get(cat, EDUCATION_DATA['Développement & IT'])
                nb_edu = random.randint(1, min(3, len(edu_pool)))
                base_year = today.year - max(0, exp_years - 1)
                year = base_year
                for diplome, etablissements in random.sample(edu_pool, nb_edu):
                    year = max(1998, year - random.randint(0, 1))
                    educations.append(Education(
                        provider_profile=p,
                        diplome=diplome,
                        etablissement=random.choice(etablissements),
                        annee_obtention=year,
                        mention=random.choice(MENTIONS),
                    ))
                    year -= random.randint(2, 4)

            # ── Portfolio (2 à 4 projets, ~35 % des experts) ──
            if p.user_id not in with_port and random.random() < 0.35:
                pool = PORTFOLIO_DATA.get(cat, PORTFOLIO_DATA['Développement & IT'])
                nb_items = random.randint(2, min(4, len(pool)))
                for titre, desc, tags in random.sample(pool, nb_items):
                    completion = today - timedelta(days=random.randint(30, 1460))
                    url = ''
                    if random.random() < 0.25:
                        url = f'https://github.com/{p.user.username}'
                    portfolios.append(PortfolioItem(
                        provider=p.user,
                        title=titre,
                        description=desc,
                        image='',
                        project_url=url,
                        completion_date=completion,
                        tags=tags,
                    ))

        Experience.objects.bulk_create(experiences, batch_size=500)
        Education.objects.bulk_create(educations, batch_size=500)
        PortfolioItem.objects.bulk_create(portfolios, batch_size=500)

        self.stdout.write(self.style.SUCCESS(
            f'  [parcours] {len(experiences)} expériences, {len(educations)} formations, '
            f'{len(portfolios)} projets de portfolio ajoutés'
        ))

    # ─────────────────────────────────────────────────────────────────────
    # ACTIVITÉ (CLIENTS / MISSIONS / PROPOSITIONS / AVIS)
    # ─────────────────────────────────────────────────────────────────────

    def _seed_clients(self, target, password):
        """Crée les comptes clients manquants (idempotent par e-mail)."""
        existing_emails = set(User.objects.filter(role=User.Role.CLIENT).values_list('email', flat=True))
        quartiers = list(Quartier.objects.all())
        regions = list(Region.objects.all())
        plans = list(SubscriptionPlan.objects.order_by('price_fcfa'))
        pwd = make_password(password)
        now = timezone.now()

        users, profiles, wallets, subs = [], [], [], []
        for i in range(1, max(1, target - len(existing_emails)) + 1):
            prenom, nom, _genre = self._random_name()
            email = f'client_{prenom.lower()}_{i}@example.ml'
            if email in existing_emails:
                continue
            existing_emails.add(email)

            is_entreprise = random.random() < 0.35
            prefix = random.choice(PREFIXES_TEL)
            users.append(User(
                username=f'client_{prenom.lower()}_{i}',
                email=email,
                first_name=prenom if not is_entreprise else '',
                last_name=nom if not is_entreprise else '',
                role=User.Role.CLIENT,
                account_type=User.AccountType.ENTREPRISE if is_entreprise else User.AccountType.PARTICULIER,
                company_name=random.choice(CLIENTS_ENTREPRISES) if is_entreprise else '',
                phone_number=f'+223{prefix}{random.randint(1000000, 9999999)}',
                city='Bamako',
                country='Mali',
                is_active=True,
                email_verified=True,
                is_verified_profile=random.random() > 0.25,
                password=pwd,
                bio=(
                    'Entreprise active sur la plateforme Linker Mali, à la recherche de talents IT.'
                    if is_entreprise else 'Client actif sur la plateforme Linker Mali.'
                ),
            ))
            profiles.append(ClientProfile(
                user=users[-1],
                budget_avg=random.choice([50000, 100000, 200000, 500000, 1000000]),
                quartier=random.choice(quartiers) if quartiers else None,
                region_obj=random.choice(regions) if regions else None,
            ))
            wallets.append(Wallet(user=users[-1], balance=random.randint(0, 800000)))
            subs.append(Subscription(
                user=users[-1],
                plan=random.choice(plans),
                end_date=now + timedelta(days=random.choice(plans).duration_days or 30),
                is_active=True,
            ))

        User.objects.bulk_create(users, batch_size=200)
        for p in profiles:
            p.user_id = p.user.pk
        ClientProfile.objects.bulk_create(profiles, batch_size=200)
        Wallet.objects.bulk_create(wallets, batch_size=200)
        Subscription.objects.bulk_create(subs, batch_size=200)
        if users:
            self.stdout.write(self.style.SUCCESS(f'  [activité] {len(users)} clients créés'))

    def _seed_activity(self, target_missions=700):
        """
        Crée des missions, propositions, avis et factures réalistes (idempotent :
        ne traite que les missions manquantes pour atteindre le total visé).
        """
        existing = ServiceRequest.objects.count()
        to_create = max(0, target_missions - existing)
        if to_create == 0:
            return

        clients = list(User.objects.filter(role=User.Role.CLIENT).select_related('provider_profile'))
        providers = list(
            ProviderProfile.objects
            .filter(user__email__startswith='expert_')
            .select_related('user')
        )
        if not clients or not providers:
            return

        regions = list(Region.objects.all())
        quartiers = list(Quartier.objects.all())
        categories = list(Category.objects.all())
        cat_names = {c.name for c in categories}
        competences = list(Competence.objects.all())

        # Prestataires par catégorie de métier (pour un matching cohérent)
        prov_by_cat = {}
        for p in providers:
            prov_by_cat.setdefault(self._category_for_title(p.title), []).append(p)

        missions, proposals, reviews, client_reviews, invoices = [], [], [], [], []
        competence_links = []
        now = timezone.now()
        statuses = ['ouverte'] * 45 + ['en_cours'] * 20 + ['terminee'] * 20 + ['annulee'] * 8 + ['brouillon'] * 7

        for i in range(to_create):
            cat_name = random.choice(list(MISSION_DATA.keys()))
            if cat_name not in cat_names:
                cat_name = random.choice(list(MISSION_DATA.keys()))
            cat = next((c for c in categories if c.name == cat_name), None)
            titres, bmin, bmax, descriptions = MISSION_DATA[cat_name]

            client = random.choice(clients)
            status = random.choice(statuses)
            budget = random.randint(bmin, bmax)
            mission = ServiceRequest(
                client=client,
                title=random.choice(titres),
                description=random.choice(descriptions),
                category=cat,
                budget_fcfa=budget,
                status=status,
                deadline=(now + timedelta(days=random.randint(7, 90))).date(),
                city='Bamako' if random.random() < 0.6 else random.choice([r.nom for r in regions]),
                region_obj=random.choice(regions) if regions else None,
                quartier_mission=random.choice(quartiers) if quartiers else None,
                country='Mali',
                is_active=status not in ['annulee', 'brouillon'],
                payment_status=(
                    'pending' if status in ['ouverte', 'brouillon', 'annulee']
                    else 'escrow' if status == 'en_cours' else 'paid'
                ),
                completed_at=now - timedelta(days=random.randint(1, 60)) if status == 'terminee' else None,
            )
            missions.append(mission)

            # Compétences requises (cohérentes avec la catégorie)
            comps = random.sample(competences, min(random.randint(1, 3), len(competences)))
            competence_links.append((mission, comps))

            # Propositions selon le statut
            pool = prov_by_cat.get(cat_name) or providers
            nb = random.randint(3, 9) if status in ['ouverte', 'en_cours'] else random.randint(2, 6)
            nb = min(nb, len(pool))
            candidats = random.sample(pool, nb)

            winner = None
            for p in candidats:
                exp = p.experience_years or 3
                duree = random.randint(3, 60)
                price = int(budget * random.uniform(0.7, 1.2))
                msg = random.choice(MESSAGES_PROPOSITION).format(
                    exp=exp, price=f'{price:,}', missions=random.randint(5, 40), duree=duree,
                )
                if status == 'ouverte':
                    p_status = 'pending'
                elif status in ['en_cours', 'terminee']:
                    p_status = 'accepted' if winner is None else random.choice(['pending', 'rejected', 'pending', 'rejected'])
                    if p_status == 'accepted':
                        winner = p
                else:
                    p_status = random.choice(['pending', 'rejected', 'cancelled'])
                proposals.append(Proposal(
                    provider=p.user,
                    service_request=mission,
                    price_fcfa=price,
                    message=msg,
                    delivery_days=duree,
                    status=p_status,
                ))

            # Terminée : avis + facture pour le gagnant
            if status == 'terminee' and winner:
                reviews.append(Review(
                    client=mission.client,
                    provider=winner.user,
                    service_request=mission,
                    rating=random.randint(3, 5),
                    comment=random.choice(COMMENTAIRES_AVIS),
                    is_verified=True,
                    is_public=True,
                ))
                client_reviews.append(ClientReview(
                    provider=winner.user,
                    client=mission.client,
                    service_request=mission,
                    rating=random.randint(3, 5),
                    comment=random.choice(COMMENTAIRES_CLIENTS),
                    clarity_rating=random.randint(3, 5),
                    communication_rating=random.randint(3, 5),
                    is_public=True,
                ))
                invoices.append(Invoice(
                    service_request=mission,
                    provider=winner.user,
                    amount_fcfa=budget,
                    description=f'Facturation pour : {mission.title}',
                    status='paid',
                    paid_at=mission.completed_at,
                ))

        # Insertions groupées
        ServiceRequest.objects.bulk_create(missions, batch_size=300)

        through = ServiceRequest.competences_requises.through
        through.objects.bulk_create([
            through(servicerequest=mission, competence=c)
            for mission, comps in competence_links
            for c in comps
        ], batch_size=500)

        Proposal.objects.bulk_create(proposals, batch_size=500)
        Review.objects.bulk_create(reviews, batch_size=300)
        ClientReview.objects.bulk_create(client_reviews, batch_size=300)
        Invoice.objects.bulk_create(invoices, batch_size=300)

        self.stdout.write(self.style.SUCCESS(
            f'  [activite] {len(missions)} missions, {len(proposals)} propositions, '
            f'{len(reviews)} avis client->expert, {len(client_reviews)} avis expert->client, '
            f'{len(invoices)} factures'
        ))

    def _print_regional_summary(self):
        from django.db.models import Count
        rows = (
            User.objects.filter(role=User.Role.PRESTATAIRE)
            .values('provider_profile__region_obj__nom')
            .annotate(total=Count('id'))
            .order_by('-total')
        )
        self.stdout.write('  Répartition par région :')
        for row in rows:
            nom = row['provider_profile__region_obj__nom'] or 'Non renseigné'
            self.stdout.write(f'    - {nom} : {row["total"]}')
