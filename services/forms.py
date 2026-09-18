from django import forms
from django.db.models import Q
from .it_choices import (
    IT_CATEGORY_CHOICES,
    IT_SPECIALTY_CHOICES,
    IT_TITLE_CHOICES,
    REGION_SELECT_CHOICES,
    QUARTIER_SELECT_CHOICES,
)
from .models import ServiceRequest, Message, Review, PortfolioItem, ServiceOffer, Proposal, Report, Delivery, ClientReview, IssueReport, SupportTicket, SupportMessage
from accounts.models import Education


class VerificationRequestForm(forms.Form):
    """
    Vérification de profil sans document : plus aucune pièce d'identité
    (CNI, passeport) ni document d'entreprise (RCCM, NIF) n'est demandée.
    Le prestataire certifie simplement l'exactitude des informations de
    son profil (auto-déclaration).
    """
    confirm = forms.BooleanField(
        label="Je certifie que les informations de mon profil sont exactes et à jour.",
        required=True,
        error_messages={
            'required': 'Veuillez cocher la case pour activer la vérification.',
        },
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class SupportTicketForm(forms.ModelForm):
    """Formulaire pour créer un ticket de support"""
    class Meta:
        model = SupportTicket
        fields = ['category', 'subject', 'priority', 'service_request']
        widgets = {
            'category': forms.Select(attrs={'class': 'form-select'}),
            'subject': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Problème de paiement, bug technique...'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'service_request': forms.Select(attrs={'class': 'form-select'}),
        }
        labels = {
            'category': 'Catégorie',
            'subject': 'Sujet de votre demande',
            'priority': 'Priorité',
            'service_request': 'Mission concernée (optionnel)'
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user:
            # Filtrer les missions pour ne montrer que celles de l'utilisateur
            self.fields['service_request'].queryset = ServiceRequest.objects.filter(
                Q(client=user) | Q(proposals__provider=user)
            ).distinct()
        
        self.fields['priority'].choices = [
            ('faible', '🟢 Faible'),
            ('moyen', '🟡 Moyen'),
            ('eleve', '🔴 Élevé'),
            ('urgent', '🚨 Urgent')
        ]


class SupportMessageForm(forms.ModelForm):
    """Formulaire pour envoyer un message dans un ticket de support"""
    class Meta:
        model = SupportMessage
        fields = ['message', 'attachment']
        widgets = {
            'message': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Votre réponse...'}),
            'attachment': forms.FileInput(attrs={'class': 'form-control'}),
        }
        labels = {
            'message': '',
            'attachment': 'Pièce jointe (optionnel)'
        }


class EmailVerificationCodeForm(forms.Form):
    code = forms.CharField(
        label="Code de verification",
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
            'placeholder': '123456',
        }),
    )

    def clean_code(self):
        code = ''.join(ch for ch in self.cleaned_data['code'] if ch.isdigit())
        if len(code) != 6:
            raise forms.ValidationError("Entrez un code valide a 6 chiffres.")
        return code

