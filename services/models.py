"""
Module définissant le schéma de base de données (Models) de l'application 'services'.

Ce fichier contient la structure complète de la base de données de la plateforme, organisée autour
de plusieurs domaines fonctionnels clés :
1. Données Géographiques : Quartier, Region
2. Utilisateurs et Profils : User (Personnalisé), ProviderProfile, Education
3. Missions et Gigs : ServiceCategory, ServiceRequest, ServiceOffer
4. Flux de travail : Proposal, Delivery, Review, Conversation, Message
5. Abonnements et Facturation : SubscriptionPlan, UserSubscription
6. Notifications et Modération : Notification, IssueReport, Report, ActivityLog

Chaque modèle représente une table en base de données.
"""
from django.db import models
from django.conf import settings

from accounts.fields import UnboundedFileField, UnboundedImageField
from django.utils import timezone
from django.core.validators import MinValueValidator
from decimal import Decimal

class Quartier(models.Model):
    """Modèle pour les quartiers de Bamako (69 quartiers)"""
    COMMUNES = [
        ('commune_1', 'Commune I'),
        ('commune_2', 'Commune II'),
        ('commune_3', 'Commune III'),
        ('commune_4', 'Commune IV'),
        ('commune_5', 'Commune V'),
        ('commune_6', 'Commune VI'),
    ]
    
    QUARTIERS_PAR_COMMUNE = {
        'commune_1': [
            'Banconi', 'Boulkassombougou', 'Djélibougou', 'Doumanzana', 'Fadjiguila',
            'Korofina Nord', 'Korofina Sud', 'Missabougou', 'N\'Tomikorobougou', 'Sikoroni'
        ],
        'commune_2': [
            'Bacodjicoroni', 'Bozola', 'Hippodrome', 'Médina Coura', 'Niaréla',
            'Quartier du Fleuve', 'Route de Koulikoro', 'Zone industrielle'
        ],
        'commune_3': [
            'Badalabougou', 'Bamako Coura', 'Belle-Vue', 'Bollé', 'Dar Salam',
            'Dravéla', 'Hamdallaye', 'Koulouba', 'Magnambougou', 'N\'Tombougou',
            'Point G', 'Quartier du Niger', 'Soudan'
        ],
        'commune_4': [
            'Djikoroni Para', 'Lassa', 'Lafiabougou', 'Niamakoro', 'Sabalibougou',
            'Sébenikoro', 'Sokoniko', 'Taliko'
        ],
        'commune_5': [
            'Badialan', 'Badialan 1', 'Badialan 2', 'Banankabougou', 'Djalakorodji',
            'Kalabancoro', 'Kanadjiguila', 'Karidabougou', 'M\'tapé', 'N\'Gabacoro',
            'N\'Golobougou', 'Ouolofobougou', 'Sabalabougou', 'Sogonafing', 'Sotuba',
            'Titibougou', 'Torokorobougou', 'Yirimadjo'
        ],
        'commune_6': [
            'Banankoro', 'Dialakorodji', 'Faladié', 'Missira', 'N\'Gafourou',
            'N\'Gorodougou', 'Samanko', 'Sénou', 'Sirakorobougou', 'Sokorodji',
            'Yèlèmanibougou', 'Zan Coulibaly'
        ]
    }
    
    nom = models.CharField(max_length=100, verbose_name="Nom du quartier")
    commune = models.CharField(max_length=20, choices=COMMUNES, verbose_name="Commune")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Quartier"
        verbose_name_plural = "Quartiers"
        ordering = ['commune', 'nom']
        unique_together = ['nom', 'commune']
    
    def __str__(self):
        return f"{self.nom} ({self.get_commune_display()})"

class Region(models.Model):
    """Modèle pour les 19 régions administratives du Mali"""
    nom = models.CharField(max_length=100, unique=True, verbose_name="Nom de la région")
    code = models.CharField(max_length=10, unique=True, verbose_name="Code région")
    
    class Meta:
        verbose_name = "Région"
        verbose_name_plural = "Régions"
        ordering = ['nom']
        
    def __str__(self):
        return self.nom

    @classmethod
    def seed_regions(cls):
        """Peupler les 19 régions du Mali + Bamako"""
        regions = [
            ('Bamako', 'ML-BKO'), ('Kayes', 'ML-KAY'), ('Koulikoro', 'ML-KOU'),
            ('Sikasso', 'ML-SIK'), ('Ségou', 'ML-SEG'), ('Mopti', 'ML-MOP'),
            ('Tombouctou', 'ML-TOM'), ('Gao', 'ML-GAO'), ('Kidal', 'ML-KID'),
            ('Taoudénit', 'ML-TAO'), ('Ménaka', 'ML-MEN'), ('Nioro du Sahel', 'ML-NIO'),
            ('Kita', 'ML-KIT'), ('Dioïla', 'ML-DIO'), ('Nara', 'ML-NAR'),
            ('Bougouni', 'ML-BOU'), ('Koutiala', 'ML-KTLA'), ('San', 'ML-SAN'),
            ('Bandiagara', 'ML-BAN'), ('Douentza', 'ML-DOU')
        ]
        count = 0
        for nom, code in regions:
            obj, created = cls.objects.get_or_create(nom=nom, defaults={'code': code})
            if created:
                count += 1
        return count
    
    @classmethod
    def create_quartiers_bamako(cls):
        """Créer automatiquement tous les quartiers de Bamako"""
        created_count = 0
        for commune_code, quartiers in Quartier.QUARTIERS_PAR_COMMUNE.items():
            for quartier_nom in quartiers:
                quartier, created = Quartier.objects.get_or_create(
                    nom=quartier_nom,
                    commune=commune_code
                )
                if created:
                    created_count += 1
        return created_count

class Competence(models.Model):
    """Modèle pour les compétences détaillées"""
    class Niveau(models.TextChoices):
        DEBUTANT = 'debutant', 'Débutant (0-2 ans)'
        INTERMEDIAIRE = 'intermediaire', 'Intermédiaire (2-5 ans)'
        CONFIRME = 'confirme', 'Confirmé (5-10 ans)'
        EXPERT = 'expert', 'Expert (10+ ans)'
    
    CATEGORIES = [
        ('developpement_tech', 'Développement & Tech'),
        ('data_ia', 'Data & IA'),
        ('securite', 'Sécurité'),
        ('business_support', 'Business & Support IT'),
        ('design_graphique', 'Designer Graphique'),
        ('ui_ux', 'UI/UX Design'),
    ]
    
    TOUTES_COMPETENCES = [
        # Développement & Tech
        ('developpement_web', 'Développement Web', 'developpement_tech'),
        ('applications_mobiles', 'Applications Mobiles', 'developpement_tech'),
        ('devops', 'DevOps', 'developpement_tech'),
        ('cloud_computing', 'Cloud Computing (AWS/Azure/GCP)', 'developpement_tech'),
        ('base_donnees', 'Base de Données (SQL/NoSQL)', 'developpement_tech'),
        ('reseaux_telecoms', 'Réseaux et Télécoms', 'developpement_tech'),
        ('python', 'Python', 'developpement_tech'),
        ('django', 'Django', 'developpement_tech'),
        ('nodejs', 'Node.js', 'developpement_tech'),
        ('react', 'React', 'developpement_tech'),
        ('react_native', 'React Native', 'developpement_tech'),
        ('flutter', 'Flutter', 'developpement_tech'),
        ('postgresql', 'PostgreSQL', 'developpement_tech'),
        ('apis_rest', 'APIs REST', 'developpement_tech'),
        ('ui_ux_design', 'UI/UX Design', 'developpement_tech'),
        # Sécurité
        ('cybersecurite', 'Cybersécurité', 'securite'),
        ('reseaux_telecoms_sec', 'Réseaux et Télécoms', 'securite'),
        # Data & IA
        ('data_science', 'Data Science', 'data_ia'),
        ('machine_learning', 'Machine Learning', 'data_ia'),
        # Business & Support IT
        ('maintenance_informatique', 'Maintenance Informatique', 'business_support'),
        ('help_desk', 'Help Desk / Support', 'business_support'),
        ('consulting_it', 'Consulting IT', 'business_support'),
        ('ecommerce', 'E-commerce', 'business_support'),
        ('crm', 'CRM (Salesforce/Odoo)', 'business_support'),
        ('erp', 'ERP (SAP/Odoo)', 'business_support'),
        # UI/UX Design
        ('design_ui', "Design d'interfaces (UI)", 'ui_ux'),
        ('experience_utilisateur', 'Expérience utilisateur (UX)', 'ui_ux'),
        ('prototypage_figma', 'Prototypage (Figma)', 'ui_ux'),
        ('design_system', 'Design System', 'ui_ux'),
        # Designer Graphique
        ('logo_identite', 'Logo & Identité visuelle', 'design_graphique'),
        ('charte_graphique', 'Charte graphique & Branding', 'design_graphique'),
        ('illustration_numerique', 'Illustration numérique', 'design_graphique'),
        ('supports_print', 'Flyers, affiches & supports print', 'design_graphique'),
        ('motion_design', 'Motion Design & Animation', 'design_graphique'),
        ('packaging_plv', 'Packaging & PLV', 'design_graphique'),
    ]
    
    nom = models.CharField(max_length=100, verbose_name="Nom de la compétence")
    categorie = models.CharField(max_length=50, choices=CATEGORIES, verbose_name="Catégorie de compétence")
    icone = models.CharField(max_length=50, blank=True, help_text="Nom de l'icône Font Awesome")
    description = models.TextField(blank=True, verbose_name="Description")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Compétence"
        verbose_name_plural = "Compétences"
        ordering = ['categorie', 'nom']
        unique_together = ['nom', 'categorie']
    
    def __str__(self):
        return f"{self.nom} ({self.get_categorie_display()})"
    
    @classmethod
    def create_competences_predeterminees(cls):
        """Créer automatiquement toutes les compétences prédéfinies"""
        created_count = 0
        for code, nom, categorie in cls.TOUTES_COMPETENCES:
            competence, created = cls.objects.get_or_create(
                nom=nom,
                categorie=categorie,
                defaults={'icone': 'fa-solid fa-code'}
            )
            if created:
                created_count += 1
        return created_count

