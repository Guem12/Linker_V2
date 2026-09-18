from django.http import HttpResponseRedirect, FileResponse
from services.filters import ProviderFilter
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from .mixins import ClientRequiredMixin
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView, View
from django.urls import reverse_lazy, reverse
import logging
from django.contrib import messages
from django.db.models import Q, Avg, Count, Sum, F, Prefetch, OuterRef, Subquery
from django.utils import timezone
from django.http import JsonResponse
from .models import (
    ServiceRequest, Proposal, Delivery, IssueReport, 
    Conversation, Message, Notification, 
    Category, Review, ServiceOffer, PortfolioItem, ClientReview, Subscription, Wallet,
    Transaction, PartialPaymentProposal, Dispute,
)
from accounts.models import Education
from .forms import (
    IssueReportForm, ServiceRequestForm, MessageForm, ReviewForm,
    VerificationRequestForm
)
from .utils import update_provider_stats, get_completion_rate_stats
from .email_service import send_email_task_safely
from accounts.models import User, ProviderProfile

logger = logging.getLogger(__name__)


class ClientDashboardView(ClientRequiredMixin, TemplateView):
    """
    Vue principale de l'espace client.
    Génère une vue d'ensemble des activités : missions, dépenses, messages et réputation.
    """
    template_name = 'services/client/dashboard.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        
        # Statistiques générales
        # Optimisation : Agrégation groupée (1 seule requête au lieu de 6),
        # incluant le comptage du mois utilisé pour le quota (req. 5 évitée).
        first_day = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        stats = ServiceRequest.objects.filter(client=user).aggregate(
            total=Count('id'),
            completed=Count('id', filter=Q(status='terminee')),
            active=Count('id', filter=Q(status='en_cours')),
            pending=Count('id', filter=Q(status='ouverte')),
            cancelled=Count('id', filter=Q(status='annulee')),
            spent=Sum('budget_fcfa', filter=Q(status='terminee')),
            this_month=Count('id', filter=Q(created_at__gte=first_day)),
        )
        total_requests = stats['total']
        completed_requests = stats['completed']
        active_requests = stats['active']
        pending_requests = stats['pending']
        cancelled_requests = stats['cancelled']
        total_spent = stats['spent'] or 0
        
        # Même clé de cache que le context processor user_notifications (30 s) :
        # évite un 2e COUNT identique sur chaque affichage du dashboard.
        from django.core.cache import cache
        notif_cache_key = f'notif_count_{user.id}'
        unread_notifications = cache.get(notif_cache_key)
        if unread_notifications is None:
            unread_notifications = Notification.objects.filter(user=user, is_read=False).count()
            cache.set(notif_cache_key, unread_notifications, 30)
        
        # 4. Quotas d'Abonnement (une seule requête, réutilisée pour le gestionnaire de compte)
        active_sub = Subscription.objects.filter(
            user=user, is_active=True, end_date__gt=timezone.now()
        ).select_related('plan').order_by('-start_date').first()
        max_requests = active_sub.plan.max_requests_per_month if active_sub else 3
        
        request_count = stats['this_month'] or 0
        
        context['quota_requests'] = {
            'used': request_count,
            'total': max_requests,
            'percentage': min(100, (request_count / max_requests * 100)) if max_requests > 0 else 0,
            'is_unlimited': max_requests == -1
        }

        # Projets Actifs : uniquement les missions ouvertes ou en cours (les missions
        # terminées/annulées/archivées basculent automatiquement dans l'Historique),
        # limitées aux 3 plus récentes.
        recent_requests = ServiceRequest.objects.filter(
            client=user,
            status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.IN_PROGRESS]
        ).select_related('category').order_by('-created_at')[:3]
        
        # Conversations actives (chat) ordonnées par date de dernier message
        active_conversations = Conversation.objects.filter(
            client=user,
            is_active=True
        ).select_related('provider', 'service_request').order_by('-updated_at')[:5]
        
        # Recommandations IA (top 5) - SUPPRIMÉ
        ia_recommendations = []
        
        # Taux de complétion : terminées / (terminées + annulées)
        closed_requests = completed_requests + cancelled_requests
        completion_percentage = (completed_requests / closed_requests * 100) if closed_requests > 0 else 0
        
        # Avis reçus par le client : une SEULE agrégation couvre la moyenne,
        # le total public et le comptage des avis cachés (Blind Review).
        review_stats = ClientReview.objects.filter(client=user).aggregate(
            avg_rating=Avg('rating', filter=Q(is_public=True)),
            total_public=Count('id', filter=Q(is_public=True)),
            hidden=Count('id', filter=Q(is_public=False)),
        )
        context['avg_rating'] = round(review_stats['avg_rating'] or 0.0, 1)
        context['total_reviews_count'] = review_stats['total_public'] or 0
        context['hidden_reviews_count'] = review_stats['hidden'] or 0
        context['recent_reviews'] = ClientReview.objects.filter(
            client=user, is_public=True
        ).select_related('provider').order_by('-created_at')[:2]

        # Vérification du profil (badge validé par l'admin)
        from .models import VerificationRequest
        from .utils import compute_verification_eligibility
        context['verification_request'] = user.verification_requests.select_related('reviewed_by').first()
        context['verification_eligibility'] = compute_verification_eligibility(user)

        # ── Actions en attente ──
        pending_actions = []
        
        # Missions ouvertes sans proposition
        open_no_proposals = ServiceRequest.objects.filter(
            client=user,
            status='ouverte'
        ).annotate(proposal_count=Count('proposals')).filter(
            proposal_count=0
        ).order_by('-created_at')[:3]
        for req in open_no_proposals:
            pending_actions.append({
                'icon': 'fa-inbox',
                'label': f"Aucune proposition pour « {(req.title[:27] + '...') if len(req.title) > 30 else req.title} »",
                'url': reverse('client_proposals', args=[req.id]),
                'color': '#f59e0b',
                'type': 'warning'
            })
        
        # Avis à laisser (missions terminées sans review)
        reviewed_ids = ClientReview.objects.filter(
            client=user
        ).values_list('service_request_id', flat=True)
        to_review = ServiceRequest.objects.filter(
            client=user,
            status='terminee'
        ).exclude(id__in=reviewed_ids).order_by('-created_at')[:3]
        for req in to_review:
            pending_actions.append({
                'icon': 'fa-star',
                'label': f"Laisser un avis pour « {(req.title[:27] + '...') if len(req.title) > 30 else req.title} »",
                'url': reverse('client_review_create', args=[req.id]),
                'color': '#3b82f6',
                'type': 'success'
            })
        
        context.update({
            'total_requests': total_requests,
            'completed_requests': completed_requests,
            'active_requests': active_requests,
            'pending_requests': pending_requests,
            'cancelled_requests': cancelled_requests,
            'total_spent': total_spent,
            'unread_notifications': unread_notifications,
            'recent_requests': recent_requests,
            'active_conversations': active_conversations,
            'ia_recommendations': ia_recommendations,
            'completion_percentage': completion_percentage,
            'pending_actions': pending_actions,
        })

        return context


class ClientDashboardStatsAPIView(ClientRequiredMixin, View):
    """API endpoint pour rafraîchir les stats du dashboard en AJAX."""
    def get(self, request, *args, **kwargs):
        user = request.user
        stats = ServiceRequest.objects.filter(client=user).aggregate(
            total=Count('id'),
            completed=Count('id', filter=Q(status='terminee')),
            active=Count('id', filter=Q(status='en_cours')),
            cancelled=Count('id', filter=Q(status='annulee')),
        )
        total = stats['total'] or 0
        completed = stats['completed'] or 0
        cancelled = stats['cancelled'] or 0
        closed = completed + cancelled
        completion_pct = (completed / closed * 100) if closed > 0 else 0
        
        # Pending actions count
        open_no_proposals = ServiceRequest.objects.filter(
            client=user, status='ouverte'
        ).annotate(proposal_count=Count('proposals')).filter(proposal_count=0).count()
        reviewed_ids = ClientReview.objects.filter(client=user).values_list('service_request_id', flat=True)
        to_review = ServiceRequest.objects.filter(
            client=user, status='terminee'
        ).exclude(id__in=reviewed_ids).count()
        pending_actions_count = open_no_proposals + to_review
        
        return JsonResponse({
            'total_requests': total,
            'completed_requests': completed,
            'cancelled_requests': cancelled,
            'active_requests': stats['active'] or 0,
            'completion_percentage': round(completion_pct, 1),
            'pending_actions_count': pending_actions_count,
        })


