from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login
from django.urls import reverse_lazy, reverse
from django.views.generic import ListView, DetailView, View, TemplateView, DeleteView, UpdateView
from django.contrib.auth.mixins import UserPassesTestMixin

from django.contrib import messages
from django.db.models import Count, Avg, Q, Sum, OuterRef, Subquery, Exists, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from .models import (
    ServiceRequest, Review, Proposal, Report, ActivityLog, 
    Notification, Category, Competence, Quartier, 
    Delivery, Conversation, IssueReport, ServiceOffer,
    ClientReview, SupportTicket, SupportMessage, Region,
    Subscription, SubscriptionPlan, AdminPreferences, Message,
    Transaction, PlatformConfig, PlatformWallet, PlatformPayout,
    CancellationRequest, PartialPaymentProposal, Dispute,
)
from accounts.models import User, ProviderProfile
from django.contrib.sessions.models import Session
from .utils import (
    detect_fraudulent_activity, compute_verification_eligibility,
    get_completion_rate_stats,
)
import csv
from django.http import HttpResponse, JsonResponse


def _fmt_fcfa(amount):
    """Formate un montant décimal pour l'affichage admin : 50000 → « 50 000 FCFA »."""
    return f"{int(amount):,}".replace(",", " ") + " FCFA"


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


class StaffAdminRequiredMixin(UserPassesTestMixin):
    """Mixin pour les admins simples (lecture seule, pas d'accès finances/settings)"""
    def test_func(self):
        return self.request.user.is_authenticated and (
            self.request.user.is_superuser or 
            getattr(self.request.user, 'role', None) == 'ADMIN'
        )

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return redirect('admin_login')
        from django.contrib import messages
        messages.error(self.request, "Accès refusé. Réservé aux Super Admins.")
        return redirect('admin_dashboard')


class AdminLoginView(View):
    """Page de connexion dédiée à l'administration"""
    template_name = 'services/admin/admin_login.html'

    def get(self, request):
        if request.user.is_authenticated and (request.user.is_superuser or request.user.role == 'ADMIN'):
            return redirect('admin_dashboard')
        return render(request, self.template_name)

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
        
        return render(request, self.template_name)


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
            revenue = Transaction.objects.filter(status=Transaction.Status.RELEASED).aggregate(total=Sum('amount'))['total'] or 0
            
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
            active_disputes_count = Dispute.objects.filter(status__in=[
                Dispute.Status.OPEN,
                Dispute.Status.PENDING_RESPONSE,
                Dispute.Status.IN_ARBITRATION,
            ]).count()
            
            # 6bis. Demandes de vérification en attente
            from .models import VerificationRequest
            pending_verifications_count = VerificationRequest.objects.filter(
                status=VerificationRequest.Status.PENDING
            ).count()

            # 6ter. Retraits auto-traités cette semaine (7 derniers jours) —
            # flux traité sans intervention admin (sous le seuil d'auto-approbation).
            from .models import WithdrawalRequest
            auto_w_stats = WithdrawalRequest.objects.filter(
                is_auto_approved=True,
                status=WithdrawalRequest.Status.PROCESSED,
                processed_at__gte=timezone.now() - timedelta(days=7),
            ).aggregate(count=Count('id'), total=Sum('amount'))

            # 7. Satisfaction
            avg_rating = Review.objects.aggregate(avg=Avg('rating'))['avg']
            satisfaction_rate = round((avg_rating * 20), 1) if avg_rating else 0
            avg_stars = round(avg_rating, 1) if avg_rating else 0

            # 7bis. Tendances réelles : comparaison au mois calendaire précédent.
            # Croissance en % = (période − période précédente) / période précédente,
            # ``None`` quand la base est nulle (pas de comparaison possible).
            # UNE requête GROUP BY par modèle (3 au total) au lieu de 6 COUNT/SUM.
            now_dt = timezone.now()
            month_start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            prev_month_start = (month_start - timedelta(days=1)).replace(day=1)

            def _pct_growth(current, previous):
                if previous:
                    return round((current - previous) / previous * 100, 1)
                return None  # pas de base de comparaison

            users_growth_stats = User.objects.exclude(role='ADMIN').aggregate(
                cur=Count('id', filter=Q(date_joined__gte=month_start)),
                prev=Count('id', filter=Q(date_joined__gte=prev_month_start, date_joined__lt=month_start)),
            )
            users_growth = _pct_growth(users_growth_stats['cur'] or 0, users_growth_stats['prev'] or 0)

            requests_growth_stats = ServiceRequest.objects.aggregate(
                cur=Count('id', filter=Q(created_at__gte=month_start)),
                prev=Count('id', filter=Q(created_at__gte=prev_month_start, created_at__lt=month_start)),
            )
            requests_growth = _pct_growth(requests_growth_stats['cur'] or 0, requests_growth_stats['prev'] or 0)

            revenue_growth_stats = Transaction.objects.filter(
                status=Transaction.Status.RELEASED,
            ).aggregate(
                cur=Sum('amount', filter=Q(updated_at__gte=month_start)),
                prev=Sum('amount', filter=Q(updated_at__gte=prev_month_start, updated_at__lt=month_start)),
            )
            revenue_growth = _pct_growth(
                revenue_growth_stats['cur'] or 0, revenue_growth_stats['prev'] or 0)

            # Libellés de tendance affichés sur les cartes (fallback « Stable »).
            def _trend_label(growth):
                if growth is None:
                    return ('Stable — pas de données le mois dernier', 'muted')
                if growth > 0:
                    return (f'+{growth} % vs mois dernier', 'up')
                if growth < 0:
                    return (f'{growth} % vs mois dernier', 'down')
                return ('Stable vs mois dernier', 'muted')

            users_trend_label, users_trend_dir = _trend_label(users_growth)
            requests_trend_label, requests_trend_dir = _trend_label(requests_growth)
            revenue_trend_label, revenue_trend_dir = _trend_label(revenue_growth)
            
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

                'active_disputes_count': active_disputes_count,
                'satisfaction_rate': satisfaction_rate,
                'avg_stars': avg_stars,
                'users_growth': users_growth,
                'requests_growth': requests_growth,
                'revenue_growth': revenue_growth,
                'users_trend_label': users_trend_label,
                'requests_trend_label': requests_trend_label,
                'revenue_trend_label': revenue_trend_label,
                'users_trend_dir': users_trend_dir,
                'requests_trend_dir': requests_trend_dir,
                'revenue_trend_dir': revenue_trend_dir,
                'top_providers': top_providers,
                'top_active_clients': top_active_clients,
                'system_errors_count': system_errors_count,
                'top_categories': top_categories,
                'pending_verifications_count': pending_verifications_count,
                'auto_withdrawals_week_count': auto_w_stats['count'] or 0,
                'auto_withdrawals_week_total': auto_w_stats['total'] or 0,
            }
            cache.set(cache_key, metrics, 120) # Cache pendant 2 minutes (120s)

        context.update(metrics)

        # Modération : demandes d'annulation & paiements partiels en attente —
        # PLUS comptées ici : le context processor admin_stats (injecté dans
        # le RequestContext de admin_base.html ET de cette page) exécute déjà
        # ces 2 COUNT pour chaque requête admin. Les dupliquer coûtait 2
        # requêtes identiques par affichage du dashboard.

        # Security: Hide financial data from standard admins
        if not self.request.user.is_superuser:
            context['total_revenue'] = None
            context['auto_withdrawals_week_total'] = None
        
        # Les listes récentes doivent être chargées en temps réel (ou avec un cache très court)
        context['recent_requests'] = ServiceRequest.objects.select_related('client', 'category').order_by('-created_at')[:10]
        context['recent_clients'] = User.objects.filter(role='CLIENT').order_by('-date_joined')[:4]
        context['recent_providers'] = User.objects.filter(role='PRESTATAIRE').order_by('-date_joined')[:4]
        context['recent_admins'] = User.objects.filter(role='ADMIN').order_by('-date_joined')[:4]
        context['recent_reviews'] = Review.objects.select_related('client', 'provider', 'service_request').order_by('-created_at')[:6]
        context['recent_notifications'] = Notification.objects.filter(user=self.request.user).order_by('-created_at')[:5]
        context['business_metrics'] = {
            'growth': context.get('users_growth'),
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
        verified = self.request.GET.get('verified')
        if verified == '1':
            queryset = queryset.filter(is_verified_profile=True)
        elif verified == '0':
            queryset = queryset.filter(is_verified_profile=False)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_search'] = self.request.GET.get('search', '')
        context['current_verified'] = self.request.GET.get('verified', '')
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


class AdminAdminListView(AdminRequiredMixin, ListView):
    """Liste des comptes administrateurs"""
    model = User
    template_name = 'services/admin/admin_list.html'
    context_object_name = 'admins'
    paginate_by = 20

    def get_queryset(self):
        return User.objects.filter(
            Q(role='ADMIN') | Q(is_superuser=True),
            is_deleted=False
        ).distinct().order_by('-date_joined')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['total_admins'] = self.get_queryset().count()
        context['active_admins'] = self.get_queryset().filter(is_active_account=True).count()
        return context


class AdminAdminCreateView(SuperAdminRequiredMixin, View):
    """Créer un compte administrateur (Super Admin uniquement)"""

    def get(self, request, *args, **kwargs):
        return redirect('admin_admins')

    def post(self, request, *args, **kwargs):
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password')
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        phone_number = request.POST.get('phone_number', '').strip()
        is_superuser = request.POST.get('is_superuser') == 'on'
        avatar = request.FILES.get('avatar')

        if not email or not password:
            messages.error(request, "L'email et le mot de passe sont obligatoires.")
            return redirect('admin_admins')

        if User.objects.filter(email=email).exists():
            messages.error(request, f'Un utilisateur avec l\'email {email} existe déjà.')
            return redirect('admin_admins')

        # Generate a unique username from the email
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
            role='ADMIN',
            is_staff=True,
            is_superuser=is_superuser,
        )

        if avatar:
            user.avatar = avatar
            user.save()

        role_label = 'Super Admin' if is_superuser else 'Admin'
        messages.success(
            request,
            f'Le compte {role_label} "{first_name} {last_name}" a été créé avec succès.'
        )
        return redirect('admin_admins')