class Category(models.Model):
    """
    Représente une catégorie principale de services (ex: Informatique, Marketing).
    Permet d'organiser les demandes et les offres de services.
    """
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name

class SubCategory(models.Model):
    """
    Sous-catégorie rattachée à une catégorie parente (ex: Développement Web sous Informatique).
    Permet un ciblage plus précis des compétences.
    """
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='subcategories')
    name = models.CharField(max_length=100)

    class Meta:
        verbose_name_plural = "Sub-Categories"
        unique_together = ('category', 'name')

    def __str__(self):
        return f"{self.category.name} > {self.name}"

class ServiceRequest(models.Model):
    """
    Modèle central représentant une mission ou un projet publié par un client.
    Gère le cycle de vie de la demande via le champ 'status'.
    """
    class Status(models.TextChoices):
        OPEN = 'ouverte', 'Ouverte'             # La mission attend des propositions
        IN_PROGRESS = 'en_cours', 'En cours'   # Un prestataire a été choisi et travaille
        COMPLETED = 'terminee', 'Terminée'     # Le travail est livré et payé
        CANCELLED = 'annulee', 'Annulée'       # La mission a été abandonnée
        # NB : les missions terminées/annulées ne migrent pas vers un état
        # « archivée » : elles restent consultables via les vues d'historique
        # (ClientArchivesView, ClientRequestHistoryView, ProviderArchiveListView).

    client = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='requests'
    )
    title = models.CharField(max_length=200, default="Nouvelle demande")
    description = models.TextField(blank=True)
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True)
    service_offer = models.ForeignKey('ServiceOffer', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Issue de l'offre", help_text="Si cette demande provient d'une commande directe d'offre")
    budget_fcfa = models.PositiveIntegerField(default=0, verbose_name="Budget en FCFA")
    payment_status = models.CharField(
        max_length=20, 
        choices=[
            ('pending', 'En attente'),
            ('escrow', 'Payé (Séquestre)'),
            ('paid', 'Libéré au prestataire'),
            ('refunded', 'Remboursé')
        ],
        default='pending'
    )
    is_frozen = models.BooleanField(default=False, verbose_name="Paiement gelé (Litige)")

    # Statuts de paiement où les fonds ne sont plus « en jeu » : libérés au
    # prestataire ('paid') ou remboursés au client ('refunded'), notamment
    # après une décision de litige tranché par l'administration.
    FUNDS_SETTLED_PAYMENT_STATUSES = ('paid', 'refunded')

    subcategory = models.ForeignKey(SubCategory, on_delete=models.SET_NULL, null=True, blank=True)
    competences_requises = models.ManyToManyField(Competence, blank=True, verbose_name="Compétences requises")
    experience_years_required = models.IntegerField(default=0, verbose_name="Années d'expérience requises")
    deadline = models.DateField(null=True, blank=True, verbose_name="Délai de réalisation")
    city = models.CharField(max_length=100, blank=True)
    region_obj = models.ForeignKey(Region, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Région (Mali)")
    region = models.CharField(max_length=50, blank=True, null=True, verbose_name="Région (Legacy)")
    country = models.CharField(max_length=100, blank=True)
    
    # Localisation détaillée
    quartier_mission = models.ForeignKey(Quartier, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Quartier de la mission")
    adresse_mission = models.TextField(blank=True, verbose_name="Adresse exacte de la mission")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    attachment = UnboundedFileField(upload_to='requests/attachments/', null=True, blank=True, verbose_name="Pièce jointe")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Date de fin de mission")

    @property
    def funds_settled(self):
        """
        True si les fonds du séquestre ont été réglés (versés au prestataire
        ou remboursés au client). Aucune action financière (annulation,
        litige, paiement) n'a alors plus de sens côté utilisateur.
        """
        return self.payment_status in self.FUNDS_SETTLED_PAYMENT_STATUSES

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['client', 'service_offer'],
                condition=models.Q(status__in=['ouverte', 'en_cours']),
                name='unique_active_request_per_offer'
            )
        ]
        indexes = [
            models.Index(fields=['client', 'status'], name='idx_sr_client_status'),
            models.Index(fields=['client', '-created_at'], name='idx_sr_client_date'),
            models.Index(fields=['status', '-created_at'], name='idx_sr_status_date'),
            models.Index(fields=['category', 'status'], name='idx_sr_cat_status'),
        ]

    def __str__(self):
        return self.title

    def are_reviews_revealed(self):
        """
        Logique de Blind Review stricte : Les avis deviennent publics
        uniquement lorsque les deux parties (client et prestataire)
        ont chacune soumis leur évaluation.
        """
        has_client_review = Review.objects.filter(service_request=self).exists()
        has_provider_review = ClientReview.objects.filter(service_request=self).exists()
        return bool(has_client_review and has_provider_review)

    def reveal_reviews(self):
        """
        Met à jour le champ 'is_public' des avis liés si les conditions sont remplies.
        Appelé après chaque sauvegarde d'une nouvelle évaluation.
        """
        if self.are_reviews_revealed():
            Review.objects.filter(service_request=self).update(is_public=True)
            ClientReview.objects.filter(service_request=self).update(is_public=True)
            return True
        return False


class Favorite(models.Model):
    """Système de favoris pour projets et prestataires"""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='user_favorites')
    provider = models.ForeignKey('accounts.ProviderProfile', on_delete=models.CASCADE, null=True, blank=True, related_name='favorited_by')
    project = models.ForeignKey(ServiceRequest, on_delete=models.CASCADE, null=True, blank=True, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'provider', 'project')
        verbose_name = "Favori"
        verbose_name_plural = "Favoris"

