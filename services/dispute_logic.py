from django.utils import timezone
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.db import transaction
from django.contrib.auth import get_user_model
from .models import ServiceRequest, Dispute, DisputeEvidence, Notification, ActivityLog

User = get_user_model()

@transaction.atomic
def open_dispute(mission: ServiceRequest, user: User, reason: str, description: str, files=None):
    """
    Ouvre un litige sur une mission, gèle les paiements et notifie l'autre partie.
    """
    if mission.is_frozen:
        raise ValidationError("La mission est déjà gelée (un litige est peut-être déjà en cours).")
    
    if mission.status in [ServiceRequest.Status.DRAFT, ServiceRequest.Status.CANCELLED, ServiceRequest.Status.ARCHIVED]:
        raise ValidationError("Impossible d'ouvrir un litige pour cette mission vu son statut.")

    if mission.disputes.filter(status__in=[Dispute.Status.OPEN, Dispute.Status.PENDING_RESPONSE, Dispute.Status.IN_ARBITRATION]).exists():
        raise ValidationError("Un litige est déjà actif pour cette mission.")

    # Trouver l'autre partie
    client = mission.client
    accepted_proposal = mission.proposals.filter(status='accepted').first()
    provider = accepted_proposal.provider if accepted_proposal else None

    if user != client and user != provider:
        raise ValidationError("Vous n'êtes pas impliqué dans cette mission.")

    if not provider:
        raise ValidationError("Aucun prestataire n'est assigné à cette mission.")

    opposing_user = client if user == provider else provider

    deadline = timezone.now() + timedelta(hours=72)
    
    dispute = Dispute.objects.create(
        mission=mission,
        opened_by=user,
        reason=reason,
        description=description,
        status=Dispute.Status.PENDING_RESPONSE,
        response_deadline=deadline
    )

    if files:
        for file in files:
            DisputeEvidence.objects.create(dispute=dispute, submitted_by=user, file=file)

    mission.is_frozen = True
    mission.save(update_fields=['is_frozen'])

    Notification.objects.create(
        user=opposing_user,
        type=Notification.NotificationType.DISPUTE_OPENED,
        title=f"Un litige a été ouvert sur la mission {mission.title}",
        message=f"{user.username} a ouvert un litige. Vous avez 72h pour répondre.",
        link=f"/disputes/{dispute.id}/"
    )

    return dispute

@transaction.atomic
def respond_to_dispute(dispute: Dispute, user: User, response_text: str, files=None):
    """
    Enregistre la réponse de la partie adverse.
    """
    if dispute.status != Dispute.Status.PENDING_RESPONSE:
        raise ValidationError("Ce litige n'est pas en attente de réponse.")
    
    if user == dispute.opened_by:
        raise ValidationError("Vous ne pouvez pas répondre à un litige que vous avez ouvert.")
    
    client = dispute.mission.client
    accepted_proposal = dispute.mission.proposals.filter(status='accepted').first()
    provider = accepted_proposal.provider if accepted_proposal else None

    if user != client and user != provider:
        raise ValidationError("Vous n'êtes pas impliqué dans ce litige.")

    if timezone.now() > dispute.response_deadline:
        raise ValidationError("Le délai de réponse est dépassé.")

    dispute.opposing_response = response_text
    dispute.status = Dispute.Status.IN_ARBITRATION
    dispute.save(update_fields=['opposing_response', 'status', 'updated_at'])

    if files:
        for file in files:
            DisputeEvidence.objects.create(dispute=dispute, submitted_by=user, file=file)

    # Notifier l'admin ?
    # Ici, on pourrait envoyer un email ou une notif aux superusers
    
    return dispute

@transaction.atomic
def resolve_dispute(dispute: Dispute, admin_user: User, decision: str, split_percentage: int = None, notes: str = ""):
    """
    Résout un litige par un administrateur.
    """
    if dispute.status not in [Dispute.Status.PENDING_RESPONSE, Dispute.Status.IN_ARBITRATION]:
        raise ValidationError("Le litige ne peut pas être résolu dans son état actuel.")
        
    dispute.status = decision
    dispute.resolution_notes = notes
    dispute.resolution_split_percentage = split_percentage
    dispute.resolved_by = admin_user
    dispute.resolved_at = timezone.now()
    dispute.save()

    mission = dispute.mission
    mission.is_frozen = False
    
    if decision == Dispute.Status.RESOLVED_PROVIDER:
        # Libérer les fonds pour le prestataire
        mission.payment_status = 'paid'
    elif decision == Dispute.Status.RESOLVED_CLIENT:
        # Rembourser le client
        mission.payment_status = 'refunded'
    elif decision == Dispute.Status.RESOLVED_SPLIT:
        # Partage
        mission.payment_status = 'refunded' # Ou autre gestion spécifique

    mission.save(update_fields=['is_frozen', 'payment_status', 'updated_at'])

    client = mission.client
    accepted_proposal = mission.proposals.filter(status='accepted').first()
    provider = accepted_proposal.provider if accepted_proposal else None

    # Notifier les deux parties
    for u in [client, provider]:
        if u:
            Notification.objects.create(
                user=u,
                type=Notification.NotificationType.DISPUTE_RESOLVED,
                title=f"Décision rendue: Litige sur {mission.title}",
                message="L'administration a rendu sa décision sur le litige.",
                link=f"/disputes/{dispute.id}/"
            )

    # Journalisation
    ActivityLog.objects.create(
        user=admin_user,
        action="resolve_dispute",
        description=f"Le litige #{dispute.id} a été résolu: {decision}",
        ip_address="Système"
    )

    return dispute