class ClientVerificationRequestView(ClientRequiredMixin, View):
    """
    Demande de vérification du profil client : le client certifie l'exactitude
    de ses informations et la demande est examinée par un administrateur
    (file d'attente admin). Le badge n'est accordé qu'après approbation.
    """
    template_name = 'services/client/verification_request.html'

    def _render(self, request, form=None, extra=None):
        from .models import VerificationRequest
        from .utils import compute_verification_eligibility
        context = {
            'form': form or VerificationRequestForm(),
            'eligibility': compute_verification_eligibility(request.user),
            'history': request.user.verification_requests.all()[:5],
        }
        if extra:
            context.update(extra)
        return render(request, self.template_name, context)

    def get(self, request, *args, **kwargs):
        from .models import VerificationRequest
        if request.user.is_verified_profile:
            messages.info(request, 'Votre profil est déjà vérifié : le badge est actif.')
            return redirect('client_dashboard')
        pending = request.user.verification_requests.filter(status=VerificationRequest.Status.PENDING).first()
        if pending:
            messages.info(request, 'Une demande de vérification est déjà en attente de revue.')
            return redirect('client_dashboard')
        return self._render(request)

    def post(self, request, *args, **kwargs):
        from .models import VerificationRequest, ActivityLog
        from .utils import compute_verification_eligibility

        if request.user.is_verified_profile:
            messages.info(request, 'Votre profil est déjà vérifié : le badge est actif.')
            return redirect('client_dashboard')

        pending = request.user.verification_requests.filter(status=VerificationRequest.Status.PENDING).first()
        if pending:
            messages.error(request, 'Vous avez déjà une demande en attente de revue.')
            return redirect('client_dashboard')

        form = VerificationRequestForm(request.POST)
        if not form.is_valid():
            messages.error(request, 'Veuillez cocher la case de certification pour envoyer votre demande.')
            return redirect('client_verification_request')

        eligibility = compute_verification_eligibility(request.user)
        if not eligibility['eligible']:
            messages.error(
                request,
                'Votre profil ne remplit pas encore toutes les conditions de vérification '
                '(email vérifié, téléphone, photo de profil et pièce d\'identité).'
            )
            return redirect('client_verification_request')

        VerificationRequest.objects.create(
            user=request.user,
            document='',
            status=VerificationRequest.Status.PENDING,
            admin_comment='Demande de vérification client — revue admin requise.',
        )
        ActivityLog.objects.create(
            user=request.user,
            action='client_verification_request',
            description=f"{request.user.username} a demandé la vérification de son profil client (ID:{request.user.id})",
        )
        messages.success(
            request,
            'Votre demande de vérification a été envoyée. Un administrateur va l\'examiner sous peu.'
        )
        return redirect('client_dashboard')


class ClientRequestListView(ClientRequiredMixin, ListView):
    """
    Espace client : Affiche la liste de toutes les demandes de services publiées par l'utilisateur connecté.
    Utilise select_related et prefetch_related pour optimiser les performances des requêtes.
    """
    model = ServiceRequest
    template_name = 'services/client/request_list.html'
    context_object_name = 'requests'
    
    def get_queryset(self):
        # On filtre par utilisateur et on précharge les propositions pour éviter le problème N+1.
        # Seules les demandes ACTIVES (ouverte / en cours) apparaissent ici : les missions
        # terminées / annulées / archivées basculent automatiquement dans l'Historique.
        qs = ServiceRequest.objects.filter(
            client=self.request.user,
            status__in=[
                ServiceRequest.Status.OPEN,
                ServiceRequest.Status.IN_PROGRESS,
            ]
        ).select_related('category')\
            .prefetch_related('proposals')\
            .order_by('-created_at')
        status = self.request.GET.get('status')
        if status:
            qs = qs.filter(status=status)
        return qs


class ClientOngoingMissionsView(ClientRequiredMixin, ListView):
    """
    Espace client : Affiche la liste des missions en cours d'exécution.
    Permet au client de voir rapidement ses projets actifs et les prestataires assignés.
    """
    model = ServiceRequest
    template_name = 'services/client/ongoing_missions.html'
    context_object_name = 'requests'
    
    
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        # Performances : select_related + prefetch_related pour éviter les N+1
        # (proposition acceptée, litiges éventuels par mission).
        return ServiceRequest.objects.filter(
            client=self.request.user,
            status='en_cours'
        ).select_related('category').prefetch_related(
            Prefetch('proposals', queryset=Proposal.objects.filter(status='accepted').select_related('provider'), to_attr='accepted_proposal'),
            Prefetch('disputes', queryset=Dispute.objects.only('id', 'mission_id', 'status')),
        ).order_by('-updated_at')

class ClientRequestCreateView(ClientRequiredMixin, CreateView):
    """
    Permet à un client de créer un nouveau projet.
    Supporte le pré-remplissage via une offre de service (ServiceOffer).
    """
    model = ServiceRequest
    form_class = ServiceRequestForm
    template_name = 'services/request_form.html'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        from .utils import check_user_subscription_limits
        is_allowed, message = check_user_subscription_limits(request.user, 'requests')
        if not is_allowed:
            messages.warning(request, message)
            return HttpResponseRedirect(reverse('subscription_upgrade'))
            
        # Empêcher la commande en double d'une offre de service
        offer_id = request.GET.get('offer_id')
        if offer_id:
            existing = ServiceRequest.objects.filter(
                client=request.user,
                service_offer_id=offer_id,
                status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.IN_PROGRESS]
            ).first()
            if existing:
                messages.error(request, "Vous avez déjà une commande en cours pour ce service. Il n'est pas possible de le commander plusieurs fois simultanément.")
                return redirect('client_request_list')
                
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        offer_id = self.request.GET.get('offer_id')
        if offer_id:
            try:
                offer = ServiceOffer.objects.get(id=offer_id)
                initial.update({
                    'title': f"Commande : {offer.title}",
                    'description': f"Basé sur votre offre : {offer.title}\n\n{offer.description}",
                    'budget_fcfa': offer.price_fcfa,
                    'category': offer.category,
                })
            except ServiceOffer.DoesNotExist:
                pass
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .it_choices import IT_CATEGORIES
        context['it_categories'] = IT_CATEGORIES
        return context

    def get_success_url(self):
        return reverse_lazy('client_request_list')

    def form_valid(self, form):
        form.instance.client = self.request.user
        form.instance.status = ServiceRequest.Status.OPEN
        
        # Lier l'offre de service à la commande
        offer_id = self.request.GET.get('offer_id')
        if offer_id:
            try:
                form.instance.service_offer_id = offer_id
            except ValueError:
                pass
                
        response = super().form_valid(form)
        
        # Envoyer un email aux prestataires qualifiés
        try:
            from .email_service import send_new_request_email
            send_email_task_safely(send_new_request_email, form.instance.id)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Erreur d'envoi d'email : {e}")
        
        messages.success(self.request, 'Votre demande a été créée avec succès!')
        return response
        
    def form_invalid(self, form):
        logger.error("Validation du formulaire de demande échouée : %s", form.errors)
        return super().form_invalid(form)


