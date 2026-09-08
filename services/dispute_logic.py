from decimal import Decimal
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.db import transaction
from django.contrib.auth import get_user_model
from .models import (
    ServiceRequest, Dispute, DisputeEvidence, Notification, ActivityLog,
    Transaction,
)
from .escrow_utils import split_escrow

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

    # Un litige déjà tranché par l'administration est définitif : les fonds du
    # séquestre ont été réglés (versés / remboursés / partagés). Rouvrir un
    # litige n'aurait plus rien à arbitrer et perturberait la comptabilité des
    # wallets. Toute réclamation passe désormais par le support.
    if mission.disputes.filter(status__in=[
        Dispute.Status.RESOLVED_CLIENT,
        Dispute.Status.RESOLVED_PROVIDER,
        Dispute.Status.RESOLVED_SPLIT,
    ]).exists():
        raise ValidationError(
            "Cette mission a déjà fait l'objet d'un litige tranché par l'administration : "
            "la décision est définitive et les fonds ont été réglés. Contactez le support "
            "pour toute réclamation."
        )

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
        link=reverse('dispute_detail', args=[dispute.id])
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

    # Normalisation défensive : le formulaire peut soumettre une chaîne vide
    # (champ caché du partage) — ne jamais la laisser atteindre le champ entier.
    if split_percentage == '' or split_percentage is None:
        split_percentage = None
    else:
        try:
            split_percentage = int(split_percentage)
        except (TypeError, ValueError):
            raise ValidationError("La part du client doit être un pourcentage valide.")
        
    dispute.status = decision
    dispute.resolution_notes = notes
    dispute.resolution_split_percentage = split_percentage
    dispute.resolved_by = admin_user
    dispute.resolved_at = timezone.now()
    dispute.save()

    mission = dispute.mission
    mission.is_frozen = False

    # ─── Règlement réel des fonds séquestrés ────────────────────────────────
    # split_percentage = part du client en % (le reste va au prestataire).
    escrow_txn = Transaction.objects.filter(
        service_request=mission,
        status=Transaction.Status.ESCROW,
    ).first()
    escrow_total = escrow_txn.amount if escrow_txn else None

    provider_amount = None  # None → tout au prestataire
    if decision == Dispute.Status.RESOLVED_PROVIDER:
        provider_amount = escrow_total
    elif decision == Dispute.Status.RESOLVED_CLIENT:
        provider_amount = Decimal('0') if escrow_total is not None else None
    elif decision == Dispute.Status.RESOLVED_SPLIT:
        client_percent = split_percentage if split_percentage is not None else 50
        if escrow_total is not None:
            provider_amount = escrow_total * (Decimal(100) - client_percent) / Decimal(100)

    settlement = None
    if provider_amount is not None:
        settlement = split_escrow(mission, provider_amount=provider_amount)

    if settlement is None:
        # Aucun séquestre actif : on conserve le comportement historique
        mission.payment_status = 'paid' if decision == Dispute.Status.RESOLVED_PROVIDER else 'refunded'
        mission.save(update_fields=['is_frozen', 'payment_status', 'updated_at'])
    else:
        # Les fonds ont été réglés par split_escrow (payment_status mis à jour) ;
        # on enregistre uniquement le dégel ici.
        mission.save(update_fields=['is_frozen', 'updated_at'])

    settlement_note = ""
    if settlement:
        settlement_note = (
            f" Prestataire : {settlement['provider_amount']} FCFA "
            f"(net {settlement['provider_net']} FCFA, commission "
            f"{settlement['commission']} FCFA) — Remboursé client : "
            f"{settlement['refunded']} FCFA."
        )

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
                message=f"L'administration a rendu sa décision sur le litige.{settlement_note}",
                link=reverse('dispute_detail', args=[dispute.id])
            )

    # Journalisation
    ActivityLog.objects.create(
        user=admin_user,
        action="resolve_dispute",
        description=(
            f"Le litige #{dispute.id} a été résolu: {decision}.{settlement_note}"
        ),
        ip_address="Système"
    )

    return dispute