class AdminUserDetailView(AdminRequiredMixin, DetailView):
    """Détail d'un utilisateur"""
    model = User
    template_name = 'services/admin/user_detail.html'
    context_object_name = 'user_obj'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.get_object()

        # Taux de complétion (terminées / terminées+annulées) & compteurs.
        # UNE requête GROUP BY au lieu de 2 COUNT séparés.
        context['completion_stats'] = get_completion_rate_stats(user)

        if user.role == 'PRESTATAIRE':
            try:
                # user.provider_profile est déjà chargé via _meta (FK OneToOne)
                context['provider_profile'] = user.provider_profile
                context['service_offers'] = ServiceOffer.objects.filter(provider=user)
                # Historique des clients (ceux qui ont accepté une proposition)
                client_ids = Proposal.objects.filter(provider=user, status='accepted').values_list('service_request__client_id', flat=True).distinct()
                context['past_clients'] = User.objects.filter(id__in=client_ids)
            except Exception:
                pass

        # Détail CLIENT : profil + documents (le template affiche aussi
        # service_offers/past_clients pour les prestataires, reviews_received
        # pour les clients ; les listes non rendues ne sont plus chargées).
        if user.role == 'CLIENT':
            try:
                context['client_profile'] = user.client_profile
            except Exception:
                context['client_profile'] = None
            # Prestataires contactés (ceux qui ont fait une proposition acceptée
            # ou en attente). select_related : le template accède à
            # provider.provider_profile.title pour CHAQUE ligne (sinon N+1).
            contacted_ids = Proposal.objects.filter(service_request__client=user).values_list('provider_id', flat=True).distinct()
            context['contacted_providers'] = User.objects.filter(id__in=contacted_ids).select_related('provider_profile')

            # Notes reçues par le client (données par les prestataires)
            context['reviews_received'] = ClientReview.objects.filter(client=user).select_related('provider', 'service_request')

            context['document_types'] = [
                ('cni', "Carte d'identité", 'fa-id-card'),
                ('autre', 'Autre', 'fa-file-lines'),
            ]
            # Audit de complétude des documents d'identité
            cp = context.get('client_profile')
            if cp:
                docs_status = [
                    ("Carte d'identité", bool(cp.identity_document_cni)),
                    ('Autre', bool(cp.identity_document_autre)),
                ]
                docs_uploaded = sum(1 for _, ok in docs_status if ok)
                docs_total = len(docs_status)
                context['docs_status'] = docs_status
                context['docs_uploaded_count'] = docs_uploaded
                context['docs_total_count'] = docs_total
                context['docs_percent'] = round((docs_uploaded / docs_total) * 100) if docs_total else 0
                # URLs pre-resoluees pour le template
                context['doc_cni_url'] = cp.identity_document_cni.url if cp.identity_document_cni else None
                context['doc_autre_url'] = cp.identity_document_autre.url if cp.identity_document_autre else None

        # --- SÉCURITÉ & LITIGES (CONFORMITÉ 2026) ---
        # Signalements concernant ou émis par cet utilisateur
        context['user_reports'] = Report.objects.filter(
            Q(reporter=user) | Q(reported_user=user)
        ).select_related('reporter', 'reported_user', 'reported_request')

        # Demandes de vérification de profil
        from .models import VerificationRequest
        context['verification_requests'] = user.verification_requests.select_related('reviewed_by').all()

        # Éligibilité à la vérification (conditions préalables)
        context['verification_eligibility'] = compute_verification_eligibility(user)

        # ─── Historique admin : décisions d'arbitrage impliquant l'utilisateur ───
        # Missions où l'utilisateur est impliqué (client ou prestataire assigné)
        involved_mission_ids = ServiceRequest.objects.filter(
            Q(client=user) | Q(proposals__provider=user, proposals__status='accepted')
        ).distinct().values_list('id', flat=True)

        # Listes matérialisées (list()) : le template évalue .count() pour les
        # badges ET itère les éléments — un queryset évaluerait la requête 2 fois
        # (COUNT + SELECT) ; une liste évalue le SELECT une seule fois, et
        # len() fournit le total sans requête supplémentaire.
        cancellations = list(CancellationRequest.objects.filter(
            mission_id__in=involved_mission_ids
        ).select_related('mission', 'requested_by', 'responded_by').order_by('-created_at'))

        partial_payments = list(PartialPaymentProposal.objects.filter(
            mission_id__in=involved_mission_ids
        ).select_related('mission', 'delivery', 'proposed_by', 'responded_by').order_by('-created_at'))

        disputes = list(Dispute.objects.filter(
            mission_id__in=involved_mission_ids
        ).select_related('mission', 'opened_by', 'resolved_by').order_by('-created_at'))

        context['admin_history_cancellations'] = cancellations
        context['admin_history_partial_payments'] = partial_payments
        context['admin_history_disputes'] = disputes
        context['admin_history_total'] = len(cancellations) + len(partial_payments) + len(disputes)
        return context


def verification_notification_link(user, *, rejected=False):
    """
    Lien de notification de vérification adapté au rôle de l'utilisateur.
    - PRESTATAIRE : tableau de bord (badge) ou page de vérification en cas de refus
    - CLIENT : page de modification du profil (seule page de vérification côté client)
    """
    if getattr(user, 'role', None) == 'PRESTATAIRE':
        return (reverse('provider_verification_request') if rejected
                else reverse('provider_dashboard'))
    return reverse('profile_edit')


class AdminVerificationRequestsView(AdminRequiredMixin, View):
    """File d'attente des demandes de vérification de profil (statut et revue)."""
    template_name = 'services/admin/verification_requests_list.html'

    def get(self, request, *args, **kwargs):
        from .models import VerificationRequest
        verification_requests = VerificationRequest.objects.select_related('user', 'user__client_profile', 'user__provider_profile', 'reviewed_by').order_by('-created_at')[:200]
        pending_count = VerificationRequest.objects.filter(
            status=VerificationRequest.Status.PENDING
        ).count()

        return render(request, self.template_name, {
            'verification_requests': verification_requests,
            'pending_count': pending_count,
        })