class ClientRequestUpdateView(ClientRequiredMixin, UpdateView):
    """Modifier une demande"""
    model = ServiceRequest
    form_class = ServiceRequestForm
    template_name = 'services/request_form.html'
    success_url = reverse_lazy('client_request_list')
    
    def get_queryset(self):
        return ServiceRequest.objects.filter(client=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .it_choices import IT_CATEGORIES
        context['it_categories'] = IT_CATEGORIES
        return context

    def dispatch(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.status != ServiceRequest.Status.OPEN:
            messages.error(request, "Impossible de modifier une mission qui n'est plus ouverte (en cours ou terminée). Veuillez contacter le prestataire pour tout changement.")
            return redirect('client_request_list')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, 'Demande modifiée avec succès!')
        return super().form_valid(form)


class ClientRequestDeleteView(ClientRequiredMixin, DeleteView):
    """Supprimer une demande"""
    model = ServiceRequest
    template_name = 'services/client/request_confirm_delete.html'
    success_url = reverse_lazy('client_request_list')

    def get_queryset(self):
        return ServiceRequest.objects.filter(client=self.request.user)

    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Demande supprimée avec succès!')
        return super().delete(request, *args, **kwargs)


# Classes de recommandation supprimées


class ConversationListView(ClientRequiredMixin, ListView):
    """Liste des conversations du client"""
    model = Conversation
    template_name = 'services/client/conversation_list.html'
    context_object_name = 'conversations'

    def get_queryset(self):
        # Sous-requête pour récupérer le contenu du dernier message sans charger tous les messages
        last_message = Message.objects.filter(conversation=OuterRef('pk')).order_by('-created_at')
        
        return Conversation.objects.filter(
            client=self.request.user,
            is_active=True
        ).select_related('provider', 'service_request')\
         .annotate(last_message_content=Subquery(last_message.values('content')[:1]))\
         .order_by('-updated_at')


class ConversationDetailView(ClientRequiredMixin, DetailView):
    """
    Messagerie instantanée : Affiche le fil de discussion entre un client et un prestataire.
    Gère l'envoi de nouveaux messages et les notifications associées.
    """
    model = Conversation
    template_name = 'services/client/conversation_detail.html'
    context_object_name = 'conversation'

    def get_queryset(self):
        # Sécurité : Un client ne peut voir que ses propres conversations
        return Conversation.objects.filter(client=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Historique des messages trié par chronologie avec optimisation N+1 sur l'expéditeur
        context['chat_messages'] = self.object.messages.select_related('sender').all().order_by('created_at')
        context['form'] = MessageForm()
        
        # Marquer les messages reçus comme 'lus' dès l'ouverture de la page
        Message.objects.filter(
            conversation=self.object,
            is_read=False
        ).exclude(sender=self.request.user).update(is_read=True)
        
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
            return redirect('client_conversation_detail', pk=self.get_object().pk)
            
        # Modération du message : coordonnées de contact + contenus interdits
        # (même grille que les briefs).
        from .utils import message_moderation_error
        warning = message_moderation_error(request.POST.get('content', ''))
        if warning:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': warning}, status=403)
            messages.error(request, warning)
            return redirect('client_conversation_detail', pk=self.get_object().pk)

        # Traitement de l'envoi d'un message via formulaire
        conversation = self.get_object()
        form = MessageForm(request.POST, request.FILES)
        
        if form.is_valid():
            message = form.save(commit=False)
            message.conversation = conversation
            message.sender = request.user
            message.save()
            
            # Mise à jour de la conversation pour le tri par récence
            conversation.updated_at = timezone.now()
            conversation.save()
            
            # Notification du destinataire
            recipient = conversation.provider if request.user == conversation.client else conversation.client
            notif_link = reverse('provider_conversation_detail', kwargs={'pk': conversation.id}) if recipient.role == 'PRESTATAIRE' else reverse('client_conversation_detail', kwargs={'pk': conversation.id})
            
            Notification.objects.create(
                user=recipient,
                type=Notification.NotificationType.MESSAGE_RECEIVED,
                title='Nouveau message',
                message=f'{request.user.username} vous a envoyé un message',
                link=notif_link
            )

            # WebSocket Broadcast (pour les PJ envoyées via AJAX/HTTP)
            try:
                from channels.layers import get_channel_layer
                from asgiref.sync import async_to_sync
                channel_layer = get_channel_layer()
                async_to_sync(channel_layer.group_send)(
                    f'chat_{conversation.id}',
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
                logger.warning("Erreur broadcast WebSocket : %s", e)
            
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success'})
                
            messages.success(request, 'Message envoyé!')
        
        return redirect('client_conversation_detail', pk=conversation.pk)


class ChatMessagesAPIView(LoginRequiredMixin, View):
    """API pour récupérer les nouveaux messages d'une conversation"""
    
    def get(self, request, pk, *args, **kwargs):
        conversation = get_object_or_404(Conversation, id=pk)
        if request.user != conversation.client and request.user != conversation.provider:
            return JsonResponse({'status': 'error', 'message': 'Accès refusé'}, status=403)
            
        last_id = request.GET.get('last_id', 0)
        messages = conversation.messages.select_related('sender').filter(id__gt=last_id).order_by('created_at')
        
        # Marquer comme lu si le receveur consulte
        conversation.messages.filter(is_read=False).exclude(sender=request.user).update(is_read=True)
        
        data = []
        for msg in messages:
            data.append({
                'id': msg.id,
                'content': msg.content,
                'sender': msg.sender.username,
                'is_me': msg.sender == request.user,
                'time': msg.created_at.strftime('%H:%M'),
                'has_attachment': bool(msg.attachment),
                'attachment_url': msg.attachment.url if msg.attachment else None,
                'attachment_name': msg.attachment.name.split('/')[-1] if msg.attachment else None
            })
        return JsonResponse({'status': 'success', 'messages': data})


class StartConversationView(ClientRequiredMixin, View):
    """Démarrer une nouvelle conversation avec un prestataire"""
    
    def get(self, request, *args, **kwargs):
        from .utils import check_user_subscription_limits
        is_allowed, msg = check_user_subscription_limits(request.user, 'messaging')
        if not is_allowed:
            messages.error(request, msg)
            return redirect('client_dashboard')
            
        provider_id = kwargs.get('provider_id')
        request_id = kwargs.get('request_id')  # Optionnel
        
        logger.info(f"StartConversationView: Client {request.user.id} attempting to contact Provider {provider_id} (Request: {request_id})")
        
        try:
            provider = get_object_or_404(User, id=provider_id, role='PRESTATAIRE')

            # service_request est optionnel
            service_request = None
            if request_id:
                try:
                    service_request = ServiceRequest.objects.get(id=request_id, client=request.user)
                except ServiceRequest.DoesNotExist:
                    logger.warning(f"StartConversationView: Request {request_id} not found for client {request.user.id}, ignoring")
                    service_request = None

            # Créer ou récupérer la conversation
            conversation, created = Conversation.objects.get_or_create(
                client=request.user,
                provider=provider,
                service_request=service_request
            )
            
            if created:
                logger.info(f"StartConversationView: New conversation {conversation.id} created")
            else:
                logger.debug(f"StartConversationView: Existing conversation {conversation.id} retrieved")
                
            return redirect('client_conversation_detail', pk=conversation.pk)
            
        except Exception as e:
            logger.error(f"StartConversationView: Error starting conversation - {str(e)}", exc_info=True)
            messages.error(request, "Une erreur est survenue lors de l'ouverture de la conversation.")
            return redirect('client_dashboard')



class NotificationListView(LoginRequiredMixin, ListView):
    """Liste des notifications"""
    model = Notification
    template_name = 'services/client/notification_list.html'
    context_object_name = 'notifications'
    paginate_by = 50

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user).order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['unread_count'] = Notification.objects.filter(
            user=self.request.user,
            is_read=False
        ).count()
        return context


class MarkNotificationReadView(LoginRequiredMixin, View):
    """Marquer une notification comme lue"""
    
    def post(self, request, *args, **kwargs):
        notification_id = kwargs.get('notification_id')
        notification = get_object_or_404(Notification, id=notification_id, user=request.user)
        notification.is_read = True
        notification.save()
        
        return JsonResponse({'status': 'success'})


class MarkAllNotificationsReadView(LoginRequiredMixin, View):
    """Marquer toutes les notifications comme lues"""
    
    def post(self, request, *args, **kwargs):
        Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        return JsonResponse({'status': 'success'})

class DeleteNotificationView(LoginRequiredMixin, View):
    """Supprimer une notification spécifique"""
    
    def post(self, request, *args, **kwargs):
        notification_id = kwargs.get('notification_id')
        notification = get_object_or_404(Notification, id=notification_id, user=request.user)
        notification.delete()
        return JsonResponse({'status': 'success'})

class ClearReadNotificationsView(LoginRequiredMixin, View):
    """Supprimer toutes les notifications (luées ou non)"""
    
    def post(self, request, *args, **kwargs):
        Notification.objects.filter(user=request.user).delete()
        return JsonResponse({'status': 'success'})

class NotificationCountView(LoginRequiredMixin, View):
    """Endpoint pour récupérer le nombre de notifications non lues"""
    
    def get(self, request, *args, **kwargs):
        unread_notifications = Notification.objects.filter(user=request.user, is_read=False).order_by('-created_at')
        count = unread_notifications.count()
        latest = unread_notifications[:5]
        
        notifs_data = []
        for n in latest:
            notifs_data.append({
                'id': n.id,
                'title': n.title,
                'message': n.message,
                'link': n.link or '#',
                'timestamp': n.created_at.strftime("%d %b %H:%M"),
            })
            
        return JsonResponse({
            'count': count,
            'notifications': notifs_data
        })

class VerifyEmailView(ClientRequiredMixin, View):
    """
    Redirige vers le dashboard. La verification email n'est plus necessaire :
    tous les comptes sont considers verifies des la creation.
    """

    def get(self, request, *args, **kwargs):
        messages.info(request, 'Votre email est deja verifie.')
        return redirect('dashboard')


class VerifyEmailInputView(ClientRequiredMixin, View):
    """
    Redirige vers le dashboard. La verification email n'est plus necessaire.
    """

    def get(self, request, *args, **kwargs):
        messages.info(request, 'Votre email est deja verifie.')
        return redirect('dashboard')

    def post(self, request, *args, **kwargs):
        messages.info(request, 'Votre email est deja verifie.')
        return redirect('dashboard')


class ClientReviewCreateView(ClientRequiredMixin, CreateView):
    """Créer une évaluation pour un prestataire"""
    model = Review
    form_class = ReviewForm
    template_name = 'services/client/review_form.html'
    
    def _get_valid_request(self):
        """Retourne la mission si elle est évaluable par ce client, sinon None."""
        request_id = self.kwargs.get('request_id')
        service_request = get_object_or_404(ServiceRequest, id=request_id, client=self.request.user)
        if service_request.status != 'terminee':
            messages.error(self.request, 'Vous ne pouvez évaluer que les missions terminées.')
            return None
        if Review.objects.filter(service_request=service_request).exists():
            messages.info(self.request, 'Vous avez déjà évalué ce prestataire.')
            return None
        if not service_request.proposals.filter(status='accepted').exists():
            messages.error(self.request, 'Aucun prestataire n\'a été sélectionné pour cette mission.')
            return None
        return service_request

    def get(self, request, *args, **kwargs):
        service_request = self._get_valid_request()
        if service_request is None:
            return redirect('client_request_list')
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        context['service_request'] = get_object_or_404(ServiceRequest, id=request_id, client=self.request.user)
        return context
    
    def form_valid(self, form):
        service_request = self._get_valid_request()
        if service_request is None:
            return redirect('client_request_list')
        
        # Trouver le prestataire (via la proposition acceptée)
        accepted_proposal = service_request.proposals.filter(status='accepted').first()
        
        form.instance.client = self.request.user
        form.instance.provider = accepted_proposal.provider
        form.instance.service_request = service_request
        
        messages.success(self.request, 'Merci pour votre évaluation !')
        
        # Mettre à jour les stats du prestataire
        update_provider_stats(accepted_proposal.provider)
        
        return super().form_valid(form)
    
    def get_success_url(self):
        return reverse_lazy('client_request_list')


class ClientReviewListView(ClientRequiredMixin, ListView):
    """Voir les évaluations données par le client"""
    model = Review
    template_name = 'services/client/review_list.html'
    context_object_name = 'reviews'
    
    def get_queryset(self):
        return Review.objects.filter(client=self.request.user)\
            .select_related('provider', 'service_request')\
            .order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        reviews = context['reviews']
        total = reviews.count()
        context['total_reviews'] = total
        context['verified_reviews'] = reviews.filter(is_verified=True).count()
        context['avg_rating'] = (sum(r.rating for r in reviews) / total) if total else 0

        # Répartition des notes (5 → 1) pour les barres de progression
        # Optimisation : une seule requête agrégée au lieu de 5 comptages
        rating_counts = dict(
            reviews.values_list('rating').annotate(c=Count('id'))
        )
        distribution = []
        for rating in range(5, 0, -1):
            count = rating_counts.get(rating, 0)
            distribution.append({
                'rating': rating,
                'count': count,
                'pct': round(count / total * 100) if total else 0,
            })
        context['rating_distribution'] = distribution

        # Missions terminées sans évaluation de la part du client (bannière d'incitation)
        context['missions_to_review'] = ServiceRequest.objects.filter(
            client=self.request.user,
            status=ServiceRequest.Status.COMPLETED,
            review__isnull=True,
            proposals__status='accepted',
        ).distinct().prefetch_related(
            Prefetch(
                'proposals',
                queryset=Proposal.objects.filter(status='accepted').select_related('provider'),
                to_attr='accepted_proposals',
            )
        )
        return context


class ClientRequestHistoryView(ClientRequiredMixin, ListView):
    """Historique des demandes du client avec filtres"""
    model = ServiceRequest
    template_name = 'services/client/request_history.html'
    context_object_name = 'requests'
    
    def get_queryset(self):
        queryset = ServiceRequest.objects.filter(client=self.request.user)\
            .select_related('category')\
            .prefetch_related('proposals')\
            .order_by('-created_at')
        
        # Filtres
        status = self.request.GET.get('status')
        category = self.request.GET.get('category')
        
        if status:
            queryset = queryset.filter(status=status)
        
        if category:
            queryset = queryset.filter(category_id=category)
        
        return queryset
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.all()
        context['current_status'] = self.request.GET.get('status', '')
        context['current_category'] = self.request.GET.get('category', '')
        
        # Statistiques
        context['total_spent'] = ServiceRequest.objects.filter(
            client=self.request.user,
            status='terminee'
        ).aggregate(total=Sum('budget_fcfa'))['total'] or 0
        
        context['completed_count'] = ServiceRequest.objects.filter(
            client=self.request.user,
            status='terminee'
        ).count()
        
        context['total_requests'] = ServiceRequest.objects.filter(
            client=self.request.user
        ).count()
        
        return context


# ClientPersonalizedRecommendationsView supprimé


def calculate_pertinence_score(service_request, profile):
    """
    Score de pertinence (0-100) mesurant l'adéquation entre une demande de
    service et le profil du prestataire candidat. Quatre critères pondérés
    (total exactement 100) :
      1. Compétences requises maîtrisées      [45 pts]
      2. Localisation (région 15 + quartier)  [25 pts]
      3. Expérience professionnelle           [20 pts]
      4. Taux de succès (plancher 5 pts)      [10 pts]
    """
    if not profile:
        return 0
        
    score = 0
    
    # 1. Compétences (Skills matching) [Max 45 points]
    req_competences = set(service_request.competences_requises.all())
    if not req_competences:
        score += 45
    else:
        prov_competences = set(profile.competences.all())
        matching_competences = req_competences.intersection(prov_competences)
        
        base_skills_score = (len(matching_competences) / len(req_competences)) * 45
        score += base_skills_score

    # 2. Localisation (Location matching) [Max 25 points]
    if service_request.region_obj and profile.region_obj:
        if service_request.region_obj == profile.region_obj:
            score += 15
            if service_request.quartier_mission and profile.quartier:
                if service_request.quartier_mission == profile.quartier:
                    score += 10
    else:
        score += 15

    # 3. Expérience (Experience matching) [Max 20 points]
    req_exp = service_request.experience_years_required or 0
    prov_exp = profile.experience_years or 0
    if req_exp == 0:
        score += 20
    else:
        if prov_exp >= req_exp:
            score += 20
        else:
            score += (prov_exp / req_exp) * 20
            
    # 4. Taux de succès et réputation [Max 10 points]
    success_rate = profile.taux_succes or 0.0
    reputation_contrib = max(5.0, (success_rate / 100.0) * 10.0)
    score += reputation_contrib

    # Les pondérations totalisent exactement 100 : le score brut est déjà
    # sur l'échelle 0-100, un simple bornage défensif suffit.
    return min(100, max(0, round(score)))


class ClientAllProposalsListView(ClientRequiredMixin, ListView):
    """Liste de toutes les propositions reçues par le client"""
    model = Proposal
    template_name = 'services/client/all_proposals_list.html'
    context_object_name = 'proposals'
    paginate_by = 10
    
    def get_queryset(self):
        user = self.request.user
        if user.is_superuser:
            proposals = Proposal.objects.all()
        else:
            proposals = Proposal.objects.filter(service_request__client=user)
            
        proposals = proposals.select_related(
            'provider', 
            'provider__provider_profile', 
            'provider__provider_profile__competence_principale',
            'provider__provider_profile__region_obj',
            'provider__provider_profile__quartier',
            'service_request',
            'service_request__region_obj',
            'service_request__quartier_mission',
        ).prefetch_related(
            'provider__provider_profile__competences',
            'service_request__competences_requises'
        ).order_by('-created_at')
        
        # Attacher le score de pertinence
        for proposal in proposals:
            try:
                profile = proposal.provider.provider_profile
                proposal.pertinence_score = calculate_pertinence_score(proposal.service_request, profile)
            except Exception:
                proposal.pertinence_score = 0
                
        return proposals


class ClientProposalListView(ClientRequiredMixin, ListView):
    """Liste des propositions reçues pour une demande"""
    model = Proposal
    template_name = 'services/client/proposal_list.html'
    context_object_name = 'proposals'
    
    def dispatch(self, request, *args, **kwargs):
        request_id = kwargs.get('request_id')
        user = request.user
        
        # Check if the service request exists and belongs to the user
        if user.is_superuser:
            exists = ServiceRequest.objects.filter(id=request_id).exists()
        else:
            exists = ServiceRequest.objects.filter(id=request_id, client=user).exists()
            
        if not exists:
            messages.error(request, "Cette mission n'existe plus ou vous n'y avez pas accès.")
            return redirect('client_dashboard')
            
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        request_id = self.kwargs.get('request_id')
        user = self.request.user
        
        # Filtre de base : appartient au client OU l'utilisateur est admin
        if user.is_superuser:
            proposals = Proposal.objects.filter(service_request_id=request_id)
        else:
            proposals = Proposal.objects.filter(
                service_request_id=request_id,
                service_request__client=user
            )
            
        proposals = proposals.select_related(
            'provider', 
            'provider__provider_profile', 
            'provider__provider_profile__competence_principale',
            'provider__provider_profile__region_obj',
            'provider__provider_profile__quartier',
            'service_request',
            'service_request__region_obj',
            'service_request__quartier_mission',
        ).prefetch_related(
            'provider__provider_profile__competences',
            'service_request__competences_requises'
        ).order_by('-created_at')
        
        # Attacher le score de pertinence
        for proposal in proposals:
            try:
                profile = proposal.provider.provider_profile
                proposal.pertinence_score = calculate_pertinence_score(proposal.service_request, profile)
            except Exception:
                proposal.pertinence_score = 0
                
        return proposals
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        user = self.request.user
        
        if user.is_superuser:
            context['service_request'] = get_object_or_404(ServiceRequest, id=request_id)
        else:
            context['service_request'] = get_object_or_404(
                ServiceRequest,
                id=request_id,
                client=user
            )
        return context


class ClientProposalAcceptView(ClientRequiredMixin, View):
    """Accepter une proposition"""
    
    def post(self, request, *args, **kwargs):
        proposal_id = kwargs.get('proposal_id')
        proposal = get_object_or_404(
            Proposal,
            id=proposal_id,
            service_request__client=request.user
        )
        
        # Accepter cette proposition
        proposal.status = 'accepted'
        proposal.save()
        
        # Refuser automatiquement les autres propositions
        Proposal.objects.filter(
            service_request=proposal.service_request
        ).exclude(id=proposal.id).update(status='rejected')
        
        # Mettre à jour le statut de la demande
        proposal.service_request.status = 'en_cours'
        proposal.service_request.save()
        
        # Notification au prestataire
        Notification.objects.create(
            user=proposal.provider,
            type=Notification.NotificationType.PROPOSAL_ACCEPTED,
            title='Proposition acceptée !',
            message=f'Le client a accepté votre devis pour "{proposal.service_request.title}". Il doit maintenant sécuriser les fonds en séquestre pour que la mission commence.',
            link=reverse('provider_proposals')
        )
        
        # Envoyer un email au prestataire
        from .email_service import send_proposal_accepted_email
        try:
            send_email_task_safely(send_proposal_accepted_email, proposal.id)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Erreur d'envoi d'email (accepted) : {e}")
        
        messages.success(request, 'Proposition acceptée ! Veuillez maintenant sécuriser les fonds pour démarrer la mission.')
        return redirect('client_proposals', request_id=proposal.service_request.id)


class ClientProposalRejectView(ClientRequiredMixin, View):
    """Refuser une proposition"""
    
    def post(self, request, *args, **kwargs):
        proposal_id = kwargs.get('proposal_id')
        proposal = get_object_or_404(
            Proposal,
            id=proposal_id,
            service_request__client=request.user
        )
        
        proposal.status = 'rejected'
        proposal.save()
        
        # Notification au prestataire
        Notification.objects.create(
            user=proposal.provider,
            type=Notification.NotificationType.PROPOSAL_REJECTED,
            title='Proposition déclinée',
            message=f'Votre proposition pour "{proposal.service_request.title}" n\'a pas été retenue.',
            link=reverse('provider_proposals')
        )
        
        # Envoyer un email au prestataire
        from .email_service import send_proposal_rejected_email
        try:
            try:
                send_email_task_safely(send_proposal_rejected_email, proposal.id)
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Erreur d'envoi d'email (rejected) : {e}")
        except Exception as e:
            logger.error(f"ClientProposalRejectView: Failed to trigger email task - {str(e)}")
            
        messages.info(request, 'La proposition a été refusée.')
        return redirect('client_proposals', request_id=proposal.service_request.id)

class ProviderSearchView(ClientRequiredMixin, ListView):
    """Vue de recherche avancée de prestataires avec filtres"""
    model = User
    template_name = 'services/client/provider_search.html'
    context_object_name = 'providers'
    paginate_by = 12
    
    def get_queryset(self):
        from .filters import ProviderFilter
        
        # Récupérer tous les prestataires actifs et non supprimés avec leurs profils
        queryset = User.objects.filter(
            role='PRESTATAIRE', is_deleted=False, is_active_account=True
        ).select_related('provider_profile').prefetch_related(
            'provider_profile__competences'
        ).only(
            'id', 'first_name', 'last_name', 'username', 'avatar',
            'city', 'is_verified_profile',
            'provider_profile__id', 'provider_profile__title',
            'provider_profile__reputation_score', 'provider_profile__experience_years',
            'provider_profile__flat_rate_fcfa', 'provider_profile__nombre_missions_realisees',
            'provider_profile__taux_succes', 'provider_profile__disponibilite',
        )
        
        # Appliquer les filtres
        filter_set = ProviderFilter(self.request.GET, queryset=queryset)
        queryset = filter_set.qs
        
        # Annoter avec la note moyenne et le nombre d'avis
        queryset = queryset.annotate(
            avg_rating=Avg('reviews_received__rating'),
            review_count=Count('reviews_received')
        )
        
        # Annotation Premium pour le tri déterministe
        from django.db.models import Case, When, Value, BooleanField
        from django.utils import timezone
        queryset = queryset.annotate(
            is_premium=Case(
                When(
                    user_subscriptions__plan__is_featured=True, 
                    user_subscriptions__is_active=True, 
                    user_subscriptions__end_date__gt=timezone.now(), 
                    then=Value(True)
                ),
                default=Value(False),
                output_field=BooleanField()
            )
        )
        
        # Tri déterministe : Profil Vérifié > Premium > Score de Réputation > Note Moyenne
        queryset = queryset.order_by(
            '-is_verified_profile', 
            '-is_premium', 
            '-provider_profile__reputation_score', 
            '-avg_rating'
        )
        
        # Tri utilisateur (barre de tri de la page)
        sort = self.request.GET.get('sort')
        if sort == 'rating':
            queryset = queryset.order_by('-avg_rating', '-provider_profile__reputation_score')
        elif sort == 'experience':
            queryset = queryset.order_by('-provider_profile__experience_years', '-avg_rating')
        elif sort == 'missions':
            queryset = queryset.order_by('-provider_profile__nombre_missions_realisees', '-avg_rating')
        elif sort == 'tarif':
            queryset = queryset.order_by('provider_profile__flat_rate_fcfa', '-avg_rating')
        
        return queryset
    
    def get_client_ip(self):
        """Récupérer l'adresse IP du client"""
        x_forwarded_for = self.request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0]
        else:
            ip = self.request.META.get('REMOTE_ADDR')
        return ip
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filter'] = ProviderFilter(self.request.GET)
        
        # Préserver les paramètres de filtre dans la pagination (hors page)
        params = self.request.GET.copy()
        params.pop('page', None)
        context['filter_params'] = params.urlencode()
        
        # Passer les IDs des prestataires favoris pour l'affichage du coeur
        if self.request.user.is_authenticated:
            from .models import Favorite
            context['user_favorite_provider_ids'] = list(
                Favorite.objects.filter(user=self.request.user, provider__isnull=False)
                .values_list('provider_id', flat=True)
            )
        else:
            context['user_favorite_provider_ids'] = []
            
        return context


class ProviderCompareView(ClientRequiredMixin, TemplateView):
    """Vue de comparaison de prestataires (jusqu'à 3)"""
    template_name = 'services/client/provider_compare.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        provider_ids = self.request.GET.get('ids', '').split(',')
        
        providers = []
        for provider_id in provider_ids:
            if provider_id.strip():
                try:
                    provider = User.objects.get(
                        id=int(provider_id.strip()),
                        role='PRESTATAIRE',
                        is_deleted=False,
                        is_active_account=True,
                    )
                    avg_rating = provider.reviews_received.aggregate(
                        avg_rating=Avg('rating')
                    )['avg_rating'] or 0
                    review_count = provider.reviews_received.count()
                    completed_missions = provider.provider_profile.nombre_missions_realisees or 0
                    success_rate = provider.provider_profile.taux_succes or 0
                    experience_years = provider.provider_profile.experience_years or 0
                    flat_rate = provider.provider_profile.flat_rate_fcfa or 0
                    
                    # Calculate comprehensive score (0-100)
                    # Rating: 40% (0-5 stars)
                    rating_score = (avg_rating / 5) * 40
                    # Success rate: 30% (0-100%)
                    success_score = (success_rate / 100) * 30
                    # Experience: 15% (0-10+ years, capped at 10)
                    experience_score = min(experience_years, 10) / 10 * 15
                    # Completed missions: 10% (0-50+ missions, capped at 50)
                    missions_score = min(completed_missions, 50) / 50 * 10
                    # Reviews: 5% (0-20+ reviews, capped at 20)
                    reviews_score = min(review_count, 20) / 20 * 5
                    
                    total_score = rating_score + success_score + experience_score + missions_score + reviews_score
                    
                    provider_data = {
                        'user': provider,
                        'profile': provider.provider_profile,
                        'avg_rating': avg_rating,
                        'review_count': review_count,
                        'completed_missions': completed_missions,
                        'success_rate': success_rate,
                        'experience_years': experience_years,
                        'flat_rate': flat_rate,
                        'total_score': round(total_score, 1)
                    }
                    providers.append(provider_data)
                except (User.DoesNotExist, ProviderProfile.DoesNotExist):
                    continue
        
        # Sort providers by score and determine the best
        providers_sorted = sorted(providers, key=lambda x: x['total_score'], reverse=True)
        best_provider = providers_sorted[0] if providers_sorted else None
        
        context['providers'] = providers_sorted[:3]  # Maximum 3 prestataires
        context['best_provider'] = best_provider
        return context


class ProviderPublicProfileView(ClientRequiredMixin, DetailView):
    """Vue publique du profil d'un prestataire pour les clients"""
    model = User
    template_name = 'services/client/provider_profile.html'
    context_object_name = 'provider_user'
    
    def get_object(self, queryset=None):
        provider_id = self.kwargs.get('provider_id')
        return get_object_or_404(
            User.objects.select_related('provider_profile'),
            id=provider_id
        )
        
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        provider_user = self.get_object()
        
        profile = getattr(provider_user, 'provider_profile', None)
        context['profile'] = profile

        # Taux de complétion : terminées / (terminées + annulées)
        context['completion_stats'] = get_completion_rate_stats(provider_user)

        # Vérification de la mise en relation validée (proposition acceptée) pour afficher les données privées
        has_connection = Proposal.objects.filter(
            provider=provider_user, 
            service_request__client=self.request.user,
            status='accepted'
        ).exists()
        
        context['has_connection'] = has_connection
        context['can_view_full_profile'] = has_connection

        # Les services et le portfolio sont désormais publics pour attirer les clients
        context['services'] = ServiceOffer.objects.filter(
            provider=provider_user,
            is_active=True,
        ).select_related('category').order_by('-created_at')
        
        context['portfolio_items'] = PortfolioItem.objects.filter(provider=provider_user)

        # Parcours : formations
        context['educations'] = (
            profile.educations.all()
            if profile else Education.objects.none()
        )
        
        # Les avis publics
        context['reviews'] = Review.objects.filter(
            provider=provider_user,
            is_public=True,
        ).order_by('-created_at')
        
        # Récupérer la dernière demande ouverte du client pour permettre la mise en relation
        active_request = ServiceRequest.objects.filter(
            client=self.request.user,
            status=ServiceRequest.Status.OPEN
        ).order_by('-created_at').first()
        context['active_request'] = active_request
        
        # Vérification si ce prestataire est en favori
        if self.request.user.is_authenticated and context['profile']:
            from .models import Favorite
            context['is_favorite'] = Favorite.objects.filter(
                user=self.request.user, 
                provider=context['profile']
            ).exists()
        else:
            context['is_favorite'] = False
            
        return context


class ClientDeliveryListView(ClientRequiredMixin, ListView):
    """Voir les livraisons pour une demande"""
    model = Delivery
    template_name = 'services/client/delivery_list.html'
    context_object_name = 'deliveries'

    def get_queryset(self):
        request_id = self.kwargs.get('request_id')
        return Delivery.objects.filter(
            service_request_id=request_id,
            service_request__client=self.request.user
        ).order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        service_request = get_object_or_404(
            ServiceRequest, id=self.kwargs.get('request_id'), client=self.request.user
        )
        context['service_request'] = service_request

        # Contexte du paiement partiel (livraison soumise, séquestre actif)
        escrow_total = None
        if service_request.payment_status == 'escrow':
            txn = Transaction.objects.filter(
                service_request=service_request,
                status=Transaction.Status.ESCROW,
            ).first()
            if txn:
                escrow_total = int(txn.amount)
        context['escrow_total'] = escrow_total
        context['has_pending_partial'] = PartialPaymentProposal.objects.filter(
            mission=service_request,
            status=PartialPaymentProposal.Status.PENDING,
        ).exists()
        context['has_pending_delivery'] = context['deliveries'].filter(is_accepted=False).exists()
        return context


class ClientDeliveryAcceptView(ClientRequiredMixin, View):
    """Accepter une livraison"""
    
    def post(self, request, *args, **kwargs):
        delivery_id = kwargs.get('delivery_id')
        delivery = get_object_or_404(
            Delivery, id=delivery_id, service_request__client=request.user
        )
        
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        
        delivery.is_accepted = True
        delivery.accepted_at = timezone.now()
        delivery.save()
        
        # Notification au prestataire
        Notification.objects.create(
            user=delivery.provider,
            type=Notification.NotificationType.DELIVERY_ACCEPTED,
            title='Livraison acceptée !',
            message=f'Le client a accepté votre livraison pour "{delivery.service_request.title}".',
            link=reverse('provider_deliveries')
        )
        
        # Libérer les fonds automatiquement
        service_request = delivery.service_request
        if service_request.payment_status == 'escrow':
            from .models import Transaction
            transaction = Transaction.objects.filter(
                service_request=service_request, 
                status=Transaction.Status.ESCROW
            ).first()
            if transaction:
                transaction.status = Transaction.Status.RELEASED
                transaction.save()
                service_request.payment_status = 'paid'
                service_request.status = ServiceRequest.Status.COMPLETED
                service_request.save()
                
                accepted_proposal = service_request.proposals.filter(status='accepted').first()
                if accepted_proposal:
                    wallet = accepted_proposal.provider.wallet

                    # Commission plateforme (taux configurable)
                    from .models import PlatformConfig, PlatformWallet
                    rate = PlatformConfig.get_commission_rate()
                    commission = transaction.amount * rate
                    net_amount = transaction.amount - commission

                    # Enregistrer la commission sur la transaction
                    transaction.commission_rate = rate
                    transaction.commission_fcfa = commission
                    transaction.save(update_fields=['commission_rate', 'commission_fcfa'])

                    # Créditer le wallet de la plateforme
                    platform_wallet = PlatformWallet.get_wallet()
                    platform_wallet.balance += commission
                    platform_wallet.total_earned += commission
                    platform_wallet.save(update_fields=['balance', 'total_earned'])

                    wallet.pending_balance -= transaction.amount
                    wallet.balance += net_amount
                    wallet.save(update_fields=['pending_balance', 'balance'])

                    # Inviter le prestataire à noter le client
                    Notification.objects.create(
                        user=accepted_proposal.provider,
                        type=Notification.NotificationType.MISSION_ENDED,
                        title='Mission terminée - Évaluez le client',
                        message=f'Les fonds ont été libérés pour "{service_request.title}". Laissez un avis !',
                        link=reverse('provider_client_review_new', kwargs={'request_id': service_request.id})
                    )
                    
                    # Email de fin de mission au client et au prestataire
                    from .email_service import send_mission_completed_email
                    send_email_task_safely(send_mission_completed_email, service_request.id)
                    
        review_url = reverse('client_review_create', kwargs={'request_id': service_request.id})
        
        if is_ajax:
            return JsonResponse({
                'status': 'success', 
                'message': 'Livraison acceptée ! Les fonds ont été libérés.',
                'redirect_url': review_url
            })
            
        messages.success(request, 'Livraison acceptée et fonds libérés !')
        return redirect(review_url)


class ReportIssueView(ClientRequiredMixin, CreateView):
    """Signaler un problème sur une mission"""
    model = IssueReport
    form_class = IssueReportForm
    template_name = 'services/client/report_issue.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request_id = self.kwargs.get('request_id')
        if request_id:
            context['service_request'] = get_object_or_404(
                ServiceRequest, 
                id=request_id, 
                client=self.request.user
            )
        return context
    
    def form_valid(self, form):
        request_id = self.kwargs.get('request_id')
        if request_id:
            service_request = get_object_or_404(
                ServiceRequest, 
                id=request_id, 
                client=self.request.user
            )
            form.instance.service_request = service_request
        
        form.instance.reporter = self.request.user
        
        # Créer le signalement
        response = super().form_valid(form)
        
        # Notifier les administrateurs
        from django.contrib.auth.models import User
        from django.core.mail import send_mail
        from django.conf import settings
        
        admin_users = User.objects.filter(is_staff=True, is_active=True)
        
        # Envoyer un email aux administrateurs
        subject = f"🚨 Nouveau signalement de problème - {form.instance.title}"
        message = f"""
Un nouveau problème a été signalé sur Linker :

Type : {form.instance.get_issue_type_display()}
Priorité : {form.instance.get_priority_display()}
Signaleur : {self.request.user.get_full_name() or self.request.user.username}
Mission : {form.instance.service_request.title if form.instance.service_request else 'Non spécifiée'}

Description :
{form.instance.description}

Date : {form.instance.created_at.strftime('%d/%m/%Y %H:%M')}

Veuillez examiner ce signalement dans l'administration.
        """
        
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[admin.email for admin in admin_users],
                fail_silently=False
            )
        except Exception as e:
            logger.error(f"Erreur lors de l'envoi de l'email aux administrateurs: {e}")
        
        # Créer une notification pour l'utilisateur
        Notification.objects.create(
            user=self.request.user,
            type=Notification.NotificationType.REQUEST_UPDATED,
            title='Problème signalé',
            message=f'Votre signalement "{form.instance.title}" a été transmis à notre équipe d\'administrateurs.',
            link=reverse('client_issue_detail', args=[form.instance.id])
        )
        
        messages.success(
            self.request, 
            'Votre signalement a été enregistré avec succès. Notre équipe d\'administrateurs examinera votre demande dans les plus brefs délais.'
        )
        
        return response
    
    def get_success_url(self):
        return reverse_lazy('client_request_list')


