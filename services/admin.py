from django.contrib import admin
from accounts.models import ProviderProfile, Education
from .models import (
    Category, SubCategory, Competence, ServiceRequest, Proposal, 
    Review, SubscriptionPlan, Subscription, Wallet, Transaction,
    Quartier, Region, WithdrawalRequest, CancellationRequest,
    PartialPaymentProposal, Dispute, DisputeEvidence, Delivery, IssueReport,
    PushDevice,
)

class EducationInline(admin.TabularInline):
    model = Education
    extra = 0
    fields = ('diplome', 'etablissement', 'annee_obtention', 'mention', 'photo')

@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'title', 'experience_years', 'flat_rate_fcfa', 'reputation_score',
                    'completed_missions', 'cancelled_missions')
    search_fields = ('user__email', 'user__first_name', 'user__last_name', 'title')

@admin.register(Education)
class EducationAdmin(admin.ModelAdmin):
    list_display = ('diplome', 'etablissement', 'annee_obtention', 'provider_profile')
    search_fields = ('diplome', 'etablissement', 'provider_profile__user__email')

@admin.register(ServiceRequest)
class ServiceRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'client', 'status', 'payment_status', 'budget_fcfa',
                    'is_frozen', 'created_at')
    list_filter = ('status', 'payment_status', 'is_frozen', 'category')
    search_fields = ('title', 'description', 'client__email', 'client__username')
    readonly_fields = ('created_at', 'updated_at')
    list_per_page = 50


class DisputeEvidenceInline(admin.TabularInline):
    model = DisputeEvidence
    extra = 0
    fields = ('submitted_by', 'file', 'created_at')
    readonly_fields = ('created_at',)


@admin.register(Dispute)
class DisputeAdmin(admin.ModelAdmin):
    list_display = ('id', 'mission', 'opened_by', 'reason', 'status',
                    'resolution_split_percentage', 'resolved_by', 'created_at')
    list_filter = ('status', 'reason')
    search_fields = ('mission__title', 'opened_by__email', 'opened_by__username',
                     'description', 'resolution_notes')
    inlines = [DisputeEvidenceInline]
    readonly_fields = ('created_at', 'updated_at', 'resolved_at')


@admin.register(CancellationRequest)
class CancellationRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'mission', 'requested_by', 'status', 'response_deadline',
                    'responded_by', 'created_at')
    list_filter = ('status',)
    search_fields = ('mission__title', 'requested_by__email', 'requested_by__username',
                     'reason')
    readonly_fields = ('created_at', 'updated_at', 'responded_at')
    date_hierarchy = 'created_at'


@admin.register(PartialPaymentProposal)
class PartialPaymentProposalAdmin(admin.ModelAdmin):
    list_display = ('id', 'mission', 'delivery', 'proposed_by', 'proposed_amount',
                    'status', 'response_deadline', 'responded_by', 'created_at')
    list_filter = ('status',)
    search_fields = ('mission__title', 'proposed_by__email', 'proposed_by__username',
                     'note')
    readonly_fields = ('created_at', 'updated_at', 'responded_at')


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'transaction_type', 'amount', 'commission_fcfa',
                    'status', 'service_request', 'payment_id', 'created_at')
    list_filter = ('transaction_type', 'status')
    search_fields = ('user__email', 'user__username', 'payment_id',
                     'service_request__title')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ('id', 'service_request', 'provider', 'is_accepted', 'created_at')
    list_filter = ('is_accepted',)
    search_fields = ('service_request__title', 'provider__email', 'provider__username')


@admin.register(IssueReport)
class IssueReportAdmin(admin.ModelAdmin):
    list_display = ('id', 'service_request', 'reporter', 'issue_type', 'status', 'created_at')
    list_filter = ('status', 'issue_type')
    search_fields = ('service_request__title', 'reporter__email', 'description')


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

# Enregistrement basique des modèles restants
admin.site.register(Category)
admin.site.register(SubCategory)
admin.site.register(Competence)
admin.site.register(Proposal)
admin.site.register(Review)
admin.site.register(Wallet)
admin.site.register(Quartier)
admin.site.register(Region)


@admin.register(PushDevice)
class PushDeviceAdmin(admin.ModelAdmin):
    list_display = ('user', 'platform', 'is_active', 'updated_at')
    list_filter = ('platform', 'is_active')
    search_fields = ('user__email', 'user__username', 'token')