class Transaction(models.Model):
    """
    Suivi de toutes les transactions financières sur la plateforme.
    Gère le paiement initial du client, le séquestre (escrow) et le versement final.
    """
    class Type(models.TextChoices):
        SUBSCRIPTION = 'subscription', 'Abonnement'
        PROJECT_PAYMENT = 'project_payment', 'Paiement Projet'
        WITHDRAWAL = 'withdrawal', 'Retrait'
        REFUND = 'refund', 'Remboursement'
        DEPOSIT = 'deposit', 'Dépôt / Recharge'

    class Status(models.TextChoices):
        PENDING = 'pending', 'En attente'
        SUCCESS = 'success', 'Succès'
        FAILED = 'failed', 'Échec'
        ESCROW = 'escrow', 'Séquestre (Bloqué)'
        RELEASED = 'released', 'Libéré'
        CANCELLED = 'cancelled', 'Annulé'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='transactions')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="Montant (FCFA)")
    transaction_type = models.CharField(max_length=20, choices=Type.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    
    # Références
    payment_id = models.CharField(max_length=100, unique=True, null=True, blank=True, verbose_name="ID Transaction")
    service_request = models.ForeignKey('ServiceRequest', on_delete=models.SET_NULL, null=True, blank=True)
    subscription_ref = models.ForeignKey('Subscription', on_delete=models.SET_NULL, null=True, blank=True)

    # Commission plateforme
    commission_rate = models.DecimalField(
        max_digits=5, decimal_places=4, default=0,
        verbose_name="Taux de commission appliqué",
    )
    commission_fcfa = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        verbose_name="Commission perçue (FCFA)",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Transaction"
        verbose_name_plural = "Transactions"
        # Performances : recherche de l'escrow actif d'une mission (split_escrow,
        # résolution de litige) et historiques filtrés par statut.
        indexes = [
            models.Index(fields=['service_request', 'status'], name='idx_txn_sr_status'),
        ]

    @property
    def net_amount(self):
        """Montant net versé au prestataire après commission."""
        return self.amount - self.commission_fcfa

    @property
    def commission_rate_percentage(self):
        """Taux de commission en pourcentage (0.10 → '10.0%')."""
        return f'{self.commission_rate * 100:.1f}'

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.amount} FCFA ({self.status})"

class Wallet(models.Model):
    """Portefeuille numérique pour tous les utilisateurs (Clients et Prestataires)"""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet')
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    pending_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name="Fonds en séquestre")
    
    def __str__(self):
        return f"Portefeuille de {self.user.username} ({self.balance} FCFA)"

class SubscriptionPlan(models.Model):
    """Plans tarifaires SaaS (Freemium/Premium)"""
    name = models.CharField(max_length=100, verbose_name="Nom du plan")
    price_fcfa = models.PositiveIntegerField(verbose_name="Prix en FCFA")
    duration_days = models.PositiveIntegerField(default=30, verbose_name="Durée (jours)")
    
    # Limites et privilèges
    max_proposals_per_month = models.IntegerField(default=5, verbose_name="Max candidatures / mois (-1 = illimité)")
    max_requests_per_month = models.IntegerField(default=3, verbose_name="Max demandes / mois (-1 = illimité)")
    max_service_offers_per_month = models.IntegerField(default=0, verbose_name="Max offres de service / mois (-1 = illimité)")
    has_messaging = models.BooleanField(default=False, verbose_name="Accès messagerie illimitée")
    has_real_time_notifications = models.BooleanField(default=False, verbose_name="Notifications temps réel")
    is_featured = models.BooleanField(default=False, verbose_name="Priorité dans les recherches")

    def __str__(self):
        return f"{self.name} ({self.price_fcfa} FCFA)"

    # ------------------------------------------------------------------
    # Offre annuelle (remise de 20 % vs 12 mois au tarif mensuel)
    # ------------------------------------------------------------------

    @property
    def is_yearly(self):
        """Variante annuelle remisée : durée 365 jours et prix positif."""
        return self.duration_days == YEARLY_DURATION_DAYS and self.price_fcfa > 0

    @property
    def monthly_equivalent_price(self):
        """Tarif mensuel de référence d'un plan annuel (prix ÷ 12 ÷ remise).

        Ex. Premium Annuel à 48 000 FCFA → 48 000 / 9,6 = 5 000 FCFA/mois.
        None pour un plan non annuel.
        """
        if self.is_yearly:
            return int(round(self.price_fcfa / (12 * YEARLY_DISCOUNT_RATE)))
        return None

    @property
    def annual_regular_price(self):
        """Coût de 12 mois au tarif mensuel de référence — base de la remise.

        Ex. Premium Annuel : 5 000 × 12 = 60 000 FCFA. None sinon.
        """
        monthly = self.monthly_equivalent_price
        return monthly * 12 if monthly else None

    @property
    def annual_savings_fcfa(self):
        """Économie réalisée par le plan annuel vs 12 mois mensuels (FCFA)."""
        regular = self.annual_regular_price
        if regular and regular > self.price_fcfa:
            return regular - self.price_fcfa
        return None

    @property
    def discount_percent(self):
        """Remise effective du plan annuel, en pourcentage (ex. 20). None sinon."""
        regular = self.annual_regular_price
        if regular and regular > self.price_fcfa:
            return round((1 - self.price_fcfa / regular) * 100)
        return None


# ---------------------------------------------------------------------------
# Plan gratuit : source de vérité unique
# ---------------------------------------------------------------------------
# Un seul plan à 0 FCFA doit exister. Toute autre définition (anciens seeds
# « Offre Gratuite » à 36500 jours et sans messagerie, etc.) est fusionnée
# vers ce plan canonique par merge_duplicate_free_plans() — appelée à chaque
# ensure_default_subscription_plans() et par la migration de données 0072.
FREE_PLAN_NAME = "Gratuit"
FREE_PLAN_DEFAULTS = {
    "price_fcfa": 0,
    "duration_days": 30,
    "max_proposals_per_month": 5,
    "max_requests_per_month": 3,
    "max_service_offers_per_month": 0,
    "has_messaging": True,
    "has_real_time_notifications": False,
    "is_featured": False,
}
# Anciens noms du plan gratuit dans les seeds / bases existantes.
FREE_PLAN_ALIASES = ["Gratuit", "Offre Gratuite", "Free"]

# ---------------------------------------------------------------------------
# Offre annuelle : « <Plan> Annuel » = 12 mois avec une remise de 20 %
# (prix annuel = mensuel × 12 × 0,8). Source unique pour les variantes
# créées par ensure_default_subscription_plans() et le calcul du cycle
# annuel dans la page d'abonnement.
YEARLY_DISCOUNT_RATE = 0.8
YEARLY_DURATION_DAYS = 365

# Familles de plans payants (mots-clés du nom, comme les alias de
# ensure_default_subscription_plans) : permet de détecter les doublons de
# famille — ex. « Offre Premium » à 10 000 en doublon de « Premium » à 5 000.
PAID_PLAN_FAMILIES = {
    "premium": ("premium", "pro"),
    "business": ("business", "entreprise"),
}


def plan_family(name):
    """Famille d'un plan d'après son nom : 'free', 'premium', 'business' ou None."""
    normalized = (name or "").lower()
    if "gratuit" in normalized or normalized == "free":
        return "free"
    for family, keywords in PAID_PLAN_FAMILIES.items():
        if any(keyword in normalized for keyword in keywords):
            return family
    return None


def get_free_plan(create=True):
    """
    Plan gratuit canonique : recherche déterministe par nom (et anciens
    alias), jamais par `price_fcfa=0` seul — plusieurs plans à 0 FCFA
    rendaient cette recherche ambiguë (30 jours ou 100 ans selon la base).
    """
    for alias in FREE_PLAN_ALIASES:
        plan = SubscriptionPlan.objects.filter(name__iexact=alias).first()
        if plan:
            return plan
    if create:
        return SubscriptionPlan.objects.create(name=FREE_PLAN_NAME, **FREE_PLAN_DEFAULTS)
    return None


def merge_duplicate_free_plans():
    """
    Fusionne les plans à 0 FCFA autres que le plan canonique : les
    abonnements liés sont repointés vers « Gratuit » puis les doublons
    supprimés. Idempotent, sans effet si un seul plan gratuit existe.
    """
    canonical = get_free_plan(create=True)
    duplicates = SubscriptionPlan.objects.filter(price_fcfa=0).exclude(pk=canonical.pk)
    for duplicate in duplicates:
        Subscription.objects.filter(plan=duplicate).update(plan=canonical)
        duplicate.delete()
    return canonical


