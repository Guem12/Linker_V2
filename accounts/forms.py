from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.forms import UserCreationForm, PasswordResetForm, SetPasswordForm
from django.template import loader
import re
from services.email_service import send_password_reset_email_task
from .models import User, ProviderProfile, ClientProfile
from services import models as services_models

class CustomPasswordResetForm(PasswordResetForm):
    def clean_email(self):
        email = self.cleaned_data.get('email')
        # On ne vérifie plus l'existence ici pour renvoyer un message générique
        return email

class PasswordResetVerifyForm(forms.Form):
    email = forms.EmailField(widget=forms.HiddenInput())
    code = forms.CharField(
        max_length=6,
        min_length=6,
        label="Code de vérification",
        widget=forms.TextInput(attrs={'placeholder': '000000', 'class': 'form-control auth-input text-center fs-2 fw-800', 'style': 'letter-spacing: 0.5em;'})
    )

    def send_mail(self, subject_template_name, email_template_name,
                  context, _from_email, to_email, html_email_template_name=None):
        """
        Envoyer l'email via Celery.
        """
        subject = loader.render_to_string(subject_template_name, context)
        subject = ''.join(subject.splitlines())
        body = loader.render_to_string(email_template_name, context)
        
        html_message = None
        if html_email_template_name is not None:
            html_message = loader.render_to_string(html_email_template_name, context)
        
        try:
            send_password_reset_email_task.delay(
                subject,
                body,
                html_message,
                [to_email]
            )
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Erreur d'envoi d'email (password reset) : {e}")

class CustomSetPasswordForm(SetPasswordForm):
    def clean_new_password1(self):
        password = self.cleaned_data.get('new_password1')
        if len(password) < 8:
            raise ValidationError("Le mot de passe doit contenir au moins 8 caractères.")
        if not re.search(r"\d", password):
            raise ValidationError("Le mot de passe doit contenir au moins un chiffre.")
        if not re.search(r"[A-Z]", password):
            raise ValidationError("Le mot de passe doit contenir au moins une lettre majuscule.")
        return password

class CustomUserCreationForm(UserCreationForm):
    first_name = forms.CharField(
        label="Prénom", 
        required=True,
        widget=forms.TextInput(attrs={
            'pattern': r'^[A-Za-zÀ-ÿ\s\-]+$',
            'title': 'Veuillez saisir uniquement des lettres.',
            'oninput': "this.value = this.value.replace(/[^A-Za-zÀ-ÿ\\s\\-]/g, '');"
        })
    )
    last_name = forms.CharField(
        label="Nom", 
        required=True,
        widget=forms.TextInput(attrs={
            'pattern': r'^[A-Za-zÀ-ÿ\s\-]+$',
            'title': 'Veuillez saisir uniquement des lettres.',
            'oninput': "this.value = this.value.replace(/[^A-Za-zÀ-ÿ\\s\\-]/g, '');"
        })
    )
    email = forms.EmailField(label="Adresse Email", required=True)
    phone_number = forms.CharField(
        label="Numéro de téléphone", 
        required=True,
        max_length=30,
        widget=forms.TextInput(attrs={
            'type': 'tel',
            'pattern': r'^[0-9\-\+\s\(\)]+$',
            'title': 'Veuillez saisir un numéro de téléphone valide (uniquement des chiffres).',
            'oninput': "this.value = this.value.replace(/[^0-9\\+\\-\\s\\(\\)]/g, '');",
            'maxlength': '30'
        })
    )
    role = forms.ChoiceField(choices=[
        ('CLIENT', 'Client'),
        ('PRESTATAIRE', 'Prestataire')
    ], label="Je souhaite m'inscrire en tant que", required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('first_name', 'last_name', 'email', 'phone_number', 'role')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].initial = User.Role.CLIENT
        if not self.data.get('role') and not self.initial.get('role'):
            self.initial['role'] = User.Role.CLIENT

    def clean_phone_number(self):
        phone = self.cleaned_data.get('phone_number', '').strip()
        # Supprime les espaces superflus tout en conservant la validité du format
        cleaned = ''.join(phone.split())
        return cleaned if len(cleaned) <= 30 else phone

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email and User.objects.filter(email=email).exists():
            raise ValidationError(
                "Un compte avec cette adresse email existe déjà. "
                "Connectez-vous ou réinitialisez votre mot de passe."
            )
        return email

    def clean_role(self):
        return self.cleaned_data.get('role') or User.Role.CLIENT

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["email"]
        user.role = self.cleaned_data.get('role') or User.Role.CLIENT
        if commit:
            user.save()
        return user

