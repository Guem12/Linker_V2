from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from .mixins import ProviderRequiredMixin
from django.views import View
from django.views.generic import ListView, DetailView, CreateView, UpdateView, TemplateView, DeleteView
from django.contrib import messages
from django.urls import reverse_lazy, reverse
from django.db.models import Q, Avg, Count, Case, When, IntegerField, OuterRef, Subquery, F, Value
from .models import ServiceRequest, Proposal, Review, PortfolioItem, ServiceOffer, Category, Delivery, ClientReview, Notification, Conversation, Region, Favorite, Wallet, Message
from accounts.models import User, Education
from .forms import PortfolioItemForm, ServiceOfferForm, ProposalForm, DeliveryForm, ClientReviewForm, ReviewReplyForm, EducationForm, VerificationRequestForm
from django.utils import timezone
import logging
logger = logging.getLogger(__name__)


class ProviderDashboardView(ProviderRequiredMixin, TemplateView):
    """
    Tableau de bord principal pour les prestataires.
    Regroupe les statistiques financières, de réputation, les missions en cours 
    et les recommandations de missions disponibles.
    """
    template_name = 'services/provider/dashboard.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        
        # 1. Statistiques de performance (Réputation et volume de travail)
        # Une SEULE requête d'agrégation remplace 5 COUNT/AVG séparés.
        # Le quota du mois est calculé dans la MÊME agrégation (Count filtré)
        # plutôt que par un COUNT séparé plus bas.
        first_day = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        proposal_stats = Proposal.objects.filter(provider=user).aggregate(
            total=Count('id'),
            accepted=Count('id', filter=Q(status='accepted')),
            pending=Count('id', filter=Q(status='pending')),
            completed=Count('id', filter=Q(status='accepted', service_request__status='terminee')),
            avg_price=Avg('price_fcfa', filter=Q(status='accepted')),
            this_month=Count('id', filter=Q(created_at__gte=first_day)),
        )
        total_proposals = proposal_stats['total'] or 0
        accepted_proposals = proposal_stats['accepted'] or 0
        completed_missions = proposal_stats['completed'] or 0

        # Handle case where user (e.g. admin) has no provider_profile
        profile = getattr(user, 'provider_profile', None)
        # Les compétences sont chargées UNE fois (les .exists() répétés
        # généraient une requête SQL à chaque appel).
        profile_competence_ids = (
            list(profile.competences.values_list('id', flat=True)) if profile else []
        )
        has_competences = bool(profile_competence_ids)
        context['reputation_score'] = profile.reputation_score if profile else 0
        context['success_rate'] = (accepted_proposals / total_proposals * 100) if total_proposals > 0 else 0
        context['completed_missions'] = completed_missions
        # 2. Avis : une seule agrégation (publics + en attente de révélation)
        review_stats = Review.objects.filter(provider=user).aggregate(
            public=Count('id', filter=Q(is_public=True)),
            hidden=Count('id', filter=Q(is_public=False)),
        )
        context['total_reviews'] = review_stats['public'] or 0
        context['hidden_reviews_count'] = review_stats['hidden'] or 0

        # 2. Statistiques de candidatures (déjà couvertes par l'agrégation ci-dessus)
        context['pending_proposals'] = proposal_stats['pending'] or 0
        context['accepted_proposals'] = accepted_proposals

        # 3. Calcul du chiffre d'affaires prévisionnel (moyenne des prix acceptés,
        #    déjà calculée dans la même requête)
        context['estimated_revenue'] = proposal_stats['avg_price'] or 0
        
        # 4. Retours clients (Avis publics uniquement) — 4 derniers sur le
        # dashboard ; le reste est accessible via le bouton « Voir plus »
        # (page Mes Avis, cf. ProviderReviewListView).
        context['recent_reviews'] = Review.objects.filter(
            provider=user, is_public=True
        ).select_related('client', 'service_request').order_by('-created_at')[:4]
        # Nombre total d'avis publics : conditionne l'affichage du bouton
        # « Voir plus » (masqué si tout est déjà visible).
        context['total_public_reviews'] = review_stats['public'] or 0
        
        # 4b. Avis en attente de révélation (Blind Review) — déjà comptés dans review_stats
        
        # 5. Workflow opérationnel : missions en cours d'exécution ou terminées mais
        #    non évaluées. UNE SEULE requête alimente les deux blocs du template :
        #    current_missions (toutes) et completed_missions_to_review (sous-ensemble
        #    « terminee », trié en premier). Le template exclut lui-même les évaluées.
        context['current_missions'] = Proposal.objects.filter(
            Q(service_request__status='en_cours') | 
            Q(service_request__status='terminee', service_request__client_evaluation__isnull=True),
            provider=user, 
            status='accepted'
        ).select_related('service_request', 'service_request__client').order_by(
            F('service_request__status').asc(), '-service_request__updated_at'
        )
        context['completed_missions_to_review'] = context['current_missions']

        # 6. Missions disponibles avec système de tri (Pour vous, Mieux payées, Plus récentes)
        sort_by = self.request.GET.get('sort', 'relevant')
        
        available_qs = ServiceRequest.objects.filter(
            status='ouverte'
        ).exclude(
            proposals__provider=user
        ).select_related('category', 'client', 'quartier_mission', 'region_obj')

        # Calculer l'expression de matching_skills pour tous les cas.
        # NB : le fallback « Count('id') » d'origine comptait TOUTES les lignes
        # (les annotations de tri « budget »/« recent » affichaient donc des
        # scores fantômes) — remplacé par une annotation à 0 explicite.
        if has_competences:
            matching_expr = Count('competences_requises', filter=Q(competences_requises__in=profile_competence_ids))
        elif profile and profile.competence_principale:
            matching_expr = Case(
                When(competences_requises=profile.competence_principale, then=1),
                default=0,
                output_field=IntegerField(),
            )
        else:
            matching_expr = Value(0, output_field=IntegerField())

        if sort_by == 'budget':
            available_qs = available_qs.annotate(matching_skills=matching_expr).order_by('-budget_fcfa', '-created_at')
        elif sort_by == 'recent':
            available_qs = available_qs.annotate(matching_skills=matching_expr).order_by('-created_at')
        else:
            # Tri par pertinence : d'abord les missions correspondantes, puis les autres
            if has_competences:
                available_qs = available_qs.annotate(
                    matching_skills=Count('competences_requises', filter=Q(competences_requises__in=profile_competence_ids))
                ).order_by('-matching_skills', '-created_at')
            elif profile and profile.competence_principale:
                available_qs = available_qs.annotate(
                    matching_skills=Case(
                        When(competences_requises=profile.competence_principale, then=1),
                        default=0,
                        output_field=IntegerField(),
                    )
                ).order_by('-matching_skills', '-created_at')
            else:
                available_qs = available_qs.annotate(matching_skills=Value(0, output_field=IntegerField())).order_by('-created_at')

        # Vérifier si au moins une mission correspond aux compétences.
        # Pour le tri par pertinence, inutile d'une requête EXISTS : la liste est
        # déjà triée par matching_skills descendant — le 1er élément suffit.
        has_matching = False
        if has_competences:
            if sort_by == 'relevant':
                missions_list = list(available_qs[:6]) # 6 pour une grille 3 colonnes parfaite
                context['available_missions'] = missions_list
                has_matching = bool(missions_list) and missions_list[0].matching_skills > 0
            else:
                has_matching = available_qs.filter(matching_skills__gt=0).exists()
        if 'available_missions' not in context:
            context['available_missions'] = available_qs[:6]
        context['current_sort'] = sort_by
        context['has_matching_missions'] = has_matching

        # 7. Portefeuille et Quotas d'Abonnement
        wallet, _ = Wallet.objects.get_or_create(user=user)
        context['wallet'] = wallet
        
        # Quota de candidatures : réutilise le compte du mois déjà calculé
        # dans l'agrégation principale (pas de COUNT supplémentaire).
        from .models import Subscription
        proposal_count = proposal_stats['this_month'] or 0
        
        active_sub = Subscription.objects.filter(
            user=user, is_active=True, end_date__gt=timezone.now()
        ).select_related('plan').order_by('-start_date').first()
        # Valeurs par défaut si pas d'abonnement (Freemium)
        max_proposals = active_sub.plan.max_proposals_per_month if active_sub else 5
        
        context['quota_proposals'] = {
            'used': proposal_count,
            'total': max_proposals,
            'percentage': min(100, (proposal_count / max_proposals * 100)) if max_proposals > 0 else 0,
            'is_unlimited': max_proposals == -1
        }

        # 8. Complétude du profil (étape 1 de la grille de vérification)
        # Le comptage de compétences est passé (déjà chargées en tête de vue) :
        # la fonction n'exécute plus son COUNT redondant.
        from .utils import compute_provider_profile_completeness
        completeness, missing_items = compute_provider_profile_completeness(
            user, competence_count=len(profile_competence_ids)
        )
        context['profile_completeness'] = completeness
        context['profile_missing_items'] = missing_items

        # 9. Demande de vérification en cours (étape 2)
        from .models import VerificationRequest
        context['verification_request'] = user.verification_requests.first()

        return context