def ensure_default_subscription_plans():
    """Crée les plans de base si la table est vide pour garantir l'affichage des tarifs."""
    default_plans = [
        {
            "name": FREE_PLAN_NAME,
            **FREE_PLAN_DEFAULTS,
        },
        {
            "name": "Premium",
            "price_fcfa": 5000,
            "duration_days": 30,
            "max_proposals_per_month": 20,
            "max_requests_per_month": 15,
            "max_service_offers_per_month": 15,
            "has_messaging": True,
            "has_real_time_notifications": True,
            "is_featured": True,
        },
        {
            "name": "Business",
            "price_fcfa": 15000,
            "duration_days": 30,
            "max_proposals_per_month": -1,
            "max_requests_per_month": -1,
            "max_service_offers_per_month": -1,
            "has_messaging": True,
            "has_real_time_notifications": True,
            "is_featured": True,
        },
    ]

    plans = []
    for plan_data in default_plans:
        alias_candidates = [plan_data["name"]]
        normalized = plan_data["name"].lower()
        if "gratuit" in normalized:
            alias_candidates.extend(["Offre Gratuite", "Gratuit"])
        elif "premium" in normalized or "pro" in normalized:
            alias_candidates.extend(["Offre Premium", "Premium", "Pro"])
        elif "business" in normalized or "entreprise" in normalized:
            alias_candidates.extend(["Offre Business", "Business", "Entreprise"])

        plan = None
        for alias in alias_candidates:
            plan = SubscriptionPlan.objects.filter(name__iexact=alias).first()
            if plan:
                break

        if plan is None:
            plan = SubscriptionPlan.objects.create(
                name=plan_data["name"],
                price_fcfa=plan_data["price_fcfa"],
                duration_days=plan_data["duration_days"],
                max_proposals_per_month=plan_data["max_proposals_per_month"],
                max_requests_per_month=plan_data["max_requests_per_month"],
                max_service_offers_per_month=plan_data["max_service_offers_per_month"],
                has_messaging=plan_data["has_messaging"],
                has_real_time_notifications=plan_data["has_real_time_notifications"],
                is_featured=plan_data["is_featured"],
            )

        plan.name = plan_data["name"]
        plan.price_fcfa = plan_data["price_fcfa"]
        plan.duration_days = plan_data["duration_days"]
        plan.max_proposals_per_month = plan_data["max_proposals_per_month"]
        plan.max_requests_per_month = plan_data["max_requests_per_month"]
        plan.max_service_offers_per_month = plan_data["max_service_offers_per_month"]
        plan.has_messaging = plan_data["has_messaging"]
        plan.has_real_time_notifications = plan_data["has_real_time_notifications"]
        plan.is_featured = plan_data["is_featured"]
        plan.save()
        plans.append(plan)

    # Variantes annuelles « <Plan> Annuel » : mêmes privilèges que le plan
    # mensuel, durée 365 jours et prix remisé de 20 % (12 × mensuel × 0,8).
    # Elles sont affichées sur la page tarifs ; l'achat au cycle annuel reste
    # par ailleurs possible depuis la page d'abonnement sans variante.
    for plan_data in default_plans:
        if plan_data["price_fcfa"] == 0:
            continue  # pas de variante annuelle du plan gratuit
        yearly_data = {
            **plan_data,
            "name": f"{plan_data['name']} Annuel",
            "price_fcfa": int(plan_data["price_fcfa"] * 12 * YEARLY_DISCOUNT_RATE),
            "duration_days": YEARLY_DURATION_DAYS,
            "is_featured": False,
        }
        plan = SubscriptionPlan.objects.filter(name__iexact=yearly_data["name"]).first()
        if plan is None:
            plan = SubscriptionPlan.objects.create(
                name=yearly_data["name"],
                **{k: v for k, v in yearly_data.items() if k != "name"},
            )
        else:
            for field, value in yearly_data.items():
                setattr(plan, field, value)
            plan.save()
        plans.append(plan)

    # Un seul plan gratuit doit exister : fusion des doublons hérités des
    # anciens seeds (« Offre Gratuite » à 36500 jours, sans messagerie...).
    merge_duplicate_free_plans()
    return plans


class Subscription(models.Model):
    """Abonnement actif d'un utilisateur"""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='user_subscriptions')
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.CASCADE)
    start_date = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField(verbose_name="Date de fin")
    is_active = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        # Consulté à chaque dashboard (quota) et stats admin : filtre
        # user + is_active, tri par date de début desc.
        indexes = [
            models.Index(fields=['user', 'is_active'], name='idx_sub_user_active'),
            models.Index(fields=['is_active', '-start_date'], name='idx_sub_active_start'),
        ]

    def is_valid(self):
        return self.is_active and self.end_date > timezone.now()

    def __str__(self):
        return f"{self.user.email} - {self.plan.name}"

class Conversation(models.Model):
    """Conversation entre un client et un prestataire"""
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='client_conversations'
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='provider_conversations'
    )
    service_request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='conversations',
        null=True,
        blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-updated_at']
        unique_together = ['client', 'provider', 'service_request']

    def __str__(self):
        return f"Conversation entre {self.client.username} et {self.provider.username}"

class Message(models.Model):
    """
    Message individuel au sein d'une conversation.
    Gère l'expéditeur, le contenu et l'état de lecture.
    """
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name='messages'
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='sent_messages'
    )
    content = models.TextField()
    attachment = UnboundedFileField(upload_to='messages/attachments/', null=True, blank=True, verbose_name="Pièce jointe")
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['created_at'] # Chronologie des messages
        # Sous-requête « dernier message de la conversation » (listes de
        # conversations) : filtre conversation + tri created_at desc.
        indexes = [
            models.Index(fields=['conversation', '-created_at'], name='idx_msg_conv_date'),
        ]

    def __str__(self):
        return f"Message de {self.sender.username} - {self.created_at}"

    def save(self, *args, **kwargs):
        if self.content:
            from .utils import sanitize_message_content
            self.content = sanitize_message_content(self.content)
        super().save(*args, **kwargs)

class Notification(models.Model):

    """
    Système de notifications centralisé pour informer les utilisateurs des événements importants
    (nouveaux messages, paiements, mises à jour de missions, etc.).
    """
    class NotificationType(models.TextChoices):
        NEW_PROPOSAL = 'nouvelle_proposition', 'Nouvelle proposition'
        PROPOSAL_ACCEPTED = 'proposition_acceptee', 'Proposition acceptée'
        PROPOSAL_REJECTED = 'proposition_refusee', 'Proposition refusée'
        MESSAGE_RECEIVED = 'message_recu', 'Message reçu'
        MISSION_ENDED = 'fin_mission', 'Fin de mission'
        REQUEST_UPDATED = 'demande_mise_a_jour', 'Demande mise à jour'
        PROFILE_VERIFIED = 'profil_verifie', 'Profil vérifié'
        ACCOUNT_SUSPENDED = 'compte_suspendu', 'Compte suspendu'
        DELIVERY_SUBMITTED = 'livraison_soumise', 'Livraison soumise'
        DELIVERY_ACCEPTED = 'livraison_acceptee', 'Livraison acceptée'
        INVOICE_PAID = 'facture_payee', 'Paiement effectué'
        PAYMENT_RECEIVED = 'paiement_recu', 'Paiement reçu'
        CLIENT_REVIEWED = 'client_evalue', 'Client évalué'
        NEW_MATCHING_REQUEST = 'nouvelle_mission_correspondante', 'Nouvelle mission correspondante'
        DISPUTE_OPENED = 'litige_ouvert', 'Litige ouvert'
        DISPUTE_RESOLVED = 'litige_resolu', 'Litige résolu'
        MISSION_CANCELLED = 'mission_annulee', 'Mission annulée'
        CANCELLATION_REQUESTED = 'annulation_demandee', "Demande d'annulation"
        CANCELLATION_ACCEPTED = 'annulation_acceptee', 'Annulation acceptée'
        CANCELLATION_DECLINED = 'annulation_refusee', 'Annulation refusée'
        PARTIAL_PAYMENT_PROPOSED = 'paiement_partiel_propose', 'Paiement partiel proposé'
        PARTIAL_PAYMENT_ACCEPTED = 'paiement_partiel_accepte', 'Paiement partiel accepté'
        PARTIAL_PAYMENT_DECLINED = 'paiement_partiel_refuse', 'Paiement partiel refusé'
        VERIFICATION_REJECTED = 'verification_refusee', 'Vérification refusée'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    type = models.CharField(max_length=35, choices=NotificationType.choices)
    title = models.CharField(max_length=200)
    message = models.TextField()
    is_read = models.BooleanField(default=False, db_index=True)
    link = models.CharField(max_length=500, blank=True, help_text="URL associée à la notification")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'is_read', '-created_at'], name='idx_notif_user_read'),
        ]

    def __str__(self):
        return f"Notification pour {self.user.username}: {self.title}"


