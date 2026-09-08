import re
from django.db.models import Avg, Count
from django.urls import reverse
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


def get_completion_rate_stats(user):
    """
    Calcule le taux de complétion : missions terminées / (terminées + annulées).

    - Côté client : missions dont il est le client.
    - Côté prestataire : missions liées à ses propositions (cohérent avec
      update_provider_stats / calculate_success_rate).

    Retourne un dict : completed, cancelled, total (terminées + annulées), rate.
    """
    if getattr(user, 'role', None) == 'CLIENT':
        qs = ServiceRequest.objects.filter(client=user)
    else:
        qs = ServiceRequest.objects.filter(proposals__provider=user)
    completed = qs.filter(status='terminee').count()
    cancelled = qs.filter(status='annulee').count()
    total = completed + cancelled
    rate = round(completed / total * 100, 1) if total else 0.0
    return {
        'completed': completed,
        'cancelled': cancelled,
        'total': total,
        'rate': rate,
    }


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
        profile.temps_reponse_moyen = calculate_response_time(provider_user)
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
    Retourne un entier (arrondi à l'heure la plus proche).
    """
    from django.db.models import ExpressionWrapper, fields, F
    stats = Proposal.objects.filter(provider=provider_user).annotate(
        response_time=ExpressionWrapper(
            F('created_at') - F('service_request__created_at'),
            output_field=fields.DurationField()
        )
    ).aggregate(avg_duration=Avg('response_time'))
    
    if stats['avg_duration']:
        return round(stats['avg_duration'].total_seconds() / 3600)
    return 0


def compute_verification_eligibility(user):
    """
    Vérifie si un utilisateur remplit les conditions minimales pour que
    l'admin puisse lui attribuer le badge « Profil Vérifié ».

    Retourne un dict :
        {
            'eligible': bool,       # True si TOUTES les conditions sont remplies
            'conditions': [
                {'label': str, 'ok': bool, 'icon': str},
                ...
            ]
        }

    Les conditions diffèrent selon le rôle :
        - PRESTATAIRE : conditions strictes (profil professionnel complet ≥ 80 %)
        - CLIENT       : conditions légères (identité & contact de base)
    """
    conditions = []

    def check(label, ok, icon):
        conditions.append({'label': label, 'ok': ok, 'icon': icon})

    if user.role == 'PRESTATAIRE':
        # ---- Conditions PRESTATAIRE ----
        check('Numéro de téléphone renseigné', bool(user.phone_number), 'fa-phone')
        check('Photo de profil (avatar)', bool(user.avatar), 'fa-image')
        check('Nom complet (prénom + nom)', bool(user.first_name and user.last_name), 'fa-user')
        check('Biographie rédigée', bool(user.bio), 'fa-align-left')
        check('Ville renseignée', bool(user.city), 'fa-location-dot')

        profile = getattr(user, 'provider_profile', None)
        check('Titre professionnel renseigné', bool(profile and profile.title), 'fa-briefcase')
        check('Compétence principale définie', bool(profile and profile.competence_principale_id), 'fa-star')
        check('Au moins 3 compétences', bool(profile and profile.competences.count() >= 3), 'fa-list-check')
        check('Tarif forfaitaire défini', bool(profile and profile.flat_rate_fcfa), 'fa-coins')

        # Score de complétude ≥ 80 %
        score, _ = compute_provider_profile_completeness(user)
        check('Score de complétude du profil >= 80%', score >= 80, 'fa-chart-bar')

    else:
        # ---- Conditions CLIENT ----
        check('Numéro de téléphone renseigné', bool(user.phone_number), 'fa-phone')
        check('Photo de profil (avatar)', bool(user.avatar), 'fa-image')

        client_profile = getattr(user, 'client_profile', None)
        if client_profile:
            has_any_id = (
                bool(client_profile.identity_document_cni)
                or bool(client_profile.identity_document_autre)
            )
            check(
                "Document d'identité uploadé",
                has_any_id,
                'fa-id-card',
            )
            check(
                'Budget moyen par mission renseigné',
                bool(client_profile.budget_avg),
                'fa-coins',
            )
        else:
            check("Carte d'identité uploadée", False, 'fa-id-card')
            check('Budget moyen par mission renseigné', False, 'fa-coins')

    eligible = all(c['ok'] for c in conditions)
    return {'eligible': eligible, 'conditions': conditions}


def compute_provider_profile_completeness(user):
    """
    Score de complétude du profil prestataire (0-100), étape 1 de la grille de
    vérification. Retourne (score, missing_items) où missing_items est une
    liste de dicts {label, url, icon} pour afficher la checklist sur le dashboard.
    """
    from .models import PortfolioItem

    score = 0
    missing = []
    profile = getattr(user, 'provider_profile', None)

    def add_missing(label, url, icon):
        missing.append({'label': label, 'url': url, 'icon': icon})

    # --- Compte & identité (35 pts) ---
    # Email toujours vérifié (plus de vérification nécessaire)
    score += 10

    if user.phone_number:
        score += 5
    else:
        add_missing('Ajouter votre numéro de téléphone', reverse('profile_edit'), 'fa-phone')

    if user.first_name and user.last_name:
        score += 5
    else:
        add_missing('Renseigner votre nom complet', reverse('profile_edit'), 'fa-user')

    if user.avatar:
        score += 5
    else:
        add_missing('Ajouter une photo de profil', reverse('profile_edit'), 'fa-image')

    if user.bio:
        score += 5
    else:
        add_missing('Rédiger votre biographie', reverse('profile_edit'), 'fa-align-left')

    if user.city:
        score += 5
    else:
        add_missing('Indiquer votre ville', reverse('profile_edit'), 'fa-location-dot')

    # --- Profil professionnel (50 pts) ---
    if profile:
        if profile.title:
            score += 10
        else:
            add_missing('Ajouter votre titre professionnel', reverse('profile_edit'), 'fa-briefcase')

        if profile.competence_principale:
            score += 10
        else:
            add_missing('Choisir votre compétence principale', reverse('profile_edit'), 'fa-star')

        if profile.competences.count() >= 3:
            score += 10
        else:
            add_missing('Ajouter au moins 3 compétences', reverse('profile_edit'), 'fa-list-check')

        if profile.experience_years:
            score += 5
        else:
            add_missing('Indiquer vos années d\'expérience', reverse('profile_edit'), 'fa-calendar')

        if profile.flat_rate_fcfa:
            score += 10
        else:
            add_missing('Définir votre tarif forfaitaire', reverse('profile_edit'), 'fa-coins')

        if profile.cv_file:
            score += 5
        else:
            add_missing('Ajouter votre CV', reverse('profile_edit'), 'fa-file-pdf')

        if profile.disponibilite:
            score += 5
        else:
            add_missing('Préciser votre disponibilité', reverse('profile_edit'), 'fa-clock')
    else:
        score += 0
        add_missing('Compléter votre profil professionnel', reverse('profile_edit'), 'fa-briefcase')

    # --- Preuves de compétence (15 pts) ---
    if profile and profile.educations.exists():
        score += 5
    else:
        add_missing('Ajouter vos formations / diplômes', reverse('provider_educations'), 'fa-graduation-cap')

    if PortfolioItem.objects.filter(provider=user).exists():
        score += 10
    else:
        add_missing('Ajouter au moins un projet à votre portfolio', reverse('provider_portfolio'), 'fa-folder-open')

    return min(score, 100), missing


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
    des plans payants (Premium/Business) sont réellement appliquées.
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


# ============================================================
# Protection anti-contournement de la plateforme (messagerie)
# ============================================================

# 1. Adresses e-mail (normales et obfusquées, français inclus) :
#    user@example.com | user [at] example [dot] com | user(at)example(dot)com
#    user at gmail dot com | user arobase gmail point com | user chez gmail POINT com
# Séparateurs "@" acceptés : @, [at], (at), {at}, arobase, chez, at (mot)
# + point/dot (l'email peut être écrit sans @ : "user point gmail point com")
# Séparateurs de domaine acceptés : ., [dot], (dot), {dot}, point, dot (mot)
EMAIL_PATTERN = re.compile(
    r'\b[A-Za-z0-9._%+-]+'  # partie locale
    r'\s*(?:@|\[\s*at\s*\]|\(\s*at\s*\)|\{\s*at\s*\}|arobase|chez|\bat\b|point|dot)\s*'  # @
    r'[A-Za-z0-9-]+'  # domaine
    r'(?:\s*(?:\.|\[\s*dot\s*\]|\(\s*dot\s*\)|\{\s*dot\s*\}|point|dot)\s*[A-Za-z0-9-]+)+'  # .tld
    r'\b',
    flags=re.IGNORECASE
)

# 2. Numéros de téléphone (locaux, internationaux avec espaces/points/tirets/parenthèses)
# Détecte les séquences de 8 à 15 chiffres pouvant contenir des séparateurs
# (+33 6 12 34 56 78, 06.12.34.56.78, 0022507080910, 07-08-09-10-11, (70) 00 00 00)
PHONE_PATTERN = re.compile(
    r'(?:\+?\d{1,4}[\s.-]*)?(?:\(?\d{2,4}\)?[\s.-]*)?\d{2,4}[\s.-]*\d{2,4}[\s.-]*\d{2,4}(?:[\s.-]*\d{1,4})?'
)

# 3. Applications / pseudos externes (WhatsApp, Telegram, Skype, Viber)
SOCIAL_PATTERN = re.compile(
    r'\b(whatsapp|wa\.me|telegram|t\.me|viber|skype)\s*[:=-]?\s*([+a-zA-Z0-9_.-]+)?',
    flags=re.IGNORECASE
)

CONTACT_LABELS = {
    'email': 'une adresse email',
    'telephone': 'un numéro de téléphone',
    'social': 'une application externe (WhatsApp, Telegram, Skype, Viber…)',
}


def _is_phone_like(match) -> bool:
    """Vrai si la séquence comporte 8 à 15 chiffres (évite les années, prix courts…)."""
    digits_only = re.sub(r'\D', '', match.group(0))
    return 8 <= len(digits_only) <= 15


def can_view_mission_brief(user, mission) -> bool:
    """
    Droit de consulter une mission (et télécharger son cahier de charges) :
    - le client propriétaire, les admins et le super admin : toujours ;
    - tout prestataire authentifié (modèle Upwork) pour les missions ouvertes.
    """
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser or getattr(user, 'role', '') == 'ADMIN':
        return True
    if mission.client_id == user.id:
        return True
    return getattr(user, 'role', '') == 'PRESTATAIRE'


def detect_contact_info(content) -> list:
    """
    Détecte les coordonnées de contact direct (email, téléphone, application externe)
    dans un texte. Retourne la liste des types trouvés : ['email'], ['telephone'],
    ['social'], ['email', 'telephone'], … (liste vide si aucun).
    Utilisé pour BLOQUER l'envoi d'un message contenant des coordonnées.
    """
    if not content:
        return []

    found = []
    if EMAIL_PATTERN.search(content):
        found.append('email')
    if any(_is_phone_like(m) for m in PHONE_PATTERN.finditer(content)):
        found.append('telephone')
    if SOCIAL_PATTERN.search(content):
        found.append('social')
    return found


def contact_blocked_message(found_types) -> str:
    """Message d'avertissement affiché à l'expéditeur quand l'envoi est bloqué."""
    labels = [CONTACT_LABELS[t] for t in found_types]
    detail = " et ".join(labels)
    return (
        f"⚠️ Envoi bloqué : votre message contient {detail}. "
        "Les coordonnées de contact direct sont interdites sur Linker pour "
        "protéger les deux parties. Toutes les communications passent par la "
        "messagerie sécurisée de la plateforme."
    )


def sanitize_message_content(content: str) -> str:
    """
    Filet de sécurité : masque toute coordonnée qui aurait échappé au blocage
    (appliqué dans Message.save() sur tous les canaux d'envoi).
    """
    if not content:
        return content

    replacement = "[coordonnée masquée par la plateforme]"

    content = EMAIL_PATTERN.sub(replacement, content)

    def replace_phone(match):
        if _is_phone_like(match):
            return replacement
        return match.group(0)

    content = PHONE_PATTERN.sub(replace_phone, content)
    content = SOCIAL_PATTERN.sub(replacement, content)

    return content


def extract_text_from_pdf(file_obj) -> str:
    """
    Extrait le texte d'un PDF avec PyPDF2 (dégradation gracieuse : chaîne
    vide si la librairie est absente, fichier illisible ou scanné sans
    couche texte). Utilisé pour la modération des cahiers des charges —
    les coordonnées (email, téléphone) doivent être détectées quel que
    soit le format du document téléversé.
    """
    try:
        from PyPDF2 import PdfReader
    except ImportError:
        return ''
    try:
        file_obj.seek(0)
        reader = PdfReader(file_obj)
        pages_text = []
        for page in reader.pages:
            try:
                pages_text.append(page.extract_text() or '')
            except Exception:
                pages_text.append('')
        return '\n'.join(pages_text)
    except Exception:
        return ''
    finally:
        try:
            file_obj.seek(0)
        except Exception:
            pass