class ProviderVerificationRequestView(ProviderRequiredMixin, View):
    """
    Demande de vérification de profil prestataire.
    Le prestataire soumet une demande qui est ensuite examinée par un administrateur.
    Le badge « Profil Vérifié » n'est accordé qu'après approbation admin.
    """
    template_name = 'services/provider/verification_request.html'

    def _render(self, request, form=None, extra=None):
        from .models import VerificationRequest
        from .utils import compute_provider_profile_completeness
        completeness, missing_items = compute_provider_profile_completeness(request.user)
        history = request.user.verification_requests.all()[:5]
        context = {
            'form': form or VerificationRequestForm(),
            'history': history,
            'profile_completeness': completeness,
            'profile_missing_items': missing_items,
        }
        if extra:
            context.update(extra)
        return render(request, self.template_name, context)

    def get(self, request, *args, **kwargs):
        from .models import VerificationRequest
        if request.user.is_verified_profile:
            messages.info(request, 'Votre profil est déjà vérifié : le badge est actif.')
            return redirect('provider_dashboard')
        pending = request.user.verification_requests.filter(status=VerificationRequest.Status.PENDING).first()
        if pending:
            messages.info(request, 'Une demande de vérification est déjà en attente de revue.')
            return redirect('provider_dashboard')
        return self._render(request)

    def post(self, request, *args, **kwargs):
        from .models import VerificationRequest, Notification, ActivityLog
        from .utils import compute_provider_profile_completeness

        if request.user.is_verified_profile:
            messages.info(request, 'Votre profil est déjà vérifié : le badge est actif.')
            return redirect('provider_dashboard')

        pending = request.user.verification_requests.filter(status=VerificationRequest.Status.PENDING).first()
        if pending:
            messages.error(request, 'Vous avez déjà une demande en attente de revue.')
            return redirect('provider_dashboard')

        form = VerificationRequestForm(request.POST)
        completeness, missing_items = compute_provider_profile_completeness(request.user)

        if not form.is_valid():
            return self._render(request, form=form)

        if completeness < 80:
            messages.error(
                request,
                'Votre profil doit atteindre 80 % de complétude pour activer la vérification. '
                'Aucun document n\u2019est requis : complétez simplement votre profil.'
            )
            return redirect('provider_verification_request')

        # Demande de vérification soumise à revue admin (même processus que les clients)
        VerificationRequest.objects.create(
            user=request.user,
            document='',
            status=VerificationRequest.Status.PENDING,
            admin_comment='Demande de vérification prestataire — revue admin requise.',
        )
        ActivityLog.objects.create(
            user=request.user,
            action='provider_verification_request',
            description=f"{request.user.username} a demandé la vérification de son profil prestataire (ID:{request.user.id})",
        )
        messages.success(
            request,
            'Votre demande de vérification a été envoyée. Un administrateur va l\'examiner sous peu.'
        )
        return redirect('provider_dashboard')