class Review(models.Model):
    """Évaluation d'un prestataire par un client"""
    rating = models.IntegerField(
        choices=[(i, f'{i} étoile{"s" if i > 1 else ""}') for i in range(1, 6)],
        verbose_name="Note (1-5 étoiles)"
    )
    comment = models.TextField(verbose_name="Commentaire")
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reviews_given',
        verbose_name="Client évaluateur"
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reviews_received',
        verbose_name="Prestataire évalué"
    )
    service_request = models.OneToOneField(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='review',
        verbose_name="Demande associée"
    )
    is_verified = models.BooleanField(default=True, verbose_name="Achat vérifié")
    provider_reply = models.TextField(blank=True, verbose_name="Réponse du prestataire")
    reply_at = models.DateTimeField(null=True, blank=True)
    is_public = models.BooleanField(default=False, verbose_name="Est public")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ['provider', 'service_request']

    def __str__(self):
        return f"{self.client.username} → {self.provider.username} ({self.rating}/5)"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.service_request.reveal_reviews()


class PortfolioItem(models.Model):
    """Élément du portfolio d'un prestataire"""
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='portfolio',
        verbose_name="Prestataire"
    )
    title = models.CharField(max_length=200, verbose_name="Titre du projet")
    description = models.TextField(verbose_name="Description")
    image = UnboundedImageField(upload_to='portfolio/', verbose_name="Image du projet")
    project_url = models.URLField(blank=True, verbose_name="URL du projet")
    completion_date = models.DateField(verbose_name="Date de completion")
    tags = models.CharField(
        max_length=500,
        help_text="Tags séparés par des virgules",
        blank=True,
        verbose_name="Tags"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-completion_date']
        verbose_name = "Élément de portfolio"
        verbose_name_plural = "Portfolios"

    def __str__(self):
        return f"{self.provider.username} - {self.title}"


class IssueReport(models.Model):
    """Signalement de problèmes/litiges sur les missions"""
    
    class IssueType(models.TextChoices):
        QUALITY_PROBLEM = 'qualite', 'Problème de qualité'
        DELAY_ISSUE = 'retard', 'Retard de livraison'
        PAYMENT_DISPUTE = 'paiement', 'Litige de paiement'
        COMMUNICATION_ISSUE = 'communication', 'Problème de communication'
        SCOPE_CHANGE = 'perimetre', 'Changement de périmètre'
        MISCONDUCT = 'conduite', 'Conduite inappropriée'
        TECHNICAL_ISSUE = 'technique', 'Problème technique'
        OTHER = 'autre', 'Autre'
    
    class Status(models.TextChoices):
        OPEN = 'ouvert', 'Ouvert'
        INVESTIGATING = 'en_cours', 'En investigation'
        RESOLVED = 'resolu', 'Résolu'
        CLOSED = 'ferme', 'Fermé'
    
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reported_issues',
        verbose_name="Signaleur"
    )
    service_request = models.ForeignKey(
        'ServiceRequest',
        on_delete=models.CASCADE,
        related_name='issue_reports',
        verbose_name="Mission concernée"
    )
    issue_type = models.CharField(
        max_length=20,
        choices=IssueType.choices,
        verbose_name="Type de problème"
    )
    title = models.CharField(
        max_length=200,
        verbose_name="Titre du problème"
    )
    description = models.TextField(
        verbose_name="Description détaillée"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
        verbose_name="Statut"
    )
    priority = models.CharField(
        max_length=10,
        choices=[
            ('low', 'Faible'),
            ('medium', 'Moyen'),
            ('high', 'Élevé'),
            ('urgent', 'Urgent')
        ],
        default='medium',
        verbose_name="Priorité"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Date de signalement")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Dernière mise à jour")
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name="Date de résolution")
    admin_notes = models.TextField(blank=True, verbose_name="Notes de l'administrateur")
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = "Signalement de problème"
        verbose_name_plural = "Signalements de problèmes"
    
    def __str__(self):
        return f"{self.issue_type} - {self.title[:50]}"
    
    def save(self, *args, **kwargs):
        # Mettre à jour la date de résolution si le statut passe à résolu
        if self.status == self.Status.RESOLVED and not self.resolved_at:
            self.resolved_at = timezone.now()
        elif self.status != self.Status.RESOLVED:
            self.resolved_at = None
        super().save(*args, **kwargs)


class ServiceOffer(models.Model):
    """Offre de service d'un prestataire"""
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='service_offers',
        verbose_name="Prestataire"
    )
    title = models.CharField(max_length=200, verbose_name="Titre du service")
    description = models.TextField(verbose_name="Description détaillée")
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Catégorie"
    )
    price_fcfa = models.IntegerField(
        default=0,
        validators=[MinValueValidator(0, "Le prix ne peut pas être négatif.")],
        verbose_name="Prix en FCFA"
    )
    delivery_days = models.IntegerField(
        help_text="Délai de livraison en jours",
        validators=[MinValueValidator(1, "Le délai doit être d'au moins 1 jour.")],
        verbose_name="Délai (jours)"
    )
    is_active = models.BooleanField(default=True, verbose_name="Actif")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Offre de service"
        verbose_name_plural = "Offres de services"

    def __str__(self):
        return f"{self.provider.username} - {self.title} ({self.price_fcfa} FCFA)"


class Proposal(models.Model):
    """
    Offre commerciale soumise par un prestataire pour une demande de mission spécifique.
    Inclut le prix, le délai et un message de motivation.
    """
    class Status(models.TextChoices):
        PENDING = 'pending', 'En attente'
        ACCEPTED = 'accepted', 'Acceptée' # Si acceptée, la mission passe en 'en_cours'
        REJECTED = 'rejected', 'Refusée'
        CANCELLED = 'cancelled', 'Annulée'

    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='proposals',
        verbose_name="Prestataire"
    )
    service_request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='proposals',
        verbose_name="Demande de service"
    )
    price_fcfa = models.IntegerField(default=0, verbose_name="Prix proposé en FCFA")
    message = models.TextField(
        verbose_name="Message personnalisé",
        help_text="Expliquez pourquoi vous êtes le meilleur choix"
    )
    delivery_days = models.IntegerField(verbose_name="Délai de réalisation (jours)")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Statut",
        db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = ['provider', 'service_request']
        # Performances : filtres et jointures très fréquents (listes de
        # missions, propositions, dashboards).
        indexes = [
            models.Index(fields=['service_request', 'status'], name='idx_prop_sr_status'),
            models.Index(fields=['provider', 'status', '-created_at'], name='idx_prop_provider_status'),
        ]

    def __str__(self):
        return f"{self.provider.username} → {self.service_request.title} ({self.status})"


class ActivityLog(models.Model):
    """Journal d'activité pour la sécurité et l'audit"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='activity_logs',
        verbose_name="Utilisateur"
    )
    action = models.CharField(max_length=100, verbose_name="Action")
    description = models.TextField(verbose_name="Description")
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name="Adresse IP"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Log d'activité"
        verbose_name_plural = "Logs d'activité"

    def __str__(self):
        return f"{self.user.username} - {self.action} - {self.created_at}"


class Report(models.Model):
    """Signalement de contenu ou d'utilisateur"""
    class Reason(models.TextChoices):
        CONTENU_INAPPROPRIE = 'contenu_inapproprie', 'Contenu inapproprié'
        ARNAQUE_SUSPECTEE = 'arnaque_suspectee', 'Arnaque suspectée'
        FAUX_PROFIL = 'faux_profil', 'Faux profil'
        HARCELEMENT = 'harcelement', 'Harcèlement'
        OTHER = 'autre', 'Autre'

    class Status(models.TextChoices):
        PENDING = 'en_attente', 'En attente'
        IN_PROGRESS = 'en_cours_examen', 'En cours d\'examen'
        RESOLVED = 'resolu', 'Résolu'
        REJECTED = 'rejete', 'Rejeté'

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reports_made',
        verbose_name="Signaleur"
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reports_received',
        null=True,
        blank=True,
        verbose_name="Utilisateur signalé"
    )
    reported_request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="Demande signalée"
    )
    reported_conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="Conversation signalée"
    )
    reason = models.CharField(
        max_length=30,
        choices=Reason.choices,
        verbose_name="Raison"
    )
    description = models.TextField(verbose_name="Description détaillée")
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Statut"
    )
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reports_handled',
        verbose_name="Traité par"
    )
    admin_notes = models.TextField(null=True, blank=True, verbose_name="Notes de l'administrateur")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Signalement"
        verbose_name_plural = "Signalements"

    def __str__(self):
        return f"Signalement par {self.reporter.username} - {self.get_reason_display()}"


