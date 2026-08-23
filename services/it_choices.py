"""
Référentiel du domaine informatique de la plateforme Linker.

Linker est une plateforme 100 % informatique : les missions publiées par les
clients doivent choisir leur titre, catégorie majeure et spécialité dans ces
listes. Les régions/villes et quartiers correspondent au Mali (Bamako).

Ces constantes alimentent les <select> du formulaire de publication de mission
(ServiceRequestForm) et le filtrage dynamique Spécialité -> Catégorie.
"""

# ---------------------------------------------------------------------------
# Catégories majeures du domaine informatique, avec leurs spécialités
# ---------------------------------------------------------------------------
IT_CATEGORIES = {
    "Réseau Informatique": [
        "Administration Réseau",
        "Ingénierie Réseau",
        "Sécurité Réseau",
        "Fibre Optique",
        "Wi-Fi & Sans fil",
        "VoIP & Téléphonie IP",
    ],
    "Développement Web": [
        "Développement Front-End",
        "Développement Back-End",
        "Développement Full-Stack",
        "WordPress",
        "E-commerce",
        "API & Intégration",
    ],
    "Développement Mobile": [
        "Applications Android",
        "Applications iOS",
        "Flutter",
        "React Native",
        "Applications hybrides",
    ],
    "Développement Logiciel": [
        "Applications de gestion",
        "Logiciels métiers",
        "ERP (Odoo, Sage)",
        "Automatisation des processus",
        "Systèmes embarqués",
    ],
    "Cybersécurité": [
        "Audit & Test d'intrusion (Pentest)",
        "Sécurité des systèmes & réseaux",
        "Analyse des menaces (Forensic)",
        "Sensibilisation & Formation sécurité",
    ],
    "Base de données": [
        "Administration (DBA)",
        "Modélisation & Conception",
        "SQL / NoSQL",
        "Optimisation & Performance",
        "Migration de données",
    ],
    "Cloud & DevOps": [
        "Infrastructure Cloud (AWS, Azure, GCP)",
        "Docker & Kubernetes",
        "CI/CD & Automatisation",
        "Monitoring & Supervision",
        "Hébergement & Serveurs",
    ],
    "Data & Intelligence Artificielle": [
        "Data Analysis",
        "Data Science",
        "Machine Learning / Deep Learning",
        "Business Intelligence (Power BI, Tableau)",
        "Chatbots & IA générative",
    ],
    "Support & Maintenance Informatique": [
        "Support Helpdesk",
        "Maintenance du parc informatique",
        "Installation & Configuration",
        "Dépannage à distance",
    ],
    "UI/UX Design": [
        "Design d'interfaces (UI)",
        "Expérience utilisateur (UX)",
        "Prototypage (Figma)",
        "Design System",
    ],
    "Designer Graphique": [
        "Logo & Identité visuelle",
        "Charte graphique & Branding",
        "Illustration numérique",
        "Flyers, affiches & supports print",
        "Motion Design & Animation",
        "Packaging & PLV",
    ],
}

# ---------------------------------------------------------------------------
# Titres de mission (domaine informatique)
# ---------------------------------------------------------------------------
IT_TITLES = [
    "Administrateur réseau",
    "Administrateur systèmes",
    "Ingénieur réseau & télécom",
    "Technicien fibre optique",
    "Développeur web",
    "Développeur front-end",
    "Développeur back-end",
    "Développeur full-stack",
    "Développeur mobile",
    "Développeur WordPress",
    "Développeur e-commerce",
    "Ingénieur DevOps",
    "Ingénieur Cloud",
    "Administrateur base de données (DBA)",
    "Analyste cybersécurité",
    "Pentester (test d'intrusion)",
    "Data Analyst",
    "Data Scientist",
    "Ingénieur IA / Machine Learning",
    "UI/UX Designer",
    "Designer Graphique",
    "Directeur Artistique",
    "Motion Designer",
    "Illustrateur numérique",
    "Technicien support informatique",
    "Chef de projet IT",
    "Consultant ERP (Odoo / Sage)",
]

# ---------------------------------------------------------------------------
# Régions / Villes du Mali (mêmes que le seed Region.seed_regions)
# ---------------------------------------------------------------------------
REGION_CHOICES = [
    "Bamako", "Kayes", "Koulikoro", "Sikasso", "Ségou", "Mopti",
    "Tombouctou", "Gao", "Kidal", "Taoudénit", "Ménaka", "Nioro du Sahel",
    "Kita", "Dioïla", "Nara", "Bougouni", "Koutiala", "San", "Bandiagara",
    "Douentza",
]

# ---------------------------------------------------------------------------
# Quartiers de Bamako (mêmes que Quartier.QUARTIERS_PAR_COMMUNE)
# ---------------------------------------------------------------------------
_QUARTIERS_PAR_COMMUNE = {
    'commune_1': [
        'Banconi', 'Boulkassombougou', 'Djélibougou', 'Doumanzana', 'Fadjiguila',
        'Korofina Nord', 'Korofina Sud', 'Missabougou', 'N\'Tomikorobougou', 'Sikoroni',
    ],
    'commune_2': [
        'Bacodjicoroni', 'Bozola', 'Hippodrome', 'Médina Coura', 'Niaréla',
        'Quartier du Fleuve', 'Route de Koulikoro', 'Zone industrielle',
    ],
    'commune_3': [
        'Badalabougou', 'Bamako Coura', 'Belle-Vue', 'Bollé', 'Dar Salam',
        'Dravéla', 'Hamdallaye', 'Koulouba', 'Magnambougou', 'N\'Tombougou',
        'Point G', 'Quartier du Niger', 'Soudan',
    ],
    'commune_4': [
        'Djikoroni Para', 'Lassa', 'Lafiabougou', 'Niamakoro', 'Sabalibougou',
        'Sébenikoro', 'Sokoniko', 'Taliko',
    ],
    'commune_5': [
        'Badialan', 'Badialan 1', 'Badialan 2', 'Banankabougou', 'Djalakorodji',
        'Kalabancoro', 'Kanadjiguila', 'Karidabougou', 'M\'tapé', 'N\'Gabacoro',
        'N\'Golobougou', 'Ouolofobougou', 'Sabalabougou', 'Sogonafing', 'Sotuba',
        'Titibougou', 'Torokorobougou', 'Yirimadjo',
    ],
    'commune_6': [
        'Banankoro', 'Dialakorodji', 'Faladié', 'Missira', 'N\'Gafourou',
        'N\'Gorodougou', 'Samanko', 'Sénou', 'Sirakorobougou', 'Sokorodji',
        'Yèlèmanibougou', 'Zan Coulibaly',
    ],
}

QUARTIER_CHOICES = sorted(
    {q for quartiers in _QUARTIERS_PAR_COMMUNE.values() for q in quartiers}
)


# ---------------------------------------------------------------------------
# Paires (valeur, libellé) pour les widgets Select
# ---------------------------------------------------------------------------
def _to_choices(items):
    return [(item, item) for item in items]


IT_CATEGORY_CHOICES = _to_choices(list(IT_CATEGORIES.keys()))
IT_SPECIALTY_CHOICES = _to_choices(
    [spec for specs in IT_CATEGORIES.values() for spec in specs]
)
IT_TITLE_CHOICES = _to_choices(IT_TITLES)
REGION_SELECT_CHOICES = _to_choices(REGION_CHOICES)
QUARTIER_SELECT_CHOICES = _to_choices(QUARTIER_CHOICES)