class ProviderPortfolioListView(ProviderRequiredMixin, ListView):
    """Liste du portfolio du prestataire"""
    model = PortfolioItem
    template_name = 'services/provider/portfolio_list.html'
    context_object_name = 'portfolio_items'
    
    def get_queryset(self):
        return PortfolioItem.objects.filter(provider=self.request.user).order_by('-completion_date')


class ProviderPortfolioCreateView(ProviderRequiredMixin, CreateView):
    """Ajouter un projet au portfolio"""
    model = PortfolioItem
    form_class = PortfolioItemForm
    template_name = 'services/provider/portfolio_form.html'
    success_url = reverse_lazy('provider_portfolio')
    
    def form_valid(self, form):
        form.instance.provider = self.request.user
        messages.success(self.request, 'Projet ajouté au portfolio !')
        return super().form_valid(form)


class ProviderPortfolioUpdateView(ProviderRequiredMixin, UpdateView):
    """
    Permet au prestataire de modifier un projet existant de son portfolio.
    Restreint l'accès uniquement aux projets lui appartenant.
    """
    model = PortfolioItem
    form_class = PortfolioItemForm
    template_name = 'services/provider/portfolio_form.html'
    success_url = reverse_lazy('provider_portfolio')
    
    def get_queryset(self):
        # Sécurité : On ne peut modifier que ses propres éléments
        return PortfolioItem.objects.filter(provider=self.request.user)
    
    def form_valid(self, form):
        messages.success(self.request, 'Projet modifié avec succès !')
        return super().form_valid(form)


class ProviderPortfolioDeleteView(ProviderRequiredMixin, DeleteView):
    """Supprimer un projet du portfolio"""
    model = PortfolioItem
    template_name = 'services/provider/portfolio_confirm_delete.html'
    success_url = reverse_lazy('provider_portfolio')
    
    def get_queryset(self):
        return PortfolioItem.objects.filter(provider=self.request.user)
    
    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Projet supprimé du portfolio.')
        return super().delete(request, *args, **kwargs)


class ProviderEducationListView(ProviderRequiredMixin, ListView):
    """Liste des formations (diplômes) du prestataire"""
    model = Education
    template_name = 'services/provider/education_list.html'
    context_object_name = 'educations'

    def get_queryset(self):
        profile = getattr(self.request.user, 'provider_profile', None)
        if profile:
            return profile.educations.all().order_by('-annee_obtention')
        return Education.objects.none()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs = self.get_queryset()
        context['mention_count'] = qs.exclude(mention='').count()
        context['latest_year'] = qs.first().annee_obtention if qs.first() else None
        return context


class ProviderEducationCreateView(ProviderRequiredMixin, CreateView):
    """Ajouter une formation au parcours du prestataire"""
    model = Education
    form_class = EducationForm
    template_name = 'services/provider/education_form.html'
    success_url = reverse_lazy('provider_educations')

    def form_valid(self, form):
        form.instance.provider_profile = self.request.user.provider_profile
        messages.success(self.request, 'Formation ajoutée à votre parcours !')
        return super().form_valid(form)