class IssueDetailView(ClientRequiredMixin, DetailView):
    """Voir les détails d'un signalement"""
    model = IssueReport
    template_name = 'services/client/issue_detail.html'
    context_object_name = 'issue'
    
    def get_object(self, queryset=None):
        issue_id = self.kwargs.get('issue_id')
        return get_object_or_404(
            IssueReport, 
            id=issue_id, 
            reporter=self.request.user
        )


class ClientArchivesView(ClientRequiredMixin, ListView):
    """Vue des archives demandes terminées"""
    model = ServiceRequest
    template_name = 'services/client/archives.html'
    context_object_name = 'archived_requests'
    paginate_by = 12
    
    def get_queryset(self):
        queryset = ServiceRequest.objects.filter(
            client=self.request.user,
            status__in=['terminee', 'annulee']
        ).select_related('category', 'subcategory')\
         .prefetch_related('proposals', 'proposals__provider')\
         .order_by('-updated_at')
        
        # Filtres
        status = self.request.GET.get('status')
        category = self.request.GET.get('category')
        date_from = self.request.GET.get('date_from')
        date_to = self.request.GET.get('date_to')
        
        if status:
            queryset = queryset.filter(status=status)
        
        if category:
            queryset = queryset.filter(category_id=category)
        
        if date_from:
            try:
                queryset = queryset.filter(created_at__gte=date_from)
            except ValueError:
                pass
        
        if date_to:
            try:
                queryset = queryset.filter(created_at__lte=date_to)
            except ValueError:
                pass
        
        return queryset
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.all()
        context['current_status'] = self.request.GET.get('status', '')
        context['current_category'] = self.request.GET.get('category', '')
        context['current_date_from'] = self.request.GET.get('date_from', '')
        context['current_date_to'] = self.request.GET.get('date_to', '')
        
        # Statistiques des archives
        archived_requests = self.get_queryset()
        context['total_archived'] = archived_requests.count()
        context['completed_count'] = archived_requests.filter(status='terminee').count()
        context['cancelled_count'] = archived_requests.filter(status='annulee').count()
        
        # Budget total des missions terminées
        total_spent = archived_requests.filter(
            status='terminee'
        ).aggregate(total=Sum('budget_fcfa'))['total'] or 0
        context['total_spent'] = total_spent
        
        # Temps moyen de complétion
        completed_requests = archived_requests.filter(status='terminee', completed_at__isnull=False)
        if completed_requests.exists():
            avg_duration = completed_requests.aggregate(
                avg_duration=Avg(F('completed_at') - F('created_at'))
            )['avg_duration']
            context['avg_completion_days'] = avg_duration.days if avg_duration else 0
        else:
            context['avg_completion_days'] = 0
        
        return context