class AdminVerificationReviewView(AdminRequiredMixin, View):
    """
    Approuver ou refuser une demande de vérification de profil.
    Réservé aux demandes héritées de l'ancien processus (avec pièce
    justificative) : les nouvelles vérifications sont instantanées et
    ne nécessitent aucun document. L'approbation active le badge
    « Profil Vérifié » ; le refus notifie l'utilisateur avec le
    commentaire de l'administrateur.
    """

    def post(self, request, *args, **kwargs):
        from .models import VerificationRequest, Notification, ActivityLog
        verification = get_object_or_404(
            VerificationRequest,
            id=kwargs.get('request_id'),
            user_id=kwargs.get('user_id'),
            status=VerificationRequest.Status.PENDING,
        )
        user = verification.user
        action = request.POST.get('action')
        comment = request.POST.get('admin_comment', '').strip()

        if action == 'approve':
            verification.status = VerificationRequest.Status.APPROVED
            verification.admin_comment = comment or 'Demande de vérification acceptée.'
            verification.reviewed_by = request.user
            verification.reviewed_at = timezone.now()
            verification.save()

            user.is_verified_profile = True
            user.save(update_fields=['is_verified_profile'])

            Notification.objects.create(
                user=user,
                type=Notification.NotificationType.PROFILE_VERIFIED,
                title='Profil vérifié',
                message='Votre profil a été vérifié avec succès par notre équipe. Le badge « Profil Vérifié » est maintenant visible sur votre vitrine.',
                link=verification_notification_link(user),
            )
            ActivityLog.objects.create(
                user=request.user,
                action='admin_verification_approve',
                description=f"Admin {request.user.username} a approuvé la vérification de {user.username} (ID:{user.id})",
            )
            messages.success(request, f'Vérification de {user.username} approuvée.')

        elif action == 'reject':
            verification.status = VerificationRequest.Status.REJECTED
            verification.admin_comment = comment or 'Les informations du profil sont insuffisantes.'
            verification.reviewed_by = request.user
            verification.reviewed_at = timezone.now()
            verification.save()

            # Le badge reste actif si déjà vérifié (on ne retire pas un badge
            # déjà accordé suite à un refus ultérieur), mais on notifie l'utilisateur.
            Notification.objects.create(
                user=user,
                type=Notification.NotificationType.VERIFICATION_REJECTED,
                title='Vérification refusée',
                message=f'Votre demande de vérification a été refusée : {verification.admin_comment}',
                link=verification_notification_link(user, rejected=True),
            )
            ActivityLog.objects.create(
                user=request.user,
                action='admin_verification_reject',
                description=f"Admin {request.user.username} a refusé la vérification de {user.username} (ID:{user.id})",
            )
            messages.warning(request, f'Vérification de {user.username} refusée.')
        else:
            messages.error(request, 'Action invalide.')

        return redirect('admin_user_detail', pk=user.id)


class AdminUserToggleActiveView(SuperAdminRequiredMixin, View):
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
            link=reverse('profile_edit')
        )
        
        return redirect('admin_user_detail', pk=user.id)


class AdminUserVerifyProfileView(AdminRequiredMixin, View):
    """Vérifier / Retirer la vérification du profil d'un utilisateur.
    
    Le badge ne peut être ACCORDÉ que si toutes les conditions d'éligibilité
    sont satisfaites. Le retrait du badge reste toujours possible.
    """
    
    def post(self, request, *args, **kwargs):
        user = get_object_or_404(User, id=kwargs.get('user_id'))

        # --- Retrait du badge : toujours autorisé ---
        if user.is_verified_profile:
            user.is_verified_profile = False
            user.save(update_fields=['is_verified_profile'])

            messages.success(request, f'Vérification retirée pour {user.username}.')

            ActivityLog.objects.create(
                user=request.user,
                action='admin_user_verify',
                description=f"Admin {request.user.username} a retiré la vérification du profil de {user.username} (ID:{user.id})"
            )
            Notification.objects.create(
                user=user,
                type=Notification.NotificationType.PROFILE_VERIFIED,
                title='Vérification retirée',
                message='La vérification de votre profil a été retirée par un administrateur.',
                link=verification_notification_link(user)
            )
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'success',
                    'is_verified': False,
                    'message': f'Vérification retirée pour {user.username}.'
                })
            return redirect('admin_user_detail', pk=user.id)

        # --- Attribution du badge : vérifier les conditions ---
        eligibility = compute_verification_eligibility(user)
        if not eligibility['eligible']:
            failed = [c['label'] for c in eligibility['conditions'] if not c['ok']]
            failed_str = ', '.join(failed)
            messages.error(
                request,
                f"Impossible de vérifier {user.username} : conditions non remplies — {failed_str}. "
                f"Pour forcer la vérification, utilisez la page \"Modifier le compte\"."
            )
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'error',
                    'eligible': False,
                    'failed_conditions': failed,
                    'message': f'Conditions non remplies : {failed_str}'
                }, status=400)
            return redirect('admin_user_detail', pk=user.id)

        # Toutes les conditions sont remplies → attribution du badge
        user.is_verified_profile = True
        user.save(update_fields=['is_verified_profile'])

        messages.success(request, f'Profil de {user.username} vérifié avec succès.')

        ActivityLog.objects.create(
            user=request.user,
            action='admin_user_verify',
            description=f"Admin {request.user.username} a vérifié le profil de {user.username} (ID:{user.id})"
        )
        Notification.objects.create(
            user=user,
            type=Notification.NotificationType.PROFILE_VERIFIED,
            title='Profil vérifié',
            message='Votre profil a été vérifié avec succès par un administrateur.',
            link=verification_notification_link(user)
        )
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'status': 'success',
                'is_verified': True,
                'message': f'Profil de {user.username} vérifié avec succès.'
            })
        return redirect('admin_user_detail', pk=user.id)


class AdminUserCreateView(SuperAdminRequiredMixin, View):
    """Créer un compte client ou prestataire (la création d'admin est désactivée)"""

    def get(self, request, *args, **kwargs):
        return redirect('admin_users')
    
    def post(self, request, *args, **kwargs):
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password')
        role = request.POST.get('role', 'CLIENT')

        # Blocage création de comptes ADMIN
        if role == 'ADMIN':
            messages.error(request, "La création de comptes administrateur est désactivée.")
            return redirect('admin_users')
        
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        phone_number = request.POST.get('phone_number', '').strip()
        city = request.POST.get('city', '')
        country = request.POST.get('country', 'Mali')
        avatar = request.FILES.get('avatar')

        # Determine redirect target
        redirect_map = {'PRESTATAIRE': 'admin_providers', 'CLIENT': 'admin_users'}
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
        
        # Le profil ProviderProfile est automatiquement créé par le signal
        # accounts/signals.py lors de la création de l'utilisateur.

        messages.success(request, f'Le compte {role.lower()} "{first_name} {last_name}" a été créé avec succès.')
        return redirect(target)


WARNING_NOTIFICATION_TITLE = "Avertissement de modération"
WARNING_STANDARD_MESSAGE = ("Votre comportement a fait l'objet d'un signalement "
                            "qui s'est avéré justifié. Merci de respecter les règles "
                            "de la plateforme.")


def _warned_users_subquery():
    """Sous-requête : nombre d'avertissements (notifications de modération)
    reçus par l'utilisateur signalé d'un Report."""
    return Notification.objects.filter(
        user=OuterRef('reported_user'),
        title=WARNING_NOTIFICATION_TITLE,
    ).values('user').annotate(c=Count('id')).values('c')[:1]


class AdminReportListView(AdminRequiredMixin, ListView):
    """Liste des signalements"""
    model = Report
    template_name = 'services/admin/report_list.html'
    context_object_name = 'reports'
    paginate_by = 20
    
    def get_queryset(self):
        queryset = (Report.objects.select_related('reporter', 'reported_user', 'reported_request')
                    .annotate(warn_count=Coalesce(_warned_users_subquery(), Value(0)))
                    .all().order_by('-created_at'))
        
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
        # Actions rapides AJAX : la liste met à jour la ligne sans rechargement.
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'report_id': report.id,
                                 'status': report.status,
                                 'message': 'Signalement résolu.'})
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
            # Historique d'avertissements de l'utilisateur signalé,
            # affiché dans la modale de confirmation avant l'envoi.
            context['warn_count'] = Notification.objects.filter(
                user=self.object.reported_user,
                title=WARNING_NOTIFICATION_TITLE,
            ).count()
            context['is_repeat_offender'] = context['warn_count'] >= 2
        return context


