from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login
from django.urls import reverse_lazy, reverse
from django.views.generic import ListView, DetailView, View, TemplateView, DeleteView, UpdateView, CreateView
from django.contrib.auth.mixins import UserPassesTestMixin
from django.contrib import messages
from django.db.models import Count, Avg, Q, Sum, OuterRef, Subquery, Exists
from django.utils import timezone
from datetime import timedelta
from .models import (
    ServiceRequest, Review, Proposal, Report, ActivityLog, 
    Notification, Category, Competence, Quartier, Invoice, 
    Delivery, Conversation, IssueReport, ServiceOffer,
    ClientReview, SupportTicket, SupportMessage, Region,
    Subscription, SubscriptionPlan, AdminPreferences, Message,
    AccountManager
)
from accounts.models import User, ProviderProfile
from .forms import AccountManagerForm
from .signals import notify_account_manager_assigned
from django.contrib.sessions.models import Session
from .utils import detect_fraudulent_activity
import csv
from django.http import HttpResponse, JsonResponse


class SuperAdminRequiredMixin(UserPassesTestMixin):
    """Mixin pour restreindre l'accès STRICTEMENT aux superutilisateurs"""
    def test_func(self):
        return self.request.user.is_authenticated and self.request.user.is_superuser

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return redirect('admin_login')
        from django.contrib import messages
        messages.error(self.request, "Accès refusé. Réservé aux Super Admins.")
        return redirect('dashboard')

class AdminRequiredMixin(UserPassesTestMixin):
    """Mixin pour restreindre l'accès aux administrateurs (Superusers ou Role ADMIN)"""
    def test_func(self):
        return self.request.user.is_authenticated and (
            self.request.user.is_superuser or 
            getattr(self.request.user, 'role', None) == 'ADMIN'
        )

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return redirect('admin_login')
        from django.contrib import messages
        messages.error(self.request, "Accès refusé. Vous n'avez pas les droits d'administration.")
        return redirect('dashboard')


class AdminLoginView(View):
    """Page de connexion dédiée à l'administration"""
    template_name = 'services/admin/admin_login.html'

    def _get_context(self):
        """Statistiques live affichées sur la page de connexion (dash SaaS)"""
        return {
            'stat_users': User.objects.exclude(role='ADMIN').count(),
            'stat_missions': ServiceRequest.objects.count(),
            'stat_reviews': Review.objects.count(),
        }

    def get(self, request):
        if request.user.is_authenticated and (request.user.is_superuser or request.user.role == 'ADMIN'):
            return redirect('admin_dashboard')
        return render(request, self.template_name, self._get_context())

    def post(self, request):
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)

        if user is not None:
            if user.is_superuser or user.role == 'ADMIN':
                login(request, user)
                
                # Utiliser le prénom/nom s'ils existent, sinon un message générique
                display_name = user.get_full_name().strip()
                if not display_name:
                    display_name = "Administrateur"
                    
                messages.success(request, f"Bienvenue dans votre espace, {display_name} !")
                return redirect('admin_dashboard')
            else:
                messages.error(request, "Accès refusé. Ce compte n'a pas de droits d'administration.")
        else:
            messages.error(request, "Identifiants incorrects.")
        
        return render(request, self.template_name, self._get_context())


class AdminDashboardView(AdminRequiredMixin, TemplateView):
    """Dashboard analytique admin"""
    template_name = 'services/admin/dashboard.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from django.core.cache import cache
        
        cache_key = 'admin_dashboard_metrics'
        metrics = cache.get(cache_key)
        
        if not metrics:
            # 1. Statistiques utilisateurs (agrégées)
            u_stats = User.objects.exclude(role='ADMIN').aggregate(
                total=Count('id'),
                clients=Count('id', filter=Q(role='CLIENT')),
                providers=Count('id', filter=Q(role='PRESTATAIRE')),
                active_month=Count('id', filter=Q(last_login__gte=timezone.now() - timedelta(days=30)))
            )
            total_users = u_stats['total']
            active_count = u_stats['active_month']
            user_active_percent = (active_count / total_users * 100) if total_users > 0 else 0
            
            # 2. Statistiques missions (agrégées)
            r_stats = ServiceRequest.objects.aggregate(
                total=Count('id'),
                open=Count('id', filter=Q(status='ouverte')),
                in_progress=Count('id', filter=Q(status='en_cours')),
                completed=Count('id', filter=Q(status='terminee'))
            )
            total_req = r_stats['total']
            open_req = r_stats['open']
            comp_req = r_stats['completed']
            
            request_open_percent = (open_req / total_req * 100) if total_req > 0 else 0
            request_completed_percent = (comp_req / total_req * 100) if total_req > 0 else 0
            
            # 3. Revenus
            revenue = Invoice.objects.filter(status='paid').aggregate(total=Sum('amount_fcfa'))['total'] or 0
            
            # 4. Taux de conversion
            prop_stats = Proposal.objects.aggregate(
                total=Count('id'),
                accepted=Count('id', filter=Q(status='accepted'))
            )
            total_proposals = prop_stats['total']
            accepted_proposals = prop_stats['accepted']
            conversion_rate = round((accepted_proposals / total_proposals * 100), 1) if total_proposals > 0 else 0
            
            # 5. Graphique d'activité (7 derniers jours)
            from django.db.models.functions import TruncDate
            seven_days_ago = timezone.now() - timedelta(days=7)
            u_daily = User.objects.filter(date_joined__gte=seven_days_ago).annotate(d=TruncDate('date_joined')).values('d').annotate(c=Count('id'))
            r_daily = ServiceRequest.objects.filter(created_at__gte=seven_days_ago).annotate(d=TruncDate('created_at')).values('d').annotate(c=Count('id'))
            
            date_map = {(timezone.now().date() - timedelta(days=i)): {'u': 0, 'r': 0} for i in range(7)}
            for s in u_daily:
                if s['d'] in date_map:
                    date_map[s['d']]['u'] = s['c']
            for s in r_daily:
                if s['d'] in date_map:
                    date_map[s['d']]['r'] = s['c']
                
            sorted_dates = sorted(date_map.keys())
            chart_labels = [d.strftime('%d %b') for d in sorted_dates]
            chart_user_data = [date_map[d]['u'] for d in sorted_dates]
            chart_request_data = [date_map[d]['r'] for d in sorted_dates]
            
            # 6. Autres métriques
            unresolved_reports = Report.objects.filter(status__in=[Report.Status.PENDING, Report.Status.IN_PROGRESS]).count()
            pending_invoices_count = Invoice.objects.filter(status='pending').count()
            active_disputes_count = IssueReport.objects.exclude(status='resolu').count()
            
            # 7. Satisfaction
            avg_rating = Review.objects.aggregate(avg=Avg('rating'))['avg']
            satisfaction_rate = round((avg_rating * 20), 1) if avg_rating else 0
            avg_stars = round(avg_rating, 1) if avg_rating else 0
            
            # 8. Tops et erreurs
            top_providers = list(User.objects.filter(role='PRESTATAIRE').annotate(proposal_count=Count('proposals')).order_by('-proposal_count')[:5])
            top_active_clients = list(User.objects.filter(role='CLIENT').annotate(request_count=Count('requests')).order_by('-request_count')[:5])
            system_errors_count = ActivityLog.objects.filter(Q(action__icontains='error') | Q(description__icontains='fail')).count()
            top_categories = list(ServiceRequest.objects.values('category__name').annotate(count=Count('id')).order_by('-count')[:5])
            
            metrics = {
                'total_users': total_users,
                'total_clients': u_stats['clients'],
                'total_providers': u_stats['providers'],
                'active_users_month': active_count,
                'user_active_percent': user_active_percent,
                'total_requests': total_req,
                'open_requests': open_req,
                'in_progress_requests': r_stats['in_progress'],
                'completed_requests': comp_req,
                'request_open_percent': request_open_percent,
                'request_completed_percent': request_completed_percent,
                'total_revenue': revenue,
                'conversion_rate': conversion_rate,
                'chart_labels': chart_labels,
                'chart_user_data': chart_user_data,
                'chart_request_data': chart_request_data,
                'unresolved_reports': unresolved_reports,
                'pending_invoices_count': pending_invoices_count,
                'active_disputes_count': active_disputes_count,
                'satisfaction_rate': satisfaction_rate,
                'avg_stars': avg_stars,
                'top_providers': top_providers,
                'top_active_clients': top_active_clients,
                'system_errors_count': system_errors_count,
                'top_categories': top_categories,
            }
            cache.set(cache_key, metrics, 120) # Cache pendant 2 minutes (120s)

        context.update(metrics)
        
        # Security: Hide financial data from standard admins
        if not self.request.user.is_superuser:
            context['total_revenue'] = None
        
        # Les listes récentes doivent être chargées en temps réel (ou avec un cache très court)
        context['recent_requests'] = ServiceRequest.objects.select_related('client', 'category').order_by('-created_at')[:10]
        context['recent_clients'] = User.objects.filter(role='CLIENT').order_by('-date_joined')[:4]
        context['recent_providers'] = User.objects.filter(role='PRESTATAIRE').order_by('-date_joined')[:4]
        context['recent_admins'] = User.objects.filter(role='ADMIN').order_by('-date_joined')[:4]
        context['recent_reviews'] = Review.objects.select_related('client', 'provider', 'service_request').order_by('-created_at')[:6]
        context['recent_notifications'] = Notification.objects.filter(user=self.request.user).order_by('-created_at')[:5]
        context['business_metrics'] = {
            'growth': 12.5,
            'retention': 85.0,
            'active_rate': context['user_active_percent']
        }
        
        return context