class ClientAnalyticsView(ClientRequiredMixin, TemplateView):
    """Vue du dashboard analytics avec graphiques dynamiques"""
    template_name = 'services/client/dashboard_analytics.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        
        # Importer les utilitaires d'analyse
        from .utils_analytics import get_client_spending_analytics, get_category_analytics
        
        # Récupérer les données analytiques
        months = int(self.request.GET.get('months', 12))
        spending_analytics = get_client_spending_analytics(user, months)
        category_analytics = get_category_analytics(user, months)
        
        # Préparer les données pour le template
        context['analytics'] = spending_analytics
        context['category_analytics_raw'] = category_analytics
        
        return context


class ClientSpendingAnalyticsAPIView(ClientRequiredMixin, View):
    """API endpoint pour les données analytiques du client"""
    
    def get(self, request, *args, **kwargs):
        from django.http import JsonResponse
        from .utils_analytics import get_client_spending_analytics, get_category_analytics
        
        months = int(request.GET.get('months', 12))
        spending_data = get_client_spending_analytics(request.user, months)
        category_data = get_category_analytics(request.user, months)
        
        spending_data['category_analytics'] = category_data
        
        return JsonResponse(spending_data)
class ServiceOfferListView(ListView):
    """Catalogue des offres de services publiées par les prestataires"""
    model = ServiceOffer
    template_name = 'services/client/service_offer_list.html'
    context_object_name = 'offers'
    paginate_by = 12

    def get_queryset(self):
        queryset = ServiceOffer.objects.filter(is_active=True).select_related('provider', 'provider__provider_profile', 'category')
        
        # Filtrage par catégorie
        category_id = self.request.GET.get('category')
        if category_id:
            queryset = queryset.filter(category_id=category_id)
            
        # Recherche par mot-clé
        q = self.request.GET.get('q')
        if q:
            queryset = queryset.filter(
                Q(title__icontains=q) | 
                Q(description__icontains=q) |
                Q(provider__username__icontains=q)
            )
            
        return queryset.order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.exclude(name__icontains='informatique').order_by('name')
        return context