class ServiceRequestForm(forms.ModelForm):
    # Plateforme 100 % informatique : ces champs sont des listes prédéfinies (select).
    category_text = forms.CharField(
        label="Catégorie Majeure", max_length=100, required=False,
        widget=forms.Select(choices=IT_CATEGORY_CHOICES, attrs={'class': 'form-select'})
    )
    subcategory_text = forms.CharField(
        label="Spécialité", max_length=100, required=False,
        widget=forms.Select(choices=IT_SPECIALTY_CHOICES, attrs={'class': 'form-select'})
    )
    region_text = forms.CharField(
        label="Région/Ville", max_length=100, required=False,
        widget=forms.Select(choices=REGION_SELECT_CHOICES, attrs={'class': 'form-select'})
    )
    quartier_text = forms.CharField(
        label="Quartier de la mission", max_length=100, required=False,
        widget=forms.Select(choices=QUARTIER_SELECT_CHOICES, attrs={'class': 'form-select'})
    )

    class Meta:
        model = ServiceRequest
        fields = [
            'title', 'description', 
            'budget_fcfa', 'deadline', 'experience_years_required', 
            'city', 'country', 'status', 'attachment'
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'budget_fcfa': forms.NumberInput(attrs={'step': 1000, 'placeholder': '50000', 'min': 1000, 'required': True}),
            'deadline': forms.DateInput(attrs={'type': 'date'}),
            'status': forms.HiddenInput(),  # Hidden by default, set in view
        }
        labels = {
            'budget_fcfa': "Budget (FCFA) *",
            'deadline': "Délai de réalisation",
            'experience_years_required': "Nombre d'années d'expérience requis",
            'city': "Ville de la mission (ex: Bamako)",
            'country': "Pays de la mission",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Le titre de la mission est choisi dans le référentiel informatique
        self.fields['title'].widget = forms.Select(
            choices=IT_TITLE_CHOICES, attrs={'class': 'form-select'}
        )
        if self.instance.pk:
            if self.instance.category:
                self.fields['category_text'].initial = self.instance.category.name
            if self.instance.subcategory:
                self.fields['subcategory_text'].initial = self.instance.subcategory.name
            if getattr(self.instance, 'region_obj', None):
                self.fields['region_text'].initial = self.instance.region_obj.nom
            if self.instance.quartier_mission:
                self.fields['quartier_text'].initial = self.instance.quartier_mission.nom
        if not self.instance.pk:
            self.fields['status'].initial = ServiceRequest.Status.OPEN
            # Par défaut, proposer le premier titre du référentiel informatique
            default_title = self.initial.get('title')
            if not default_title or default_title == 'Nouvelle demande':
                self.initial['title'] = IT_TITLE_CHOICES[0][0]
        # Garder sélectionnables les anciennes valeurs (offres, demandes existantes)
        for field_name in ('title', 'category_text', 'subcategory_text', 'region_text', 'quartier_text'):
            value = self.initial.get(field_name)
            if value is None:
                value = getattr(self.fields[field_name], 'initial', None)
            if value:
                choices = list(self.fields[field_name].widget.choices)
                if value not in [c[0] for c in choices]:
                    choices.append((value, value))
                    self.fields[field_name].widget.choices = choices

    def save(self, commit=True):
        instance = super().save(commit=False)
        
        cat_text = self.cleaned_data.get('category_text')
        if cat_text:
            from .models import Category
            cat, _ = Category.objects.get_or_create(name=cat_text)
            instance.category = cat
            
        subcat_text = self.cleaned_data.get('subcategory_text')
        if subcat_text:
            from .models import SubCategory
            if cat_text:
                cat = instance.category
                subcat, _ = SubCategory.objects.get_or_create(name=subcat_text, category=cat)
            else:
                from .models import Category
                default_cat, _ = Category.objects.get_or_create(name="Autre")
                subcat, _ = SubCategory.objects.get_or_create(name=subcat_text, category=default_cat)
            instance.subcategory = subcat
            
        region_text = self.cleaned_data.get('region_text')
        if region_text:
            from .models import Region
            import uuid
            region, _ = Region.objects.get_or_create(nom=region_text, defaults={'code': f'REG-{str(uuid.uuid4())[:4]}'})
            instance.region_obj = region
            
        quartier_text = self.cleaned_data.get('quartier_text')
        if quartier_text:
            from .models import Quartier
            quartier, _ = Quartier.objects.get_or_create(nom=quartier_text, defaults={'commune': 'commune_1'})
            instance.quartier_mission = quartier

        if commit:
            instance.save()
            self.save_m2m()
        return instance

    def clean_title(self):
        """Modération du titre : complétude + contenus interdits."""
        title = self.cleaned_data.get('title') or ''
        from .utils import (
            check_brief_completeness, find_forbidden_brief_content,
            brief_moderation_message,
        )
        problems = check_brief_completeness(title=title)
        forbidden = find_forbidden_brief_content(title)
        if problems or forbidden:
            raise forms.ValidationError(brief_moderation_message(problems, forbidden))
        return title

    def clean_description(self):
        """Modération de la description : complétude + contenus interdits."""
        description = self.cleaned_data.get('description') or ''
        from .utils import (
            check_brief_completeness, find_forbidden_brief_content,
            brief_moderation_message,
        )
        # La complétude du titre relève de clean_title ; ici on ne cumule que
        # les problèmes de la description.
        problems = check_brief_completeness(description=description)
        forbidden = find_forbidden_brief_content(description)
        if problems or forbidden:
            raise forms.ValidationError(brief_moderation_message(problems, forbidden))
        return description

    def clean_attachment(self):
        attachment = self.cleaned_data.get('attachment')
        if attachment:
            if attachment.size > 15 * 1024 * 1024:  # 15 Mo max pour les cahiers des charges
                raise forms.ValidationError("La taille du fichier ne doit pas dépasser 15 Mo.")
            dangerous_extensions = ['exe', 'bat', 'sh', 'php', 'js', 'py', 'vbs', 'cmd']
            ext = attachment.name.split('.')[-1].lower()
            if ext in dangerous_extensions:
                raise forms.ValidationError(f"Fichier refusé : l'extension .{ext} n'est pas sécurisée.")

            # Modération Upwork : le cahier des charges sera visible par les
            # prestataires — on y détecte les coordonnées de contact direct.
            # L'extraction est adaptée au format : PDF → couche texte réelle,
            # texte brut → décodage, binaires (docx, zip…) → pas d'analyse
            # (leur décodage produit des faux positifs massifs qui bloquent
            # des documents parfaitement propres).
            from .utils import detect_contact_info, CONTACT_LABELS, extract_text_from_attachment
            try:
                raw = attachment.read()
            except Exception:
                raw = b''
            finally:
                attachment.seek(0)  # indispensable : le fichier sera relu à l'enregistrement
            text = extract_text_from_attachment(raw, attachment.name)
            found = detect_contact_info(text)
            if found:
                labels = [CONTACT_LABELS[t] for t in found]
                raise forms.ValidationError(
                    "⚠️ Publication bloquée : le cahier des charges contient "
                    f"{' et '.join(labels)}. Les coordonnées de contact direct sont "
                    "interdites dans les annonces (elles exposent le client et le "
                    "prestataire). Retirez-les du document et passez par la messagerie "
                    "sécurisée de la plateforme."
                )
        return attachment
    
    def clean_budget_fcfa(self):
        budget = self.cleaned_data.get('budget_fcfa')
        if not budget or budget == 0:
            raise forms.ValidationError("Le budget est obligatoire et doit être supérieur à 0 FCFA.")
        if budget < 1000:
            raise forms.ValidationError("Le budget minimum est 1 000 FCFA.")
        return budget


class MessageForm(forms.ModelForm):
    """Formulaire pour envoyer un message"""
    class Meta:
        model = Message
        fields = ['content', 'attachment']
        widgets = {
            'content': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Écrivez votre message...'}),
            'attachment': forms.FileInput(attrs={'class': 'd-none', 'id': 'message-attachment-input', 'accept': '.pdf,.doc,.docx,.xls,.xlsx,.zip,.jpg,.jpeg,.png,.gif,.webp'})
        }
        labels = {
            'content': '',
            'attachment': ''
        }

    def clean_content(self):
        content = self.cleaned_data.get('content') or ''
        from .utils import message_moderation_error
        err = message_moderation_error(content)
        if err:
            raise forms.ValidationError(err)
        return content

    def clean_attachment(self):
        attachment = self.cleaned_data.get('attachment')
        if attachment:
            if attachment.size > 10 * 1024 * 1024:  # 10 Mo max
                raise forms.ValidationError("La taille du fichier ne doit pas dépasser 10 Mo.")
            valid_extensions = ['pdf', 'doc', 'docx', 'xls', 'xlsx', 'zip', 'jpg', 'jpeg', 'png', 'gif', 'webp']
            ext = attachment.name.split('.')[-1].lower()
            if ext not in valid_extensions:
                raise forms.ValidationError(f"Format invalide. Extensions acceptées : {', '.join(valid_extensions)}")
        return attachment


class ReviewForm(forms.ModelForm):
    """Formulaire d'évaluation d'un prestataire"""
    class Meta:
        model = Review
        fields = ['rating', 'comment']
        widgets = {
            'rating': forms.RadioSelect(attrs={'class': 'rating-input'}),
            'comment': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Partagez votre expérience avec ce prestataire...'
            }),
        }
        labels = {
            'rating': 'Note',
            'comment': 'Commentaire'
        }