class Dispute(models.Model):
    """
    Litige ouvert sur une mission
    """
    class Reason(models.TextChoices):
        LIVRAISON_NON_CONFORME = 'livraison_non_conforme', 'Livraison non conforme'
        RETARD_IMPORTANT = 'retard_important', 'Retard important'
        TRAVAIL_NON_LIVRE = 'travail_non_livre', 'Travail non livré'
        DESACCORD_MONTANT = 'desaccord_montant', 'Désaccord sur le montant'
        CLIENT_INJOIGNABLE = 'client_injoignable', 'Client injoignable ou non coopératif'
        OTHER = 'autre', 'Autre'

    # Raisons proposées selon la partie qui ouvre le litige : le client se
    # plaint de la prestation reçue, le prestataire du comportement du client ;
    # le désaccord sur le montant et « Autre » concernent les deux parties.
    CLIENT_REASONS = (
        'livraison_non_conforme', 'retard_important', 'travail_non_livre',
        'desaccord_montant', 'autre',
    )
    PROVIDER_REASONS = (
        'client_injoignable', 'desaccord_montant', 'autre',
    )

    @classmethod
    def reasons_for_party(cls, user, mission):
        """Choix de raisons cohérents avec le rôle de `user` sur `mission`."""
        values = cls.CLIENT_REASONS if user == getattr(mission, 'client', None) else cls.PROVIDER_REASONS
        return [(value, cls.Reason(value).label) for value in values]

    class Status(models.TextChoices):
        OPEN = 'ouvert', 'Ouvert'
        PENDING_RESPONSE = 'en_attente_reponse', 'En attente de réponse'
        IN_ARBITRATION = 'en_arbitrage', 'En arbitrage'
        RESOLVED_CLIENT = 'resolu_client', 'Résolu (Faveur Client)'
        RESOLVED_PROVIDER = 'resolu_prestataire', 'Résolu (Faveur Prestataire)'
        RESOLVED_SPLIT = 'resolu_partage', 'Résolu (Partage)'
        CLOSED = 'clos', 'Clos'

    mission = models.ForeignKey(
        ServiceRequest, 
        on_delete=models.CASCADE, 
        related_name='disputes',
        verbose_name="Mission concernée"
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='disputes_opened',
        verbose_name="Ouvert par"
    )
    reason = models.CharField(max_length=50, choices=Reason.choices, verbose_name="Raison")
    description = models.TextField(verbose_name="Description du litige")
    
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.OPEN,
        verbose_name="Statut"
    )
    response_deadline = models.DateTimeField(null=True, blank=True, verbose_name="Date limite de réponse")
    
    opposing_response = models.TextField(null=True, blank=True, verbose_name="Réponse de la partie adverse")
    
    resolution_notes = models.TextField(null=True, blank=True, verbose_name="Notes de résolution (Admin)")
    resolution_split_percentage = models.IntegerField(
        null=True, 
        blank=True, 
        verbose_name="Pourcentage (ex: 50 pour 50/50)",
        help_text="Pourcentage attribué au client (le reste va au prestataire) si resolu_partage."
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='disputes_resolved',
        verbose_name="Résolu par (Admin)"
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Litige"
        verbose_name_plural = "Litiges"
        # Performances : les gardes « litige actif ? » sur la mission filtrent
        # par (mission, status) à chaque affichage de liste.
        indexes = [
            models.Index(fields=['mission', 'status'], name='idx_dispute_mission_status'),
        ]

    def __str__(self):
        return f"Litige #{self.id} sur {self.mission.title} ({self.get_status_display()})"


class DisputeEvidence(models.Model):
    """
    Preuves (fichiers) associées à un litige (soit par le plaignant, soit par le défendeur)
    """
    dispute = models.ForeignKey(Dispute, on_delete=models.CASCADE, related_name='evidence_files')
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='dispute_evidences'
    )
    file = UnboundedFileField(upload_to='disputes/evidences/')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Preuve pour Litige #{self.dispute.id} par {self.submitted_by.username}"
class Delivery(models.Model):
    """
    Permet au prestataire de déposer ses livrables (fichiers, liens, preuves de travail).
    Le client doit valider la livraison pour déclencher la facturation finale.
    """
    service_request = models.ForeignKey(
        ServiceRequest, 
        on_delete=models.CASCADE, 
        related_name='deliveries',
        verbose_name="Demande associée"
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE,
        related_name='deliveries_made',
        verbose_name="Prestataire"
    )
    file = UnboundedFileField(upload_to='deliveries/', verbose_name="Fichier livré")
    description = models.TextField(verbose_name="Commentaires/Preuves de travail")
    created_at = models.DateTimeField(auto_now_add=True)
    is_accepted = models.BooleanField(default=False, verbose_name="Acceptée par le client")
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Livraison"
        verbose_name_plural = "Livraisons"

    def __str__(self):
        return f"Livraison pour {self.service_request.title} par {self.provider.username}"


class CancellationRequest(models.Model):
    """
    Demande bilatérale d'annulation d'une mission en cours (modèle Fiverr).

    L'une des deux parties demande l'annulation ; l'autre dispose de
    `response_deadline` (48 h) pour accepter ou refuser. Sans réponse, une
    tâche planifiée considère la demande comme acceptée et annule la mission
    (remboursement de l'escrow au client). En cas de refus, le demandeur est
    orienté vers l'ouverture d'un litige.
    """
    class Status(models.TextChoices):
        PENDING = 'en_attente', 'En attente'
        ACCEPTED = 'acceptee', 'Acceptée'
        DECLINED = 'refusee', 'Refusée'

    mission = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='cancellation_requests',
        verbose_name='Mission concernée'
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='cancellation_requests_made',
        verbose_name='Demande envoyée par'
    )
    reason = models.TextField(blank=True, verbose_name="Raison de l'annulation")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name='Statut'
    )
    response_deadline = models.DateTimeField(verbose_name='Date limite de réponse')
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cancellation_requests_handled',
        verbose_name='Réponse donnée par'
    )
    responded_at = models.DateTimeField(null=True, blank=True, verbose_name='Date de réponse')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Demande d'annulation"
        verbose_name_plural = "Demandes d'annulation"
        constraints = [
            models.UniqueConstraint(
                fields=['mission'],
                condition=models.Q(status='en_attente'),
                name='unique_pending_cancellation_per_mission',
            )
        ]

    def __str__(self):
        return f"Annulation de {self.mission.title} par {self.requested_by.username}"


class PartialPaymentProposal(models.Model):
    """
    Proposition de paiement partiel émise par le client lorsque le prestataire
    a soumis une livraison jugée incomplète / non conforme.

    Le client propose de libérer seulement `proposed_amount` (au lieu du
    séquestre complet). Si le prestataire accepte, la livraison est validée,
    le montant proposé est versé (commission déduite) et le solde est
    remboursé au client. En cas de refus, le client est orienté vers un litige.
    """
    class Status(models.TextChoices):
        PENDING = 'en_attente', 'En attente'
        ACCEPTED = 'acceptee', 'Acceptée'
        DECLINED = 'refusee', 'Refusée'

    mission = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='partial_payment_proposals',
        verbose_name='Mission concernée'
    )
    delivery = models.ForeignKey(
        Delivery,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='partial_payment_proposals',
        verbose_name='Livraison concernée'
    )
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='partial_payment_proposals_made',
        verbose_name='Proposé par (client)'
    )
    proposed_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name='Montant proposé au prestataire (FCFA)'
    )
    note = models.TextField(blank=True, verbose_name='Justification (optionnel)')
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name='Statut'
    )
    response_deadline = models.DateTimeField(verbose_name='Date limite de réponse')
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='partial_payment_proposals_handled',
        verbose_name='Réponse donnée par (prestataire)'
    )
    responded_at = models.DateTimeField(null=True, blank=True, verbose_name='Date de réponse')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Proposition de paiement partiel'
        verbose_name_plural = 'Propositions de paiement partiel'
        constraints = [
            models.UniqueConstraint(
                fields=['mission'],
                condition=models.Q(status='en_attente'),
                name='unique_pending_partial_payment_per_mission',
            )
        ]

    def __str__(self):
        return f"Paiement partiel {self.proposed_amount} FCFA sur {self.mission.title}"