class ProviderEducationUpdateView(ProviderRequiredMixin, UpdateView):
    """Modifier une formation existante (réservé aux formations du prestataire)"""
    model = Education
    form_class = EducationForm
    template_name = 'services/provider/education_form.html'
    success_url = reverse_lazy('provider_educations')

    def get_queryset(self):
        profile = getattr(self.request.user, 'provider_profile', None)
        if profile:
            return profile.educations.all()
        return Education.objects.none()

    def form_valid(self, form):
        messages.success(self.request, 'Formation modifiée avec succès !')
        return super().form_valid(form)


class ProviderEducationDeleteView(ProviderRequiredMixin, DeleteView):
    """Supprimer une formation du parcours"""
    model = Education
    template_name = 'services/provider/education_confirm_delete.html'
    success_url = reverse_lazy('provider_educations')

    def get_queryset(self):
        profile = getattr(self.request.user, 'provider_profile', None)
        if profile:
            return profile.educations.all()
        return Education.objects.none()

    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Formation supprimée de votre parcours.')
        return super().delete(request, *args, **kwargs)


class ProviderServiceOfferListView(ProviderRequiredMixin, ListView):
    """Liste des offres de service du prestataire"""
    model = ServiceOffer
    template_name = 'services/provider/service_offer_list.html'
    context_object_name = 'service_offers'
    
    def get_queryset(self):
        return ServiceOffer.objects.filter(provider=self.request.user).order_by('-created_at')


class ProviderServiceOfferCreateView(ProviderRequiredMixin, CreateView):
    """Créer une offre de service"""
    model = ServiceOffer
    form_class = ServiceOfferForm
    template_name = 'services/provider/service_offer_form.html'
    success_url = reverse_lazy('provider_services')

    def get(self, request, *args, **kwargs):
        # Vérifie le quota AVANT d'afficher le formulaire : un utilisateur à la
        # limite (ex : plan Gratuit à 0 offre/mois) ne doit pas remplir tout le
        # formulaire pour perdre sa saisie. Redirection directe vers l'upgrade.
        from .utils import check_user_subscription_limits

        allowed, limit_message = check_user_subscription_limits(request.user, 'service_offers')
        if not allowed:
            messages.warning(request, limit_message)
            return redirect('subscription_upgrade')
        return super().get(request, *args, **kwargs)

    def form_valid(self, form):
        # Défense en profondeur : le quota peut être atteint entre-temps.
        from .utils import check_user_subscription_limits

        allowed, limit_message = check_user_subscription_limits(self.request.user, 'service_offers')
        if not allowed:
            messages.warning(self.request, limit_message)
            return redirect('provider_services')

        form.instance.provider = self.request.user
        messages.success(self.request, 'Offre de service créée !')
        return super().form_valid(form)


class ProviderServiceOfferUpdateView(ProviderRequiredMixin, UpdateView):
    """Modifier une offre de service"""
    model = ServiceOffer
    form_class = ServiceOfferForm
    template_name = 'services/provider/service_offer_form.html'
    success_url = reverse_lazy('provider_services')
    
    def get_queryset(self):
        return ServiceOffer.objects.filter(provider=self.request.user)
    
    def form_valid(self, form):
        messages.success(self.request, 'Offre modifiée avec succès !')
        return super().form_valid(form)


class ProviderServiceOfferDeleteView(ProviderRequiredMixin, DeleteView):
    """Supprimer une offre de service"""
    model = ServiceOffer
    template_name = 'services/provider/service_offer_confirm_delete.html'
    success_url = reverse_lazy('provider_services')
    
    def get_queryset(self):
        return ServiceOffer.objects.filter(provider=self.request.user)
    
    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Offre supprimée.')
        return super().delete(request, *args, **kwargs)


