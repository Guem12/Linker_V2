from django.contrib import admin
from accounts.models import ProviderProfile, Education
from .models import (
    Category, SubCategory, Competence, ServiceRequest, Proposal, 
    Review, SubscriptionPlan, Subscription, Wallet, Transaction,
    Quartier, Region, WithdrawalRequest
)

class EducationInline(admin.TabularInline):
    model = Education
    extra = 0
    fields = ('diplome', 'etablissement', 'annee_obtention', 'mention', 'photo')

@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'title', 'experience_years', 'flat_rate_fcfa', 'reputation_score')
    search_fields = ('user__email', 'user__first_name', 'user__last_name', 'title')
    inlines = [EducationInline]

@admin.register(Education)
class EducationAdmin(admin.ModelAdmin):
    list_display = ('diplome', 'etablissement', 'annee_obtention', 'provider_profile')
    search_fields = ('diplome', 'etablissement', 'provider_profile__user__email')

@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'price_fcfa', 'duration_days', 'is_featured')

@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'plan', 'start_date', 'end_date', 'is_active')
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