class ClientReview(models.Model):
    """Évaluation d'un client par un prestataire"""
    rating = models.IntegerField(
        choices=[(i, f'{i} étoile{"s" if i > 1 else ""}') for i in range(1, 6)],
        verbose_name="Note (1-5 étoiles)"
    )
    comment = models.TextField(verbose_name="Commentaire")
    clarity_rating = models.IntegerField(
        choices=[(i, f'{i}/5') for i in range(1, 6)],
        verbose_name="Clarté des instructions",
        default=5
    )
    communication_rating = models.IntegerField(
        choices=[(i, f'{i}/5') for i in range(1, 6)],
        verbose_name="Qualité de la communication",
        default=5
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='client_reviews_given',
        verbose_name="Prestataire évaluateur"
    )
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='client_reviews_received',
        verbose_name="Client évalué"
    )
    service_request = models.OneToOneField(
        ServiceRequest, 
        on_delete=models.CASCADE, 
        related_name='client_evaluation',
        verbose_name="Demande associée"
    )
    is_public = models.BooleanField(default=False, verbose_name="Est public")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Évaluation Client"
        verbose_name_plural = "Évaluations Clients"
        # Dashboard client : filtres (client, is_public). Le prestataire est
        # couvert par l'index natif de la FK.
        indexes = [
            models.Index(fields=['client', 'is_public'], name='idx_creview_client_pub'),
        ]

    def __str__(self):
        return f"{self.provider.username} → {self.client.username} ({self.rating}/5)"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.service_request.reveal_reviews()


class SupportTicket(models.Model):
    """Système de tickets de support client global"""
    class Category(models.TextChoices):
        TECHNICAL = 'technique', 'Problème technique'
        BILLING = 'facturation', 'Facturation & Paiement'
        ACCOUNT = 'compte', 'Gestion du compte'
        GENERAL = 'general', 'Question générale'
        OTHER = 'autre', 'Autre'
    
    class Status(models.TextChoices):
        NEW = 'nouveau', 'Nouveau'
        IN_PROGRESS = 'en_cours', 'En cours'
        PENDING_USER = 'attente_utilisateur', 'En attente du client'
        RESOLVED = 'resolu', 'Résolu'
        CLOSED = 'ferme', 'Fermé'

    class Priority(models.TextChoices):
        LOW = 'faible', 'Faible'
        MEDIUM = 'moyen', 'Moyen'
        HIGH = 'eleve', 'Élevé'
        URGENT = 'urgent', 'Urgent'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_tickets',
        verbose_name="Utilisateur"
    )
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.GENERAL)
    subject = models.CharField(max_length=200, verbose_name="Sujet")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    service_request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='support_tickets',
        help_text="Optionnel : Mission concernée"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    first_response_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Première réponse de l'équipe"
    )

    class Meta:
        ordering = ['-updated_at']
        verbose_name = "Ticket de support"
        verbose_name_plural = "Tickets de support"

    def save(self, *args, **kwargs):
        # Horodate la résolution/clôture (utilisé par les stats SLA).
        if self.status in (self.Status.RESOLVED, self.Status.CLOSED) and not self.resolved_at:
            self.resolved_at = timezone.now()
        elif self.status not in (self.Status.RESOLVED, self.Status.CLOSED):
            self.resolved_at = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.get_status_display()}] {self.subject} - {self.user.username}"

    # ── SLA « réponse en moins de 2 heures » ──
    SLA_HOURS = 2

    @property
    def first_response_duration(self):
        """Délai entre la création du ticket et la première réponse de l'équipe."""
        if self.first_response_at and self.created_at:
            return self.first_response_at - self.created_at
        return None

    @property
    def first_response_display(self):
        """Libellé lisible du délai de première réponse (ex : « 1 h 23 min »)."""
        duration = self.first_response_duration
        if duration is None:
            return None
        total_min = int(duration.total_seconds() // 60)
        if total_min < 60:
            return f"{total_min} min"
        hours, mins = divmod(total_min, 60)
        if hours < 24:
            return f"{hours} h {mins:02d} min"
        days, hours = divmod(hours, 24)
        return f"{days} j {hours} h"

    @property
    def is_within_sla(self):
        """
        True si la première réponse est arrivée en moins de {SLA_HOURS} h,
        False si hors délai, None si pas encore de réponse.
        """
        if self.first_response_at is None:
            return None
        duration = self.first_response_duration
        if duration is None:
            return None
        return duration.total_seconds() <= self.SLA_HOURS * 3600


class SupportMessage(models.Model):
    """Messages échangés au sein d'un ticket de support"""
    ticket = models.ForeignKey(
        SupportTicket,
        on_delete=models.CASCADE,
        related_name='messages'
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE
    )
    message = models.TextField()
    attachment = UnboundedFileField(upload_to='support/attachments/', null=True, blank=True)
    is_admin_reply = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"Message de {self.sender.username} sur {self.ticket.subject}"


class PlatformConfig(models.Model):
    """Configuration globale de la plateforme (taux de commission, seuil de retrait, etc.)."""
    commission_rate = models.DecimalField(
        max_digits=5, decimal_places=4, default=0.1000,
        verbose_name="Taux de commission (0.10 = 10 %)",
        help_text="Pourcentage prélevé sur chaque transaction libérée. Ex : 0.1000 = 10 %",
    )
    withdrawal_auto_approval_threshold = models.DecimalField(
        max_digits=12, decimal_places=2, default=50000,
        verbose_name="Seuil d'auto-approbation des retraits (FCFA)",
        help_text=(
            "Montant au-delà duquel une demande de retrait exige l'approbation "
            "d'un administrateur. Un retrait strictement inférieur à ce seuil est "
            "approuvé automatiquement. Ex : 50000 = les retraits de moins de 50 000 FCFA "
            "sont automatiques, à partir de 50 000 FCFA l'admin doit approuver."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='platform_configs',
    )

    class Meta:
        verbose_name = "Configuration plateforme"
        verbose_name_plural = "Configurations plateforme"

    def __str__(self):
        return f"Commission : {self.commission_rate * 100:.1f} %"

    @classmethod
    def get_commission_rate(cls):
        """Retourne le taux de commission actuel (ou 10 % par défaut)."""
        config = cls.objects.first()
        return config.commission_rate if config else Decimal('0.1000')

    @classmethod
    def get_withdrawal_auto_approval_threshold(cls):
        """Retourne le seuil d'auto-approbation des retraits (50 000 FCFA par défaut).

        Un retrait dont le montant est strictement inférieur à ce seuil est
        approuvé automatiquement ; à partir du seuil, l'admin doit l'approuver.
        """
        config = cls.objects.first()
        if config and config.withdrawal_auto_approval_threshold is not None:
            return config.withdrawal_auto_approval_threshold
        return Decimal('50000')


class PlatformWallet(models.Model):
    """Portefeuille de la plateforme — accumule les commissions perçues."""
    balance = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        verbose_name="Solde disponible (FCFA)",
    )
    total_earned = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        verbose_name="Total commissions reçues (FCFA)",
    )
    total_withdrawn = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        verbose_name="Total viré en banque (FCFA)",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Wallet plateforme"
        verbose_name_plural = "Wallets plateforme"

    def __str__(self):
        return f"Wallet plateforme : {self.balance} FCFA"

    @classmethod
    def get_wallet(cls):
        """Retourne (ou crée) l'unique wallet plateforme."""
        wallet, _ = cls.objects.get_or_create(id=1)
        return wallet


