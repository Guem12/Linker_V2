"""
Module regroupant les Vues (Views) générales et transversales de la plateforme.

Ce fichier gère les fonctionnalités communes à tous les utilisateurs (Authentification,
Inscription, Redirection au tableau de bord, Édition de profil, Légal).

NOTE:
- Les vues spécifiques aux Clients sont dans `client_views.py`.
- Les vues spécifiques aux Prestataires sont dans `provider_views.py`.
- Les vues spécifiques aux Administrateurs sont dans `admin_views.py`.
- Les vues de paiement sont dans `payment_views.py`.
"""
from django.contrib import messages
from django.shortcuts import redirect, get_object_or_404
from django.utils import timezone
from django.urls import reverse_lazy, reverse
from django.views.generic import TemplateView, CreateView, ListView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView
from django.contrib.auth import login
from django.contrib.auth.forms import AuthenticationForm
from datetime import timedelta


from .models import (
    ServiceRequest, Proposal, SubscriptionPlan, Subscription,
    Favorite, ensure_default_subscription_plans, get_free_plan,
    YEARLY_DISCOUNT_RATE, YEARLY_DURATION_DAYS,
)
from accounts.models import User, ProviderProfile, ClientProfile
from accounts.forms import CustomUserCreationForm, ProfileForm, UserUpdateForm, ClientProfileForm
from django.views import View
from django.views.generic import RedirectView
# AI services removed for pure SaaS version

class DashboardRedirectView(LoginRequiredMixin, RedirectView):
    """
    Redirige l'utilisateur vers le tableau de bord approprié selon son rôle.
    """
    permanent = False
    query_string = True

    def get_redirect_url(self, *args, **kwargs):
        user = self.request.user
        if user.is_superuser:
            return reverse_lazy('admin_dashboard')
        elif user.role == 'CLIENT':
            return reverse_lazy('client_dashboard')
        elif user.role == 'PRESTATAIRE':
            return reverse_lazy('provider_dashboard')
        return reverse_lazy('home')

class SwitchRoleView(LoginRequiredMixin, View):
    """
    Permet à l'utilisateur de basculer entre le Mode Client et le Mode Prestataire.
    """
    def get(self, request, *args, **kwargs):
        new_role = request.GET.get('role')
        if new_role in ['CLIENT', 'PRESTATAIRE']:
            # Sécurité : Un client pur (sans profil prestataire) n'est pas autorisé à basculer
            if not hasattr(request.user, 'providerprofile'):
                messages.error(request, "Accès refusé. Seuls les prestataires peuvent basculer de mode.")
                return redirect('client_dashboard')

            # Sécurité : Un prestataire ne peut pas basculer en compte client
            if new_role == 'CLIENT':
                messages.error(request, "Un compte prestataire ne peut pas être basculé en compte client.")
                return redirect('provider_dashboard')

            request.user.role = new_role
            request.user.save()
            messages.success(request, f"Vous êtes passé en Mode {new_role.capitalize()}.")
            if new_role == 'CLIENT':
                return redirect('client_dashboard')
            elif new_role == 'PRESTATAIRE':
                return redirect('provider_dashboard')
        return redirect('dashboard')

class SignupView(CreateView):
    """
    Gère l'inscription des nouveaux utilisateurs.
    Redirige les utilisateurs déjà connectés vers le dashboard.
    """
    form_class = CustomUserCreationForm
    template_name = 'registration/signup.html'
    success_url = reverse_lazy('dashboard')

    def get(self, request, *args, **kwargs):
        plan_id = request.GET.get('plan')
        if plan_id:
            request.session['selected_plan_id'] = plan_id
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['role_from_get'] = self.request.GET.get('role', '')
        context['role_from_post'] = self.request.POST.get('role', '')
        return context

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect('dashboard')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        messages.success(self.request, f"Bienvenue {self.object.username} ! Votre compte a été créé avec succès.")

        # Plan éventuellement choisi avant l'inscription (via ?plan=ID sur la page de tarifs).
        # Le plan est stocké en session par le GET, mais on retombe sur le paramètre d'URL
        # si la session a été perdue ou si le formulaire est soumis directement.
        plan_id = self.request.session.pop('selected_plan_id', None) or self.request.GET.get('plan')
        selected_plan = None
        if plan_id:
            selected_plan = SubscriptionPlan.objects.filter(id=plan_id).first()

        # Inscription avec une formule payante (Premium / Business) : on envoie
        # l'utilisateur vers la page d'abonnement pour finaliser le paiement.
        # Aucun abonnement Gratuit n'est créé dans ce cas.
        if selected_plan and selected_plan.price_fcfa > 0:
            return redirect(f"{reverse('subscription_upgrade')}?auto_plan={selected_plan.id}")

        # Par défaut : abonnement Gratuit actif (client ou prestataire),
        # sauf si l'utilisateur s'inscrit via une formule payante.
        self._assign_default_free_plan(self.object)
        return response

    def _assign_default_free_plan(self, user):
        """
        Attribue automatiquement l'abonnement Gratuit actif à un nouveau compte,
        quel que soit son rôle (CLIENT ou PRESTATAIRE).
        """
        ensure_default_subscription_plans()
        # Plan gratuit canonique (recherche par nom, jamais price_fcfa=0 seul :
        # plusieurs plans à 0 FCFA rendaient cette recherche ambiguë).
        free_plan = get_free_plan(create=False)
        if free_plan is None:
            return
        if Subscription.objects.filter(
            user=user, is_active=True, end_date__gt=timezone.now()
        ).exists():
            return
        Subscription.objects.create(
            user=user,
            plan=free_plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=free_plan.duration_days or 30),
            is_active=True,
        )