class AdminClientListView(AdminRequiredMixin, ListView):
    """Liste uniquement les clients"""
    model = User
    template_name = 'services/admin/client_list.html'
    context_object_name = 'clients'
    paginate_by = 20
    
    def get_queryset(self):
        queryset = User.objects.filter(role='CLIENT', is_deleted=False).order_by('-date_joined')
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) | 
                Q(email__icontains=search) | 
                Q(phone_number__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_search'] = self.request.GET.get('search', '')
        return context


class AdminInfluentialProvidersView(AdminRequiredMixin, ListView):
    """Page des prestataires les plus influents"""
    model = User
    template_name = 'services/admin/influential_providers.html'
    context_object_name = 'providers'
    paginate_by = 20

    def get_queryset(self):
        queryset = User.objects.filter(role='PRESTATAIRE').annotate(
            proposal_count=Count('proposals')
        ).filter(
            proposal_count__gt=0
        ).order_by('-proposal_count', '-date_joined')
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) |
                Q(email__icontains=search) |
                Q(phone_number__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = self.get_queryset()
        total_proposals = queryset.aggregate(total=Sum('proposal_count'))['total'] or 0
        provider_count = queryset.count() or 1
        top_provider = queryset.first()

        context['current_search'] = self.request.GET.get('search', '')
        context['total_proposals'] = total_proposals
        context['avg_proposals'] = round(total_proposals / provider_count, 1)
        context['top_provider_name'] = top_provider.get_full_name() if top_provider else '—'
        context['top_provider_proposals'] = top_provider.proposal_count if top_provider else 0
        return context


class AdminHyperactiveClientsView(AdminRequiredMixin, ListView):
    """Page des clients hyperactifs"""
    model = User
    template_name = 'services/admin/hyperactive_clients.html'
    context_object_name = 'clients'
    paginate_by = 20

    def get_queryset(self):
        queryset = User.objects.filter(role='CLIENT').annotate(
            request_count=Count('requests')
        ).filter(
            request_count__gt=0
        ).order_by('-request_count', '-date_joined')
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) |
                Q(email__icontains=search) |
                Q(phone_number__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = self.get_queryset()
        total_requests = queryset.aggregate(total=Sum('request_count'))['total'] or 0
        client_count = queryset.count() or 1
        top_client = queryset.first()

        context['current_search'] = self.request.GET.get('search', '')
        context['total_requests'] = total_requests
        context['avg_requests'] = round(total_requests / client_count, 1)
        context['top_client_name'] = top_client.get_full_name() if top_client else '—'
        context['top_client_requests'] = top_client.request_count if top_client else 0
        return context


class AdminAdminListView(SuperAdminRequiredMixin, ListView):
    """Liste uniquement les administrateurs"""
    model = User
    template_name = 'services/admin/admin_list.html'
    context_object_name = 'admins'
    
    def get_queryset(self):
        return User.objects.filter(Q(role='ADMIN') | Q(is_superuser=True) | Q(is_staff=True), is_deleted=False).distinct().order_by('-date_joined')


class AdminUserDetailView(AdminRequiredMixin, DetailView):
    """Détail d'un utilisateur"""
    model = User
    template_name = 'services/admin/user_detail.html'
    context_object_name = 'user_obj'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.get_object()
        
        if user.role == 'PRESTATAIRE':
            try:
                context['provider_profile'] = user.provider_profile
                context['reviews'] = Review.objects.filter(provider=user).select_related('client')
                context['proposals'] = Proposal.objects.filter(provider=user).select_related('service_request')
                context['service_offers'] = ServiceOffer.objects.filter(provider=user)
                
                # Historique des clients (ceux qui ont accepté une proposition)
                client_ids = Proposal.objects.filter(provider=user, status='accepted').values_list('service_request__client_id', flat=True).distinct()
                context['past_clients'] = User.objects.filter(id__in=client_ids)
            except Exception:
                pass
        
        context['requests'] = ServiceRequest.objects.filter(client=user).order_by('-created_at')
        
        # Données spécifiques aux CLIENTS
        if user.role == 'CLIENT':
            try:
                context['client_profile'] = user.client_profile
            except Exception:
                context['client_profile'] = None
            # Prestataires contactés (ceux qui ont fait une proposition acceptée ou en attente)
            contacted_ids = Proposal.objects.filter(service_request__client=user).values_list('provider_id', flat=True).distinct()
            context['contacted_providers'] = User.objects.filter(id__in=contacted_ids)
            
            # Missions passées (terminées)
            context['completed_missions_list'] = context['requests'].filter(status='terminee')
            
            # Notes reçues par le client (données par les prestataires)
            context['reviews_received'] = ClientReview.objects.filter(client=user).select_related('provider', 'service_request')
            
            # Notes données aux prestataires
            context['reviews_given'] = Review.objects.filter(client=user).select_related('provider', 'service_request')

        # --- SÉCURITÉ & LITIGES (CONFORMITÉ 2026) ---
        # Signalements concernant ou émis par cet utilisateur
        context['user_reports'] = Report.objects.filter(
            Q(reporter=user) | Q(reported_user=user)
        ).select_related('reporter', 'reported_user', 'reported_request')

        # Litiges liés aux missions de cet utilisateur
        if user.role == 'CLIENT':
            context['user_issues'] = IssueReport.objects.filter(service_request__client=user).select_related('service_request')
        else:
            context['user_issues'] = IssueReport.objects.filter(service_request__proposals__provider=user).distinct().select_related('service_request')

        context['activity_logs'] = ActivityLog.objects.filter(user=user).order_by('-created_at')[:15]
        return context


class AdminUserToggleActiveView(AdminRequiredMixin, View):
    """Activer/désactiver un compte"""
    
    def post(self, request, *args, **kwargs):
        user = get_object_or_404(User, id=kwargs.get('user_id'))
        user.is_active_account = not user.is_active_account
        # Synchroniser le champ Django is_active pour bloquer/autoriser la connexion
        user.is_active = user.is_active_account
        user.save()
        
        status = "activé" if user.is_active_account else "suspendu"
        messages.success(request, f'Compte de {user.username} {status} avec succès.')
        
        # Journalisation de l'action
        ActivityLog.objects.create(
            user=request.user,
            action='admin_user_toggle',
            description=f"Admin {request.user.username} a {status} le compte de {user.username} (ID:{user.id})"
        )
        
        # Notification à l'utilisateur
        Notification.objects.create(
            user=user,
            type=Notification.NotificationType.ACCOUNT_SUSPENDED,
            title=f'Compte {status}',
            message=f'Votre compte a été {status} par un administrateur.',
            link='/services/profile/edit/'
        )
        
        return redirect('admin_user_detail', pk=user.id)


class AdminUserVerifyProfileView(AdminRequiredMixin, View):
    """Vérifier / Retirer la vérification du profil d'un utilisateur"""
    
    def post(self, request, *args, **kwargs):
        user = get_object_or_404(User, id=kwargs.get('user_id'))
        user.is_verified_profile = not user.is_verified_profile
        user.save()
        
        if user.is_verified_profile:
            status_msg = 'vérifié'
            notif_title = 'Profil vérifié'
            notif_message = 'Votre profil a été vérifié avec succès par un administrateur.'
        else:
            status_msg = 'non vérifié'
            notif_title = 'Vérification retirée'
            notif_message = 'La vérification de votre profil a été retirée par un administrateur.'
        
        messages.success(request, f'Profil de {user.username} marqué comme {status_msg}.')
        
        # Journalisation
        ActivityLog.objects.create(
            user=request.user,
            action='admin_user_verify',
            description=f"Admin {request.user.username} a marqué le profil de {user.username} comme {status_msg} (ID:{user.id})"
        )
        
        Notification.objects.create(
            user=user,
            type=Notification.NotificationType.PROFILE_VERIFIED,
            title=notif_title,
            message=notif_message,
            link='/services/profile/'
        )
        
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'status': 'success',
                'is_verified': user.is_verified_profile,
                'message': f'Profil de {user.username} marqué comme {status_msg}.'
            })
            
        return redirect('admin_user_detail', pk=user.id)