class PlatformPayout(models.Model):
    """Retrait Mobile Money du wallet plateforme vers le compte entreprise."""
    class Status(models.TextChoices):
        PENDING = 'pending', 'En attente'
        APPROVED = 'approved', 'Approuvé'
        COMPLETED = 'completed', 'Versé'
        REJECTED = 'rejected', 'Rejeté'

    amount = models.DecimalField(
        max_digits=14, decimal_places=2,
        verbose_name="Montant du retrait (FCFA)",
    )
    method = models.CharField(
        max_length=30,
        choices=[
            ('orange_money', 'Orange Money'),
            ('moov_money', 'Moov Money'),
            ('wave', 'Wave'),
            ('bank_transfer', 'Virement bancaire'),
        ],
        default='orange_money',
        verbose_name="Méthode de retrait",
    )
    account_name = models.CharField(
        max_length=200, verbose_name="Nom du bénéficiaire",
    )
    account_number = models.CharField(
        max_length=100, verbose_name="Numéro de compte / téléphone",
    )
    bank_name = models.CharField(
        max_length=200, blank=True, verbose_name="Banque / opérateur",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices,
        default=Status.PENDING, db_index=True,
    )
    reference = models.CharField(
        max_length=100, blank=True,
        verbose_name="Référence du retrait",
    )
    # Double validation
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='platform_payouts_approved',
        verbose_name="Approuvé par",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='platform_payouts_processed',
        verbose_name="Versé par",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Retrait plateforme"
        verbose_name_plural = "Retraits plateforme"
        ordering = ['-created_at']

    def __str__(self):
        return f"Retrait {self.amount} FCFA — {self.get_status_display()}"


class AdminPreferences(models.Model):
    """Préférences persistantes de l'administrateur (thème, langue, notifications…)"""

    THEME_CHOICES = [
        ('light', 'Mode Clair'),
        ('dark', 'Mode Sombre'),
    ]
    LANG_CHOICES = [
        ('fr', 'Français'),
        ('en', 'Anglais'),
    ]
    DATE_FORMAT_CHOICES = [
        ('dmy', 'DD/MM/YYYY'),
        ('mdy', 'MM/DD/YYYY'),
    ]
    REPORT_FREQ_CHOICES = [
        ('daily', 'Quotidien'),
        ('weekly', 'Hebdomadaire'),
        ('monthly', 'Mensuel'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='admin_preferences',
        verbose_name="Administrateur",
    )
    theme = models.CharField(max_length=10, choices=THEME_CHOICES, default='light', verbose_name="Thème")
    langue = models.CharField(max_length=5, choices=LANG_CHOICES, default='fr', verbose_name="Langue")
    date_format = models.CharField(max_length=5, choices=DATE_FORMAT_CHOICES, default='dmy', verbose_name="Format de date")
    email_alerts = models.BooleanField(default=True, verbose_name="Alertes Email")
    dashboard_notifications = models.BooleanField(default=True, verbose_name="Notifications Dashboard")
    report_frequency = models.CharField(max_length=10, choices=REPORT_FREQ_CHOICES, default='daily', verbose_name="Fréquence rapports")
    two_fa_enabled = models.BooleanField(default=False, verbose_name="Double Authentification (2FA)")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Préférences Admin"
        verbose_name_plural = "Préférences Administrateurs"

    def __str__(self):
        return f"Préférences de {self.user.username}"


class WithdrawalRequest(models.Model):
    """
    Demande de retrait de fonds (du wallet vers le compte Mobile Money du prestataire)

    Mode hybride (seuil configurable via PlatformConfig) :
    - Montant < seuil → Approuvé automatiquement
    - Montant >= seuil → Approbation admin requise
    """

    # Seuil par défaut si aucune configuration plateforme n'existe
    # (valeur réelle : PlatformConfig.get_withdrawal_auto_approval_threshold())
    AUTO_APPROVAL_THRESHOLD = 50000

    class Status(models.TextChoices):
        PENDING = 'pending', 'En attente'
        APPROVED = 'approved', 'Approuvée'
        PROCESSED = 'processed', 'Traitée'
        REJECTED = 'rejected', 'Rejetée'
        AUTO_APPROVED = 'auto_approved', 'Approuvée automatiquement'

    class PaymentMethod(models.TextChoices):
        ORANGE_MONEY = 'orange_money', 'Orange Money'
        WAVE = 'wave', 'Wave'
        MOOV_MONEY = 'moov_money', 'Moov Money'

    provider = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='withdrawal_requests')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="Montant (FCFA)")
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices, verbose_name="Moyen de paiement")
    payment_details = models.CharField(max_length=255, verbose_name="Détails (Numéro Mobile Money)")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    admin_notes = models.TextField(blank=True, verbose_name="Notes de l'administrateur")
    is_auto_approved = models.BooleanField(default=False, verbose_name="Auto-approuvé")
    
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Demande de retrait"
        verbose_name_plural = "Demandes de retrait"

    def __str__(self):
        return f"Retrait de {self.amount} FCFA par {self.provider.username} ({self.get_status_display()})"

    @property
    def can_auto_approve(self):
        """Vérifie si ce retrait peut être approuvé automatiquement (seuil PlatformConfig)."""
        return self.amount < PlatformConfig.get_withdrawal_auto_approval_threshold()

    def apply_auto_processing(self):
        """Traite entièrement un retrait auto-approuvé, sans intervention admin.

        Passe la demande directement au statut TRAITÉE (« processed ») et crée
        la transaction de suivi (type « withdrawal », statut SUCCESS, référence
        WDR-<id>-<timestamp>), comme le ferait l'action « marquer comme payé »
        de l'admin. Idempotent : ne fait rien si la demande n'est pas en
        statut AUTO_APPROVED, et ne duplique jamais la transaction de suivi.
        """
        if self.status != self.Status.AUTO_APPROVED:
            return False
        if self.processed_at is None:
            self.processed_at = timezone.now()
        self.status = self.Status.PROCESSED
        self.save(update_fields=['status', 'processed_at'])

        # Transaction de suivi — créée une seule fois (idempotence)
        already_tracked = Transaction.objects.filter(
            user=self.provider,
            transaction_type=Transaction.Type.WITHDRAWAL,
            payment_id=f"WDR-{self.id}",
        ).exists()
        if not already_tracked:
            Transaction.objects.create(
                user=self.provider,
                amount=self.amount,
                transaction_type=Transaction.Type.WITHDRAWAL,
                status=Transaction.Status.SUCCESS,
                payment_id=f"WDR-{self.id}",
            )
        return True


class VerificationRequest(models.Model):
    """
    Historique de vérification de profil.

    Depuis la simplification du processus, plus aucun document d'identité
    (CNI, passeport) ni document d'entreprise (RCCM, NIF) n'est exigé : le
    prestataire dont le profil est complet (score 100/100) obtient le badge
    « Profil Vérifié » instantanément, sans revue administrative. Le champ
    document reste disponible pour l'historique des anciennes demandes
    soumises avant cette évolution.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'En attente'
        APPROVED = 'approved', 'Approuvée'
        REJECTED = 'rejected', 'Rejetée'

    class DocumentType(models.TextChoices):
        CNI = 'cni', "Carte Nationale d'Identité (CNI)"
        AUTRE = 'autre', 'Autre document officiel'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='verification_requests'
    )
    document = UnboundedFileField(
        upload_to='verifications/',
        verbose_name="Pièce justificative (PDF, JPG ou PNG)",
        null=True,
        blank=True,
    )
    document_type = models.CharField(
        max_length=20,
        choices=DocumentType.choices,
        default=DocumentType.CNI,
        verbose_name="Type de pièce"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Statut"
    )
    admin_comment = models.TextField(blank=True, verbose_name="Commentaire de l'administrateur")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verification_reviews'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Demande de vérification"
        verbose_name_plural = "Demandes de vérification"

    def __str__(self):
        return f"Vérification de {self.user.username} ({self.get_status_display()})"


class PushDevice(models.Model):
    """Appareil enregistré pour les notifications push Firebase (Android / iOS)."""
    class Platform(models.TextChoices):
        ANDROID = 'android', 'Android'
        IOS = 'ios', 'iOS'
        WEB = 'web', 'Web'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='push_devices',
    )
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=16, choices=Platform.choices)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['user', 'is_active'], name='idx_push_user_active'),
        ]
        verbose_name = "Appareil Push"
        verbose_name_plural = "Appareils Push"

    def __str__(self):
        return f"{self.user.username} ({self.platform})"

