from django import forms
from django.db.models import Q
from .models import ServiceRequest, Message, Review, PortfolioItem, ServiceOffer, Proposal, Report, Delivery, Invoice, ClientReview, IssueReport, SupportTicket, SupportMessage, AccountManager
from accounts.models import User


class AccountManagerForm(forms.ModelForm):
    """Formulaire de création / modification d'un gestionnaire de compte dédié"""

    class Meta:
        model = AccountManager
        fields = ['user', 'title', 'phone_number', 'whatsapp_available', 'bio', 'is_active']
        widgets = {
            'user': forms.Select(attrs={'class': 'form-select'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Responsable Comptes Entreprises'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: +223 70 00 00 00'}),
            'whatsapp_available': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'bio': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Courte présentation affichée aux abonnés Business/Entreprise.'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'user': 'Compte utilisateur',
            'title': 'Fonction / Titre',
            'phone_number': 'Téléphone',
            'whatsapp_available': 'Disponible sur WhatsApp',
            'bio': 'Présentation',
            'is_active': 'Gestionnaire actif',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # À la création : n'afficher que les comptes sans profil gestionnaire.
        # À la modification : inclure le compte déjà lié au profil.
        if self.instance.pk:
            self.fields['user'].queryset = User.objects.filter(
                Q(account_manager_profile__isnull=True) | Q(pk=self.instance.user_id)
            ).order_by('username')
        else:
            self.fields['user'].queryset = User.objects.exclude(
                account_manager_profile__isnull=False
            ).order_by('username')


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
    category_text = forms.CharField(label="Catégorie Majeure", max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Informatique'}))
    subcategory_text = forms.CharField(label="Spécialité", max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Développement Web'}))
    region_text = forms.CharField(label="Région/Ville", max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Bamako'}))
    quartier_text = forms.CharField(label="Quartier de la mission", max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Faladiè'}))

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
            'country': "Pays de la mission"
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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

    def clean_attachment(self):
        attachment = self.cleaned_data.get('attachment')
        if attachment:
            if attachment.size > 15 * 1024 * 1024:  # 15 Mo max pour les cahiers des charges
                raise forms.ValidationError("La taille du fichier ne doit pas dépasser 15 Mo.")
            dangerous_extensions = ['exe', 'bat', 'sh', 'php', 'js', 'py', 'vbs', 'cmd']
            ext = attachment.name.split('.')[-1].lower()
            if ext in dangerous_extensions:
                raise forms.ValidationError(f"Fichier refusé : l'extension .{ext} n'est pas sécurisée.")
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
            'attachment': forms.FileInput(attrs={'class': 'd-none', 'id': 'message-attachment-input', 'accept': '.pdf,.doc,.docx,.xls,.xlsx,.zip'})
        }
        labels = {
            'content': '',
            'attachment': ''
        }

    def clean_attachment(self):
        attachment = self.cleaned_data.get('attachment')
        if attachment:
            if attachment.size > 10 * 1024 * 1024:  # 10 Mo max
                raise forms.ValidationError("La taille du fichier ne doit pas dépasser 10 Mo.")
            valid_extensions = ['pdf', 'doc', 'docx', 'xls', 'xlsx', 'zip', 'jpg', 'jpeg', 'png']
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


class ServiceOfferForm(forms.ModelForm):
    """Formulaire pour créer une offre de service"""
    category_name = forms.CharField(
        max_length=100, 
        label='Catégorie', 
        required=True,
        widget=forms.TextInput(attrs={'placeholder': 'Ex: Développement Web'})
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

    def save(self, commit=True):
        offer = super().save(commit=False)
        category_name = self.cleaned_data.get('category_name')
        if category_name:
            from .models import Category
            # On cherche de manière insensible à la casse pour éviter les doublons avec des majuscules différentes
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


class InvoiceForm(forms.ModelForm):
    """Formulaire pour générer une demande de paiement"""
    class Meta:
        model = Invoice
        fields = ['amount_fcfa', 'description']
        widgets = {
            'amount_fcfa': forms.NumberInput(attrs={'step': 1000, 'placeholder': 'Montant en FCFA'}),
            'description': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Détails de la facture (ex: Phase 1 terminée, site web finalisé...)'
            }),
        }
        labels = {
            'amount_fcfa': 'Montant de la demande (FCFA)',
            'description': 'Détails de la facturation'
        }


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