class ServiceOfferDetailView(DetailView):
    """Détail d'une offre de service spécifique"""
    model = ServiceOffer
    template_name = 'services/client/service_offer_detail.html'
    context_object_name = 'offer'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Autres offres du même prestataire
        context['other_offers'] = ServiceOffer.objects.filter(
            provider=self.object.provider,
            is_active=True
        ).exclude(id=self.object.id)[:3]
        
        # Vérifier si le client a déjà commandé cette offre
        if self.request.user.is_authenticated and hasattr(self.request.user, 'role') and self.request.user.role == 'client':
            from .models import ServiceRequest
            context['already_ordered'] = ServiceRequest.objects.filter(
                client=self.request.user,
                service_offer=self.object,
                status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.IN_PROGRESS]
            ).exists()
        else:
            context['already_ordered'] = False
            
        return context




class ServiceOfferCheckoutView(ClientRequiredMixin, View):
    """
    Checkout pour l'achat direct d'une offre de service.
    Crée la ServiceRequest et redirige vers le paiement.
    """
    def dispatch(self, request, *args, **kwargs):
        offer_id = kwargs.get('pk')
        if offer_id and request.user.is_authenticated:
            existing = ServiceRequest.objects.filter(
                client=request.user,
                service_offer_id=offer_id,
                status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.IN_PROGRESS]
            ).first()
            if existing:
                messages.error(request, "Vous avez déjà une commande en cours pour ce service.")
                return redirect('client_request_list')
        return super().dispatch(request, *args, **kwargs)
    def get(self, request, pk):
        offer = get_object_or_404(ServiceOffer, pk=pk, is_active=True)
        return render(request, 'services/client/checkout_service_offer.html', {'offer': offer})

    def post(self, request, pk):
        offer = get_object_or_404(ServiceOffer, pk=pk, is_active=True)
        brief = request.POST.get('brief', '')

        # Modération du brief saisi : complétude, coordonnées et contenus
        # interdits (même grille que les demandes de service).
        from .utils import (
            detect_contact_info, contact_blocked_message,
            check_brief_completeness, find_forbidden_brief_content,
            brief_moderation_message,
        )
        problems = check_brief_completeness(description=brief)
        forbidden = find_forbidden_brief_content(brief)
        contact_types = detect_contact_info(brief)
        if problems or forbidden or contact_types:
            text = brief_moderation_message(problems, forbidden)
            if contact_types:
                text = (text + " " if text else "") + contact_blocked_message(contact_types)
            messages.error(request, text)
            return redirect('client_service_offer_checkout', pk=offer.pk)

        # Quota mensuel de missions publiées (même règle que ClientRequestCreateView)
        from .utils import check_user_subscription_limits
        is_allowed, message = check_user_subscription_limits(request.user, 'requests')
        if not is_allowed:
            messages.warning(request, message)
            return redirect('subscription_upgrade')

        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        if wallet.balance < offer.price_fcfa:
            missing = offer.price_fcfa - wallet.balance
            messages.error(
                request,
                f"Fonds insuffisants pour commander cette offre. Il vous manque {missing} FCFA. Veuillez recharger votre portefeuille avant de poursuivre."
            )
            return redirect('client_wallet')

        # 1. Création de la mission (ServiceRequest)
        service_request = ServiceRequest.objects.create(
            client=request.user,
            title=f"Commande : {offer.title}",
            description=f"Commande directe de l'offre '{offer.title}'.\n\nBrief du client :\n{brief}",
            category=offer.category,
            service_offer=offer,
            budget_fcfa=offer.price_fcfa,
            deadline=timezone.now() + timezone.timedelta(days=offer.delivery_days),
            status=ServiceRequest.Status.IN_PROGRESS,
            payment_status='pending'
        )
        
        # 2. Création de la proposition acceptée
        Proposal.objects.create(
            provider=offer.provider,
            service_request=service_request,
            price_fcfa=offer.price_fcfa,
            message="Commande automatique issue de l'offre de service.",
            delivery_days=offer.delivery_days,
            status=Proposal.Status.ACCEPTED
        )
        
        # 3. Notification et Conversation
        Notification.objects.create(
            user=offer.provider,
            type=Notification.NotificationType.REQUEST_UPDATED,
            title="Nouvelle commande de service !",
            message=f"{request.user.username} a commandé votre service : {offer.title}.",
            link=reverse('provider_ongoing_missions')
        )
        
        conversation, _ = Conversation.objects.get_or_create(
            client=request.user,
            provider=offer.provider,
            service_request=service_request
        )
        
        if brief:
            Message.objects.create(
                conversation=conversation,
                sender=request.user,
                content=f"Bonjour, je viens de commander votre service '{offer.title}'.\n\nVoici mon brief :\n{brief}"
            )
        
        messages.success(request, "Commande initiée ! Veuillez procéder au dépôt des fonds sur le séquestre pour valider le démarrage.")
        
        # 4. Transfert vers le paiement du projet au lieu d'une redirection GET (qui cause un 405 Method Not Allowed)
        from .payment_views import InitiateProjectPaymentView
        return InitiateProjectPaymentView.as_view()(request, request_id=service_request.id)