class AdminReportWarnView(AdminRequiredMixin, View):
    """Envoyer un avertissement à l'utilisateur signalé et résoudre"""
    
    def post(self, request, *args, **kwargs):
        report = get_object_or_404(Report, id=kwargs.get('pk'))
        
        if report.reported_user:
            # Message personnalisé éventuellement saisi dans la modale de
            # confirmation ; sinon message standard de modération.
            custom_message = (request.POST.get('custom_message') or '').strip()
            if custom_message:
                warning_message = custom_message[:1000]
            else:
                warning_message = WARNING_STANDARD_MESSAGE

            # Avertissement déjà reçu(s) par cet utilisateur ? (avant création)
            previous_warnings = Notification.objects.filter(
                user=report.reported_user,
                title=WARNING_NOTIFICATION_TITLE,
            ).count()

            # Envoyer la notification à l'utilisateur signalé
            Notification.objects.create(
                user=report.reported_user,
                title=WARNING_NOTIFICATION_TITLE,
                message=warning_message,
                type='warning',
                link=reverse('client_archives') # Optionnel
            )

            # Récidive : alerte complémentaire quand ce n'est pas le premier
            # avertissement, pour que l'utilisateur mesure l'accumulation.
            if previous_warnings >= 1:
                Notification.objects.create(
                    user=report.reported_user,
                    title="Avertissement répété",
                    message=(f"Ceci est votre avertissement n°{previous_warnings + 1}. "
                             "De nouveaux avertissements pourraient entraîner la "
                             "suspension de votre compte."),
                    type='warning',
                    link=reverse('client_archives')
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
            
        # Actions rapides AJAX : la liste met à jour la ligne sans rechargement.
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'report_id': report.id,
                                 'status': report.status,
                                 'message': 'Avertissement envoyé, signalement résolu.'})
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
        # Actions rapides AJAX : la liste met à jour la ligne sans rechargement.
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'report_id': report.id,
                                 'status': report.status,
                                 'message': 'Signalement classé sans suite.'})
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


class AdminReviewDeleteView(SuperAdminRequiredMixin, View):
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
        queryset = ProviderProfile.objects.select_related('user').filter(user__is_deleted=False).prefetch_related('competences')
        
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
        mission = self.get_object()

        # Prestataires disponibles pour l'assignation manuelle
        context['available_providers'] = User.objects.filter(
            role=User.Role.PRESTATAIRE, is_active=True
        ).select_related('provider_profile').order_by('first_name')[:50]

        # Finances de la mission : séquestre, remboursements, libérations
        mission_txns = Transaction.objects.filter(service_request=mission)
        context['transactions'] = mission_txns.order_by('-created_at')
        escrow_txn = mission_txns.filter(status=Transaction.Status.ESCROW).first()
        context['escrow_amount'] = escrow_txn.amount if escrow_txn else 0
        context['refunded_total'] = mission_txns.filter(
            transaction_type=Transaction.Type.REFUND,
            status=Transaction.Status.SUCCESS,
        ).aggregate(t=Sum('amount'))['t'] or 0
        context['released_total'] = mission_txns.filter(
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.RELEASED,
        ).aggregate(t=Sum('amount'))['t'] or 0

        # Prestataire assigné (proposition acceptée)
        accepted_proposal = mission.proposals.filter(status='accepted').select_related(
            'provider', 'provider__provider_profile'
        ).first()
        context['accepted_proposal'] = accepted_proposal
        context['assigned_provider'] = accepted_proposal.provider if accepted_proposal else None

        # Arbitrages : demandes d'annulation, paiements partiels, litiges
        context['cancellation_requests'] = mission.cancellation_requests.select_related(
            'requested_by', 'responded_by'
        ).order_by('-created_at')
        context['partial_payment_proposals'] = mission.partial_payment_proposals.select_related(
            'delivery', 'proposed_by', 'responded_by'
        ).order_by('-created_at')
        context['disputes'] = mission.disputes.select_related(
            'opened_by', 'resolved_by'
        ).order_by('-created_at')
        return context

class AdminRequestDeleteView(SuperAdminRequiredMixin, DeleteView):
    """Supprimer une mission"""
    model = ServiceRequest
    template_name = 'services/admin/request_delete_confirm.html'
    success_url = reverse_lazy('admin_requests')
    
    def delete(self, request, *args, **kwargs):
        messages.success(request, "Mission supprimée avec succès.")
        return super().delete(request, *args, **kwargs)


class AdminAnalyticsView(SuperAdminRequiredMixin, TemplateView):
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
        
        # Statistiques générales — UNE agrégation multi-modèles en 3 requêtes
        # GROUP BY au lieu de 2 SUM + 3 COUNT séparés (5 requêtes).
        tx_stats = Transaction.objects.filter(status=Transaction.Status.RELEASED).aggregate(
            total_transactions=Count('id'),
            total_amount=Sum('amount'),
        )
        delivery_stats = Delivery.objects.aggregate(
            total_delivered=Count('id', filter=Q(is_accepted=True)),
            total_delivery=Count('id'),
        )
        context['stats'] = {
            'total_transactions': tx_stats['total_transactions'] or 0,
            'total_delivered': delivery_stats['total_delivered'] or 0,
            'total_delivery': delivery_stats['total_delivery'] or 0,
            'active_conversations': Conversation.objects.count(),
        }
        
        return context


class AdminCategoryListView(SuperAdminRequiredMixin, TemplateView):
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

class AdminCategoryCreateView(SuperAdminRequiredMixin, View):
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

class AdminCategoryDeleteView(SuperAdminRequiredMixin, DeleteView):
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
        context['withdrawal_threshold'] = PlatformConfig.get_withdrawal_auto_approval_threshold()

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

        # ── Seuil d'auto-approbation des retraits (super admin) ───────────────
        elif action == 'update_withdrawal_threshold':
            threshold_str = (request.POST.get('withdrawal_threshold', '').strip()
                             .replace('\u00a0', '').replace(' ', '').replace(',', '.'))
            try:
                threshold = Decimal(threshold_str)
                if threshold < 0:
                    raise ValueError
            except (InvalidOperation, ValueError):
                messages.error(request, "Seuil invalide. Entrez un montant positif en FCFA (ex : 50000).")
                return redirect(f"{reverse('admin_settings')}?tab=prefs")

            config, _ = PlatformConfig.objects.get_or_create(id=1)
            old_threshold = config.withdrawal_auto_approval_threshold
            config.withdrawal_auto_approval_threshold = threshold
            config.updated_by = request.user
            config.save()

            _log_admin_action(
                request,
                'UPDATE_WITHDRAWAL_THRESHOLD',
                f"Seuil d'auto-approbation des retraits modifié : "
                f"{_fmt_fcfa(old_threshold)} → {_fmt_fcfa(threshold)}"
            )
            messages.success(
                request,
                f"💰 Seuil d'auto-approbation mis à jour : {_fmt_fcfa(threshold)}. "
                f"Les retraits strictement inférieurs seront approuvés automatiquement."
            )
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



class AdminDeliveryListView(AdminRequiredMixin, ListView):
    """Audit des livraisons"""
    model = Delivery
    template_name = 'services/admin/delivery_list.html'
    context_object_name = 'deliveries'
    paginate_by = 20

    def get_queryset(self):
        # select_related jusqu'au client : le tableau affiche
        # delivery.service_request.client.display_name par ligne (sinon N+1).
        return Delivery.objects.select_related(
            'service_request', 'service_request__client', 'provider'
        ).order_by('-created_at')



class AdminDeliveryDetailView(AdminRequiredMixin, DetailView):
    """Détail d'une livraison pour audit admin"""
    model = Delivery
    template_name = 'services/admin/delivery_detail.html'
    context_object_name = 'delivery'

    def get_queryset(self):
        # Le détail affiche aussi le client de la mission (template
        # delivery_detail.html) : fusionné dans le select_related.
        return Delivery.objects.select_related(
            'service_request', 'service_request__client', 'provider'
        ).all()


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