class ReviewReplyForm(forms.ModelForm):
    """Formulaire pour le droit de réponse du prestataire"""
    class Meta:
        model = Review
        fields = ['provider_reply']
        widgets = {
            'provider_reply': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Votre réponse à cet avis...'
            }),
        }
        labels = {
            'provider_reply': 'Votre réponse'
        }


class PortfolioItemForm(forms.ModelForm):
    """Formulaire pour ajouter un projet au portfolio"""
    class Meta:
        model = PortfolioItem
        fields = ['title', 'description', 'image', 'project_url', 'completion_date', 'tags']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Titre du projet'}),
            'description': forms.Textarea(attrs={'rows': 4, 'placeholder': 'Décrivez le projet...'}),
            'project_url': forms.URLInput(attrs={'placeholder': 'https://...'}),
            'completion_date': forms.DateInput(attrs={'type': 'date'}),
            'tags': forms.TextInput(attrs={'placeholder': 'React, Python, Django...'}),
        }
        labels = {
            'title': 'Titre du projet',
            'description': 'Description détaillée',
            'image': 'Image du projet',
            'project_url': 'Lien vers le projet (optionnel)',
            'completion_date': 'Date de completion',
            'tags': 'Tags (séparés par des virgules)'
        }

    def clean_image(self):
        image = self.cleaned_data.get('image')
        if image:
            if image.size > 5 * 1024 * 1024:  # 5 Mo max
                raise forms.ValidationError("La taille de l'image ne doit pas dépasser 5 Mo.")
            valid_extensions = ['jpg', 'jpeg', 'png', 'webp']
            ext = image.name.split('.')[-1].lower()
            if ext not in valid_extensions:
                raise forms.ValidationError(f"Format invalide. Formats d'image acceptés : {', '.join(valid_extensions)}")
        return image