class AdminUserCreateView(SuperAdminRequiredMixin, View):
    """Créer un compte administrateur ou autre rôle"""

    def get(self, request, *args, **kwargs):
        """Redirect GET requests back to the appropriate list page"""
        return redirect('admin_admins')
    
    def post(self, request, *args, **kwargs):
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password')
        role = request.POST.get('role', 'ADMIN')  # Defaults to ADMIN for the admin form
        
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        phone_number = request.POST.get('phone_number', '').strip()
        city = request.POST.get('city', '')
        country = request.POST.get('country', 'Mali')
        avatar = request.FILES.get('avatar')

        # Determine redirect target
        redirect_map = {'ADMIN': 'admin_admins', 'PRESTATAIRE': 'admin_providers'}
        target = redirect_map.get(role, 'admin_users')

        if not email or not password:
            messages.error(request, 'L\'email et le mot de passe sont obligatoires.')
            return redirect(target)

        if User.objects.filter(email=email).exists():
            messages.error(request, f'Un utilisateur avec l\'email {email} existe déjà.')
            return redirect(target)

        # Generate a unique username from the email (prefix before @)
        base_username = email.split('@')[0]
        username = base_username
        counter = 1
        while User.objects.filter(username=username).exists():
            username = f"{base_username}{counter}"
            counter += 1
        
        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            city=city,
            country=country,
            role=role,
            is_staff=(role == 'ADMIN'),
            is_superuser=False,  # Only super admins can grant superuser
        )
        
        if avatar:
            user.avatar = avatar
            user.save()
        
        # Additional setup for specific roles
        if role == 'PRESTATAIRE':
            ProviderProfile.objects.get_or_create(user=user)
        
        messages.success(request, f'Le compte {role.lower()} "{first_name} {last_name}" a été créé avec succès.')
        return redirect(target)


class AdminReportListView(AdminRequiredMixin, ListView):
    """Liste des signalements"""
    model = Report
    template_name = 'services/admin/report_list.html'
    context_object_name = 'reports'
    paginate_by = 20
    
    def get_queryset(self):
        queryset = Report.objects.select_related('reporter', 'reported_user', 'reported_request').all().order_by('-created_at')
        
        # Filtres
        status_filter = self.request.GET.get('status')
        reason = self.request.GET.get('reason')
        
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        
        if reason:
            queryset = queryset.filter(reason=reason)
        
        return queryset
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_status'] = self.request.GET.get('status', '')
        context['current_reason'] = self.request.GET.get('reason', '')
        context['report_reasons'] = Report.Reason.choices
        context['report_statuses'] = Report.Status.choices
        return context


class AdminReportResolveView(AdminRequiredMixin, View):
    """Résoudre un signalement"""
    
    def post(self, request, *args, **kwargs):
        report = get_object_or_404(Report, id=kwargs.get('report_id'))
        report.status = Report.Status.RESOLVED
        report.handled_by = request.user
        report.resolved_at = timezone.now()
        report.save()
        
        ActivityLog.objects.create(
            user=request.user,
            action=f"A résolu le signalement #{report.id}",
            ip_address=request.META.get('REMOTE_ADDR')
        )
        
        messages.success(request, 'Signalement résolu.')
        return redirect('admin_reports')


class AdminReportDetailView(AdminRequiredMixin, DetailView):
    """Détail d'un signalement"""
    model = Report
    template_name = 'services/admin/report_detail.html'
    context_object_name = 'report'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Peut-être d'autres signalements pour le même accusé
        if self.object.reported_user:
            context['other_reports'] = Report.objects.filter(
                reported_user=self.object.reported_user
            ).exclude(id=self.object.id).order_by('-created_at')[:5]
        return context


class AdminReportWarnView(AdminRequiredMixin, View):
    """Envoyer un avertissement à l'utilisateur signalé et résoudre"""
    
    def post(self, request, *args, **kwargs):
        report = get_object_or_404(Report, id=kwargs.get('pk'))
        
        if report.reported_user:
            # Envoyer la notification à l'utilisateur signalé
            Notification.objects.create(
                user=report.reported_user,
                title="Avertissement de modération",
                message="Votre comportement a fait l'objet d'un signalement qui s'est avéré justifié. Merci de respecter les règles de la plateforme.",
                type='warning',
                link='/services/client/archives/' # Optionnel
            )
            
            # Mettre à jour le signalement
            report.status = Report.Status.RESOLVED
            report.handled_by = request.user
            report.resolved_at = timezone.now()
            report.save()
            
            ActivityLog.objects.create(
                user=request.user,
                action=f"A envoyé un avertissement pour le signalement #{report.id}",
                ip_address=request.META.get('REMOTE_ADDR')
            )
            messages.success(request, f"Un avertissement a été envoyé à {report.reported_user.get_full_name()}. Signalement résolu.")
        else:
            messages.error(request, "Impossible d'avertir : aucun utilisateur n'est lié à ce signalement.")
            
        return redirect('admin_report_detail', pk=report.id)