class AdminUserEditView(SuperAdminRequiredMixin, View):
    """Modifier les informations d'un utilisateur"""
    template_name = 'services/admin/user_edit.html'

    def get(self, request, user_id):
        edit_user = get_object_or_404(User, id=user_id)
        return render(request, self.template_name, {'edit_user': edit_user})

    def post(self, request, user_id):
        user_obj = get_object_or_404(User, id=user_id)

        # Mise à jour des champs
        first_name = request.POST.get('first_name', '').strip()
        last_name  = request.POST.get('last_name', '').strip()
        email      = request.POST.get('email', '').strip()
        phone      = request.POST.get('phone_number', '').strip()
        city       = request.POST.get('city', '').strip()
        country    = request.POST.get('country', '').strip()
        role       = request.POST.get('role', user_obj.role)

        # Empêcher la promotion vers ADMIN (un seul compte admin autorisé)
        if role == 'ADMIN' and user_obj.role != 'ADMIN':
            messages.error(request, "La création de comptes administrateur est désactivée.")
            return redirect('admin_user_edit', user_id=user_id)

        # Empêcher un admin de modifier son propre rôle (sécurité)
        if user_obj == request.user and request.POST.get('role') != user_obj.role:
            messages.error(request, "Vous ne pouvez pas modifier votre propre rôle.")
            return redirect('admin_user_edit', user_id=user_id)

        # Empêcher la bascule d'un compte prestataire vers un compte client
        if user_obj.role == 'PRESTATAIRE' and role == 'CLIENT':
            messages.error(request, "Un compte prestataire ne peut pas être basculé en compte client.")
            return redirect('admin_user_edit', user_id=user_id)
        is_active  = request.POST.get('is_active') == 'true'
        is_verified = request.POST.get('is_verified_profile') == 'on'

        # Vérifier unicité de l'email (ignorer l'utilisateur courant)
        if email and User.objects.filter(email=email).exclude(id=user_obj.id).exists():
            messages.error(request, "Cet email est déjà utilisé par un autre compte.")
            return render(request, self.template_name, {'edit_user': user_obj})

        # ── Sécurité : vérifier les critères avant d'activer le badge ──
        if is_verified and not user_obj.is_verified_profile:
            eligibility = compute_verification_eligibility(user_obj)
            if not eligibility['eligible']:
                failed = [c['label'] for c in eligibility['conditions'] if not c['ok']]
                failed_str = ', '.join(failed)
                messages.error(
                    request,
                    f"Impossible de vérifier {user_obj.username} : conditions non remplies — {failed_str}. "
                    f"Le badge ne peut être attribué que si toutes les conditions sont remplies."
                )
                is_verified = False  # Forcer à False si les critères ne sont pas remplis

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
            link=reverse('profile_edit')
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
            # Le ticket passe automatiquement « en cours » dès la 1re réponse
            # de l'équipe (sinon il reste « nouveau » malgré une réponse).
            if self.object.status == SupportTicket.Status.NEW:
                self.object.status = SupportTicket.Status.IN_PROGRESS
                self.object.save(update_fields=['status'])

            # Notifier le propriétaire du ticket : sinon il ne voit la réponse
            # qu'en rafraîchissant manuellement la page du ticket.
            Notification.objects.create(
                user=self.object.user,
                type=Notification.NotificationType.MESSAGE_RECEIVED,
                title='Réponse du support Linker',
                message=f'L\'équipe support a répondu à votre ticket « {self.object.subject} ».',
                link=reverse('support_ticket_detail', kwargs={'pk': self.object.pk}),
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
        queryset = Subscription.objects.select_related('user', 'plan').all().order_by('-start_date')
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
        return context

    def post(self, request, *args, **kwargs):
        return redirect('admin_subscription_detail', pk=self.get_object().pk)


class AdminSlaPerformanceView(SuperAdminRequiredMixin, TemplateView):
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


class AdminSubscriptionDashboardView(SuperAdminRequiredMixin, TemplateView):
    """Dashboard dédié aux revenus d'abonnements avec KPIs et graphiques."""
    template_name = 'services/admin/subscription_dashboard.html'

    def get_context_data(self, **kwargs):
        from .models import PlatformWallet, Subscription
        context = super().get_context_data(**kwargs)

        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        year_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

        # Toutes les transactions d'abonnement
        all_subs_tx = Transaction.objects.filter(
            transaction_type=Transaction.Type.SUBSCRIPTION,
            status=Transaction.Status.SUCCESS
        )

        # KPIs globaux
        context['total_revenue'] = all_subs_tx.aggregate(t=Sum('amount'))['t'] or 0
        context['total_count'] = all_subs_tx.count()

        # KPIs du mois
        month_tx = all_subs_tx.filter(created_at__gte=month_start)
        context['month_revenue'] = month_tx.aggregate(t=Sum('amount'))['t'] or 0
        context['month_count'] = month_tx.count()

        # KPIs de l'année
        year_tx = all_subs_tx.filter(created_at__gte=year_start)
        context['year_revenue'] = year_tx.aggregate(t=Sum('amount'))['t'] or 0

        # Abonnements actifs / expirés
        context['active_count'] = Subscription.objects.filter(
            is_active=True, end_date__gt=now
        ).count()
        context['expired_count'] = Subscription.objects.filter(
            Q(is_active=False) | Q(end_date__lte=now)
        ).count()

        # Répartition par plan
        from django.db.models.functions import TruncMonth
        plan_stats = (
            all_subs_tx
            .select_related('subscription_ref__plan')
            .values('subscription_ref__plan__name')
            .annotate(
                count=Count('id'),
                revenue=Sum('amount'),
            )
            .order_by('-revenue')
        )
        context['plan_stats'] = plan_stats

        # Graphique évolution mensuelle
        monthly_data = (
            all_subs_tx
            .filter(created_at__gte=year_start)
            .annotate(month=TruncMonth('created_at'))
            .values('month')
            .annotate(
                total=Sum('amount'),
                count=Count('id'),
            )
            .order_by('month')
        )
        month_names = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun', 'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc']
        chart_labels = []
        chart_revenue = []
        chart_count = []
        for entry in monthly_data:
            m = entry['month']
            chart_labels.append(month_names[m.month - 1])
            chart_revenue.append(float(entry['total'] or 0))
            chart_count.append(entry['count'] or 0)
        context['chart_labels'] = chart_labels
        context['chart_revenue'] = chart_revenue
        context['chart_count'] = chart_count

        # Dernières transactions d'abonnement
        context['recent_transactions'] = (
            all_subs_tx
            .select_related('user', 'subscription_ref__plan')
            .order_by('-created_at')[:25]
        )

        # Wallet
        context['wallet'] = PlatformWallet.get_wallet()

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
        
        if withdrawal.status in ['pending', 'approved', 'auto_approved'] and action_type == 'reject':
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
                link=reverse('provider_transaction_history')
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
                link=reverse('provider_transaction_history')
            )
            
        elif withdrawal.status == 'approved' and action_type == 'process':
            withdrawal.status = 'processed'
            withdrawal.processed_at = timezone.now()
            withdrawal.save()
            
            # Création de la transaction de retrait pour le suivi
            # (référence WDR-<id>, même format que le traitement automatique)
            Transaction.objects.create(
                user=withdrawal.provider,
                amount=withdrawal.amount,
                transaction_type=Transaction.Type.WITHDRAWAL,
                status=Transaction.Status.SUCCESS,
                payment_id=f"WDR-{withdrawal.id}"
            )
            
        elif withdrawal.status == 'auto_approved' and action_type == 'process':
            # Cas auto-approuvé (sous le seuil) : finalisation manuelle —
            # réutilise la logique idempotente du modèle.
            if withdrawal.apply_auto_processing():
                messages.success(request, f"Retrait #{withdrawal.id} finalisé : marqué payé avec transaction de suivi.")
            else:
                messages.warning(request, f"Retrait #{withdrawal.id} déjà traité ou dans un état non finalisable.")
            return redirect('admin_withdrawals')

        return redirect('admin_withdrawals')