class EducationForm(forms.ModelForm):
    """Formulaire pour ajouter / modifier une formation (diplôme) d'un prestataire"""
    class Meta:
        model = Education
        fields = ['diplome', 'etablissement', 'annee_obtention', 'mention', 'photo']
        widgets = {
            'diplome': forms.TextInput(attrs={'placeholder': 'Ex: Master en Réseaux & Télécommunications'}),
            'etablissement': forms.TextInput(attrs={'placeholder': 'Ex: Université de Bamako (FST)'}),
            'annee_obtention': forms.NumberInput(attrs={'placeholder': 'Ex: 2022', 'min': 1950, 'max': 2100}),
            'mention': forms.TextInput(attrs={'placeholder': 'Ex: Très Bien (facultatif)'}),
            'photo': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
        }
        labels = {
            'diplome': 'Diplôme / Formation',
            'etablissement': 'Établissement',
            'annee_obtention': "Année d'obtention",
            'mention': 'Mention (facultatif)',
            'photo': 'Photo du diplôme (optionnel)',
        }


class ServiceOfferForm(forms.ModelForm):
    """Formulaire pour créer une offre de service"""

    # Catégories IT autorisées — maintenues en cohérence avec les catégories
    # existantes en base.  Toute tentative de créer une catégorie hors liste
    # est rejetée côté serveur.
    IT_CATEGORY_NAMES = {
        'développement web', 'développement & it', 'informatique',
        'réseau informatique', 'cloud & devops', 'business & conseil it',
        'data & ia', 'data & systèmes',
    }

    category_name = forms.CharField(
        max_length=100, 
        label='Catégorie', 
        required=True,
        widget=forms.TextInput(attrs={'placeholder': 'Ex: Développement & IT, Cloud & DevOps...'})
    )

    class Meta:
        model = ServiceOffer
        fields = ['title', 'description', 'price_fcfa', 'delivery_days', 'is_active']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Ex: Création de site web professionnel'}),
            'description': forms.Textarea(attrs={'rows': 5, 'placeholder': 'Décrivez votre service en détail...'}),
            'price_fcfa': forms.NumberInput(attrs={'step': 1000, 'placeholder': '50000'}),
            'delivery_days': forms.NumberInput(attrs={'min': 1, 'placeholder': '7'}),
        }
        labels = {
            'title': 'Titre du service',
            'description': 'Description détaillée',
            'price_fcfa': 'Prix (FCFA)',
            'delivery_days': 'Délai de livraison (jours)',
            'is_active': 'Rendre cette offre visible sur la plateforme'
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.category:
            self.fields['category_name'].initial = self.instance.category.name

    def clean_category_name(self):
        """Valide que la catégorie proposée est bien une catégorie IT autorisée."""
        raw = (self.cleaned_data.get('category_name') or '').strip()
        if not raw:
            raise forms.ValidationError("La catégorie est obligatoire.")

        # 1. Vérifier si elle existe déjà en base (insensible à la casse)
        from .models import Category
        existing = Category.objects.filter(name__iexact=raw).first()
        if existing:
            return existing.name  # on renvoie le nom canonical

        # 2. Sinon, autoriser uniquement les catégories de la whitelist IT
        normalised = raw.lower()
        if normalised not in self.IT_CATEGORY_NAMES:
            raise forms.ValidationError(
                "Cette catégorie n'est pas autorisée. "
                "Seules les catégories informatiques sont acceptées "
                "(ex : Développement & IT, Cloud & DevOps, etc.)."
            )
        return raw

    def save(self, commit=True):
        offer = super().save(commit=False)
        category_name = self.cleaned_data.get('category_name')
        if category_name:
            from .models import Category
            # On cherche de manière insensible à la casse pour éviter les doublons
            category = Category.objects.filter(name__iexact=category_name).first()
            if not category:
                category = Category.objects.create(name=category_name)
            offer.category = category
        if commit:
            offer.save()
        return offer


class ProposalForm(forms.ModelForm):
    """Formulaire pour envoyer une proposition à un client"""
    class Meta:
        model = Proposal
        fields = ['price_fcfa', 'message', 'delivery_days']
        widgets = {
            'price_fcfa': forms.NumberInput(attrs={'step': 1000, 'placeholder': 'Votre prix en FCFA'}),
            'message': forms.Textarea(attrs={
                'rows': 6,
                'placeholder': 'Expliquez pourquoi vous êtes le meilleur choix pour cette mission...'
            }),
            'delivery_days': forms.NumberInput(attrs={'min': 1, 'placeholder': 'Nombre de jours'}),
        }
        labels = {
            'price_fcfa': 'Prix proposé (FCFA)',
            'message': 'Message personnalisé',
            'delivery_days': 'Délai de réalisation (jours)'
        }


class ReportForm(forms.ModelForm):
    """Formulaire pour signaler un utilisateur ou contenu"""
    class Meta:
        model = Report
        fields = ['reason', 'description']
        widgets = {
            'reason': forms.Select(),
            'description': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Décrivez en détail le problème...'
            }),
        }
        labels = {
            'reason': 'Raison du signalement',
            'description': 'Description détaillée'
        }


