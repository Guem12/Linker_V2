"""
Module de Configuration des URLs pour l'application 'services'.

Ce fichier gère le routage central de la plateforme. Il mappe chaque URL
visitable par un utilisateur à une 'View' (vue Django) correspondante.
Les routes sont structurées en plusieurs grandes catégories :
    - Routes Générales : Accueil, Auth, Profil, Légal
    - Espace Client : Demandes de missions, Recherches, Messagerie
    - Espace Prestataire : Offres de services, Propositions, Facturation
    - Espace Administrateur : Modération, Gestion des utilisateurs et litiges
    - Système de Paiement : Checkout, Abonnements, Simulations
"""
from django.urls import path
from django.views.generic import RedirectView
from .views import (
    DashboardRedirectView, 
    SwitchRoleView,
    SignupView,
    ProfileUpdateView,
    LinkerLoginView,
    HomeView,
    TermsView,
    PrivacyView,
    ToggleFavoriteView,
    FavoriteListView,
    SubscriptionPlanListView,
    PublicSubscriptionPlanListView
)
from .client_views import (
    ClientDashboardView,
    ClientDashboardStatsAPIView,
    MissionAttachmentDownloadView,
    ClientVerificationRequestView,
    ClientRequestListView,
    ClientOngoingMissionsView,
    ClientRequestCreateView,
    ClientRequestUpdateView,
    ClientRequestDeleteView,
    ConversationListView,
    ConversationDetailView,
    ChatMessagesAPIView,
    StartConversationView,
    NotificationListView,
    MarkNotificationReadView,
    MarkAllNotificationsReadView,
    DeleteNotificationView,
    ClearReadNotificationsView,
    NotificationCountView,
    VerifyEmailView,
    VerifyEmailInputView,
    # Nouvelles vues client
    ClientReviewCreateView,
    ClientReviewListView,
    ClientRequestHistoryView,
    ClientProposalListView,
    ClientAllProposalsListView,
    ClientProposalAcceptView,
    ClientProposalRejectView,
    ProviderPublicProfileView,
    ProviderSearchView,
    ProviderCompareView,
    # Nouvelles fonctionnalités
    ClientDeliveryListView,
    ClientDeliveryAcceptView,
    ReportIssueView,
    IssueDetailView,
    ClientArchivesView,
    ClientAnalyticsView,
    ClientWalletView,
    ClientDepositView,
    ClientSpendingAnalyticsAPIView,
    ServiceOfferListView,
    ServiceOfferDetailView,
    ServiceOfferCheckoutView,
)