class ProviderAvailableRequestsView(ProviderRequiredMixin, ListView):
    """
    Flux des missions disponibles pour les prestataires.
    Inclut des filtres par catégorie, budget, localisation et compétences.
    """
    model = ServiceRequest
    template_name = 'services/provider/available_requests.html'
    context_object_name = 'available_requests'
    paginate_by = 12  # Pagination de 12 missions par page

    def get_queryset(self):
        # Missions actives et ouvertes
        queryset = ServiceRequest.objects.filter(
            is_active=True,
            status='ouverte',
        ).select_related('client', 'category', 'quartier_mission').prefetch_related('competences_requises').order_by('-created_at')
        
        # Application des filtres manuels (car le template utilise des champs GET directs)
        category_id = self.request.GET.get('category')
        quartier = self.request.GET.get('quartier')
        budget_min = self.request.GET.get('budget_min')
        budget_max = self.request.GET.get('budget_max')
        self.request.GET.getlist('competences')
        experience_min = self.request.GET.get('experience_min')
        status = self.request.GET.get('status')
        city = self.request.GET.get('city')
        region = self.request.GET.get('region')
        
        # Filtrage par catégorie
        if category_id:
            queryset = queryset.filter(category_id=category_id)
        
        # Filtrage par quartier
        if quartier:
            queryset = queryset.filter(quartier_mission__nom=quartier)
        
        # Filtrage par budget
        if budget_min:
            try:
                queryset = queryset.filter(budget_fcfa__gte=int(budget_min))
            except ValueError:
                pass
        
        if budget_max:
            try:
                queryset = queryset.filter(budget_fcfa__lte=int(budget_max))
            except ValueError:
                pass
        
                
        # Filtrage par expérience
        if experience_min:
            try:
                queryset = queryset.filter(experience_years_required__gte=int(experience_min))
            except ValueError:
                pass
        
        # Filtrage par statut
        if status:
            status_mapping = {
                'open': 'ouverte',
                'in_progress': 'en_cours',
                'completed': 'terminée'
            }
            queryset = queryset.filter(status=status_mapping.get(status, 'ouverte'))
        
        # Filtrage par ville
        if city:
            queryset = queryset.filter(city__icontains=city)
        
        # Filtrage par région
        if region:
            try:
                queryset = queryset.filter(region_obj_id=int(region))
            except (ValueError, TypeError):
                pass
        
        return queryset.distinct()
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Liste des catégories pour alimenter le menu déroulant du filtre
        context['categories'] = Category.objects.all()
        context['regions'] = Region.objects.all()
        
        # Récupérer les IDs des projets en favoris pour l'utilisateur connecté
        if self.request.user.is_authenticated:
            context['favorite_project_ids'] = list(Favorite.objects.filter(
                user=self.request.user, 
                project__isnull=False
            ).values_list('project_id', flat=True))
        else:
            context['favorite_project_ids'] = []
        
        # Quota de candidatures du mois pour la bannière d'alerte
        from .models import Subscription
        from django.utils import timezone
        user = self.request.user
        first_day = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        proposal_count = Proposal.objects.filter(provider=user, created_at__gte=first_day).count()
        active_sub = Subscription.objects.filter(user=user, is_active=True, end_date__gt=timezone.now()).order_by('-start_date').first()
        max_proposals = active_sub.plan.max_proposals_per_month if active_sub else 5
        context['quota_proposals'] = {
            'used': proposal_count,
            'total': max_proposals,
            'percentage': min(100, (proposal_count / max_proposals * 100)) if max_proposals > 0 else 0,
            'is_unlimited': max_proposals == -1
        }
            
        return context


class ProviderProposalCreateView(ProviderRequiredMixin, CreateView):
    """
    Permet à un prestataire de soumettre une offre commerciale pour une mission.
    Vérifie les doublons et notifie le client.
    """
    model = Proposal
    form_class = ProposalForm
    template_name = 'services/provider/proposal_create.html'
    
    def get_context_data(self, **kwargs):
        # Charge les détails de la mission ciblée
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        context['service_request'] = get_object_or_404(
            ServiceRequest,
            id=request_id,
            is_active=True,
            status='ouverte'
        )
        # Cahier des charges téléchargeable si le prestataire a le droit.
        mission = context['service_request']
        from .utils import can_view_mission_brief
        context['can_download_brief'] = can_view_mission_brief(self.request.user, mission)
        return context
    
    def form_valid(self, form):
        request_id = self.kwargs.get('request_id')
        service_request = get_object_or_404(ServiceRequest, id=request_id)
        
        # 1. Vérification de l'abonnement (Freemium limits)
        from .utils import check_user_subscription_limits
        allowed, limit_message = check_user_subscription_limits(self.request.user, 'proposals')
        if not allowed:
            messages.warning(self.request, limit_message)
            return redirect('provider_dashboard')

        logger.info(f"ProviderProposalCreateView: Provider {self.request.user.id} submitting proposal for Request {request_id}")
        
        try:
            # Sécurité : un prestataire ne peut pas envoyer deux offres pour la même mission
            if Proposal.objects.filter(
                provider=self.request.user,
                service_request=service_request
            ).exists():
                logger.warning(f"ProviderProposalCreateView: Duplicate proposal attempt by Provider {self.request.user.id} for Request {request_id}")
                messages.error(self.request, 'Vous avez déjà envoyé une proposition pour cette demande.')
                return redirect('provider_requests')
            
            form.instance.provider = self.request.user
            form.instance.service_request = service_request
            
            messages.success(self.request, 'Proposition envoyée au client !')
            
            # Envoi d'une notification temps-réel au client
            Notification.objects.create(
                user=service_request.client,
                type=Notification.NotificationType.NEW_PROPOSAL,
                title='Nouvelle proposition reçue',
                message=f'{self.request.user.username} a proposé ses services pour "{service_request.title}"',
                link=reverse('client_proposals', args=[service_request.id])
            )
            
            response = super().form_valid(form)
            
            # Envoyer un email au client APRÈS avoir sauvegardé la proposition (pour avoir l'ID)
            from .email_service import send_new_proposal_email, send_email_task_safely
            try:
                send_email_task_safely(send_new_proposal_email, self.object.id)
            except Exception as e:
                logger.error(f"ProviderProposalCreateView: Failed to trigger email task - {str(e)}")
            
            return response
            
        except Exception as e:
            logger.error(f"ProviderProposalCreateView: Unexpected error - {str(e)}", exc_info=True)
            messages.error(self.request, "Une erreur est survenue lors de l'envoi de la proposition.")
            return redirect('provider_requests')
    
    def get_success_url(self):
        return reverse_lazy('provider_proposals')