class AdminAccountingView(SuperAdminRequiredMixin, TemplateView):
    """Vue comptabilité plateforme : commissions, revenus, KPIs."""
    template_name = 'services/admin/accounting.html'

    def get_context_data(self, **kwargs):
        from .models import PlatformConfig, Transaction, PlatformWallet
        context = super().get_context_data(**kwargs)

        # Wallet plateforme
        context['wallet'] = PlatformWallet.get_wallet()

        # Taux de commission actuel
        config = PlatformConfig.objects.first()
        rate = config.commission_rate if config else Decimal('0.1000')
        context['commission_rate'] = rate
        context['commission_rate_percentage'] = rate * 100

        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        year_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

        # KPIs globaux — UNE agrégation (2 SUM + COUNT dans la même requête)
        all_released = Transaction.objects.filter(status=Transaction.Status.RELEASED)
        all_kpis = all_released.aggregate(
            total_released=Sum('amount'),
            total_commissions=Sum('commission_fcfa'),
            transaction_count=Count('id'),
        )
        context['total_released'] = all_kpis['total_released'] or 0
        context['total_commissions'] = all_kpis['total_commissions'] or 0
        context['total_net_paid'] = context['total_released'] - context['total_commissions']
        context['transaction_count'] = all_kpis['transaction_count'] or 0

        # KPIs du mois en cours — UNE agrégation
        month_kpis = all_released.filter(created_at__gte=month_start).aggregate(
            month_released=Sum('amount'),
            month_commissions=Sum('commission_fcfa'),
            month_transactions=Count('id'),
        )
        context['month_released'] = month_kpis['month_released'] or 0
        context['month_commissions'] = month_kpis['month_commissions'] or 0
        month_net = (context['month_released'] or 0) - (context['month_commissions'] or 0)
        context['month_net_paid'] = month_net
        context['month_transactions'] = month_kpis['month_transactions'] or 0

        # KPIs de l'année en cours — UNE agrégation
        year_kpis = all_released.filter(created_at__gte=year_start).aggregate(
            year_released=Sum('amount'),
            year_commissions=Sum('commission_fcfa'),
        )
        context['year_released'] = year_kpis['year_released'] or 0
        context['year_commissions'] = year_kpis['year_commissions'] or 0

        # Dernières transactions avec commission
        context['recent_transactions'] = (
            all_released
            .select_related('user', 'service_request')
            .order_by('-created_at')[:25]
        )

        # Données pour le graphique d'évolution (12 derniers mois)
        from django.db.models.functions import TruncMonth
        monthly_data = (
            all_released
            .filter(created_at__gte=year_start)
            .annotate(month=TruncMonth('created_at'))
            .values('month')
            .annotate(
                total_amount=Sum('amount'),
                total_commission=Sum('commission_fcfa'),
                tx_count=Count('id'),
            )
            .order_by('month')
        )
        chart_labels = []
        chart_commissions = []
        chart_revenus = []
        chart_transactions = []
        chart_subscriptions = []
        month_names = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun', 'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc']
        for entry in monthly_data:
            m = entry['month']
            chart_labels.append(month_names[m.month - 1])
            chart_commissions.append(float(entry['total_commission'] or 0))
            chart_revenus.append(float(entry['total_amount'] or 0))
            chart_transactions.append(entry['tx_count'] or 0)

        # Données abonnements par mois (même période)
        sub_monthly = (
            Transaction.objects.filter(
                transaction_type=Transaction.Type.SUBSCRIPTION,
                status=Transaction.Status.SUCCESS,
                created_at__gte=year_start,
            )
            .annotate(month=TruncMonth('created_at'))
            .values('month')
            .annotate(total=Sum('amount'))
            .order_by('month')
        )
        sub_map = {e['month']: float(e['total'] or 0) for e in sub_monthly}
        for label in chart_labels:
            # Trouver le mois correspondant
            month_idx = month_names.index(label) + 1 if label in month_names else 0
            matched = sub_map.get(month_idx)
            if matched is None:
                # Chercher dans les clés datetime
                for k, v in sub_map.items():
                    if hasattr(k, 'month') and k.month == month_idx:
                        matched = v
                        break
            chart_subscriptions.append(matched or 0)
        context['chart_labels'] = chart_labels
        context['chart_commissions'] = chart_commissions
        context['chart_revenus'] = chart_revenus
        context['chart_transactions'] = chart_transactions
        context['chart_subscriptions'] = chart_subscriptions

        # --- Revenus abonnements — 2 agrégations au lieu de 4 requêtes ---
        all_subscriptions = Transaction.objects.filter(
            transaction_type=Transaction.Type.SUBSCRIPTION,
            status=Transaction.Status.SUCCESS
        )
        sub_kpis = all_subscriptions.aggregate(
            total=Sum('amount'),
            count=Count('id'),
            month_total=Sum('amount', filter=Q(created_at__gte=month_start)),
            month_count=Count('id', filter=Q(created_at__gte=month_start)),
        )
        context['total_subscription_revenue'] = sub_kpis['total'] or 0
        context['subscription_count'] = sub_kpis['count'] or 0
        context['month_subscription_revenue'] = sub_kpis['month_total'] or 0
        context['month_subscription_count'] = sub_kpis['month_count'] or 0

        # Abonnements actifs
        from .models import Subscription
        context['active_subscriptions'] = Subscription.objects.filter(
            is_active=True, end_date__gt=now
        ).count()

        # Revenus totaux (missions + abonnements)
        context['grand_total_revenue'] = (
            (context['total_commissions'] or 0) + (context['total_subscription_revenue'] or 0)
        )

        return context


class AdminAccountingExportView(SuperAdminRequiredMixin, View):
    """Export CSV de toutes les transactions avec commission."""

    def get(self, request):
        from .models import Transaction
        import csv

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="comptabilite_commissions.csv"'

        writer = csv.writer(response)
        writer.writerow([
            'ID', 'Date', 'Utilisateur', 'Type', 'Statut',
            'Montant (FCFA)', 'Taux commission', 'Commission (FCFA)', 'Net prestataire',
            'Mission', 'ID Paiement',
        ])

        transactions = Transaction.objects.filter(
            status=Transaction.Status.RELEASED
        ).select_related('user', 'service_request').order_by('-created_at')

        for txn in transactions:
            net = txn.amount - txn.commission_fcfa
            writer.writerow([
                txn.id,
                txn.created_at.strftime('%d/%m/%Y %H:%M'),
                txn.user.get_full_name() or txn.user.username,
                txn.get_transaction_type_display(),
                txn.get_status_display(),
                f'{txn.amount:.0f}',
                f'{txn.commission_rate * 100:.1f}%',
                f'{txn.commission_fcfa:.0f}',
                f'{net:.0f}',
                txn.service_request.title if txn.service_request else '—',
                txn.payment_id or '—',
            ])

        return response


class AdminUpdateCommissionRateView(SuperAdminRequiredMixin, View):
    """Modifier le taux de commission depuis l'admin."""

    def post(self, request):
        from .models import PlatformConfig
        rate_str = request.POST.get('commission_rate', '').strip()
        try:
            rate = Decimal(rate_str)
            if not (Decimal('0') <= rate <= Decimal('1')):
                raise ValueError
        except (InvalidOperation, ValueError):
            messages.error(request, "Taux invalide. Utilisez un décimal entre 0 et 1 (ex : 0.10 pour 10 %).")
            return redirect('admin_accounting')

        config, _ = PlatformConfig.objects.get_or_create(id=1)
        old_rate = config.commission_rate
        config.commission_rate = rate
        config.updated_by = request.user
        config.save()

        _log_admin_action(
            request,
            'UPDATE_COMMISSION_RATE',
            f"Taux de commission modifié : {old_rate*100:.1f} % → {rate*100:.1f} %"
        )
        messages.success(request, f"Taux de commission mis à jour : {rate*100:.1f} %")
        return redirect('admin_accounting')


class AdminPlatformPayoutListView(SuperAdminRequiredMixin, ListView):
    """Liste des retraits du wallet plateforme vers le compte bancaire."""
    model = PlatformPayout
    template_name = 'services/admin/platform_payout_list.html'
    context_object_name = 'payouts'
    paginate_by = 25

    def get_queryset(self):
        qs = PlatformPayout.objects.all()
        status = self.request.GET.get('status')
        if status:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        wallet = PlatformWallet.get_wallet()
        context['wallet'] = wallet
        context['current_status'] = self.request.GET.get('status', '')
        context['status_choices'] = PlatformPayout.Status.choices
        context['pending_payouts'] = PlatformPayout.objects.filter(status='pending').count()
        return context


class AdminPlatformPayoutCreateView(SuperAdminRequiredMixin, View):
    """Demander un retrait depuis le wallet plateforme vers le compte Mobile Money."""
    template_name = 'services/admin/platform_payout_form.html'

    def get(self, request):
        wallet = PlatformWallet.get_wallet()
        return render(request, self.template_name, {'wallet': wallet})

    def post(self, request):
        wallet = PlatformWallet.get_wallet()
        amount_str = request.POST.get('amount', '').strip()
        method = request.POST.get('method', 'orange_money')
        account_name = request.POST.get('account_name', '').strip()
        account_number = request.POST.get('account_number', '').strip()
        bank_name = request.POST.get('bank_name', '').strip()

        try:
            amount = Decimal(amount_str)
            if amount <= 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            messages.error(request, "Montant invalide.")
            return redirect('admin_platform_payouts')

        if amount > wallet.balance:
            messages.error(
                request,
                f"Solde insuffisant. Disponible : {wallet.balance} FCFA."
            )
            return redirect('admin_platform_payouts')

        if not account_name or not account_number:
            messages.error(request, "Nom du bénéficiaire et numéro de compte requis.")
            return redirect('admin_platform_payouts')

        # Débiter le wallet immédiatement
        wallet.balance -= amount
        wallet.save(update_fields=['balance'])

        payout = PlatformPayout.objects.create(
            amount=amount,
            method=method,
            account_name=account_name,
            account_number=account_number,
            bank_name=bank_name,
            status=PlatformPayout.Status.PENDING,
        )

        _log_admin_action(
            request,
            'PLATFORM_PAYOUT_REQUESTED',
            f"Retrait de {amount} FCFA demandé via {method} vers {account_name} ({account_number})"
        )

        messages.success(
            request,
            f"Demande de retrait de {amount} FCFA créée. En attente de traitement."
        )
        return redirect('admin_platform_payouts')