class DeliveryForm(forms.ModelForm):
    """Formulaire pour déposer des fichiers ou preuves de travail"""
    class Meta:
        model = Delivery
        fields = ['file', 'description']
        widgets = {
            'description': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Décrivez ce que vous livrez (liens, explications, etc.)...'
            }),
        }
        labels = {
            'file': 'Fichier / Preuve (ZIP, PDF, etc.)',
            'description': 'Description de la livraison'
        }

    def clean_file(self):
        file = self.cleaned_data.get('file')
        if file:
            if file.size > 50 * 1024 * 1024:  # 50 Mo max pour les livrables
                raise forms.ValidationError("La taille du fichier ne doit pas dépasser 50 Mo.")
            dangerous_extensions = ['exe', 'bat', 'sh', 'php', 'js', 'py', 'vbs', 'cmd']
            ext = file.name.split('.')[-1].lower()
            if ext in dangerous_extensions:
                raise forms.ValidationError(f"Pour des raisons de sécurité, les fichiers avec l'extension .{ext} sont interdits.")
        return file



class ClientReviewForm(forms.ModelForm):
    """Formulaire d'évaluation du client par le prestataire"""
    class Meta:
        model = ClientReview
        fields = ['rating', 'clarity_rating', 'communication_rating', 'comment']
        widgets = {
            'rating': forms.RadioSelect(attrs={'class': 'rating-input'}),
            'clarity_rating': forms.Select(),
            'communication_rating': forms.Select(),
            'comment': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Comment s\'est passée la collaboration avec ce client ?'
            }),
        }
        labels = {
            'rating': 'Note Globale',
            'clarity_rating': 'Clarté des instructions',
            'communication_rating': 'Qualité de la communication',
            'comment': 'Commentaire détaillé'
        }