class AdminReportRejectView(AdminRequiredMixin, View):
    """Classer sans suite un signalement"""
    
    def post(self, request, *args, **kwargs):
        report = get_object_or_404(Report, id=kwargs.get('pk'))
        
        report.status = Report.Status.REJECTED
        report.handled_by = request.user
        report.resolved_at = timezone.now()
        report.save()
        
        ActivityLog.objects.create(
            user=request.user,
            action=f"A classé sans suite le signalement #{report.id}",
            ip_address=request.META.get('REMOTE_ADDR')
        )
        
        messages.success(request, "Signalement classé sans suite (rejeté).")
        return redirect('admin_report_detail', pk=report.id)


class AdminActivityLogView(SuperAdminRequiredMixin, ListView):
    """Logs d'activité"""
    model = ActivityLog
    template_name = 'services/admin/activity_logs.html'
    context_object_name = 'logs'
    paginate_by = 50
    
    def get_queryset(self):
        queryset = ActivityLog.objects.select_related('user').all().order_by('-created_at')
        
        # Filtres
        user_id = self.request.GET.get('user_id')
        action = self.request.GET.get('action')
        
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        
        if action:
            queryset = queryset.filter(action__icontains=action)
        
        return queryset
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['users'] = User.objects.all()
        return context


class AdminFraudDetectionView(SuperAdminRequiredMixin, TemplateView):
    """Détection de fraude"""
    template_name = 'services/admin/fraud_detection.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['suspicious_activities'] = detect_fraudulent_activity()
        context['suspended_accounts_count'] = User.objects.filter(is_active_account=False).count()
        return context


class AdminReviewListView(AdminRequiredMixin, ListView):
    """Liste de tous les avis"""
    model = Review
    template_name = 'services/admin/review_list.html'
    context_object_name = 'reviews'
    paginate_by = 20
    
    def get_queryset(self):
        return Review.objects.select_related('client', 'provider', 'service_request').all().order_by('-created_at')


class AdminReviewDeleteView(AdminRequiredMixin, View):
    """Supprimer un avis abusif"""
    
    def post(self, request, *args, **kwargs):
        review = get_object_or_404(Review, id=kwargs.get('review_id'))
        review.delete()
        
        messages.success(request, 'Avis supprimé.')
        return redirect('admin_reviews')


class AdminProviderListView(AdminRequiredMixin, ListView):
    """Page 2 : GESTION DES PRESTATAIRES"""
    model = ProviderProfile
    template_name = 'services/admin/provider_list.html'
    context_object_name = 'providers'
    paginate_by = 50
    
    def get_queryset(self):
        queryset = ProviderProfile.objects.select_related('user').filter(user__is_deleted=False)
        
        # Filtres
        search = self.request.GET.get('search')
        skill = self.request.GET.get('skill')
        min_rating = self.request.GET.get('rating')
        
        if search:
            queryset = queryset.filter(
                Q(user__first_name__icontains=search) | 
                Q(user__last_name__icontains=search) |
                Q(user__username__icontains=search)
            )
        
        if skill:
            queryset = queryset.filter(competences__id=skill)
            
        if min_rating:
            queryset = queryset.filter(user__reviews_received__rating__gte=min_rating).distinct()
            
        return queryset.order_by('-user__date_joined')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['skills'] = Competence.objects.all()
        return context


class AdminRequestListView(AdminRequiredMixin, ListView):
    """Page 3 : GESTION DES DEMANDES"""
    model = ServiceRequest
    template_name = 'services/admin/request_list.html'
    context_object_name = 'requests'
    paginate_by = 20
    
    def get_queryset(self):
        return ServiceRequest.objects.select_related('client', 'category').order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['all_providers'] = User.objects.filter(role='PRESTATAIRE')
        return context

class AdminRequestDetailView(AdminRequiredMixin, DetailView):
    """Détail d'une mission pour audit admin"""
    model = ServiceRequest
    template_name = 'services/admin/request_detail.html'
    context_object_name = 'service_request'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Prestataires disponibles pour l'assignation manuelle
        context['available_providers'] = User.objects.filter(
            role=User.Role.PRESTATAIRE, is_active=True
        ).select_related('provider_profile').order_by('first_name')[:50]
        return context

class AdminRequestDeleteView(AdminRequiredMixin, DeleteView):
    """Supprimer une mission"""
    model = ServiceRequest
    success_url = reverse_lazy('admin_requests')
    
    def delete(self, request, *args, **kwargs):
        messages.success(request, "Mission supprimée avec succès.")
        return super().delete(request, *args, **kwargs)

class AdminInvoiceDetailView(AdminRequiredMixin, DetailView):
    """Détail d'une facture pour audit admin"""
    model = Invoice
    template_name = 'services/admin/invoice_detail.html'
    context_object_name = 'invoice'


class AdminAnalyticsView(AdminRequiredMixin, TemplateView):
    """Page 4 : ANALYTIQUE PLATEFORME"""
    template_name = 'services/admin/analytics.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Distribution des compétences
        context['skill_distribution'] = Competence.objects.annotate(
            provider_count=Count('providerprofile')
        ).order_by('-provider_count')[:10]
        
        # Moyenne des prix par catégorie
        context['price_by_category'] = Category.objects.annotate(
            avg_price=Avg('servicerequest__budget_fcfa')
        ).order_by('-avg_price')
        
        # Statistiques générales
        context['stats'] = {
            'total_invoices': Invoice.objects.count(),
            'paid_invoices': Invoice.objects.filter(status='paid').count(),
            'total_delivery': Delivery.objects.count(),
            'active_conversations': Conversation.objects.count(),
        }
        
        return context


class AdminCategoryListView(AdminRequiredMixin, TemplateView):
    """Page 5 : GESTION DES CATÉGORIES"""
    template_name = 'services/admin/category_management.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.all()
        context['competences'] = Competence.objects.all()
        context['quartiers'] = Quartier.objects.all()
        # On récupère les régions depuis le modèle Region
        context['regions'] = Region.objects.all()
        return context

class AdminCategoryCreateView(AdminRequiredMixin, View):
    """Créer une catégorie"""
    
    def post(self, request, *args, **kwargs):
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        if name:
            Category.objects.create(name=name, description=description)
            messages.success(request, f"Catégorie '{name}' créée avec succès.")
        else:
            messages.error(request, "Le nom de la catégorie est requis.")
        return redirect('admin_categories')

class AdminCategoryDeleteView(AdminRequiredMixin, DeleteView):
    """Supprimer une catégorie"""
    model = Category
    template_name = 'services/admin/category_confirm_delete.html'
    success_url = reverse_lazy('admin_categories')
    
    def delete(self, request, *args, **kwargs):
        messages.success(request, "Catégorie supprimée avec succès.")
        return super().delete(request, *args, **kwargs)




def _get_client_ip(request):
    """Récupère l'IP réelle du client (derrière proxy)."""
    x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded:
        return x_forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '0.0.0.0')


def _log_admin_action(request, action, description):
    """Enregistre une action admin dans ActivityLog avec IP réelle."""
    ActivityLog.objects.create(
        user=request.user,
        action=action,
        description=description,
        ip_address=_get_client_ip(request),
    )