class HomeView(TemplateView):
    template_name = 'home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from django.core.cache import cache
        from .models import SubscriptionPlan, Region

        def _load_home_data():
            ensure_default_subscription_plans()
            regions = list(Region.objects.all())  # Toutes les régions (sélecteur de recherche + section "Régions")
            return {
                'plans': list(SubscriptionPlan.objects.all().order_by('price_fcfa')),
                'regions': regions,
                # « Experts inscrits » = comptes prestataires actifs (profil complété ou non)
                'total_providers': User.objects.filter(role=User.Role.PRESTATAIRE, is_active=True).count(),
            }

        # Performances : page publique très sollicitée — contexte mis en cache
        # 5 minutes (les données n'ont pas besoin d'être temps réel).
        data = cache.get_or_set('home_context', _load_home_data, 300)
        context['plans'] = data['plans']
        context['regions'] = data['regions']
        context['regions_preview'] = data['regions'][:12]
        context['total_providers'] = data['total_providers']
        return context

class TermsView(TemplateView):
    template_name = 'terms.html'

class PrivacyView(TemplateView):
    template_name = 'privacy.html'



class ProfileUpdateView(LoginRequiredMixin, TemplateView):
    """
    Gère la mise à jour des profils utilisateurs.
    """
    template_name = 'accounts/profile_form.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context['u_form'] = UserUpdateForm(instance=user)
        
        if user.role == 'PRESTATAIRE':
            profile, created = ProviderProfile.objects.get_or_create(user=user)
            context['p_form'] = ProfileForm(instance=profile)
        elif user.role == 'CLIENT':
            profile, created = ClientProfile.objects.get_or_create(user=user)
            context['c_form'] = ClientProfileForm(instance=profile)
        
        return context

    def post(self, request, *args, **kwargs):
        try:
            from botocore.exceptions import ClientError as S3ClientError
        except ImportError:
            # Environnement local sans botocore (stockage fichier local) :
            # aucun ClientError S3 ne peut être déclenché, on n'attrape rien.
            S3ClientError = ()
        u_form = UserUpdateForm(request.POST, request.FILES, instance=request.user)
        context = self.get_context_data()

        if request.user.role == 'PRESTATAIRE':
            profile_obj, created = ProviderProfile.objects.get_or_create(user=request.user)
            p_form = ProfileForm(request.POST, request.FILES, instance=profile_obj)

            if u_form.is_valid() and p_form.is_valid():
                user = u_form.save(commit=False)
                profile = p_form.save(commit=False)

                user.country = 'Mali'
                if profile.quartier:
                    user.city = 'Bamako'
                elif profile.region_obj:
                    user.city = ''

                try:
                    user.save()
                    p_form.save(commit=True)
                    messages.success(request, "Votre profil prestataire a ete mis a jour !")
                    return redirect('profile_edit')
                except S3ClientError as exc:
                    op = getattr(exc, 'operation_name', 'Upload')
                    messages.error(
                        request,
                        "Erreur lors de l'upload de la photo ({}). "
                        "Les autres informations ont ete sauvegardees.".format(op)
                    )
                    # Sauvegarder sans le fichier problematique
                    if 'avatar' in u_form.changed_data:
                        u_form.instance.avatar = request.user.avatar
                    user_no_file = u_form.save(commit=False)
                    user_no_file.avatar = request.user.avatar
                    user_no_file.save(update_fields=[
                        f for f in u_form.changed_data if f != 'avatar'
                    ] or ['email'])
            else:
                messages.error(request, "Une erreur est survenue. Verifiez les champs.")
                context['u_form'] = u_form
                context['p_form'] = p_form

        elif request.user.role == 'CLIENT':
            profile_obj, created = ClientProfile.objects.get_or_create(user=request.user)
            c_form = ClientProfileForm(request.POST, request.FILES, instance=profile_obj)

            if u_form.is_valid() and c_form.is_valid():
                user = u_form.save(commit=False)
                profile = c_form.save(commit=False)

                user.country = 'Mali'
                if profile.quartier:
                    user.city = 'Bamako'
                elif profile.region_obj:
                    user.city = ''

                try:
                    user.save()
                    c_form.save(commit=True)
                    messages.success(request, "Votre profil client a ete mis a jour !")
                    return redirect('profile_edit')
                except S3ClientError as exc:
                    op = getattr(exc, 'operation_name', 'Upload')
                    messages.error(request,
                        "Erreur lors de l'upload de la photo ({}). "
                        "Reessayez.".format(op)
                    )
            else:
                messages.error(request, "Une erreur est survenue. Verifiez les champs.")
                context['u_form'] = u_form
                context['c_form'] = c_form

        else:
            if u_form.is_valid():
                try:
                    u_form.save()
                    messages.success(request, "Votre profil a ete mis a jour !")
                    return redirect('profile_edit')
                except S3ClientError as exc:
                    op = getattr(exc, 'operation_name', 'Upload')
                    messages.error(request, "Erreur upload photo ({}). Reessayez.".format(op))
            else:
                messages.error(request, "Une erreur est survenue. Verifiez les champs.")
                context['u_form'] = u_form

        return self.render_to_response(context)