class IssueReportForm(forms.ModelForm):
    """Formulaire pour signaler un problème sur une mission"""
    
    class Meta:
        model = IssueReport
        fields = ['issue_type', 'title', 'description', 'priority']
        widgets = {
            'issue_type': forms.Select(attrs={'class': 'form-select'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Décrivez brièvement le problème...'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': 'Donnez tous les détails nécessaires pour comprendre et résoudre le problème...'}),
            'priority': forms.Select(attrs={'class': 'form-select'})
        }
        labels = {
            'issue_type': 'Type de problème',
            'title': 'Titre du problème',
            'description': 'Description détaillée',
            'priority': 'Priorité'
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['title'].widget.attrs.update({'required': True})
        self.fields['description'].widget.attrs.update({'required': True})
        
        # Personnaliser les choices pour la priorité
        self.fields['priority'].choices = [
            ('low', '🟢 Faible - Mineur, ne bloque pas la mission'),
            ('medium', '🟡 Moyen - Gênant mais contournable'),
            ('high', '🔴 Élevé - Bloque le bon déroulement'),
            ('urgent', '🚨 Urgent - Critique, nécessite une intervention immédiate')
        ]


class WithdrawalRequestForm(forms.ModelForm):
    class Meta:
        from .models import WithdrawalRequest
        model = WithdrawalRequest
        fields = ['amount', 'payment_method', 'payment_details']
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '5000', 'step': '100'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'payment_details': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Numéro de téléphone (ex: 70123456)'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount and amount < 5000:
            raise forms.ValidationError("Le montant minimum de retrait est de 5000 FCFA.")
        return amount

    def clean_payment_details(self):
        import re
        details = self.cleaned_data.get('payment_details', '')
        # Supprimer les espaces éventuels
        details_clean = details.replace(' ', '')
        # Validation d'un numéro de téléphone (optionnellement +, puis 8 à 15 chiffres)
        if not re.match(r'^\+?[0-9]{8,15}$', details_clean):
            raise forms.ValidationError("Veuillez entrer un numéro de téléphone valide (composé uniquement de chiffres).")
        return details_clean
