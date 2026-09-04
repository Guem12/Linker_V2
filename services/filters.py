import django_filters
from django import forms
from django.db.models import Avg
from .models import ServiceRequest, Quartier, Competence, Region, Category
from accounts.models import User, ProviderProfile

class ServiceRequestFilter(django_filters.FilterSet):
    """Filtres avancés pour la recherche de demandes de service"""
    
    # Filtre par quartier
    quartier = django_filters.ModelChoiceFilter(
        queryset=Quartier.objects.all(),
        field_name='quartier_mission',
        label="Quartier",
        empty_label="Tous les quartiers"
    )
    
    # Filtre par fourchette de prix
    budget_min = django_filters.NumberFilter(
        field_name='budget_fcfa',
        lookup_expr='gte',
        label="Budget minimum (FCFA)",
        widget=forms.NumberInput(attrs={'placeholder': 'Min'})
    )
    budget_max = django_filters.NumberFilter(
        field_name='budget_fcfa',
        lookup_expr='lte',
        label="Budget maximum (FCFA)",
        widget=forms.NumberInput(attrs={'placeholder': 'Max'})
    )
    
    # Filtre par compétences
    competences = django_filters.ModelMultipleChoiceFilter(
        queryset=Competence.objects.all(),
        field_name='competences_requises',
        label="Compétences requises",
        conjoined=False  # OR condition
    )
    
    # Filtre par catégorie
    category = django_filters.ModelChoiceFilter(
        queryset=ServiceRequest._meta.get_field('category').related_model.objects.all(),
        field_name='category',
        label="Catégorie",
        empty_label="Toutes les catégories"
    )
    
    # Filtre par expérience requise
    experience_min = django_filters.NumberFilter(
        field_name='experience_years_required',
        lookup_expr='gte',
        label="Expérience minimum (années)",
        widget=forms.NumberInput(attrs={'placeholder': 'Min'})
    )
    experience_max = django_filters.NumberFilter(
        field_name='experience_years_required',
        lookup_expr='lte',
        label="Expérience maximum (années)",
        widget=forms.NumberInput(attrs={'placeholder': 'Max'})
    )
    
    # Filtre par région
    region = django_filters.ModelChoiceFilter(
        queryset=Region.objects.all(),
        field_name='region_obj',
        label="Région",
        empty_label="Toutes les régions"
    )

    # Filtre par statut
    status = django_filters.ChoiceFilter(
        choices=ServiceRequest.Status.choices,
        label="Statut",
        empty_label="Tous les statuts"
    )
    
    # Filtre par date de création
    created_after = django_filters.DateFilter(
        field_name='created_at',
        lookup_expr='gte',
        label="Publié après",
        widget=forms.DateInput(attrs={'type': 'date'})
    )
    created_before = django_filters.DateFilter(
        field_name='created_at',
        lookup_expr='lte',
        label="Publié avant",
        widget=forms.DateInput(attrs={'type': 'date'})
    )
    
    class Meta:
        model = ServiceRequest
        fields = []

