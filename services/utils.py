import re
from django.db.models import Avg, Count
from django.utils import timezone
from datetime import timedelta
from .models import Review, ServiceRequest, Proposal, ActivityLog
from accounts.models import ProviderProfile, User


def calculate_provider_reputation(provider_user):
    """
    Calcule le score de réputation d'un prestataire basé sur les reviews.
    """
    reviews = Review.objects.filter(provider=provider_user)
    if not reviews.exists():
        return 0.0
    
    avg_rating = reviews.aggregate(Avg('rating'))['rating__avg']
    return round(avg_rating, 2)


def calculate_success_rate(provider_user):
    """
    Calcule le taux de réussite d'un prestataire.
    """
    completed = ServiceRequest.objects.filter(
        proposals__provider=provider_user,
        status='terminee'
    ).count()
    
    cancelled = ServiceRequest.objects.filter(
        proposals__provider=provider_user,
        status='annulee'
    ).count()
    
    total = completed + cancelled
    
    if total == 0:
        return 0.0
    
    return round((completed / total) * 100, 2)


def update_provider_stats(provider_user):
    """
    Met à jour toutes les statistiques d'un prestataire.
    """
    try:
        profile = ProviderProfile.objects.get(user=provider_user)
        profile.reputation_score = calculate_provider_reputation(provider_user)
        profile.taux_succes = calculate_success_rate(provider_user)
        profile.completed_missions = ServiceRequest.objects.filter(
            proposals__provider=provider_user,
            status='terminee'
        ).count()
        profile.cancelled_missions = ServiceRequest.objects.filter(
            proposals__provider=provider_user,
            status='annulee'
        ).count()
        profile.save()
        return True
    except ProviderProfile.DoesNotExist:
        return False


def detect_fraudulent_activity():
    """
    Détecte les activités suspectes avec des scores de risque.
    """
    suspicious_activities = []
    
    # 1. Détection de comptes multiples sur la même IP
    ip_counts = ActivityLog.objects.values('ip_address').annotate(
        user_count=Count('user', distinct=True)
    ).filter(user_count__gt=3)
    
    for ip_log in ip_counts:
        if ip_log['ip_address']:
            # On récupère le dernier utilisateur ayant utilisé cette IP pour l'alerte
            last_user = ActivityLog.objects.filter(ip_address=ip_log['ip_address']).order_by('-created_at').first().user
            suspicious_activities.append({
                'type': 'Compte Multiple',
                'user': last_user,
                'reason': f"L'adresse IP {ip_log['ip_address']} est partagée par {ip_log['user_count']} comptes différents.",
                'risk_score': min(30 + (ip_log['user_count'] * 10), 95),
                'detected_at': timezone.now(),
                'severity': 'high'
            })
    
    # 2. Détection de spam de propositions
    recent_proposals = Proposal.objects.filter(
        created_at__gte=timezone.now() - timedelta(hours=1)
    ).values('provider').annotate(
        proposal_count=Count('id')
    ).filter(proposal_count__gt=10)
    
    for prop in recent_proposals:
        provider = User.objects.get(id=prop['provider'])
        suspicious_activities.append({
            'type': 'Spam de Propositions',
            'user': provider,
            'reason': f"Cet utilisateur a envoyé {prop['proposal_count']} propositions en moins d'une heure.",
            'risk_score': min(20 + (prop['proposal_count'] * 5), 90),
            'detected_at': timezone.now(),
            'severity': 'medium'
        })
    
    return suspicious_activities


def log_activity(user, action, description, request=None):
    """
    Enregistre une activité utilisateur dans les logs.
    """
    ip_address = None
    if request:
        ip_address = request.META.get('REMOTE_ADDR') or request.META.get('HTTP_X_FORWARDED_FOR')
    ActivityLog.objects.create(user=user, action=action, description=description, ip_address=ip_address)