class CustomAuthForm(AuthenticationForm):
    error_messages = {
        'invalid_login': "Oups ! Ces identifiants ne correspondent à aucun compte. Veuillez vérifier votre saisie.",
        'inactive': "Ce compte n'est pas actif.",
    }

class LinkerLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = CustomAuthForm
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse_lazy('dashboard')
    
    def form_valid(self, form):
        user = form.get_user()
        if user.is_superuser or user.role == 'ADMIN':
            form.add_error(None, "Adresse e-mail ou mot de passe incorrect.")
            return self.form_invalid(form)

        remember_me = self.request.POST.get('remember_me')
        if not remember_me:
            self.request.session.set_expiry(0)
            self.request.session.modified = True
        return super().form_valid(form)


class ToggleFavoriteView(LoginRequiredMixin, View):
    """Bascule l'état de favori pour un prestataire ou un projet"""
    def post(self, request, *args, **kwargs):
        provider_id = request.POST.get('provider_id')
        project_id = request.POST.get('project_id')
        
        provider = get_object_or_404(ProviderProfile, id=provider_id) if provider_id else None
        project = get_object_or_404(ServiceRequest, id=project_id) if project_id else None
        
        favorite, created = Favorite.objects.get_or_create(
            user=request.user,
            provider=provider,
            project=project
        )
        
        if not created:
            favorite.delete()
            action = 'removed'
        else:
            action = 'added'
            
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            from django.http import JsonResponse
            return JsonResponse({'status': 'success', 'action': action})
            
        messages.success(request, "Favoris mis à jour !")
        return redirect(request.META.get('HTTP_REFERER', 'dashboard'))

class FavoriteListView(LoginRequiredMixin, ListView):
    """Affiche la liste des favoris de l'utilisateur"""
    template_name = 'services/favorites.html'
    context_object_name = 'favorites'
    
    def get_queryset(self):
        return Favorite.objects.filter(user=self.request.user).order_by('-created_at')