class ProviderFilter(django_filters.FilterSet):
    """Filtres avancés pour la recherche de prestataires"""
    
    # Filtre par région
    region = django_filters.ModelChoiceFilter(
        queryset=Region.objects.all(),
        field_name='provider_profile__region_obj',
        label="Région",
        empty_label="Toutes les régions"
    )

    # Filtre par quartier
    quartier = django_filters.ModelChoiceFilter(
        queryset=Quartier.objects.all(),
        field_name='provider_profile__quartier',
        label="Quartier",
        empty_label="Tous les quartiers"
    )
    
    # Filtre par domaine / catégorie IT
    competence_categorie = django_filters.ChoiceFilter(
        choices=Competence.CATEGORIES,
        field_name='provider_profile__competences__categorie',
        label="Domaine IT",
        empty_label="Tous les domaines"
    )

    # Filtre par compétences (texte libre)
    competences = django_filters.CharFilter(
        field_name='provider_profile__competences__nom',
        lookup_expr='icontains',
        label="Compétences (recherche)",
        widget=forms.TextInput(attrs={'placeholder': 'Ex: Python, React, DevOps...', 'class': 'form-control'})
    )
    
    # Filtre par niveau de compétence
    niveau_competence = django_filters.ChoiceFilter(
        choices=ProviderProfile._meta.get_field('niveau_competence').choices,
        field_name='provider_profile__niveau_competence',
        label="Niveau de compétence",
        empty_label="Tous les niveaux"
    )
    
    # Filtre par catégorie d'expérience
    categorie_experience = django_filters.ChoiceFilter(
        choices=ProviderProfile._meta.get_field('categorie_experience').choices,
        field_name='provider_profile__categorie_experience',
        label="Catégorie d'expérience",
        empty_label="Toutes les catégories"
    )
    
    # Filtre par années d'expérience
    experience_min = django_filters.NumberFilter(
        field_name='provider_profile__experience_years',
        lookup_expr='gte',
        label="Expérience minimum (années)",
        widget=forms.NumberInput(attrs={'placeholder': 'Ex: 2'})
    )
    
    # Filtre par tarif forfaitaire maximum
    tarif_max = django_filters.NumberFilter(
        field_name='provider_profile__flat_rate_fcfa',
        lookup_expr='lte',
        label="Budget maximum (FCFA/mission)",
        widget=forms.NumberInput(attrs={'placeholder': 'Ex: 15000'})
    )
    
    # Filtre par disponibilité
    disponibilite = django_filters.ChoiceFilter(
        choices=ProviderProfile._meta.get_field('disponibilite').choices,
        field_name='provider_profile__disponibilite',
        label="Disponibilité",
        empty_label="Toutes les disponibilités"
    )
    
        
    # Filtre par taux de succès
    taux_succes_min = django_filters.NumberFilter(
        field_name='provider_profile__taux_succes',
        lookup_expr='gte',
        label="Taux de succès minimum (%)"
    )
    
    # Filtre par nombre de missions réalisées
    missions_min = django_filters.NumberFilter(
        field_name='provider_profile__nombre_missions_realisees',
        lookup_expr='gte',
        label="Missions réalisées minimum"
    )
    
    # Filtre par note moyenne (3+, 4+, 4.5+ étoiles)
    rating = django_filters.ChoiceFilter(
        choices=[
            ('3_plus', '3+ étoiles'),
            ('4_plus', '4+ étoiles'),
            ('4.5_plus', '4.5+ étoiles')
        ],
        label="Note minimum",
        empty_label="Toutes les notes",
        method='filter_by_rating'
    )

    # Recherche libre (nom, métier, compétence)
    q = django_filters.CharFilter(
        method='filter_search',
        label="Recherche",
        widget=forms.TextInput(attrs={'placeholder': 'Rechercher un prestataire...'})
    )

    def filter_search(self, queryset, name, value):
        if not value:
            return queryset
        from django.db.models import Q
        return queryset.filter(
            Q(first_name__icontains=value) |
            Q(last_name__icontains=value) |
            Q(username__icontains=value) |
            Q(provider_profile__title__icontains=value) |
            Q(provider_profile__competences__nom__icontains=value)
        ).distinct()
    
    def filter_by_rating(self, queryset, name, value):
        if not value:
            return queryset
        
        # Annoter avec la note moyenne
        queryset = queryset.annotate(
            avg_rating=Avg('reviews_received__rating')
        )
        
        if value == '3_plus':
            return queryset.filter(avg_rating__gte=3.0)
        elif value == '4_plus':
            return queryset.filter(avg_rating__gte=4.0)
        elif value == '4.5_plus':
            return queryset.filter(avg_rating__gte=4.5)
        
        return queryset
    
    class Meta:
        model = User
        fields = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Filtrer uniquement les prestataires actifs et non supprimés
        self.queryset = self.queryset.filter(
            role=User.Role.PRESTATAIRE,
            is_deleted=False,
            is_active_account=True,
        )