class AdminSettingsView(SuperAdminRequiredMixin, TemplateView):
    """Configuration complète de l'administrateur et du système"""
    template_name = 'services/admin/settings.html'

    def _get_or_create_prefs(self, user):
        prefs, _ = AdminPreferences.objects.get_or_create(user=user)
        return prefs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context['admin_user'] = user
        context['prefs'] = self._get_or_create_prefs(user)

        # Journal : 10 dernières actions avec IP réelle
        context['admin_activity'] = ActivityLog.objects.filter(
            user=user
        ).order_by('-created_at')[:10]

        # Sessions actives réelles
        active_sessions = []
        current_key = self.request.session.session_key
        user_id_str = str(user.id)
        real_ip = _get_client_ip(self.request)

        for session in Session.objects.filter(expire_date__gte=timezone.now()):
            data = session.get_decoded()
            if data.get('_auth_user_id') == user_id_str:
                active_sessions.append({
                    'session_key': session.session_key,
                    'device': 'Navigateur Web',
                    'location': 'Inconnu',
                    'ip': real_ip,
                    'is_current': session.session_key == current_key,
                    'expire_date': session.expire_date,
                })

        active_sessions.sort(key=lambda x: not x['is_current'])
        context['active_sessions'] = active_sessions
        context['real_ip'] = real_ip
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        user = request.user

        # ── Profil ────────────────────────────────────────────────────────────
        if action == 'update_profile':
            old_name = user.get_full_name()
            user.first_name = request.POST.get('first_name', user.first_name).strip()
            user.last_name  = request.POST.get('last_name',  user.last_name).strip()
            user.phone_number = request.POST.get('phone_number', user.phone_number).strip()

            # Upload avatar
            if 'avatar' in request.FILES:
                user.avatar = request.FILES['avatar']

            user.save()
            _log_admin_action(
                request,
                'UPDATE_PROFILE',
                f"Profil mis à jour : {old_name} → {user.get_full_name()}"
            )
            messages.success(request, "✅ Profil mis à jour avec succès.")

        # ── Mot de passe ──────────────────────────────────────────────────────
        elif action == 'update_password':
            new_pwd  = request.POST.get('new_password', '')
            confirm  = request.POST.get('confirm_password', '')
            if not new_pwd:
                messages.error(request, "Le nouveau mot de passe ne peut pas être vide.")
            elif len(new_pwd) < 8:
                messages.error(request, "Le mot de passe doit contenir au moins 8 caractères.")
            elif new_pwd != confirm:
                messages.error(request, "Les mots de passe ne correspondent pas.")
            else:
                user.set_password(new_pwd)
                user.save()
                _log_admin_action(request, 'UPDATE_PASSWORD', "Mot de passe modifié.")
                messages.success(request, "🔑 Mot de passe modifié. Veuillez vous reconnecter.")
                return redirect('admin_login')

        # ── Révoquer une session ──────────────────────────────────────────────
        elif action == 'revoke_session':
            session_key = request.POST.get('session_key', '')
            if session_key and session_key != request.session.session_key:
                Session.objects.filter(session_key=session_key).delete()
                _log_admin_action(request, 'REVOKE_SESSION', f"Session révoquée : {session_key[:12]}…")
                messages.success(request, "🔒 La session a été révoquée.")
            else:
                messages.warning(request, "Impossible de révoquer la session courante.")

        # ── Préférences ───────────────────────────────────────────────────────
        elif action == 'update_preferences':
            prefs = self._get_or_create_prefs(user)
            prefs.theme  = request.POST.get('theme', prefs.theme)
            prefs.langue = request.POST.get('langue', prefs.langue)
            prefs.date_format = request.POST.get('date_format', prefs.date_format)
            prefs.report_frequency = request.POST.get('freq', prefs.report_frequency)
            prefs.email_alerts            = request.POST.get('email_alerts')            == 'on'
            prefs.dashboard_notifications = request.POST.get('dashboard_notifications') == 'on'
            prefs.two_fa_enabled          = request.POST.get('two_fa_enabled')          == 'on'
            prefs.save()
            # Persist theme & langue in session so base template picks them up immediately
            request.session['admin_theme']  = prefs.theme
            request.session['admin_langue'] = prefs.langue
            _log_admin_action(request, 'UPDATE_PREFERENCES', "Préférences mises à jour.")
            messages.success(request, "⚙️ Préférences enregistrées avec succès.")
            return redirect(f"{reverse('admin_settings')}?tab=prefs")

        # Redirect keeping the active tab when available
        tab = request.POST.get('active_tab', '')
        if tab:
            return redirect(f"{reverse('admin_settings')}?tab={tab}")
        return redirect('admin_settings')


class AdminExportProvidersCSV(AdminRequiredMixin, View):
    """Export des prestataires en CSV"""
    def get(self, request):
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="prestataires.csv"'
        
        writer = csv.writer(response)
        writer.writerow(['ID', 'Nom', 'Email', 'Compétences', 'Expérience', 'Tarif', 'Score'])
        
        providers = ProviderProfile.objects.select_related('user').all()
        for p in providers:
            skills = ", ".join([c.nom for c in p.competences.all()])
            writer.writerow([
                p.user.id,
                p.user.get_full_name() or p.user.username,
                p.user.email,
                skills,
                p.experience_years,
                p.flat_rate_fcfa,
                p.reputation_score
            ])
            
        return response


class AdminAssignProviderView(AdminRequiredMixin, View):
    """Assigner manuellement un prestataire à une demande"""
    def post(self, request, *args, **kwargs):
        request_id = kwargs.get('request_id')
        provider_id = request.POST.get('provider_id')
        
        service_request = get_object_or_404(ServiceRequest, id=request_id)
        provider = get_object_or_404(User, id=provider_id, role='PRESTATAIRE')
        
        # Créer une proposition acceptée d'office
        proposal, created = Proposal.objects.get_or_create(
            service_request=service_request,
            provider=provider,
            defaults={
                'status': 'accepted',
                'price_fcfa': service_request.budget_fcfa,
                'message': 'Assigné manuellement par un administrateur.',
                'delivery_days': 7,
            }
        )
        
        if not created:
            proposal.status = 'accepted'
            proposal.save()
            
        service_request.status = 'en_cours'
        service_request.save()
        
        messages.success(request, f"Prestataire {provider.username} assigné avec succès !")
        return redirect('admin_requests')


class AdminInvoiceListView(AdminRequiredMixin, ListView):
    """Liste et gestion des factures"""
    model = Invoice
    template_name = 'services/admin/invoice_list.html'
    context_object_name = 'invoices'
    paginate_by = 20

    def get_queryset(self):
        return Invoice.objects.select_related('service_request', 'provider', 'service_request__client').order_by('-created_at')