class SubscriptionPlanListView(LoginRequiredMixin, ListView):
    """Affiche les plans d'abonnement disponibles pour mise à niveau"""
    model = SubscriptionPlan
    template_name = 'services/subscription_upgrade.html'
    context_object_name = 'plans'

    def get_queryset(self):
        ensure_default_subscription_plans()
        return SubscriptionPlan.objects.all().order_by('price_fcfa')
    
    def get_context_data(self, **kwargs):
        # Existing context code
        context = super().get_context_data(**kwargs)
        from .models import Subscription, ServiceRequest
        from django.utils import timezone
        
        # Determine selected plan if provided via query parameter
        selected_plan = None
        plan_id = self.request.GET.get('plan_id')
        if plan_id:
            try:
                selected_plan = SubscriptionPlan.objects.get(id=plan_id)
            except SubscriptionPlan.DoesNotExist:
                selected_plan = None
        context['selected_plan'] = selected_plan
        
        current_sub = Subscription.objects.filter(
            user=self.request.user, 
            is_active=True,
            end_date__gt=timezone.now()
        ).select_related('plan').first()
        context['current_subscription'] = current_sub
        
        # Constantes de l'offre annuelle (remise) pour le modal de paiement :
        # le calcul JS doit rester identique au calcul serveur du POST.
        context['yearly_discount_rate'] = YEARLY_DISCOUNT_RATE
        context['yearly_discount_percent'] = round((1 - YEARLY_DISCOUNT_RATE) * 100)

        # Calculate quota usage as before
        first_day = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if self.request.user.role == 'CLIENT':
            used = ServiceRequest.objects.filter(client=self.request.user, created_at__gte=first_day).count()
            total = current_sub.plan.max_requests_per_month if current_sub else 3
            quota_name = "Missions publiées"
        else:
            used = Proposal.objects.filter(provider=self.request.user, created_at__gte=first_day).count()
            total = current_sub.plan.max_proposals_per_month if current_sub else 5
            quota_name = "Candidatures envoyées"
            
        context['quota_usage'] = {
            'used': used,
            'total': total,
            'is_unlimited': total == -1,
            'percentage': min(100, (used / total * 100)) if total > 0 else 0,
            'name': quota_name
        }
        return context

    def post(self, request, *args, **kwargs):
        from .models import Subscription, SubscriptionPlan
        import datetime
        from django.contrib import messages
        from django.shortcuts import redirect
        
        plan_id = request.POST.get('plan_id')
        billing_cycle = request.POST.get('billing_cycle', 'monthly')
        payment_method = request.POST.get('payment_method', 'orange_money')
        
        try:
            plan = SubscriptionPlan.objects.get(id=plan_id)
        except SubscriptionPlan.DoesNotExist:
            messages.error(request, "Le plan sélectionné est invalide.")
            return redirect('subscription_upgrade')
            
        # Désactiver les anciens abonnements actifs
        Subscription.objects.filter(user=request.user, is_active=True).update(is_active=False)

        # Variante annuelle (« <Plan> Annuel ») : le cycle annuel est imposé,
        # le prix affiché est déjà remisé — jamais de remise ni de ×12 en plus.
        if plan.is_yearly:
            billing_cycle = 'yearly'

        # Calculer la durée
        duration = YEARLY_DURATION_DAYS if billing_cycle == 'yearly' else plan.duration_days
            
        end_date = timezone.now() + datetime.timedelta(days=duration)
        
        # Créer le nouvel abonnement (Auto-activé pour le mode PFE)
        subscription = Subscription.objects.create(
            user=request.user,
            plan=plan,
            start_date=timezone.now(),
            end_date=end_date,
            is_active=True  # Activé instantanément
        )
        
        # Générer une transaction pour la traçabilité
        from .models import Transaction
        import uuid
        
        # Calculer le prix final
        base_price = plan.price_fcfa
        if plan.is_yearly:
            # Variante annuelle déjà remisée : prix unique, sans recalcul.
            final_price = base_price
        elif billing_cycle == 'yearly':
            # 12 mois avec la remise annuelle (ex. 5 000 → 48 000 FCFA/an).
            final_price = int(base_price * 12 * YEARLY_DISCOUNT_RATE)
        else:
            final_price = base_price
        
        if final_price > 0:
            Transaction.objects.create(
                user=request.user,
                amount=final_price,
                transaction_type=Transaction.Type.SUBSCRIPTION,
                status=Transaction.Status.SUCCESS,
                payment_id=f"SIMULATED_{uuid.uuid4().hex[:8].upper()}",
                subscription_ref=subscription
            )
            # Créditer le wallet plateforme (100% = pas de commission sur abonnement)
            from .models import PlatformWallet
            platform_wallet = PlatformWallet.get_wallet()
            platform_wallet.balance += final_price
            platform_wallet.total_earned += final_price
            platform_wallet.save(update_fields=['balance', 'total_earned'])
        
        method_names = {
            'orange_money': 'Orange Money',
            'moov_money': 'Moov Money',
            'mtn_momo': 'MTN MoMo',
            'wave': 'Wave',
            'free_money': 'Free Money',
            'card': 'Carte Bancaire'
        }
        method_name = method_names.get(payment_method, payment_method)
        
        if final_price > 0:
            messages.success(request, f"🎉 Paiement simulé avec succès ! Votre abonnement '{plan.name}' (via {method_name}) est maintenant actif.")
        else:
            messages.success(request, f"🎉 Votre abonnement '{plan.name}' est maintenant actif !")
        return redirect('dashboard')



class PublicSubscriptionPlanListView(ListView):
    """Affiche publiquement les plans d'abonnement disponibles pour les utilisateurs non connectés et visiteurs"""
    model = SubscriptionPlan
    template_name = 'services/public_plans.html'
    context_object_name = 'plans'

    def get_queryset(self):
        ensure_default_subscription_plans()
        return SubscriptionPlan.objects.all().order_by('price_fcfa')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import Subscription

        if self.request.user.is_authenticated:
            current_sub = Subscription.objects.filter(
                user=self.request.user, 
                is_active=True,
                end_date__gt=timezone.now()
            ).select_related('plan').first()
            context['current_subscription'] = current_sub
        return context