from .payment_views import (
    InitiateProjectPaymentView, PaymentSimulatorView, 
    ReleaseFundsView, InitiateSubscriptionView,
    TransactionHistoryView, DemoActivateSubscriptionView,
    DownloadReceiptView, ClientWithdrawalCreateView
)
from .provider_views import (
    ProviderDashboardView,
    ProviderPortfolioListView,
    ProviderPortfolioCreateView,
    ProviderPortfolioUpdateView,
    ProviderPortfolioDeleteView,
    ProviderEducationListView,
    ProviderEducationCreateView,
    ProviderEducationUpdateView,
    ProviderEducationDeleteView,
    ProviderServiceOfferListView,
    ProviderServiceOfferCreateView,
    ProviderServiceOfferUpdateView,
    ProviderServiceOfferDeleteView,
    ProviderAvailableRequestsView,
    ProviderProposalCreateView,
    ProviderOngoingMissionsView,
    ProviderProposalListView,
    ProviderArchiveListView,
    ProviderReviewListView,
    ProviderConversationListView,
    ProviderConversationDetailView,
    ProviderStartConversationView,
    ProviderReviewReplyView,
    ProviderDeliveryCreateView,
    ProviderClientReviewCreateView,
    ProviderEarningsAnalyticsAPIView,
    ProviderDeliveryListView,
    ProviderWithdrawalCreateView,
    ProviderTransactionHistoryView,
    ProviderVerificationRequestView,
)
from .support_views import (
    SupportTicketListView,
    SupportTicketCreateView,
    SupportTicketDetailView
)
from .admin_views import (
    AdminLoginView,
    AdminDashboardView,
    AdminClientListView,
    AdminAdminListView,
    AdminAdminCreateView,
    AdminInfluentialProvidersView,
    AdminHyperactiveClientsView,
    AdminUserDetailView,
    AdminUserToggleActiveView,
    AdminUserVerifyProfileView,
    AdminVerificationRequestsView,
    AdminVerificationReviewView,
    AdminUserCreateView,
    AdminReportListView,
    AdminReportDetailView,
    AdminReportResolveView,
    AdminReportWarnView,
    AdminReportRejectView,
    AdminActivityLogView,
    AdminFraudDetectionView,
    AdminReviewListView,
    AdminReviewDeleteView,
    AdminProviderListView,
    AdminRequestListView,
    AdminAnalyticsView,
    AdminCategoryListView,
    AdminSettingsView,
    AdminExportProvidersCSV,
    AdminAssignProviderView,
    AdminWithdrawalListView,
    AdminWithdrawalActionView,
    AdminDeliveryListView,
    AdminDeliveryDetailView,
    AdminNotificationListView,
    AdminConversationListView,
    AdminConversationDetailView,
    AdminIssueReportListView,
    AdminIssueResolveView,
    AdminUserEditView,
    AdminUserDeleteView,
    AdminSupportTicketListView,
    AdminSupportTicketDetailView,
    AdminSlaPerformanceView,
    AdminRequestDetailView,
    AdminRequestDeleteView,
    AdminCategoryCreateView,
    AdminCategoryDeleteView,
    AdminSubscriptionListView,
    AdminSubscriptionDetailView,
    AdminSubscriptionPlanListView,
    AdminSubscriptionPlanUpdateView,
    AdminSubscriptionDashboardView,
    AdminUserSubscriptionListView,
    AdminMarkNotificationReadView,
    AdminMarkAllNotificationsReadView,
    AdminSuspendedAccountsListView,
    AdminDeletedAccountsListView,
    AdminAccountingView,
    AdminAccountingExportView,
    AdminUpdateCommissionRateView,
    AdminPlatformPayoutListView,
    AdminPlatformPayoutCreateView,
    AdminPlatformPayoutDirectView,
    AdminPlatformPayoutActionView,
    AdminForgotPasswordView,
    AdminCancellationRequestsView,
    AdminCancellationDecisionView,
    AdminPartialPaymentsView,
    AdminPartialPaymentDecisionView,
)

from .dispute_views import (
    DisputeListView, DisputeCreateView, DisputeDetailView, ReportCreateView,
    AdminDisputeListView, AdminDisputeResolveView
)
from .mission_cancel_views import MissionCancelView, CancellationRequestRespondView
from .partial_settlement_views import PartialPaymentProposeView, PartialPaymentRespondView