class ClientWalletView(ClientRequiredMixin, TemplateView):
    """Affiche le portefeuille client, le solde et l'historique"""
    template_name = 'services/client/wallet.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import Wallet
        wallet, _ = Wallet.objects.get_or_create(user=self.request.user)
        context['wallet'] = wallet
        return context

class ClientDepositView(ClientRequiredMixin, View):
    """Crée une transaction de dépôt et redirige vers le simulateur"""
    def post(self, request, *args, **kwargs):
        amount_str = request.POST.get('amount')
        from decimal import Decimal, InvalidOperation
        from .models import Transaction
        import uuid
        
        try:
            amount = Decimal(amount_str)
            if amount <= 0:
                raise ValueError
        except (ValueError, TypeError, InvalidOperation):
            messages.error(request, "Montant invalide.")
            return redirect('client_wallet')
            
        txn = Transaction.objects.create(
            user=request.user,
            amount=amount,
            transaction_type=Transaction.Type.DEPOSIT,
            status=Transaction.Status.PENDING,
            payment_id=str(uuid.uuid4())
        )
        return redirect('payment_simulator', transaction_id=txn.payment_id)


class MissionAttachmentDownloadView(LoginRequiredMixin, View):
    """
    Téléchargement protégé du cahier des charges d'une mission.

    Modèle Upwork : tout prestataire authentifié peut consulter le cahier des
    charges d'une mission ouverte. Le client propriétaire et l'administration
    ont toujours accès. Le fichier n'est jamais servi via l'URL /media/ brute,
    qui ne vérifie aucune permission.
    """
    def get(self, request, mission_id):
        from .models import ServiceRequest
        from .utils import can_view_mission_brief

        mission = get_object_or_404(ServiceRequest, id=mission_id)
        if not can_view_mission_brief(request.user, mission):
            messages.error(request, "Vous n'avez pas accès au cahier des charges de cette mission.")
            return redirect('provider_requests' if getattr(request.user, 'role', '') == 'PRESTATAIRE' else 'dashboard')

        if not mission.attachment:
            messages.error(request, "Cette mission n'a pas de cahier des charges joint.")
            return redirect('provider_requests' if getattr(request.user, 'role', '') == 'PRESTATAIRE' else 'dashboard')

        import os
        from django.conf import settings as dj_settings
        file_path = os.path.join(dj_settings.MEDIA_ROOT, mission.attachment.name)
        if not os.path.exists(file_path):
            messages.error(request, "Fichier introuvable sur le serveur.")
            return redirect('dashboard')

        content_type = 'application/octet-stream'
        ext = mission.attachment.name.split('.')[-1].lower()
        known_types = {
            'pdf': 'application/pdf', 'doc': 'application/msword',
            'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'xls': 'application/vnd.ms-excel',
            'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
            'webp': 'image/webp', 'gif': 'image/gif', 'zip': 'application/zip',
        }
        content_type = known_types.get(ext, content_type)

        response = FileResponse(
            open(file_path, 'rb'),
            content_type=content_type,
            as_attachment=True,
            filename=os.path.basename(mission.attachment.name),
        )
        return response