def calculate_response_time(provider_user):
    """
    Calcule le temps moyen de réponse d'un prestataire en heures (Optimisé SQL).
    """
    from django.db.models import ExpressionWrapper, fields, F
    stats = Proposal.objects.filter(provider=provider_user).annotate(
        response_time=ExpressionWrapper(
            F('created_at') - F('service_request__created_at'),
            output_field=fields.DurationField()
        )
    ).aggregate(avg_duration=Avg('response_time'))
    
    if stats['avg_duration']:
        return round(stats['avg_duration'].total_seconds() / 3600, 2)
    return 0.0


def _upgrade_limit_message(user, limit_type, limit_value, unit_label):
    """
    Message HTML bloquant, invitant à passer au plan supérieur.
    Suggère le prochain plan dont le quota est supérieur (ou illimité).
    """
    from .models import Subscription, SubscriptionPlan
    from django.urls import reverse
    from django.utils import timezone

    upgrade_url = reverse('subscription_upgrade')

    active_sub = Subscription.objects.filter(
        user=user,
        is_active=True,
        end_date__gt=timezone.now()
    ).select_related('plan').order_by('-start_date').first()
    current_plan = active_sub.plan if active_sub else None

    field_map = {
        'proposals': 'max_proposals_per_month',
        'requests': 'max_requests_per_month',
        'service_offers': 'max_service_offers_per_month',
    }
    field = field_map.get(limit_type)

    if current_plan and field:
        current_limit = getattr(current_plan, field, -1)
        next_plan = None
        # Le prochain plan payant dont le quota est supérieur (ou illimité)
        candidates = list(
            SubscriptionPlan.objects
            .filter(price_fcfa__gt=current_plan.price_fcfa)
            .order_by('price_fcfa')
        )
        for candidate in candidates:
            candidate_limit = getattr(candidate, field, -1)
            if candidate_limit == -1 or (current_limit != -1 and candidate_limit > current_limit):
                next_plan = candidate
                break

        if next_plan:
            next_qty = getattr(next_plan, field)
            next_label = 'un nombre illimité' if next_qty == -1 else f"jusqu'à {next_qty}"
            return (
                f"Limite de votre formule <strong>{current_plan.name}</strong> atteinte : "
                f"{limit_value} {unit_label} / mois. "
                f"<a href='{upgrade_url}' class='alert-link'><strong>Passez au plan {next_plan.name}</strong></a> "
                f"pour profiter de {next_label} {unit_label} / mois."
            )

    return (
        f"Limite atteinte : {limit_value} {unit_label} / mois. "
        f"<a href='{upgrade_url}' class='alert-link'><strong>Passez au plan supérieur</strong></a> "
        f"pour continuer sans limites."
    )