class AdminInvoiceTogglePaidView(AdminRequiredMixin, View):
    """Marquer une facture comme payée manuellement"""
    def post(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        if invoice.status == 'pending':
            invoice.status = 'paid'
            invoice.save()
            messages.success(request, f"Facture #{invoice.id} marquée comme payée.")
            
            # Notification au prestataire
            Notification.objects.create(
                user=invoice.provider,
                type=Notification.NotificationType.INVOICE_PAID,
                title="Paiement reçu",
                message=f"Le paiement pour la mission '{invoice.service_request.title}' a été validé par l'admin.",
                link=f"/services/provider/invoice/{invoice.id}/"
            )
        return redirect('admin_invoices')


class AdminDeliveryListView(AdminRequiredMixin, ListView):
    """Audit des livraisons"""
    model = Delivery
    template_name = 'services/admin/delivery_list.html'
    context_object_name = 'deliveries'
    paginate_by = 20

    def get_queryset(self):
        return Delivery.objects.select_related('service_request', 'provider').order_by('-created_at')


class AdminDeliveryDetailView(AdminRequiredMixin, DetailView):
    """Détail d'une livraison pour audit admin"""
    model = Delivery
    template_name = 'services/admin/delivery_detail.html'
    context_object_name = 'delivery'


class AdminConversationListView(AdminRequiredMixin, ListView):
    """Audit des conversations"""
    model = Conversation
    template_name = 'services/admin/conversation_list.html'
    context_object_name = 'conversations'
    paginate_by = 20

    def get_queryset(self):
        last_msg = Message.objects.filter(conversation=OuterRef('pk')).order_by('-created_at')
        unread_msg = Message.objects.filter(conversation=OuterRef('pk'), is_read=False)
        return Conversation.objects.select_related('client', 'provider', 'service_request')\
            .annotate(
                last_message=Subquery(last_msg.values('content')[:1]),
                last_message_at=Subquery(last_msg.values('created_at')[:1]),
                has_unread=Exists(unread_msg)
            )\
            .order_by('-updated_at')


class AdminConversationDetailView(AdminRequiredMixin, DetailView):
    """Détail et messages d'une conversation pour audit admin"""
    model = Conversation
    template_name = 'services/admin/conversation_detail.html'
    context_object_name = 'conversation'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['chat_messages'] = self.object.messages.all().order_by('created_at')
        return context


class AdminIssueReportListView(AdminRequiredMixin, ListView):
    """Gestion des litiges (IssueReport)"""
    model = IssueReport
    template_name = 'services/admin/issue_report_list.html'
    context_object_name = 'issues'
    paginate_by = 20

    def get_queryset(self):
        return IssueReport.objects.select_related('reporter', 'service_request').order_by('-created_at')


class AdminIssueResolveView(AdminRequiredMixin, View):
    """Résoudre un litige mission"""
    def post(self, request, pk):
        issue = get_object_or_404(IssueReport, pk=pk)
        issue.status = 'resolu'
        issue.admin_notes = request.POST.get('notes', '')
        issue.resolved_at = timezone.now()
        issue.save()
        messages.success(request, f"Litige #{issue.id} marqué comme résolu.")
        return redirect('admin_issues')


class AdminUserEditView(AdminRequiredMixin, View):
    """Modifier les informations d'un utilisateur"""
    template_name = 'services/admin/user_edit.html'

    def get(self, request, user_id):
        edit_user = get_object_or_404(User, id=user_id)
        return render(request, self.template_name, {'edit_user': edit_user})

    def post(self, request, user_id):
        user_obj = get_object_or_404(User, id=user_id)

        # Empêcher un admin de modifier son propre rôle (sécurité)
        if user_obj == request.user and request.POST.get('role') != user_obj.role:
            messages.error(request, "Vous ne pouvez pas modifier votre propre rôle.")
            return redirect('admin_user_edit', user_id=user_id)

        # Mise à jour des champs
        first_name = request.POST.get('first_name', '').strip()
        last_name  = request.POST.get('last_name', '').strip()
        email      = request.POST.get('email', '').strip()
        phone      = request.POST.get('phone_number', '').strip()
        city       = request.POST.get('city', '').strip()
        country    = request.POST.get('country', '').strip()
        role       = request.POST.get('role', user_obj.role)
        is_active  = request.POST.get('is_active') == 'true'
        is_verified = request.POST.get('is_verified_profile') == 'on'

        # Vérifier unicité de l'email (ignorer l'utilisateur courant)
        if email and User.objects.filter(email=email).exclude(id=user_obj.id).exists():
            messages.error(request, "Cet email est déjà utilisé par un autre compte.")
            return render(request, self.template_name, {'edit_user': user_obj})

        user_obj.first_name        = first_name
        user_obj.last_name         = last_name
        user_obj.email             = email
        user_obj.phone_number      = phone
        user_obj.city              = city
        user_obj.country           = country
        user_obj.role              = role
        user_obj.is_active         = is_active
        user_obj.is_active_account = is_active
        user_obj.is_verified_profile = is_verified

        if 'avatar' in request.FILES:
            user_obj.avatar = request.FILES['avatar']

        # Synchroniser les flags Django selon le rôle
        user_obj.is_staff      = (role == 'ADMIN')
        user_obj.is_superuser  = (role == 'ADMIN')
        user_obj.save()

        # Changer le mot de passe si fourni
        new_password = request.POST.get('new_password', '').strip()
        if new_password:
            user_obj.set_password(new_password)
            user_obj.save()

        # Journalisation
        ActivityLog.objects.create(
            user=request.user,
            action='admin_user_edit',
            description=f"Admin {request.user.username} a modifié le compte de {user_obj.username} (ID:{user_obj.id})"
        )

        # Notification à l'utilisateur
        Notification.objects.create(
            user=user_obj,
            type=Notification.NotificationType.ACCOUNT_SUSPENDED,
            title='Votre profil a été mis à jour',
            message='Un administrateur a modifié les informations de votre compte.',
            link='/services/profile/edit/'
        )

        messages.success(request, f"Compte de {user_obj.username} mis à jour avec succès.")
        return redirect('admin_user_detail', pk=user_obj.id)


class AdminUserDeleteView(SuperAdminRequiredMixin, View):
    """Supprimer (soft ou hard) un utilisateur"""
    template_name = 'services/admin/user_delete_confirm.html'

    def get(self, request, user_id):
        user_obj = get_object_or_404(User, id=user_id)

        # Interdire l'auto-suppression
        if user_obj == request.user:
            messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
            return redirect('admin_user_detail', pk=user_id)

        stats = {
            'requests':  ServiceRequest.objects.filter(client=user_obj).count(),
            'proposals': Proposal.objects.filter(provider=user_obj).count(),
            'reviews':   Review.objects.filter(
                Q(client=user_obj) | Q(provider=user_obj)
            ).count(),
        }
        return render(request, self.template_name, {'user_obj': user_obj, 'stats': stats})

    def post(self, request, user_id):
        user_obj = get_object_or_404(User, id=user_id)

        # Interdire l'auto-suppression
        if user_obj == request.user:
            messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
            return redirect('admin_user_detail', pk=user_id)

        username = user_obj.username

        # Suppression (Soft delete) — seulement pour les superusers
        if request.user.is_superuser:
            ActivityLog.objects.create(
                user=request.user,
                action='admin_user_delete',
                description=f"Admin {request.user.username} a supprimé le compte {username} (ID:{user_id})"
            )
            user_obj.is_deleted = True
            user_obj.is_active = False
            user_obj.is_active_account = False
            user_obj.save()
            messages.success(request, f"Compte de {username} supprimé avec succès.")
            return redirect('admin_users')
        else:
            messages.error(request, "Seuls les superusers peuvent supprimer des comptes.")
            return redirect('admin_user_detail', pk=user_id)

class AdminNotificationListView(AdminRequiredMixin, ListView):
    """Liste des notifications pour l'admin"""
    model = Notification
    template_name = 'services/admin/notification_list.html'
    context_object_name = 'notifications'
    paginate_by = 20

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user).order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['unread_count'] = Notification.objects.filter(
            user=self.request.user,
            is_read=False
        ).count()
        return context


class AdminMarkNotificationReadView(AdminRequiredMixin, View):
    """Marquer une notification admin comme lue (AJAX)"""

    def post(self, request, *args, **kwargs):
        notification_id = kwargs.get('notification_id')
        notification = get_object_or_404(Notification, id=notification_id, user=request.user)
        notification.is_read = True
        notification.save()
        return JsonResponse({'status': 'success'})