class AdminPlatformPayoutDirectView(SuperAdminRequiredMixin, View):
    """Retrait : le super admin vire l'argent immédiatement
    sans passer par la double validation."""
    template_name = 'services/admin/platform_payout_form.html'

    def get(self, request):
        wallet = PlatformWallet.get_wallet()
        return render(request, self.template_name, {
            'wallet': wallet,
            'direct_mode': True,
        })

    def post(self, request):
        wallet = PlatformWallet.get_wallet()
        amount_str = request.POST.get('amount', '').strip()
        method = request.POST.get('method', 'orange_money')
        account_name = request.POST.get('account_name', '').strip()
        account_number = request.POST.get('account_number', '').strip()
        bank_name = request.POST.get('bank_name', '').strip()

        try:
            amount = Decimal(amount_str)
            if amount <= 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            messages.error(request, "Montant invalide.")
            return redirect('admin_platform_payouts')

        if amount > wallet.balance:
            messages.error(
                request,
                f"Solde insuffisant. Disponible : {wallet.balance} FCFA."
            )
            return redirect('admin_platform_payouts')

        if not account_name or not account_number:
            messages.error(request, "Nom du bénéficiaire et numéro de compte requis.")
            return redirect('admin_platform_payouts')

        # Débiter le wallet
        wallet.balance -= amount
        wallet.total_withdrawn += amount
        wallet.save(update_fields=['balance', 'total_withdrawn'])

        # Créer le payout directement en statut COMPLETED
        payout = PlatformPayout.objects.create(
            amount=amount,
            method=method,
            account_name=account_name,
            account_number=account_number,
            bank_name=bank_name,
            status=PlatformPayout.Status.COMPLETED,
            approved_by=request.user,
            approved_at=timezone.now(),
            processed_by=request.user,
            processed_at=timezone.now(),
        )

        _log_admin_action(
            request,
            'PLATFORM_PAYOUT_DIRECT',
            f"Retrait de {amount} FCFA versé via {method} à {account_name} ({account_number})"
        )

        messages.success(
            request,
            f"Retrait de {amount} FCFA effectué avec succès !"
        )
        return redirect('admin_platform_payouts')


class AdminPlatformPayoutActionView(SuperAdminRequiredMixin, View):
    """Approuver, compléter ou rejeter un retrait plateforme.
    Double validation : l'admin qui approuve ne peut PAS être celui qui confirme le versement."""

    def post(self, request, pk, action_type):
        payout = get_object_or_404(PlatformPayout, pk=pk)
        wallet = PlatformWallet.get_wallet()

        if action_type == 'approve' and payout.status == PlatformPayout.Status.PENDING:
            payout.status = PlatformPayout.Status.APPROVED
            payout.approved_by = request.user
            payout.approved_at = timezone.now()
            payout.save()
            _log_admin_action(request, 'PLATFORM_PAYOUT_APPROVED', f"Retrait #{payout.id} approuvé")
            messages.success(request, f"Retrait #{payout.id} approuvé. Un autre admin doit confirmer le versement.")

        elif action_type == 'complete' and payout.status == PlatformPayout.Status.APPROVED:
            # Double validation : l'admin qui confirme ne peut pas être celui qui a approuvé
            if payout.approved_by and payout.approved_by == request.user:
                messages.error(
                    request,
                    "Un autre admin doit confirmer ce versement. "
                    "Vous ne pouvez pas approuver et confirmer le même retrait."
                )
                return redirect('admin_platform_payouts')
            payout.status = PlatformPayout.Status.COMPLETED
            payout.processed_at = timezone.now()
            payout.processed_by = request.user
            payout.save()
            wallet.total_withdrawn += payout.amount
            wallet.save(update_fields=['total_withdrawn'])
            _log_admin_action(request, 'PLATFORM_PAYOUT_COMPLETED', f"Retrait #{payout.id} versé — {payout.amount} FCFA")
            messages.success(request, f"Retrait #{payout.id} confirmé et versé.")

        elif action_type == 'reject' and payout.status in (PlatformPayout.Status.PENDING, PlatformPayout.Status.APPROVED):
            wallet.balance += payout.amount
            wallet.save(update_fields=['balance'])
            payout.status = PlatformPayout.Status.REJECTED
            payout.processed_by = request.user
            payout.processed_at = timezone.now()
            payout.save()
            _log_admin_action(request, 'PLATFORM_PAYOUT_REJECTED', f"Retrait #{payout.id} rejeté — {payout.amount} FCFA remboursé")
            messages.warning(request, f"Retrait #{payout.id} rejeté. {payout.amount} FCFA remboursés au wallet.")

        else:
            messages.error(request, "Action invalide pour ce statut.")

        return redirect('admin_platform_payouts')


# ══════════════════════════════════════════════════════════════════════
# MOT DE PASSE OUBLIÉ — ADMIN
# ══════════════════════════════════════════════════════════════════════

import secrets
from django.core.mail import send_mail
from django.conf import settings
from accounts.models import PasswordResetCode