def check_user_subscription_limits(user, limit_type='proposals'):
    """
    Vérifie si l'utilisateur a atteint les limites de son abonnement pour le mois
    en cours. Seul un quota configuré à -1 signifie « illimité » : les limites
    des plans payants (Pro/Entreprise) sont réellement appliquées.
    Retourne (True, "OK") si l'action est autorisée, sinon (False, message HTML)
    avec un lien vers le plan supérieur.
    """
    from .models import Subscription, SubscriptionPlan, Proposal, ServiceOffer
    from django.utils import timezone

    # 1. Récupérer l'abonnement actif
    active_sub = Subscription.objects.filter(
        user=user,
        is_active=True,
        end_date__gt=timezone.now()
    ).select_related('plan').order_by('-start_date').first()

    # 2. Si pas d'abonnement actif, on applique le plan gratuit par défaut
    if not active_sub:
        plan = SubscriptionPlan.objects.filter(price_fcfa=0).first()
        if not plan:
            # Sécurité si le plan gratuit n'a pas été seedé
            return True, "Pas de plan configuré"
    else:
        plan = active_sub.plan

    first_day = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    if limit_type == 'proposals':
        if plan.max_proposals_per_month == -1:
            return True, "Illimité"

        count = Proposal.objects.filter(provider=user, created_at__gte=first_day).count()
        if count >= plan.max_proposals_per_month:
            return False, _upgrade_limit_message(
                user, 'proposals', plan.max_proposals_per_month, 'candidatures'
            )

    elif limit_type == 'service_offers':
        if plan.max_service_offers_per_month == -1:
            return True, "Illimité"

        count = ServiceOffer.objects.filter(provider=user, created_at__gte=first_day).count()
        if count >= plan.max_service_offers_per_month:
            return False, _upgrade_limit_message(
                user, 'service_offers', plan.max_service_offers_per_month, 'offres de service'
            )

    elif limit_type == 'messaging':
        if plan.has_messaging:
            return True, "Illimité"

        # Formule sans messagerie : accès limité à 10 messages par mois
        from django.urls import reverse
        from .models import Message
        count = Message.objects.filter(sender=user, created_at__gte=first_day).count()
        if count >= 10:
            upgrade_url = reverse('subscription_upgrade')
            return False, (
                "Limite de 10 messages envoyés atteinte pour ce mois. "
                f"<a href='{upgrade_url}' class='alert-link'><strong>Passez au plan supérieur</strong></a> "
                "pour discuter sans limites."
            )

    elif limit_type == 'requests':
        if plan.max_requests_per_month == -1:
            return True, "Illimité"

        count = ServiceRequest.objects.filter(client=user, created_at__gte=first_day).count()
        if count >= plan.max_requests_per_month:
            return False, _upgrade_limit_message(
                user, 'requests', plan.max_requests_per_month, 'missions publiées'
            )

    return True, "OK"


def sanitize_message_content(content: str) -> str:
    """
    Filtre et masque les coordonnées de contact externes (email, téléphone, réseaux sociaux)
    dans le contenu d'un message pour éviter le contournement de la plateforme.
    """
    if not content:
        return content

    replacement = "[coordonnée masquée par la plateforme]"

    # 1. Regex pour les adresses e-mail (y compris obfusquées comme user [at] domain.com)
    email_pattern = r'\b[A-Za-z0-9._%+-]+(?:\s*\[\s*at\s*\]\s*|\s*@\s*|\s*\(at\)\s*)[A-Za-z0-9.-]+(?:\s*\[\s*dot\s*\]\s*|\s*\.\s*|\s*\(dot\)\s*)[A-Za-z]{2,}\b'
    content = re.sub(email_pattern, replacement, content, flags=re.IGNORECASE)

    # 2. Regex pour les numéros de téléphone (locaux, internationaux avec espaces/points/tirets)
    # Détecte les séquences de 8 à 15 chiffres pouvant contenir des séparateurs (+33 6 12 34 56 78, 06.12.34.56.78, 0022507080910, 07-08-09-10-11)
    phone_pattern = r'(?:\+?\d{1,4}[\s.-]*)?(?:\(?\d{2,4}\)?[\s.-]*)?\d{2,4}[\s.-]*\d{2,4}[\s.-]*\d{2,4}(?:[\s.-]*\d{1,4})?'
    
    def replace_phone(match):
        matched_str = match.group(0)
        digits_only = re.sub(r'\D', '', matched_str)
        # Ne masquer que si le nombre de chiffres est compris entre 8 et 15 (évite les années 2026 ou petits nombres)
        if 8 <= len(digits_only) <= 15:
            return replacement
        return matched_str

    content = re.sub(phone_pattern, replace_phone, content)

    # 3. Détection des applications/pseudos externes (WhatsApp, Telegram, Skype, Viber)
    social_pattern = r'\b(whatsapp|wa\.me|telegram|t\.me|viber|skype)\s*[:=-]?\s*([+a-zA-Z0-9_.-]+)?'
    content = re.sub(social_pattern, f"{replacement}", content, flags=re.IGNORECASE)

    return content