urlpatterns = [
    path('', HomeView.as_view(), name='home'),
    path('terms/', TermsView.as_view(), name='terms'),
    path('privacy/', PrivacyView.as_view(), name='privacy'),
    path('dashboard/', DashboardRedirectView.as_view(), name='dashboard'),
    path('switch-role/', SwitchRoleView.as_view(), name='switch_role'),
    path('signup/', SignupView.as_view(), name='signup'),
    path('login/', LinkerLoginView.as_view(), name='login'),
    path('profile/edit/', ProfileUpdateView.as_view(), name='profile_edit'),
    
    # Compatibility
    path('conversation/<int:pk>/', RedirectView.as_view(url='/services/client/conversation/%(pk)s/', permanent=True)),

    # Client-specific routes
    path('client/dashboard/', ClientDashboardView.as_view(), name='client_dashboard'),
    path('api/client/dashboard-stats/', ClientDashboardStatsAPIView.as_view(), name='client_dashboard_stats_api'),
    path('client/verification/', ClientVerificationRequestView.as_view(), name='client_verification_request'),
    path('client/wallet/', ClientWalletView.as_view(), name='client_wallet'),
    path('client/wallet/deposit/', ClientDepositView.as_view(), name='client_deposit'),
    path('client/requests/', ClientRequestListView.as_view(), name='client_request_list'),
    path('client/missions/ongoing/', ClientOngoingMissionsView.as_view(), name='client_ongoing_missions'),
    path('client/request/new/', ClientRequestCreateView.as_view(), name='client_request_create'),
    path('client/request/<int:pk>/edit/', ClientRequestUpdateView.as_view(), name='client_request_edit'),
    path('client/request/<int:pk>/delete/', ClientRequestDeleteView.as_view(), name='client_request_delete'),
    
    # Messaging
    path('client/conversations/', ConversationListView.as_view(), name='client_conversation_list'),
    path('client/conversation/<int:pk>/', ConversationDetailView.as_view(), name='client_conversation_detail'),
    path('client/conversation/start/<int:provider_id>/request/<int:request_id>/', StartConversationView.as_view(), name='client_start_conversation'),
    path('client/conversation/start/<int:provider_id>/', StartConversationView.as_view(), name='client_start_conversation_direct'),
    
    # Notifications
    path('client/notifications/', NotificationListView.as_view(), name='client_notifications'),
    path('client/notification/<int:notification_id>/read/', MarkNotificationReadView.as_view(), name='client_notification_read'),
    path('client/notification/<int:notification_id>/delete/', DeleteNotificationView.as_view(), name='client_notification_delete'),
    path('client/notifications/read-all/', MarkAllNotificationsReadView.as_view(), name='client_notifications_read_all'),
    path('client/notifications/clear-read/', ClearReadNotificationsView.as_view(), name='client_notifications_clear_read'),
    path('api/notifications/count/', NotificationCountView.as_view(), name='notification_count'),
    path('api/chat/<int:pk>/messages/', ChatMessagesAPIView.as_view(), name='chat_messages_api'),
    
    # Verification
    path('client/verify-email/', VerifyEmailView.as_view(), name='verify_email'),
    path('client/verify-email/input/', VerifyEmailInputView.as_view(), name='verify_email_input'),
    
    # Favoris
    path('favorites/', FavoriteListView.as_view(), name='favorites'),
    path('favorite/toggle/', ToggleFavoriteView.as_view(), name='toggle_favorite'),
    path('subscription/upgrade/', SubscriptionPlanListView.as_view(), name='subscription_upgrade'),
    path('plans/', PublicSubscriptionPlanListView.as_view(), name='public_plans'),
    path('client/my-subscription/', RedirectView.as_view(url='/services/subscription/upgrade/', permanent=False), name='my_subscription'),
    
    # ========================================
    # NOUVELLES ROUTES CLIENT
    # ========================================
    path('client/reviews/', ClientReviewListView.as_view(), name='client_reviews'),
    path('client/request/<int:request_id>/review/new/', ClientReviewCreateView.as_view(), name='client_review_create'),
    path('client/history/', ClientRequestHistoryView.as_view(), name='client_history'),
    path('client/proposals/', ClientAllProposalsListView.as_view(), name='client_all_proposals'),
    path('client/request/<int:request_id>/proposals/', ClientProposalListView.as_view(), name='client_proposals'),
    path('client/proposal/<int:proposal_id>/accept/', ClientProposalAcceptView.as_view(), name='client_proposal_accept'),
    path('client/proposal/<int:proposal_id>/reject/', ClientProposalRejectView.as_view(), name='client_proposal_reject'),
    path('client/provider/<int:provider_id>/profile/', ProviderPublicProfileView.as_view(), name='client_provider_profile'),
    path('client/providers/search/', ProviderSearchView.as_view(), name='client_provider_search'),
    path('client/providers/compare/', ProviderCompareView.as_view(), name='client_provider_compare'),
    
    # Signalement de problèmes et Archives
    path('client/request/<int:request_id>/report/', ReportIssueView.as_view(), name='client_report_issue'),
    path('client/issue/<int:issue_id>/', IssueDetailView.as_view(), name='client_issue_detail'),
    path('client/archives/', ClientArchivesView.as_view(), name='client_archives'),
    
    # Litiges et Signalements (Nouveau système)
    path('disputes/', DisputeListView.as_view(), name='dispute_list'),
    path('disputes/<int:pk>/', DisputeDetailView.as_view(), name='dispute_detail'),
    path('request/<int:mission_id>/dispute/new/', DisputeCreateView.as_view(), name='dispute_create'),
    path('request/<int:mission_id>/cancel/', MissionCancelView.as_view(), name='mission_cancel'),
    path('cancellation/<int:pk>/respond/', CancellationRequestRespondView.as_view(), name='cancellation_request_respond'),
    path('client/request/<int:mission_id>/partial-payment/propose/', PartialPaymentProposeView.as_view(), name='partial_payment_propose'),
    path('mission/<int:mission_id>/brief/', MissionAttachmentDownloadView.as_view(), name='mission_attachment_download'),
    path('partial-payment/<int:pk>/respond/', PartialPaymentRespondView.as_view(), name='partial_payment_respond'),
    path('report/new/', ReportCreateView.as_view(), name='report_create'),
    
    # Dashboard Analytics
    path('client/analytics/', ClientAnalyticsView.as_view(), name='client_analytics'),
    path('api/client/spending-analytics/', ClientSpendingAnalyticsAPIView.as_view(), name='client_spending_analytics_api'),
    
    # Catalogue des services (Gigs)
    path('client/services/', ServiceOfferListView.as_view(), name='client_service_offers'),
    path('client/service/<int:pk>/', ServiceOfferDetailView.as_view(), name='client_service_offer_detail'),
    path('client/service/<int:pk>/checkout/', ServiceOfferCheckoutView.as_view(), name='client_service_offer_checkout'),
    
    # Livraisons et Factures
    path('client/request/<int:request_id>/deliveries/', ClientDeliveryListView.as_view(), name='client_request_deliveries'),
    path('client/delivery/<int:delivery_id>/accept/', ClientDeliveryAcceptView.as_view(), name='client_delivery_accept'),
    
    # --- PAIEMENTS ET ABONNEMENTS ---
    path('payment/project/initiate/<int:request_id>/', InitiateProjectPaymentView.as_view(), name='payment_project_initiate'),
    path('payment/subscription/initiate/<int:plan_id>/', InitiateSubscriptionView.as_view(), name='payment_subscription_initiate'),
    path('payment/subscription/demo-activate/<int:plan_id>/', DemoActivateSubscriptionView.as_view(), name='payment_subscription_demo_activate'),
    path('payment/simulator/<str:transaction_id>/', PaymentSimulatorView.as_view(), name='payment_simulator'),
    path('payment/project/release/<int:request_id>/', ReleaseFundsView.as_view(), name='payment_project_release'),
    path('transactions/', TransactionHistoryView.as_view(), name='transaction_history'),
    path('transactions/<int:transaction_id>/receipt/', DownloadReceiptView.as_view(), name='download_receipt'),
    path('withdraw/', ClientWithdrawalCreateView.as_view(), name='client_withdrawal_create'),


    
    # ========================================
    # ROUTES PRESTATAIRE
    # ========================================
    path('provider/dashboard/', ProviderDashboardView.as_view(), name='provider_dashboard'),
    path('provider/verification/', ProviderVerificationRequestView.as_view(), name='provider_verification_request'),
    path('provider/withdraw/', ProviderWithdrawalCreateView.as_view(), name='provider_withdrawal_create'),
    path('provider/transactions/', ProviderTransactionHistoryView.as_view(), name='provider_transaction_history'),
    path('provider/portfolio/', ProviderPortfolioListView.as_view(), name='provider_portfolio'),
    path('provider/portfolio/new/', ProviderPortfolioCreateView.as_view(), name='provider_portfolio_new'),
    path('provider/portfolio/<int:pk>/edit/', ProviderPortfolioUpdateView.as_view(), name='provider_portfolio_edit'),
    path('provider/portfolio/<int:pk>/delete/', ProviderPortfolioDeleteView.as_view(), name='provider_portfolio_delete'),
    path('provider/educations/', ProviderEducationListView.as_view(), name='provider_educations'),
    path('provider/educations/new/', ProviderEducationCreateView.as_view(), name='provider_education_new'),
    path('provider/educations/<int:pk>/edit/', ProviderEducationUpdateView.as_view(), name='provider_education_edit'),
    path('provider/educations/<int:pk>/delete/', ProviderEducationDeleteView.as_view(), name='provider_education_delete'),
    path('provider/services/', ProviderServiceOfferListView.as_view(), name='provider_services'),
    path('provider/services/new/', ProviderServiceOfferCreateView.as_view(), name='provider_service_new'),
    path('provider/services/<int:pk>/edit/', ProviderServiceOfferUpdateView.as_view(), name='provider_service_edit'),
    path('provider/services/<int:pk>/delete/', ProviderServiceOfferDeleteView.as_view(), name='provider_service_delete'),
    path('provider/requests/', ProviderAvailableRequestsView.as_view(), name='provider_requests'),
    path('provider/request/<int:request_id>/propose/', ProviderProposalCreateView.as_view(), name='provider_propose'),
    path('provider/ongoing-missions/', ProviderOngoingMissionsView.as_view(), name='provider_ongoing_missions'),
    path('provider/proposals/', ProviderProposalListView.as_view(), name='provider_proposals'),
    path('provider/archives/', ProviderArchiveListView.as_view(), name='provider_archives'),
    path('provider/reviews/', ProviderReviewListView.as_view(), name='provider_reviews'),
    path('provider/review/<int:pk>/reply/', ProviderReviewReplyView.as_view(), name='provider_review_reply'),
    path('provider/conversations/', ProviderConversationListView.as_view(), name='provider_conversation_list'),
    path('provider/conversation/<int:pk>/', ProviderConversationDetailView.as_view(), name='provider_conversation_detail'),
    path('provider/conversation/start/<int:client_id>/request/<int:request_id>/', ProviderStartConversationView.as_view(), name='provider_start_conversation'),
    path('api/provider/earnings-analytics/', ProviderEarningsAnalyticsAPIView.as_view(), name='provider_earnings_analytics_api'),
    
    # Gestion des missions
    path('provider/request/<int:request_id>/delivery/new/', ProviderDeliveryCreateView.as_view(), name='provider_delivery_new'),

    path('provider/request/<int:request_id>/client-review/new/', ProviderClientReviewCreateView.as_view(), name='provider_client_review_new'),
    path('provider/deliveries/', ProviderDeliveryListView.as_view(), name='provider_deliveries'),

    
    # ========================================
    # ROUTES ADMIN
    # ========================================
    path('admin-panel/', RedirectView.as_view(url='dashboard/', permanent=True)),
    path('admin-panel/login/', AdminLoginView.as_view(), name='admin_login'),
    path('admin-panel/forgot-password/', AdminForgotPasswordView.as_view(), name='admin_forgot_password'),
    path('admin-panel/dashboard/', AdminDashboardView.as_view(), name='admin_dashboard'),
    path('admin-panel/clients/', AdminClientListView.as_view(), name='admin_users'),
    path('admin-panel/admins/', AdminAdminListView.as_view(), name='admin_admins'),
    path('admin-panel/admins/create/', AdminAdminCreateView.as_view(), name='admin_admin_create'),
    path('admin-panel/users/suspended/', AdminSuspendedAccountsListView.as_view(), name='admin_users_suspended'),
    path('admin-panel/users/deleted/', AdminDeletedAccountsListView.as_view(), name='admin_users_deleted'),
    path('admin-panel/users/create/', AdminUserCreateView.as_view(), name='admin_user_create'),
    path('admin-panel/users/<int:pk>/', AdminUserDetailView.as_view(), name='admin_user_detail'),
    path('admin-panel/users/<int:user_id>/toggle/', AdminUserToggleActiveView.as_view(), name='admin_user_toggle'),
    path('admin-panel/users/<int:user_id>/verify/', AdminUserVerifyProfileView.as_view(), name='admin_user_verify'),
    path('admin-panel/users/<int:user_id>/verification/<int:request_id>/review/', AdminVerificationReviewView.as_view(), name='admin_verification_review'),
    path('admin-panel/verifications/', AdminVerificationRequestsView.as_view(), name='admin_verifications'),
    path('admin-panel/users/<int:user_id>/edit/', AdminUserEditView.as_view(), name='admin_user_edit'),
    path('admin-panel/users/<int:user_id>/delete/', AdminUserDeleteView.as_view(), name='admin_user_delete'),
    path('admin-panel/reports/', AdminReportListView.as_view(), name='admin_reports'),
    path('admin-panel/reports/<int:pk>/', AdminReportDetailView.as_view(), name='admin_report_detail'),
    path('admin-panel/reports/<int:report_id>/resolve/', AdminReportResolveView.as_view(), name='admin_report_resolve'),
    path('admin-panel/reports/<int:pk>/warn/', AdminReportWarnView.as_view(), name='admin_report_warn'),
    path('admin-panel/reports/<int:pk>/reject/', AdminReportRejectView.as_view(), name='admin_report_reject'),
    
    path('admin-panel/disputes/', AdminDisputeListView.as_view(), name='admin_dispute_list'),
    path('admin-panel/disputes/<int:pk>/resolve/', AdminDisputeResolveView.as_view(), name='admin_dispute_resolve'),

    path('admin-panel/moderation/cancellations/', AdminCancellationRequestsView.as_view(), name='admin_cancellation_requests'),
    path('admin-panel/moderation/cancellations/<int:pk>/<str:decision>/', AdminCancellationDecisionView.as_view(), name='admin_cancellation_decision'),
    path('admin-panel/moderation/partial-payments/', AdminPartialPaymentsView.as_view(), name='admin_partial_payments'),
    path('admin-panel/moderation/partial-payments/<int:pk>/<str:decision>/', AdminPartialPaymentDecisionView.as_view(), name='admin_partial_payment_decision'),
    
    path('admin-panel/logs/', AdminActivityLogView.as_view(), name='admin_logs'),
    path('admin-panel/fraud/', AdminFraudDetectionView.as_view(), name='admin_fraud'),
    path('admin-panel/reviews/', AdminReviewListView.as_view(), name='admin_reviews'),
    path('admin-panel/reviews/<int:review_id>/delete/', AdminReviewDeleteView.as_view(), name='admin_review_delete'),
    
    path('admin-panel/providers/', AdminProviderListView.as_view(), name='admin_providers'),
    path('admin-panel/providers/influents/', AdminInfluentialProvidersView.as_view(), name='admin_influential_providers'),
    path('admin-panel/clients/hyperactifs/', AdminHyperactiveClientsView.as_view(), name='admin_hyperactive_clients'),
    path('admin-panel/requests/', AdminRequestListView.as_view(), name='admin_requests'),
    path('admin-panel/requests/<int:pk>/', AdminRequestDetailView.as_view(), name='admin_request_detail'),
    path('admin-panel/requests/<int:pk>/delete/', AdminRequestDeleteView.as_view(), name='admin_request_delete'),
    path('admin-panel/analytics/', AdminAnalyticsView.as_view(), name='admin_analytics'),
    path('admin-panel/categories/', AdminCategoryListView.as_view(), name='admin_categories'),
    path('admin-panel/categories/new/', AdminCategoryCreateView.as_view(), name='admin_category_create'),
    path('admin-panel/categories/<int:pk>/delete/', AdminCategoryDeleteView.as_view(), name='admin_category_delete'),
    path('admin-panel/settings/', AdminSettingsView.as_view(), name='admin_settings'),
    path('admin-panel/export/providers/', AdminExportProvidersCSV.as_view(), name='admin_export_providers'),
    path('admin-panel/requests/<int:request_id>/assign/', AdminAssignProviderView.as_view(), name='admin_assign_provider'),
    
    # Gestion des ressources critiques (Deliveries, Chats, Disputes)
    path('admin-panel/withdrawals/', AdminWithdrawalListView.as_view(), name='admin_withdrawals'),
    path('admin-panel/withdrawals/<int:pk>/action/<str:action_type>/', AdminWithdrawalActionView.as_view(), name='admin_withdrawal_action'),
    path('admin-panel/deliveries/', AdminDeliveryListView.as_view(), name='admin_deliveries'),
    path('admin-panel/delivery/<int:pk>/', AdminDeliveryDetailView.as_view(), name='admin_delivery_detail'),
    path('admin-panel/notifications/', AdminNotificationListView.as_view(), name='admin_notifications'),
    path('admin-panel/notification/<int:notification_id>/read/', AdminMarkNotificationReadView.as_view(), name='admin_notification_read'),
    path('admin-panel/notifications/read-all/', AdminMarkAllNotificationsReadView.as_view(), name='admin_notifications_read_all'),

    path('admin-panel/conversations/', AdminConversationListView.as_view(), name='admin_conversations'),
    path('admin-panel/conversation/<int:pk>/', AdminConversationDetailView.as_view(), name='admin_conversation_detail'),
    path('admin-panel/issues/', AdminIssueReportListView.as_view(), name='admin_issues'),
    path('admin-panel/issue/<int:pk>/resolve/', AdminIssueResolveView.as_view(), name='admin_issue_resolve'),
    path('admin-panel/support-tickets/', AdminSupportTicketListView.as_view(), name='admin_support_tickets'),
    path('admin-panel/support-ticket/<int:pk>/', AdminSupportTicketDetailView.as_view(), name='admin_support_ticket_detail'),
    path('admin-panel/support/sla/', AdminSlaPerformanceView.as_view(), name='admin_sla_performance'),
    
    # Gestion des abonnements
    path('admin-panel/subscriptions/dashboard/', AdminSubscriptionDashboardView.as_view(), name='admin_subscription_dashboard'),
    path('admin-panel/subscriptions/', AdminSubscriptionListView.as_view(), name='admin_subscriptions'),
    path('admin-panel/subscriptions/<int:pk>/', AdminSubscriptionDetailView.as_view(), name='admin_subscription_detail'),
    path('admin-panel/subscription-plans/', AdminSubscriptionPlanListView.as_view(), name='admin_subscription_plans'),
    path('admin-panel/subscription-plans/<int:pk>/edit/', AdminSubscriptionPlanUpdateView.as_view(), name='admin_subscription_plan_edit'),
    path('admin-panel/users/<int:user_id>/subscriptions/', AdminUserSubscriptionListView.as_view(), name='admin_user_subscriptions'),

    # Comptabilité & Commissions
    path('admin-panel/accounting/', AdminAccountingView.as_view(), name='admin_accounting'),
    path('admin-panel/accounting/export/', AdminAccountingExportView.as_view(), name='admin_accounting_export'),
    path('admin-panel/accounting/update-rate/', AdminUpdateCommissionRateView.as_view(), name='admin_update_commission_rate'),
    path('admin-panel/payouts/', AdminPlatformPayoutListView.as_view(), name='admin_platform_payouts'),
    path('admin-panel/payouts/new/', AdminPlatformPayoutCreateView.as_view(), name='admin_platform_payout_create'),
    path('admin-panel/payouts/direct/', AdminPlatformPayoutDirectView.as_view(), name='admin_platform_payout_direct'),
    path('admin-panel/payouts/<int:pk>/action/<str:action_type>/', AdminPlatformPayoutActionView.as_view(), name='admin_platform_payout_action'),

    # Support Client
    path('support/', SupportTicketListView.as_view(), name='support_ticket_list'),
    path('support/new/', SupportTicketCreateView.as_view(), name='support_ticket_create'),
    path('support/ticket/<int:pk>/', SupportTicketDetailView.as_view(), name='support_ticket_detail'),
]
