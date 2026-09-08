import secrets
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from services.models import Competence
from .fields import UnboundedFileField, UnboundedImageField

class User(AbstractUser):
    class Role(models.TextChoices):
        CLIENT = 'CLIENT', 'Client'
        PRESTATAIRE = 'PRESTATAIRE', 'Prestataire'
        ADMIN = 'ADMIN', 'Administrateur'

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CLIENT, db_index=True)
    phone_number = models.CharField(max_length=15, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, blank=True)
    
    # Contact et paiement 
    phone_verified = models.BooleanField(default=False, verbose_name="Téléphone vérifié")
    phone_verification_code = models.CharField(max_length=6, blank=True, verbose_name="Code de vérification téléphone")
    avatar = UnboundedImageField(upload_to='avatars/', null=True, blank=True)
    bio = models.TextField(blank=True, verbose_name="Biographie")
    email_verified = models.BooleanField(default=True)
    verification_code = models.CharField(max_length=128, blank=True)
    verification_code_expires = models.DateTimeField(null=True, blank=True)
    verification_attempts = models.PositiveSmallIntegerField(default=0)
    verification_last_sent_at = models.DateTimeField(null=True, blank=True)
    verification_locked_until = models.DateTimeField(null=True, blank=True)
    
    # Nouveaux champs pour gestion de compte avancée
    is_active_account = models.BooleanField(default=True, verbose_name="Compte actif", db_index=True)
    is_verified_profile = models.BooleanField(default=False, verbose_name="Profil vérifié", db_index=True)
    is_deleted = models.BooleanField(default=False, verbose_name="Compte supprimé", db_index=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    account_created_at = models.DateTimeField(auto_now_add=True, null=True, db_index=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    @property
    def is_online(self):
        from django.core.cache import cache
        return bool(cache.get(f"seen_{self.id}"))

    @property
    def last_seen(self):
        from django.core.cache import cache
        return cache.get(f"last_seen_{self.id}")

    @property
    def display_name(self):
        if self.first_name or self.last_name:
            return f"{self.first_name} {self.last_name}".strip()
        return self.username


    def issue_verification_code(self, *, lifetime_minutes=15):
        raw_code = f"{secrets.randbelow(90000) + 10000:05d}"
        now = timezone.now()
        self.verification_code = make_password(raw_code)
        self.verification_code_expires = now + timedelta(minutes=lifetime_minutes)
        self.verification_attempts = 0
        self.verification_locked_until = None
        self.verification_last_sent_at = now
        return raw_code

    def clear_verification_code(self):
        self.verification_code = ''
        self.verification_code_expires = None
        self.verification_attempts = 0
        self.verification_last_sent_at = None
        self.verification_locked_until = None

    def is_verification_locked(self):
        return bool(self.verification_locked_until and self.verification_locked_until > timezone.now())

    def seconds_until_verification_unlock(self):
        if not self.is_verification_locked():
            return 0
        return max(int((self.verification_locked_until - timezone.now()).total_seconds()), 0)

    def seconds_until_verification_resend(self, *, cooldown_seconds=60):
        if not self.verification_last_sent_at:
            return 0
        remaining = cooldown_seconds - int((timezone.now() - self.verification_last_sent_at).total_seconds())
        return max(remaining, 0)

    def verify_code(self, submitted_code, *, max_attempts=5, lock_minutes=15):
        now = timezone.now()
        normalized_code = ''.join(ch for ch in str(submitted_code or '') if ch.isdigit())

        if self.is_verification_locked():
            return 'locked'

        if not self.verification_code or not self.verification_code_expires:
            return 'missing'

        if self.verification_code_expires <= now:
            self.clear_verification_code()
            return 'expired'

        if not normalized_code or not check_password(normalized_code, self.verification_code):
            self.verification_attempts += 1
            if self.verification_attempts >= max_attempts:
                self.verification_locked_until = now + timedelta(minutes=lock_minutes)
                return 'locked'
            return 'invalid'

        self.verification_attempts = 0
        self.verification_locked_until = None
        return 'valid'

class ClientProfile(models.Model):

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='client_profile')
    budget_avg = models.PositiveIntegerField(null=True, blank=True, verbose_name="Budget moyen (FCFA)")
    quartier = models.ForeignKey('services.Quartier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Quartier")
    region_obj = models.ForeignKey('services.Region', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Région (Mali)")
    identity_document_cni = UnboundedFileField(
        upload_to='client_identities/cni/',
        blank=True,
        null=True,
        verbose_name="Carte d'identité"
    )
    identity_document_autre = UnboundedFileField(
        upload_to='client_identities/autre/',
        blank=True,
        null=True,
        verbose_name="Autre document officiel"
    )

    def __str__(self):
        return f"Client: {self.user.username}"

    def get_identity_documents_dict(self):
        """Retourne un dict des documents d'identité."""
        return {
            'cni': self.identity_document_cni,
            'autre': self.identity_document_autre,
        }

    def has_all_required_documents(self):
        """Vérifie si les documents requis (Carte d'identité) sont uploadés."""
        return bool(self.identity_document_cni)

class ProviderProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='provider_profile')
    title = models.CharField(max_length=200, verbose_name="Titre professionnel", blank=True)
    competences = models.ManyToManyField('services.Competence', blank=True, verbose_name="Compétences")
    competence_principale = models.ForeignKey('services.Competence', on_delete=models.SET_NULL, null=True, blank=True, related_name='competence_principale_providers', verbose_name="Compétence principale")
    niveau_competence = models.CharField(max_length=20, choices=Competence.Niveau.choices, default=Competence.Niveau.INTERMEDIAIRE, verbose_name="Niveau de compétence")
    experience_years = models.IntegerField(default=0, verbose_name="Années d'expérience")
    flat_rate_fcfa = models.IntegerField(null=True, blank=True, verbose_name="Tarif Forfaitaire (par mission) en FCFA")
    
    # Localisation
    quartier = models.ForeignKey('services.Quartier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Quartier")
    region_obj = models.ForeignKey('services.Region', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Région (Mali)")
    localisation_type = models.CharField(max_length=20, choices=[
        ('mali, bamako', 'Mali, Bamako'),
        ('autre', 'Autre')
    ], default='mali, bamako', verbose_name="Type de localisation")
    adresse_complete = models.TextField(blank=True, verbose_name="Adresse complète")
    
    # Disponibilité et horaires
    disponibilite = models.CharField(max_length=20, choices=[
        ('immediate', 'Immédiate'),
        ('3jours', 'Dans 3 jours'),
        ('1semaine', 'Dans 1 semaine'),
        ('devis', 'Sur devis')
    ], default='immediate', verbose_name="Disponibilité")
    horaires_preferes = models.CharField(max_length=20, choices=[
        ('matin', 'Matin'),
        ('apresmidi', 'Après-midi'),
        ('soir', 'Soir'),
        ('journee', 'Journée complète'),
        ('weekend', 'Week-end'),
        ('247', '24/7')
    ], default='journee', verbose_name="Horaires préférés")
    
    # Expérience et statistiques
    # categorie_experience est dérivée automatiquement de experience_years à
    # chaque sauvegarde (voir save()) : le badge affiché côté admin et les
    # filtres clients correspondent toujours aux années saisies.
    categorie_experience = models.CharField(max_length=50, choices=[
        ('junior', 'Junior (0-2 ans)'),
        ('intermediaire', 'Intermédiaire (2-5 ans)'),
        ('senior', 'Senior (5-10 ans)'),
        ('expert', 'Expert (10+ ans)')
    ], default='junior', verbose_name="Catégorie d'expérience")
    nombre_missions_realisees = models.IntegerField(default=0, verbose_name="Nombre de missions réalisées")
    taux_succes = models.FloatField(default=0.0, verbose_name="Taux de succès (%)")
    temps_reponse_moyen = models.FloatField(default=24.0, verbose_name="Temps de réponse moyen (heures)")
    
    # Performance et réputation
    reputation_score = models.FloatField(default=0.0, verbose_name="Score de réputation")
    completed_missions = models.IntegerField(default=0, verbose_name="Missions terminées")
    cancelled_missions = models.IntegerField(default=0, verbose_name="Missions annulées")
    total_earned_fcfa = models.IntegerField(default=0, verbose_name="Total gagné en FCFA")
    
    # Fichiers
    cv_file = UnboundedFileField(upload_to='cvs/', blank=True, null=True, verbose_name="CV (fichier)")
    identity_document = UnboundedImageField(
        upload_to='provider_identities/',
        blank=False,
        null=True,
        verbose_name="Pièce d'identité (Carte nationale / Passeport)"
    )

    @staticmethod
    def derive_categorie_experience(years):
        """Catégorie d'expérience correspondant à un nombre d'années.

        junior 0-2 · intermédiaire 2-5 · senior 5-10 · expert 10+.
        Utilisée par save() pour garder categorie_experience synchronisée
        avec experience_years (même logique que les commandes de seed).
        """
        if years <= 2:
            return 'junior'
        if years <= 5:
            return 'intermediaire'
        if years <= 10:
            return 'senior'
        return 'expert'

    def save(self, *args, **kwargs):
        # Synchronise toujours la catégorie avec les années saisies.
        self.categorie_experience = self.derive_categorie_experience(
            self.experience_years or 0
        )
        super().save(*args, **kwargs)

    @property
    def is_available(self):
        """Détermine si le prestataire est disponible selon sa disponibilité"""
        return self.disponibilite in ['immediate', '3jours', '1semaine']
    
    def __str__(self):
        return f"Prestataire: {self.user.username} - {self.title}"



class Education(models.Model):
    """Formation / diplôme d'un prestataire"""
    provider_profile = models.ForeignKey(
        ProviderProfile,
        on_delete=models.CASCADE,
        related_name='educations',
        verbose_name="Profil prestataire"
    )
    diplome = models.CharField(max_length=200, verbose_name="Diplôme / Formation")
    etablissement = models.CharField(max_length=200, verbose_name="Établissement")
    annee_obtention = models.PositiveIntegerField(verbose_name="Année d'obtention")
    mention = models.CharField(max_length=100, blank=True, verbose_name="Mention")
    photo = UnboundedImageField(
        upload_to='educations/',
        blank=True,
        null=True,
        verbose_name="Photo du diplôme",
        help_text="Photo ou scan de votre diplôme (optionnel)"
    )

    class Meta:
        ordering = ['-annee_obtention']
        verbose_name = "Formation"
        verbose_name_plural = "Formations"

    @property
    def is_pdf(self):
        """True si la photo est un fichier PDF"""
        return bool(self.photo and self.photo.name.lower().endswith('.pdf'))

    def __str__(self):
        return f"{self.diplome} — {self.etablissement} ({self.annee_obtention})"


class PasswordResetCode(models.Model):
    """Code de réinitialisation de mot de passe pour l'admin"""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='password_reset_codes')
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Code de réinitialisation"
        verbose_name_plural = "Codes de réinitialisation"

    def __str__(self):
        return f"Reset code for {self.user.email} ({'used' if self.is_used else 'active'})"

    def is_valid(self):
        return (
            not self.is_used
            and self.expires_at > timezone.now()
            and self.attempts < 5
        )