class ProviderOngoingMissionsView(ProviderRequiredMixin, ListView):
    """Liste des missions en cours d'exécution pour le prestataire"""
    model = Proposal
    template_name = 'services/provider/ongoing_missions.html'
    context_object_name = 'current_missions'
    
    def get_queryset(self):
        # Performances : prefetch des litiges par mission pour éviter un N+1
        # sur le garde « Ouvrir un litige » du template.
        return Proposal.objects.filter(
            Q(service_request__status='en_cours') | 
            Q(service_request__status='terminee', service_request__client_evaluation__isnull=True),
            provider=self.request.user,
            status='accepted'
        ).select_related('service_request', 'service_request__client').prefetch_related(
            'service_request__disputes',
        ).order_by('-updated_at')


class ProviderProposalListView(ProviderRequiredMixin, ListView):
    """Liste des propositions envoyées par le prestataire"""
    model = Proposal
    template_name = 'services/provider/proposal_list.html'
    context_object_name = 'proposals'
    
    def get_queryset(self):
        queryset = Proposal.objects.filter(
            provider=self.request.user
        ).exclude(service_request__status='terminee').select_related('service_request').order_by('-created_at')
        
        status = self.request.GET.get('status')
        if status:
            queryset = queryset.filter(status=status)
            
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        base_qs = Proposal.objects.filter(provider=user).exclude(service_request__status='terminee')
        context['total_count'] = base_qs.count()
        context['pending_count'] = base_qs.filter(status='pending').count()
        context['accepted_count'] = base_qs.filter(status='accepted').count()
        context['rejected_count'] = base_qs.filter(status='rejected').count()
        return context


class ProviderArchiveListView(ProviderRequiredMixin, ListView):
    """Liste des missions terminées (Archives)"""
    model = Proposal
    template_name = 'services/provider/archive_list.html'
    context_object_name = 'proposals'
    
    def get_queryset(self):
        return Proposal.objects.filter(
            provider=self.request.user,
            status='accepted',
            service_request__status='terminee'
        ).select_related('service_request', 'service_request__client').order_by('-updated_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['completed_count'] = self.get_queryset().count()
        return context


class ProviderReviewListView(ProviderRequiredMixin, ListView):
    """Voir les avis reçus"""
    model = Review
    template_name = 'services/provider/my_reviews.html'
    context_object_name = 'reviews'
    
    def get_queryset(self):
        return Review.objects.filter(provider=self.request.user)\
            .select_related('client', 'service_request')\
            .order_by('-created_at')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['avg_rating'] = Review.objects.filter(
            provider=self.request.user
        ).aggregate(avg=Avg('rating'))['avg'] or 0
        # Évite les COUNT répétés dans le template (barres de distribution)
        context['reviews_count'] = context['reviews'].count()
        return context


class ProviderConversationListView(ProviderRequiredMixin, ListView):
    """Liste des conversations pour un prestataire"""
    template_name = 'services/provider/conversation_list.html'
    context_object_name = 'conversations'

    def get_queryset(self):
        # Optimisation N+1 : sous-requête pour le dernier message (comme côté client)
        # + select_related sur le client et la mission
        last_message = Message.objects.filter(conversation=OuterRef('pk')).order_by('-created_at')
        return Conversation.objects.filter(provider=self.request.user)\
            .select_related('client', 'service_request')\
            .annotate(
                last_message_content=Subquery(last_message.values('content')[:1]),
                last_message_is_read=Subquery(last_message.values('is_read')[:1]),
                last_message_sender_id=Subquery(last_message.values('sender_id')[:1]),
            )\
            .order_by('-updated_at')


class ProviderConversationDetailView(ProviderRequiredMixin, DetailView):
    """Détail d'une conversation pour un prestataire"""
    template_name = 'services/provider/conversation_detail.html'
    context_object_name = 'conversation'

    def get_queryset(self):
        return Conversation.objects.filter(provider=self.request.user)\
            .select_related('client', 'service_request')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['chat_messages'] = self.object.messages\
            .select_related('sender').order_by('created_at')
        
        # Marquer les messages entrants comme lus
        self.object.messages.filter(is_read=False).exclude(sender=self.request.user).update(is_read=True)
        
        # Marquer également les notifications liées comme lues
        Notification.objects.filter(
            user=self.request.user,
            link__icontains=str(self.object.id),
            is_read=False
        ).update(is_read=True)
        
        return context

    def post(self, request, *args, **kwargs):
        from .utils import check_user_subscription_limits
        is_allowed, msg = check_user_subscription_limits(request.user, 'messaging')
        if not is_allowed:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg}, status=403)
            messages.error(request, msg)
            return redirect('provider_conversation_detail', pk=self.get_object().pk)
            
        # Modération du message : coordonnées de contact + contenus interdits
        # (même grille que les briefs).
        from .utils import message_moderation_error
        warning = message_moderation_error(request.POST.get('content', ''))
        if warning:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': warning}, status=403)
            messages.error(request, warning)
            return redirect('provider_conversation_detail', pk=self.get_object().pk)

        from .models import Message
        self.object = self.get_object()
        content = request.POST.get('content')
        attachment = request.FILES.get('attachment')
        if content or attachment:
            message = Message.objects.create(
                conversation=self.object,
                sender=request.user,
                content=content or '',
                attachment=attachment
            )
            
            # Notification au client
            Notification.objects.create(
                user=self.object.client,
                type=Notification.NotificationType.MESSAGE_RECEIVED,
                title='Nouveau message',
                message=f'{request.user.username} vous a envoyé un message',
                link=reverse('client_conversation_detail', kwargs={'pk': self.object.id})
            )

            # WebSocket Broadcast
            try:
                from channels.layers import get_channel_layer
                from asgiref.sync import async_to_sync
                channel_layer = get_channel_layer()
                async_to_sync(channel_layer.group_send)(
                    f'chat_{self.object.id}',
                    {
                        'type': 'chat_message',
                        'message': message.content,
                        'sender_id': request.user.id,
                        'sender_username': request.user.username,
                        'timestamp': message.created_at.strftime('%H:%M'),
                        'message_id': message.id,
                        'has_attachment': bool(message.attachment),
                        'attachment_url': message.attachment.url if message.attachment else None,
                        'attachment_name': message.attachment.name.split('/')[-1] if message.attachment else None
                    }
                )
            except Exception as e:
                logger.error(f"ProviderConversationDetailView: WebSocket broadcast error: {str(e)}", exc_info=True)

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success'})
            
        return redirect('provider_conversation_detail', pk=self.object.pk)