class AdminForgotPasswordView(View):
    """Page « Mot de passe oublié » pour l'admin — envoi de code par email"""
    template_name = 'services/admin/forgot_password.html'

    def get(self, request):
        if request.user.is_authenticated and (request.user.is_superuser or request.user.role == 'ADMIN'):
            return redirect('admin_dashboard')

        # Restauration dynamique : un rafraîchissement ou un retour arrière ne
        # doit pas faire perdre la progression (code déjà envoyé / déjà vérifié).
        user_id = request.session.get('reset_user_id')
        reset_code_id = request.session.get('reset_code_id')
        if user_id and reset_code_id:
            reset_code = PasswordResetCode.objects.filter(
                id=reset_code_id, user_id=user_id, is_used=False
            ).first()
            if reset_code and reset_code.is_valid():
                if request.session.get('reset_verified'):
                    return render(request, self.template_name, {
                        'step': 'new_password',
                        'email': reset_code.user.email,
                    })
                context = {'step': 'code', 'email': reset_code.user.email}
                if settings.DEBUG and 'smtp' not in settings.EMAIL_BACKEND:
                    context['dev_code'] = reset_code.code
                return render(request, self.template_name, context)
            # Code expiré, consommé ou trop de tentatives : on repart proprement.
            for key in ['reset_user_id', 'reset_code_id', 'reset_verified']:
                request.session.pop(key, None)

        return render(request, self.template_name, {'step': 'email'})

    def post(self, request):
        step = request.POST.get('step', 'email')

        # ── ÉTAPE 1 : Saisie de l'email ──
        if step == 'email':
            email = request.POST.get('email', '').strip().lower()
            if not email:
                messages.error(request, "Veuillez saisir votre adresse email.")
                return render(request, self.template_name, {'step': 'email'})

            user = User.objects.filter(email=email, role='ADMIN').first() or \
                   User.objects.filter(email=email, is_superuser=True).first()

            if not user:
                # Message vague pour la sécurité (pas d'info sur l'existence du compte)
                messages.success(request, "Si un compte admin existe avec cet email, vous recevrez un code de réinitialisation.")
                return render(request, self.template_name, {'step': 'email'})

            # Générer un code à 6 chiffres
            code = f"{secrets.randbelow(900000) + 100000:06d}"
            reset_code = PasswordResetCode.objects.create(
                user=user,
                code=code,
                expires_at=timezone.now() + timedelta(minutes=15),
            )

            # Envoyer l'email
            try:
                send_mail(
                    subject='[Linker] Code de réinitialisation de mot de passe',
                    message=(
                        f"Bonjour {user.get_full_name() or user.username},\n\n"
                        f"Un demande de réinitialisation de mot de passe a été effectuée pour votre compte admin Linker.\n\n"
                        f"Votre code de vérification : {code}\n\n"
                        f"Ce code expire dans 15 minutes. Si vous n'avez pas fait cette demande, ignorez cet email.\n\n"
                        f"L'équipe Linker"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[user.email],
                    fail_silently=True,
                )
                messages.success(
                    request,
                    f"Un code de vérification a été envoyé à {user.email}."
                )
            except Exception:
                messages.error(request, "Erreur lors de l'envoi de l'email. Veuillez réessayer.")
                return render(request, self.template_name, {'step': 'email'})

            request.session['reset_user_id'] = user.id
            request.session['reset_code_id'] = reset_code.id
            context = {
                'step': 'code',
                'email': user.email,
            }
            # Uniquement si aucun envoi réel n'est possible (backend fichier ou
            # console, ex. sans identifiants SMTP) : le code serait sinon perdu.
            if 'smtp' not in settings.EMAIL_BACKEND:
                context['dev_code'] = code
            return render(request, self.template_name, context)

        # ── ÉTAPE 2 : Vérification du code ──
        elif step == 'code':
            code = request.POST.get('code', '').strip()
            user_id = request.session.get('reset_user_id')
            reset_code_id = request.session.get('reset_code_id')

            if not user_id or not reset_code_id:
                messages.error(request, "Session expirée. Veuillez recommencer.")
                return redirect('admin_forgot_password')

            try:
                reset_code = PasswordResetCode.objects.get(
                    id=reset_code_id, user_id=user_id, is_used=False
                )
            except PasswordResetCode.DoesNotExist:
                messages.error(request, "Code invalide. Veuillez recommencer.")
                return redirect('admin_forgot_password')

            reset_code.attempts += 1
            reset_code.save(update_fields=['attempts'])

            if not reset_code.is_valid():
                if reset_code.attempts >= 5:
                    messages.error(request, "Trop de tentatives. Veuillez recommencer.")
                else:
                    messages.error(request, "Code expiré ou invalide.")
                return redirect('admin_forgot_password')

            if code != reset_code.code:
                remaining = 5 - reset_code.attempts
                messages.error(request, f"Code incorrect. {remaining} tentatives restantes.")
                context = {
                    'step': 'code',
                    'email': User.objects.get(id=user_id).email,
                }
                # Uniquement si aucun envoi réel n'est possible : le code
                # serait sinon perdu pour l'utilisateur.
                if settings.DEBUG and 'smtp' not in settings.EMAIL_BACKEND:
                    context['dev_code'] = reset_code.code
                return render(request, self.template_name, context)

            # Code valide → on passe à l'étape 3
            request.session['reset_verified'] = True
            return render(request, self.template_name, {
                'step': 'new_password',
                'email': User.objects.get(id=user_id).email,
            })

        # ── ÉTAPE 3 : Nouveau mot de passe ──
        elif step == 'new_password':
            new_password = request.POST.get('new_password', '')
            confirm_password = request.POST.get('confirm_password', '')
            user_id = request.session.get('reset_user_id')
            reset_code_id = request.session.get('reset_code_id')

            if not request.session.get('reset_verified') or not user_id:
                messages.error(request, "Session expirée. Veuillez recommencer.")
                return redirect('admin_forgot_password')

            if not new_password:
                messages.error(request, "Le mot de passe ne peut pas être vide.")
                return render(request, self.template_name, {
                    'step': 'new_password',
                    'email': User.objects.get(id=user_id).email,
                })

            if len(new_password) < 8:
                messages.error(request, "Le mot de passe doit contenir au moins 8 caractères.")
                return render(request, self.template_name, {
                    'step': 'new_password',
                    'email': User.objects.get(id=user_id).email,
                })

            if new_password != confirm_password:
                messages.error(request, "Les mots de passe ne correspondent pas.")
                return render(request, self.template_name, {
                    'step': 'new_password',
                    'email': User.objects.get(id=user_id).email,
                })

            user = User.objects.get(id=user_id)
            user.set_password(new_password)
            user.save()

            # Marquer le code comme utilisé
            PasswordResetCode.objects.filter(id=reset_code_id).update(is_used=True)

            # Nettoyer la session
            for key in ['reset_user_id', 'reset_code_id', 'reset_verified']:
                request.session.pop(key, None)

            ActivityLog.objects.create(
                user=user,
                action='PASSWORD_RESET',
                description=f"Mot de passe réinitialisé via lien d'oubli pour {user.email}",
                ip_address=_get_client_ip(request),
            )
            messages.success(request, "Votre mot de passe a été réinitialisé avec succès. Vous pouvez maintenant vous connecter.")
            return redirect('admin_login')

        return redirect('admin_forgot_password')


# ---------------------------------------------------------
# MODÉRATION : demandes d'annulation & paiements partiels
# ---------------------------------------------------------

class AdminCancellationRequestsView(AdminRequiredMixin, ListView):
    """Liste back-office des demandes d'annulation de mission (bilan 48 h)."""
    model = CancellationRequest
    template_name = 'services/admin/cancellation_request_list.html'
    context_object_name = 'cancellation_requests'
    paginate_by = 25

    def get_queryset(self):
        qs = CancellationRequest.objects.select_related(
            'mission', 'requested_by', 'responded_by'
        )
        status = self.request.GET.get('status', '')
        if status:
            qs = qs.filter(status=status)
        return qs.order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_status'] = self.request.GET.get('status', '')
        context['pending_count'] = CancellationRequest.objects.filter(
            status=CancellationRequest.Status.PENDING
        ).count()
        return context


class AdminCancellationDecisionView(SuperAdminRequiredMixin, View):
    """L'admin tranche une demande d'annulation en attente.

    - decision='acceptee' : annule la mission (remboursement escrow client).
    - decision='refusee'  : refuse la demande ; le demandeur est orienté litige.
    """

    def post(self, request, pk, decision):
        cancellation = get_object_or_404(CancellationRequest, pk=pk)
        from .cancel_logic import respond_to_cancellation_request
        try:
            respond_to_cancellation_request(
                cancellation_request=cancellation,
                user=request.user,
                accept=(decision == 'acceptee'),
                admin_user=request.user,
            )
            if decision == 'acceptee':
                messages.success(
                    request,
                    f"Demande d'annulation #{cancellation.id} acceptée : la mission "
                    f"« {cancellation.mission.title} » a été annulée "
                    f"(escrow remboursé au client)."
                )
            else:
                messages.success(
                    request,
                    f"Demande d'annulation #{cancellation.id} refusée : le demandeur "
                    f"a été orienté vers un litige."
                )
        except Exception as e:
            messages.error(request, str(e))
        return redirect('admin_cancellation_requests')


class AdminPartialPaymentsView(AdminRequiredMixin, ListView):
    """Liste back-office des propositions de paiement partiel (72 h)."""
    model = PartialPaymentProposal
    template_name = 'services/admin/partial_payment_list.html'
    context_object_name = 'partial_payments'
    paginate_by = 25

    def get_queryset(self):
        qs = PartialPaymentProposal.objects.select_related(
            'mission', 'delivery', 'proposed_by', 'responded_by'
        )
        status = self.request.GET.get('status', '')
        if status:
            qs = qs.filter(status=status)
        return qs.order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_status'] = self.request.GET.get('status', '')
        context['pending_count'] = PartialPaymentProposal.objects.filter(
            status=PartialPaymentProposal.Status.PENDING
        ).count()
        return context


class AdminPartialPaymentDecisionView(SuperAdminRequiredMixin, View):
    """L'admin tranche une proposition de paiement partiel en attente.

    - decision='acceptee' : règle le séquestre (montant au prestataire, solde
      remboursé au client), valide la livraison et termine la mission.
    - decision='refusee'  : refuse la proposition ; le client est orienté litige.
    """

    def post(self, request, pk, decision):
        proposal = get_object_or_404(PartialPaymentProposal, pk=pk)
        from .partial_settlement_logic import respond_to_partial_payment
        try:
            respond_to_partial_payment(
                proposal=proposal,
                user=request.user,
                accept=(decision == 'acceptee'),
                admin_user=request.user,
            )
            if decision == 'acceptee':
                messages.success(
                    request,
                    f"Proposition #{proposal.id} acceptée : {proposal.proposed_amount} "
                    f"FCFA versés au prestataire, solde remboursé au client, "
                    f"mission « {proposal.mission.title} » terminée."
                )
            else:
                messages.success(
                    request,
                    f"Proposition #{proposal.id} refusée : le client a été orienté "
                    f"vers un litige."
                )
        except Exception as e:
            messages.error(request, str(e))
        return redirect('admin_partial_payments')