class AdminMarkAllNotificationsReadView(AdminRequiredMixin, View):
    """Marquer toutes les notifications admin comme lues (AJAX)"""

    def post(self, request, *args, **kwargs):
        Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        return JsonResponse({'status': 'success', 'message': 'Toutes les notifications ont été marquées comme lues.'})


class AdminSupportTicketListView(AdminRequiredMixin, ListView):
    """Liste de tous les tickets de support pour l'admin"""
    model = SupportTicket
    template_name = 'services/admin/support/ticket_list.html'
    context_object_name = 'tickets'
    paginate_by = 20

    def get_queryset(self):
        queryset = SupportTicket.objects.select_related('user').all().order_by('-updated_at')
        status = self.request.GET.get('status')
        if status:
            queryset = queryset.filter(status=status)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['status_choices'] = SupportTicket.Status.choices
        context['current_status'] = self.request.GET.get('status', '')
        return context

class AdminSupportTicketDetailView(AdminRequiredMixin, DetailView):
    """Détail d'un ticket et réponse admin"""
    model = SupportTicket
    template_name = 'services/admin/support/ticket_detail.html'
    context_object_name = 'ticket'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['chat_messages'] = self.object.messages.all().order_by('created_at')
        context['status_choices'] = SupportTicket.Status.choices
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        message_text = request.POST.get('message', '').strip()
        new_status = request.POST.get('status')

        if new_status and new_status != self.object.status:
            self.object.status = new_status
            self.object.save()
            messages.success(request, f"Statut mis à jour : {self.object.get_status_display()}")

        if message_text:
            SupportMessage.objects.create(
                ticket=self.object,
                sender=request.user,
                message=message_text,
                is_admin_reply=True
            )
            messages.success(request, "Votre réponse a été envoyée.")
            
        return redirect(request.path)


class AdminSubscriptionListView(AdminRequiredMixin, ListView):
    """Liste de tous les abonnements pour l'admin"""
    model = Subscription
    template_name = 'services/admin/subscription_list.html'
    context_object_name = 'subscriptions'
    paginate_by = 25

    def get_queryset(self):
        queryset = Subscription.objects.select_related('user', 'plan', 'managed_by__user').all().order_by('-start_date')
        status = self.request.GET.get('status')
        plan = self.request.GET.get('plan')
        
        if status == 'active':
            queryset = queryset.filter(is_active=True, end_date__gt=timezone.now())
        elif status == 'expired':
            queryset = queryset.filter(Q(is_active=False) | Q(end_date__lte=timezone.now()))
        
        if plan:
            queryset = queryset.filter(plan_id=plan)
            
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['plans'] = SubscriptionPlan.objects.all()
        context['current_status'] = self.request.GET.get('status', '')
        context['current_plan'] = self.request.GET.get('plan', '')
        
        # Statistics
        total_subs = Subscription.objects.count()
        active_subs = Subscription.objects.filter(is_active=True, end_date__gt=timezone.now()).count()
        expired_subs = total_subs - active_subs
        
        context['stats'] = {
            'total': total_subs,
            'active': active_subs,
            'expired': expired_subs,
            'revenue': Subscription.objects.filter(is_active=True).aggregate(
                total=Sum('plan__price_fcfa')
            )['total'] or 0
        }
        return context


class AdminSubscriptionDetailView(AdminRequiredMixin, DetailView):
    """Détail d'un abonnement — permet d'assigner un gestionnaire de compte dédié"""
    model = Subscription
    template_name = 'services/admin/subscription_detail.html'
    context_object_name = 'subscription'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_active'] = self.object.is_valid()
        context['managers'] = AccountManager.objects.filter(is_active=True).select_related('user').order_by('user__first_name', 'user__last_name')
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        action = request.POST.get('action')

        if action == 'assign':
            # Marquer la sauvegarde pour ne pas déclencher l'auto-assignation du signal.
            self.object._skip_manager_auto_assign = True
            manager_id = request.POST.get('manager_id')
            if manager_id:
                manager = get_object_or_404(AccountManager, id=manager_id)
                changed = self.object.managed_by_id != manager.id
                self.object.managed_by = manager
                self.object.save(update_fields=['managed_by'])
                messages.success(request, f"Gestionnaire assigné : {manager.display_name}.")
                # Notifier l'abonné avec les coordonnées de son gestionnaire.
                if changed:
                    notify_account_manager_assigned(self.object, manager)
            else:
                self.object.managed_by = None
                self.object.save(update_fields=['managed_by'])
                messages.success(request, "Gestionnaire retiré de cet abonnement.")

        return redirect('admin_subscription_detail', pk=self.object.pk)