class ProviderStartConversationView(ProviderRequiredMixin, View):
    """Permet au prestataire de démarrer/rejoindre une conversation avec un client"""
    
    def get(self, request, *args, **kwargs):
        client_id = kwargs.get('client_id')
        request_id = kwargs.get('request_id')
        
        client = get_object_or_404(User, id=client_id)
        service_request = get_object_or_404(ServiceRequest, id=request_id)
        
        # Vérifier si la conversation existe déjà
        conversation, created = Conversation.objects.get_or_create(
            client=client,
            provider=request.user,
            service_request=service_request
        )
        
        return redirect('provider_conversation_detail', pk=conversation.pk)


class ProviderDeliveryCreateView(ProviderRequiredMixin, CreateView):
    """
    Formulaire permettant au prestataire de soumettre son travail final ou intermédiaire.
    Le client est immédiatement notifié pour valider le rendu.
    """
    model = Delivery
    form_class = DeliveryForm
    template_name = 'services/provider/delivery_form.html'

    def dispatch(self, request, *args, **kwargs):
        request_id = self.kwargs.get('request_id')
        service_request = get_object_or_404(
            ServiceRequest, id=request_id, proposals__provider=self.request.user, proposals__status='accepted'
        )
        if service_request.status == 'terminee':
            messages.error(request, 'Cette mission est déjà terminée, vous ne pouvez plus soumettre de livraison.')
            return redirect('provider_dashboard')
        elif service_request.payment_status != 'escrow':
            messages.error(request, 'Le client doit sécuriser les fonds en séquestre avant que vous ne puissiez déposer une livraison.')
            return redirect('provider_dashboard')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        # On vérifie que le prestataire a bien une proposition acceptée pour cette mission
        context['service_request'] = get_object_or_404(
            ServiceRequest, id=request_id, proposals__provider=self.request.user, proposals__status='accepted'
        )
        return context

    def form_valid(self, form):
        request_id = self.kwargs.get('request_id')
        service_request = get_object_or_404(ServiceRequest, id=request_id)
        
        form.instance.provider = self.request.user
        form.instance.service_request = service_request
        
        response = super().form_valid(form)
        
        # Notification temps-réel au client
        Notification.objects.create(
            user=service_request.client,
            type=Notification.NotificationType.DELIVERY_SUBMITTED,
            title='Nouvelle livraison reçue',
            message=f'{self.request.user.username} a déposé une livraison pour "{service_request.title}"',
            link=reverse('client_request_deliveries', kwargs={'request_id': service_request.id})
        )
        
        messages.success(self.request, 'Livraison déposée avec succès !')
        return response

    def get_success_url(self):
        return reverse('provider_dashboard')



class ProviderClientReviewCreateView(ProviderRequiredMixin, CreateView):
    """Évaluer un client"""
    model = ClientReview
    form_class = ClientReviewForm
    template_name = 'services/provider/client_review_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        context['service_request'] = get_object_or_404(
            ServiceRequest, id=request_id, proposals__provider=self.request.user, status='terminee'
        )
        return context

    def form_valid(self, form):
        request_id = self.kwargs.get('request_id')
        service_request = get_object_or_404(ServiceRequest, id=request_id)
        
        if ClientReview.objects.filter(service_request=service_request).exists():
            messages.error(self.request, 'Vous avez déjà évalué ce client.')
            return redirect('provider_dashboard')

        form.instance.provider = self.request.user
        form.instance.client = service_request.client
        form.instance.service_request = service_request
        
        response = super().form_valid(form)
        
        # Notification au client
        Notification.objects.create(
            user=service_request.client,
            type=Notification.NotificationType.CLIENT_REVIEWED,
            title='Vous avez reçu une évaluation',
            message=f'Le prestataire {self.request.user.username} vous a laissé un avis.',
            link=reverse('client_reviews')
        )
        
        messages.success(self.request, 'Merci pour votre évaluation !')
        return response

    def get_success_url(self):
        return reverse('provider_dashboard')

