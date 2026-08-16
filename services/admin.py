from django.contrib import admin
from accounts.models import ProviderProfile, Experience, Education
from .models import (
    Category, SubCategory, Competence, ServiceRequest, Proposal, 
    Review, SubscriptionPlan, Subscription, Wallet, Transaction,
    Quartier, Region, WithdrawalRequest, AccountManager
)

class ExperienceInline(admin.TabularInline):
    model = Experience
    extra = 0
    fields = ('poste', 'entreprise', 'date_debut', 'date_fin', 'est_actuel')

class EducationInline(admin.TabularInline):
    model = Education
    extra = 0
    fields = ('diplome', 'etablissement', 'annee_obtention', 'mention')

@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'title', 'experience_years', 'flat_rate_fcfa', 'reputation_score')
    search_fields = ('user__email', 'user__first_name', 'user__last_name', 'title')
    inlines = [ExperienceInline, EducationInline]

@admin.register(Experience)
class ExperienceAdmin(admin.ModelAdmin):
    list_display = ('poste', 'entreprise', 'provider_profile', 'date_debut', 'est_actuel')
    search_fields = ('poste', 'entreprise', 'provider_profile__user__email')

@admin.register(Education)
class EducationAdmin(admin.ModelAdmin):
    list_display = ('diplome', 'etablissement', 'annee_obtention', 'provider_profile')
    search_fields = ('diplome', 'etablissement', 'provider_profile__user__email')

@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'price_fcfa', 'duration_days', 'is_featured')

@admin.register(AccountManager)
class AccountManagerAdmin(admin.ModelAdmin):
    list_display = ('display_name', 'title', 'email', 'phone_number', 'whatsapp_available', 'is_active')
    list_filter = ('is_active', 'whatsapp_available')
    search_fields = ('user__email', 'user__username', 'user__first_name', 'user__last_name')

@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'plan', 'start_date', 'end_date', 'is_active', 'managed_by')
    list_filter = ('is_active', 'plan')
    search_fields = ('user__email', 'user__username')
    actions = ['activate_subscriptions']
    
    def activate_subscriptions(self, request, queryset):
        queryset.update(is_active=True)
    activate_subscriptions.short_description = "✅ Activer les abonnements sélectionnés"

@admin.register(WithdrawalRequest)
class WithdrawalRequestAdmin(admin.ModelAdmin):
    list_display = ('provider', 'amount', 'payment_method', 'status', 'created_at', 'processed_at')
    list_filter = ('status', 'payment_method')
    search_fields = ('provider__username', 'provider__email', 'payment_details')
    readonly_fields = ('created_at',)
    ordering = ('-created_at',)
    
    actions = ['approve_requests', 'process_requests', 'reject_requests']
    
    def approve_requests(self, request, queryset):
        queryset.update(status='approved')
    approve_requests.short_description = "🟢 Approuver les retraits sélectionnés"
    
    def process_requests(self, request, queryset):
        from django.utils import timezone
        queryset.update(status='processed', processed_at=timezone.now())
    process_requests.short_description = "🔵 Marquer comme traités (Payés)"
    
    def reject_requests(self, request, queryset):
        queryset.update(status='rejected')
    reject_requests.short_description = "🔴 Rejeter les retraits sélectionnés"

# Enregistrement basique des autres modèles utiles pour la soutenance
admin.site.register(Category)
admin.site.register(SubCategory)
admin.site.register(Competence)
admin.site.register(ServiceRequest)
admin.site.register(Proposal)
admin.site.register(Review)
admin.site.register(Wallet)
admin.site.register(Transaction)
admin.site.register(Quartier)
admin.site.register(Region)