class ProfileForm(forms.ModelForm):
    class Meta:
        model = ProviderProfile
        fields = [
            'title', 'flat_rate_fcfa', 'quartier', 'region_obj',
            'adresse_complete', 'disponibilite', 'horaires_preferes', 
            'experience_years', 'cv_file', 'identity_document',
        ]
        labels = {
            'flat_rate_fcfa': 'Tarif Forfaitaire (par mission) (FCFA)',
            'region_obj': 'Région',
            'adresse_complete': 'Adresse exacte / Point de repère',
            'disponibilite': 'Disponibilité',
            'horaires_preferes': 'Horaires préférés',
            'experience_years': "Années d'expérience",
        }
        widgets = {
            'flat_rate_fcfa': forms.NumberInput(attrs={'step': 1000, 'placeholder': 'Tarif indicatif en FCFA'}),
            'quartier': forms.Select(attrs={'class': 'form-select'}),
            'region_obj': forms.Select(attrs={'class': 'form-select'}),
            'localisation_type': forms.Select(attrs={'class': 'form-select'}),
            'adresse_complete': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Ex: Rue 12, Porte 45, près de la mosquée'}),
            'disponibilite': forms.Select(attrs={'class': 'form-select'}),
            'horaires_preferes': forms.Select(attrs={'class': 'form-select'}),
            'experience_years': forms.NumberInput(attrs={'min': 0, 'class': 'form-control'}),
            'cv_file': forms.FileInput(attrs={'accept': '.pdf,.doc,.docx'}),
            'identity_document': forms.FileInput(attrs={'accept': 'image/jpeg,image/png'}),
        }
    
    # Champs personnalisés pour les compétences (Convertis en champs de saisie libre)
    competences = forms.CharField(
        label="Compétences (séparez par des virgules)",
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control custom-form-control modern-select-multiple', 'placeholder': 'Ex: Python, Marketing Digital, Design UX'})
    )
    
    competence_principale = forms.CharField(
        label="Compétence principale",
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control custom-form-control', 'placeholder': 'Ex: Développement Web'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Rendre la plupart des champs facultatifs pour faciliter l'onboarding
        for field in self.fields.values():
            field.required = False
        
        # La pièce d'identité est obligatoire
        self.fields['identity_document'].required = True
            
        # Remplir les champs avec les données existantes si modification
        if kwargs.get('instance') and kwargs['instance'].pk:
            profile = kwargs['instance']
            self.initial['competences'] = ', '.join([c.nom for c in profile.competences.all()])
            if profile.competence_principale:
                self.initial['competence_principale'] = profile.competence_principale.nom
            # Si un document existe déjà, ne pas le requérir à nouveau
            if profile.identity_document:
                self.fields['identity_document'].required = False

    def _validate_identity_document(self, file_obj):
        """Valide que la pièce d'identité est une image JPG ou PNG (max 5 Mo)."""
        if not file_obj:
            return
        if not hasattr(file_obj, 'content_type'):
            return
        max_size_mb = 5
        if file_obj.size > max_size_mb * 1024 * 1024:
            self.add_error('identity_document', f'Le fichier dépasse la taille maximale de {max_size_mb} Mo.')
            return
        allowed = ['image/jpeg', 'image/png', 'image/jpg']
        file_type = file_obj.content_type or ''
        if file_type not in allowed:
            self.add_error('identity_document', 'La pièce d\'identité doit être une image JPG ou PNG.')

    def clean(self):
        cleaned_data = super().clean()
        quartier = cleaned_data.get('quartier')
        region_obj = cleaned_data.get('region_obj')
        
        if quartier and region_obj:
            raise forms.ValidationError("Vous ne pouvez pas sélectionner à la fois un Quartier et une Région. L'utilisateur ne peut être dans deux endroits.")

        # Validation de la pièce d'identité
        self._validate_identity_document(cleaned_data.get('identity_document'))

        return cleaned_data

    def save(self, commit=True):
        # Ne pas sauvegarder immédiatement
        profile = super().save(commit=False)
        
        # Gestion de la compétence principale
        comp_principale_name = self.cleaned_data.get('competence_principale')
        if comp_principale_name:
            comp_principale, _ = services_models.Competence.objects.get_or_create(
                nom__iexact=comp_principale_name.strip(),
                defaults={'nom': comp_principale_name.strip(), 'categorie': 'developpement_tech'}
            )
            profile.competence_principale = comp_principale
        else:
            profile.competence_principale = None
            
        if commit:
            profile.save()
            
            # Gestion des compétences multiples
            comp_names = [c.strip() for c in self.cleaned_data.get('competences', '').split(',') if c.strip()]
            comps = []
            for name in comp_names:
                c, _ = services_models.Competence.objects.get_or_create(
                    nom__iexact=name,
                    defaults={'nom': name, 'categorie': 'developpement_tech'}
                )
                comps.append(c)
            profile.competences.set(comps)
            
        return profile

class UserUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['avatar', 'first_name', 'last_name', 'email', 'phone_number', 'city', 'country', 'bio']
        labels = {
            'avatar': 'Photo de profil',
            'first_name': 'Prénom',
            'last_name': 'Nom de famille',
            'email': 'Adresse email',
            'phone_number': 'Numéro de téléphone',
            'city': 'Ville',
            'country': 'Pays',
            'bio': 'Biographie'
        }
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 8, 'placeholder': 'Parlez un peu de vous...'}),
            'country': forms.TextInput(attrs={'readonly': 'readonly', 'value': 'Mali', 'class': 'form-control bg-light'}),
            'city': forms.TextInput(attrs={'readonly': 'readonly', 'class': 'form-control bg-light', 'placeholder': 'Déterminé automatiquement'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Email est obligatoire, le reste est facultatif
        for field_name, field in self.fields.items():
            if field_name != 'email':
                field.required = False

    def clean_avatar(self):
        return self.cleaned_data.get('avatar')


class ClientProfileForm(forms.ModelForm):
    """Formulaire pour le profil client — documents d'identité séparés."""
    class Meta:
        model = ClientProfile
        fields = [
            'budget_avg', 'quartier', 'region_obj',
            'identity_document_cni',
            'identity_document_autre',
        ]
        labels = {
            'budget_avg': 'Budget moyen par mission',
            'quartier': 'Quartier',
            'region_obj': 'Région',
            'identity_document_cni': 'Carte d\'identité',
            'identity_document_autre': 'Autre document officiel',
        }
        help_texts = {
            'budget_avg': 'Indiquez votre budget habituel par mission. Ex : 50 000, 150 000...'
        }
        widgets = {
            'budget_avg': forms.NumberInput(attrs={
                'step': 1,
                'min': 0,
                'placeholder': 'Ex : 50000',
            }),
            'quartier': forms.Select(attrs={'class': 'form-select'}),
            'region_obj': forms.Select(attrs={'class': 'form-select'}),
            'identity_document_cni': forms.FileInput(attrs={
                'class': 'form-control custom-form-control d-none',
                'accept': 'image/*',
                'id': 'id_doc_cni',
            }),
            'identity_document_autre': forms.FileInput(attrs={
                'class': 'form-control custom-form-control d-none',
                'accept': 'image/*,.pdf',
                'id': 'id_doc_autre',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = False

    def _validate_doc_file(self, field_name, file_obj, allow_pdf=False):
        """Valide un fichier document : taille max 5 Mo, type autorisé."""
        if not file_obj:
            return
        # Ignorer la validation pour les FieldFile (fichiers déjà uploadés)
        if not hasattr(file_obj, 'content_type'):
            # C'est un FieldFile existant, pas un nouveau upload
            return
        max_size_mb = 5
        if file_obj.size > max_size_mb * 1024 * 1024:
            self.add_error(field_name, f'Le fichier dépasse la taille maximale de {max_size_mb} Mo.')
            return
        file_type = file_obj.content_type or ''
        allowed_image = ['image/jpeg', 'image/png', 'image/jpg']
        allowed_pdf = ['application/pdf']
        if allow_pdf:
            if file_type not in allowed_image and file_type not in allowed_pdf:
                self.add_error(field_name, 'Le fichier doit être une image (JPG, PNG) ou un PDF.')
        else:
            if file_type not in allowed_image:
                self.add_error(field_name, 'Le fichier doit être une image (JPG ou PNG).')

    def clean(self):
        cleaned_data = super().clean()
        quartier = cleaned_data.get('quartier')
        region_obj = cleaned_data.get('region_obj')

        if quartier and region_obj:
            raise forms.ValidationError("Vous ne pouvez pas sélectionner à la fois un Quartier et une Région. L'utilisateur ne peut être dans deux endroits.")

        # Validation des documents d'identité
        self._validate_doc_file('identity_document_cni', cleaned_data.get('identity_document_cni'))
        self._validate_doc_file('identity_document_autre', cleaned_data.get('identity_document_autre'), allow_pdf=True)

        return cleaned_data