class AdminSlaPerformanceView(AdminRequiredMixin, TemplateView):
    """
    Suivi des performances SLA du support : taux de tickets répondus en moins
    de 2 h et délai moyen de première réponse par priorité.
    """
    template_name = 'services/admin/sla_performance.html'

    @staticmethod
    def _format_duration(seconds):
        if seconds is None:
            return '—'
        total_min = int(seconds // 60)
        if total_min < 60:
            return f"{total_min} min"
        hours, mins = divmod(total_min, 60)
        if hours < 24:
            return f"{hours} h {mins:02d} min"
        days, hours = divmod(hours, 24)
        return f"{days} j {hours} h"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        total = SupportTicket.objects.count()
        answered_qs = SupportTicket.objects.filter(first_response_at__isnull=False)
        answered = answered_qs.count()
        pending = total - answered
        sla_seconds = SupportTicket.SLA_HOURS * 3600

        durations = []
        within = 0
        by_priority = {}
        for ticket in answered_qs.only('id', 'priority', 'created_at', 'first_response_at'):
            seconds = (ticket.first_response_at - ticket.created_at).total_seconds()
            durations.append(seconds)
            ok = seconds <= sla_seconds
            if ok:
                within += 1
            info = by_priority.setdefault(ticket.priority, {'count': 0, 'within': 0, 'total_seconds': 0.0})
            info['count'] += 1
            info['within'] += 1 if ok else 0
            info['total_seconds'] += seconds

        avg_seconds = (sum(durations) / len(durations)) if durations else None
        context['stats'] = {
            'total': total,
            'answered': answered,
            'pending': pending,
            'within': within,
            'rate': (within / answered * 100) if answered else 0,
            'avg_display': self._format_duration(avg_seconds) if avg_seconds is not None else '—',
            'target_hours': SupportTicket.SLA_HOURS,
        }

        priority_labels = dict(SupportTicket.Priority.choices)
        priority_order = {'urgent': 0, 'eleve': 1, 'moyen': 2, 'faible': 3}
        rows = []
        for code, info in by_priority.items():
            avg = info['total_seconds'] / info['count'] if info['count'] else None
            rows.append({
                'code': code,
                'label': priority_labels.get(code, code),
                'count': info['count'],
                'within': info['within'],
                'rate': (info['within'] / info['count'] * 100) if info['count'] else 0,
                'avg_display': self._format_duration(avg) if avg is not None else '—',
            })
        rows.sort(key=lambda row: priority_order.get(row['code'], 9))
        context['rows'] = rows

        context['recent'] = answered_qs.select_related('user').order_by('-updated_at')[:10]
        return context


class AdminAccountManagerListView(SuperAdminRequiredMixin, ListView):
    """Liste des gestionnaires de compte pour l'admin"""
    model = AccountManager
    template_name = 'services/admin/account_manager_list.html'
    context_object_name = 'managers'

    def get_queryset(self):
        now = timezone.now()
        return AccountManager.objects.select_related('user').annotate(
            workload=Count(
                'managed_subscriptions',
                filter=Q(managed_subscriptions__is_active=True, managed_subscriptions__end_date__gt=now),
            )
        ).order_by('-is_active', 'user__first_name', 'user__last_name')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        context['stats'] = {
            'total': AccountManager.objects.count(),
            'active': AccountManager.objects.filter(is_active=True).count(),
            'assigned': Subscription.objects.filter(
                is_active=True, end_date__gt=now, managed_by__isnull=False
            ).count(),
        }
        return context


class AdminAccountManagerCreateView(SuperAdminRequiredMixin, CreateView):
    """Créer un gestionnaire de compte"""
    model = AccountManager
    form_class = AccountManagerForm
    template_name = 'services/admin/account_manager_form.html'
    success_url = reverse_lazy('admin_account_managers')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Ajouter un gestionnaire de compte'
        return context


class AdminAccountManagerUpdateView(SuperAdminRequiredMixin, UpdateView):
    """Modifier un gestionnaire de compte"""
    model = AccountManager
    form_class = AccountManagerForm
    template_name = 'services/admin/account_manager_form.html'
    success_url = reverse_lazy('admin_account_managers')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = f"Modifier : {self.object.display_name}"
        return context


class AdminSubscriptionPlanListView(SuperAdminRequiredMixin, ListView):
    """Liste des plans d'abonnement pour l'admin"""
    model = SubscriptionPlan
    template_name = 'services/admin/subscription_plan_list.html'
    context_object_name = 'plans'

    def get_queryset(self):
        return SubscriptionPlan.objects.all().order_by('price_fcfa')


class AdminSubscriptionPlanUpdateView(SuperAdminRequiredMixin, UpdateView):
    """Modifier un plan d'abonnement depuis l'admin"""
    model = SubscriptionPlan
    template_name = 'services/admin/subscription_plan_form.html'
    fields = ['name', 'price_fcfa', 'duration_days', 'max_proposals_per_month', 'max_requests_per_month', 'max_service_offers_per_month', 'has_messaging', 'has_real_time_notifications', 'is_featured']
    success_url = reverse_lazy('admin_subscription_plans')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = f"Modifier le plan : {self.object.name}"
        return context


class AdminUserSubscriptionListView(AdminRequiredMixin, ListView):
    """Liste des abonnements d'un utilisateur spécifique"""
    model = Subscription
    template_name = 'services/admin/user_subscription_list.html'
    context_object_name = 'subscriptions'
    paginate_by = 20

    def get_queryset(self):
        user_id = self.kwargs.get('user_id')
        return Subscription.objects.filter(user_id=user_id).select_related('plan').order_by('-start_date')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user_id = self.kwargs.get('user_id')
        context['user'] = get_object_or_404(User, id=user_id)
        return context

    # Note: cette vue est une ListView - pas de méthode post nécessaire ici.

class AdminSuspendedAccountsListView(AdminRequiredMixin, ListView):
    """Liste des comptes suspendus"""
    model = User
    template_name = 'services/admin/suspended_accounts_list.html'
    context_object_name = 'users'
    paginate_by = 20
    
    def get_queryset(self):
        queryset = User.objects.filter(is_active_account=False, is_deleted=False).order_by('-date_joined')
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) | 
                Q(email__icontains=search) | 
                Q(phone_number__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_search'] = self.request.GET.get('search', '')
        return context

class AdminDeletedAccountsListView(AdminRequiredMixin, ListView):
    """Liste des comptes supprimés (soft delete)"""
    model = User
    template_name = 'services/admin/deleted_accounts_list.html'
    context_object_name = 'users'
    paginate_by = 20
    
    def get_queryset(self):
        queryset = User.objects.filter(is_deleted=True).order_by('-date_joined')
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) | 
                Q(email__icontains=search) | 
                Q(phone_number__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_search'] = self.request.GET.get('search', '')
        return context


class AdminWithdrawalListView(AdminRequiredMixin, ListView):
    """Liste et gestion des demandes de retrait dans l'espace Admin"""
    from .models import WithdrawalRequest
    model = WithdrawalRequest
    template_name = 'services/admin/withdrawal_list.html'
    context_object_name = 'withdrawals'
    paginate_by = 20

    def get_queryset(self):
        from .models import WithdrawalRequest
        queryset = WithdrawalRequest.objects.select_related('provider').order_by('-created_at')
        status_filter = self.request.GET.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_status'] = self.request.GET.get('status', '')
        return context


class AdminWithdrawalActionView(AdminRequiredMixin, View):
    """Approuver, Rejeter ou Marquer comme payé (traité) un retrait"""
    def post(self, request, pk, action_type):
        from .models import WithdrawalRequest, Transaction, Notification
        from django.utils import timezone
        
        withdrawal = get_object_or_404(WithdrawalRequest, pk=pk)
        
        if withdrawal.status in ['pending', 'approved'] and action_type == 'reject':
            withdrawal.status = 'rejected'
            
            # Re-créditer le portefeuille du prestataire
            wallet = withdrawal.provider.wallet
            wallet.balance += withdrawal.amount
            wallet.save()
            
            withdrawal.save()
            messages.warning(request, f"Demande de retrait #{withdrawal.id} rejetée. Le montant a été remboursé sur le portefeuille du prestataire.")
            
            Notification.objects.create(
                user=withdrawal.provider,
                type=Notification.NotificationType.PAYMENT_RECEIVED,
                title="Retrait Rejeté",
                message=f"Votre demande de retrait de {withdrawal.amount} FCFA a été rejetée. Les fonds ont été restitués à votre portefeuille.",
                link="/services/provider/transactions/"
            )
            
        elif withdrawal.status == 'pending' and action_type == 'approve':
            withdrawal.status = 'approved'
            withdrawal.save()
            messages.success(request, f"Demande de retrait #{withdrawal.id} approuvée. Vous pouvez maintenant procéder au paiement.")
            
            Notification.objects.create(
                user=withdrawal.provider,
                type=Notification.NotificationType.PAYMENT_RECEIVED,
                title="Retrait Approuvé",
                message=f"Votre demande de retrait de {withdrawal.amount} FCFA a été approuvée et est en cours de traitement.",
                link="/services/provider/transactions/"
            )
            
        elif withdrawal.status == 'approved' and action_type == 'process':
            withdrawal.status = 'processed'
            withdrawal.processed_at = timezone.now()
            withdrawal.save()
            
            # Création de la transaction de retrait pour le suivi
            Transaction.objects.create(
                user=withdrawal.provider,
                amount=withdrawal.amount,
                transaction_type=Transaction.Type.WITHDRAWAL,
                status=Transaction.Status.SUCCESS,
                payment_id=f"WDR-{withdrawal.id}-{timezone.now().strftime('%y%m%d%H%M')}"
            )
            
            messages.success(request, f"Demande de retrait #{withdrawal.id} marquée comme traitée (payée).")
            
            Notification.objects.create(
                user=withdrawal.provider,
                type=Notification.NotificationType.PAYMENT_RECEIVED,
                title="Retrait Effectué",
                message=f"Votre demande de retrait de {withdrawal.amount} FCFA a été traitée avec succès. Veuillez vérifier votre compte.",
                link="/services/provider/transactions/"
            )
            
        return redirect('admin_withdrawals')