class ProviderReviewReplyView(ProviderRequiredMixin, UpdateView):
    """
    Système de droit de réponse : Permet à un prestataire de répondre à un avis laissé par un client.
    Favorise la transparence et le dialogue en cas de litige ou pour remercier le client.
    """
    model = Review
    form_class = ReviewReplyForm
    template_name = 'services/provider/review_reply_form.html'
    success_url = reverse_lazy('provider_reviews')

    def get_queryset(self):
        # Sécurité : Un prestataire ne peut répondre qu'aux avis qu'il a reçus
        return Review.objects.filter(provider=self.request.user)

    def form_valid(self, form):
        # Enregistre l'horodatage de la réponse
        form.instance.reply_at = timezone.now()
        messages.success(self.request, 'Votre réponse a été publiée.')
        return super().form_valid(form)
class ProviderEarningsAnalyticsAPIView(ProviderRequiredMixin, View):
    """API endpoint pour les revenus du prestataire"""
    def get(self, request, *args, **kwargs):
        from .utils_analytics import get_provider_earnings_analytics
        months = int(request.GET.get('months', 12))
        data = get_provider_earnings_analytics(request.user, months)
        return JsonResponse(data)


class ProviderDeliveryListView(ProviderRequiredMixin, ListView):
    """Liste de tous les livrables déposés par le prestataire connecté."""
    model = Delivery
    template_name = 'services/provider/delivery_list.html'
    context_object_name = 'deliveries'
    paginate_by = 20

    def get_queryset(self):
        return Delivery.objects.filter(provider=self.request.user).select_related(
            'service_request', 'service_request__client'
        ).order_by('-created_at')



class ProviderWithdrawalCreateView(ProviderRequiredMixin, CreateView):
    """Permet au prestataire de demander un retrait de ses fonds disponibles."""
    from .models import WithdrawalRequest
    model = WithdrawalRequest
    from .forms import WithdrawalRequestForm
    form_class = WithdrawalRequestForm
    template_name = 'services/provider/withdrawal_form.html'
    success_url = reverse_lazy('provider_transaction_history')

    def form_valid(self, form):
        from .models import ActivityLog, Notification, WithdrawalRequest, PlatformConfig
        from django.contrib import messages
        from django.utils import timezone
        
        wallet = self.request.user.wallet
        amount = form.cleaned_data['amount']

        if amount > wallet.balance:
            messages.error(self.request, "Fonds insuffisants pour ce retrait.")
            return self.form_invalid(form)

        # Déduire du solde
        wallet.balance -= amount
        wallet.save()

        form.instance.provider = self.request.user
        
        # Mode hybride : traitement automatique complet si < seuil configurable
        # (PlatformConfig) : statut TRAITÉE + transaction de suivi, sans admin.
        if amount < PlatformConfig.get_withdrawal_auto_approval_threshold():
            form.instance.status = WithdrawalRequest.Status.AUTO_APPROVED
            form.instance.is_auto_approved = True
            form.instance.processed_at = timezone.now()
            msg = f"Votre retrait de {amount} FCFA a été approuvé et traité automatiquement."
            action_log = "Retrait auto-approuvé"
        else:
            form.instance.status = WithdrawalRequest.Status.PENDING
            msg = f"Votre demande de retrait de {amount} FCFA est en attente d'approbation par l'administrateur."
            action_log = "Demande de retrait"
        
        ActivityLog.objects.create(
            user=self.request.user,
            action=action_log,
            description=f"A demandé un retrait de {amount} FCFA via {form.instance.get_payment_method_display()}."
        )

        Notification.objects.create(
            user=self.request.user,
            type=Notification.NotificationType.PAYMENT_RECEIVED,
            title="Demande de retrait enregistrée",
            message=msg,
            link=reverse('provider_transaction_history')
        )
        
        messages.success(self.request, msg)
        response = super().form_valid(form)
        # Une fois la demande persistée (id connu) : statut TRAITÉE + transaction
        # de suivi automatiques — aucun passage par l'admin pour un retrait sous seuil.
        form.instance.apply_auto_processing()
        return response


class ProviderTransactionHistoryView(ProviderRequiredMixin, TemplateView):
    """Affiche l'historique des transactions (paiements et retraits) du prestataire."""
    template_name = 'services/provider/transaction_history.html'

    def get_context_data(self, **kwargs):
        from .models import Transaction, WithdrawalRequest
        context = super().get_context_data(**kwargs)
        
        withdrawals = WithdrawalRequest.objects.filter(provider=self.request.user).order_by('-created_at')
        provider_requests_ids = self.request.user.proposals.filter(status='accepted').values_list('service_request_id', flat=True)
        transactions = Transaction.objects.filter(service_request_id__in=provider_requests_ids).order_by('-created_at')
        
        context['withdrawals'] = withdrawals
        context['transactions'] = transactions
        context['wallet'] = self.request.user.wallet
        return context
