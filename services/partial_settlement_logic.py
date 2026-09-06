"""
Logique métier du paiement partiel (livraison soumise).

Lorsque le prestataire a déposé une livraison jugée incomplète, le client peut
proposer de ne libérer qu'un montant partiel du séquestre. Le prestataire
dispose de 72 h pour accepter (la livraison est alors validée, le montant
proposé versé net de commission et le solde remboursé au client) ou refuser
(le client est alors orienté vers un litige).
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.urls import reverse
from django.utils import timezone

from .escrow_utils import split_escrow
from .models import (
    ServiceRequest,
    Proposal,
    Delivery,
    PartialPaymentProposal,
    Notification,
    Transaction,
    ActivityLog,
)
from .utils import update_provider_stats


def _decision_actor_label(admin_user=None):
    """Nom lisible de celui qui tranche la proposition."""
    if admin_user is not None:
        return admin_user.display_name or admin_user.username or "Administration"
    return None

PARTIAL_PAYMENT_RESPONSE_HOURS = 72


@db_transaction.atomic
def propose_partial_payment(mission, client_user, amount, delivery=None, note=''):
    """
    Le client propose un montant partiel à verser au prestataire.

    Guards : le demandeur est le client, la mission est en cours et payée
    (escrow), le montant est strictement inférieur au séquestre, et aucune
    autre proposition n'est en attente sur la mission.
    """
    locked_mission = (
        ServiceRequest.objects
        .select_for_update()
        .filter(id=mission.id)
        .first()
    )
    if locked_mission is None:
        raise ValidationError("Mission introuvable.")

    if locked_mission.client != client_user:
        raise ValidationError("Seul le client de la mission peut proposer un paiement partiel.")

    if locked_mission.status != ServiceRequest.Status.IN_PROGRESS:
        raise ValidationError("Seules les missions en cours sont concernées.")

    if locked_mission.payment_status != 'escrow':
        raise ValidationError("Aucun fonds séquestré à régler sur cette mission.")

    if PartialPaymentProposal.objects.filter(
        mission=locked_mission,
        status=PartialPaymentProposal.Status.PENDING,
    ).exists():
        raise ValidationError("Une proposition de paiement partiel est déjà en attente.")

    escrow_txn = Transaction.objects.filter(
        service_request=locked_mission,
        status=Transaction.Status.ESCROW,
    ).first()
    if escrow_txn is None:
        raise ValidationError("Impossible de retrouver les fonds séquestrés de la mission.")

    total = Decimal(escrow_txn.amount)
    amount = Decimal(amount)

    if amount <= 0 or amount >= total:
        raise ValidationError(
            f"Le montant proposé doit être compris entre 1 et {int(total) - 1} FCFA "
            f"(utilisez l'acceptation totale pour le montant complet)."
        )

    # Il faut au moins une livraison en attente pour justifier le paiement partiel
    pending_delivery = None
    deliveries = Delivery.objects.filter(service_request=locked_mission, is_accepted=False)
    if delivery is not None:
        pending_delivery = deliveries.filter(id=delivery.id).first()
    else:
        pending_delivery = deliveries.order_by('-created_at').first()
    if pending_delivery is None:
        raise ValidationError("Aucune livraison en attente ne justifie un paiement partiel.")

    accepted_proposal = Proposal.objects.filter(
        service_request=locked_mission,
        status=Proposal.Status.ACCEPTED,
    ).select_related('provider').first()
    provider = accepted_proposal.provider if accepted_proposal else None
    if provider is None:
        raise ValidationError("Aucun prestataire n'est assigné à cette mission.")

    proposal = PartialPaymentProposal.objects.create(
        mission=locked_mission,
        delivery=pending_delivery,
        proposed_by=client_user,
        proposed_amount=amount,
        note=note,
        status=PartialPaymentProposal.Status.PENDING,
        response_deadline=timezone.now() + timedelta(hours=PARTIAL_PAYMENT_RESPONSE_HOURS),
    )

    Notification.objects.create(
        user=provider,
        type=Notification.NotificationType.PARTIAL_PAYMENT_PROPOSED,
        title='Proposition de paiement partiel',
        message=(
            f"{client_user.display_name} propose de vous verser {amount} FCFA "
            f"pour la mission \"{locked_mission.title}\" au lieu de {total} FCFA "
            f"(livraison jugée incomplète). Vous avez 72 h pour répondre."
        ),
        link=reverse('partial_payment_respond', kwargs={'pk': proposal.id}),
    )

    return proposal


@db_transaction.atomic
def respond_to_partial_payment(proposal, user, accept, admin_user=None):
    """
    Réponse du prestataire à une proposition de paiement partiel.

    - accept=True : règle le séquestre (montant proposé au prestataire, solde
      remboursé), valide la livraison et termine la mission.
    - accept=False : refuse la proposition ; le client est orienté vers un litige.

    Si ``admin_user`` est fourni, l'administrateur tranche à la place du
    prestataire (forçage back-office) : les vérifications d'appartenance sont
    levées, mais l'état financier reste celui d'une acceptation/refus normal.
    """
    locked = (
        PartialPaymentProposal.objects
        .select_for_update()
        .select_related('mission', 'delivery', 'proposed_by')
        .filter(id=proposal.id)
        .first()
    )
    if locked is None:
        raise ValidationError("Proposition introuvable.")

    if locked.status != PartialPaymentProposal.Status.PENDING:
        raise ValidationError("Cette proposition a déjà reçu une réponse.")

    mission = locked.mission
    accepted_proposal = Proposal.objects.filter(
        service_request=mission,
        status=Proposal.Status.ACCEPTED,
    ).select_related('provider').first()
    provider = accepted_proposal.provider if accepted_proposal else None

    if admin_user is None:
        if locked.proposed_by == user:
            raise ValidationError("Vous ne pouvez pas répondre à votre propre proposition.")
        if provider is None or user != provider:
            raise ValidationError("Seul le prestataire assigné peut répondre à cette proposition.")
        locked.responded_by = user
    else:
        if provider is None:
            raise ValidationError("Aucun prestataire assigné : proposition non réglable.")
        locked.responded_by = admin_user
    locked.responded_at = timezone.now()

    if not accept:
        locked.status = PartialPaymentProposal.Status.DECLINED
        locked.save(update_fields=['status', 'responded_by', 'responded_at', 'updated_at'])

        actor = _decision_actor_label(admin_user) or (
            provider.display_name if provider else "Le prestataire"
        )
        Notification.objects.create(
            user=locked.proposed_by,
            type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
            title='Paiement partiel refusé',
            message=(
                f"{actor} a refusé votre proposition de "
                f"{locked.proposed_amount} FCFA pour \"{mission.title}\". "
                f"Vous pouvez ouvrir un litige pour trancher."
            ),
            link=reverse('dispute_create', kwargs={'mission_id': mission.id}),
        )
        if admin_user is not None:
            # Le prestataire est aussi informé de la décision de l'administration
            Notification.objects.create(
                user=provider,
                type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
                title='Paiement partiel refusé',
                message=(
                    f"L'administration a refusé la proposition de paiement partiel "
                    f"({locked.proposed_amount} FCFA) du client pour la mission "
                    f"\"{mission.title}\" : les fonds restent en séquestre et la "
                    f"mission se poursuit."
                ),
                link=reverse('provider_proposals'),
            )
            ActivityLog.objects.create(
                user=admin_user,
                action="Paiement partiel refusé (admin)",
                description=(
                    f"L'administration a refusé la proposition de paiement partiel "
                    f"#{locked.id} ({locked.proposed_amount} FCFA) sur la mission "
                    f"#{mission.id} \"{mission.title}\"."
                ),
                ip_address="Système",
            )
            # Email au client et au prestataire (décision forcée de l'administration)
            # — non bloquant : un SMTP injoignable ne doit pas rollbacker l'action.
            from .email_service import send_partial_payment_decision_emails, send_email_task_safely
            send_email_task_safely(send_partial_payment_decision_emails, locked.id)
        return locked

    # ─── Acceptation : règlement effectif des fonds ─────────────────────────
    settlement = split_escrow(mission, provider_amount=locked.proposed_amount)
    if settlement is None:
        raise ValidationError(
            "Les fonds ne sont plus en séquestre : la proposition ne peut plus être honorée."
        )

    if locked.delivery_id:
        Delivery.objects.filter(id=locked.delivery_id, is_accepted=False).update(
            is_accepted=True,
            accepted_at=timezone.now(),
        )

    mission.status = ServiceRequest.Status.COMPLETED
    mission.completed_at = timezone.now()
    mission.save(update_fields=['status', 'completed_at', 'updated_at'])

    locked.status = PartialPaymentProposal.Status.ACCEPTED
    locked.save(update_fields=['status', 'responded_by', 'responded_at', 'updated_at'])

    # Notifications des deux parties
    actor_label = _decision_actor_label(admin_user)
    client_msg = (
        f"{actor_label} a validé votre proposition de "
        f"{settlement['provider_amount']} FCFA pour \"{mission.title}\". "
        f"{settlement['refunded']} FCFA ont été remboursés sur votre portefeuille."
        if actor_label
        else (
            f"Le prestataire a accepté votre proposition de "
            f"{settlement['provider_amount']} FCFA pour \"{mission.title}\". "
            f"{settlement['refunded']} FCFA ont été remboursés sur votre portefeuille."
        )
    )
    Notification.objects.create(
        user=locked.proposed_by,
        type=Notification.NotificationType.PARTIAL_PAYMENT_ACCEPTED,
        title='Paiement partiel accepté',
        message=client_msg,
        link=reverse('client_archives'),
    )
    Notification.objects.create(
        user=provider,
        type=Notification.NotificationType.PARTIAL_PAYMENT_ACCEPTED,
        title='Fonds partiellement libérés',
        message=(
            f"{settlement['provider_net']} FCFA ont été crédités sur votre "
            f"portefeuille pour \"{mission.title}\" (commission "
            f"{settlement['commission']} FCFA déduite)."
        ),
        link=reverse('provider_archives'),
    )

    # Statistiques du prestataire (mission terminée)
    update_provider_stats(provider)

    if admin_user is not None:
        ActivityLog.objects.create(
            user=admin_user,
            action="Paiement partiel accepté (admin)",
            description=(
                f"L'administration a accepté la proposition de paiement partiel "
                f"#{locked.id} : {settlement['provider_amount']} FCFA au prestataire "
                f"(net {settlement['provider_net']} FCFA), {settlement['refunded']} "
                f"FCFA remboursés au client sur la mission #{mission.id}."
            ),
            ip_address="Système",
        )
        # Email au client et au prestataire (décision forcée de l'administration)
        # — non bloquant : un SMTP injoignable ne doit pas rollbacker l'action.
        from .email_service import send_partial_payment_decision_emails, send_email_task_safely
        send_email_task_safely(send_partial_payment_decision_emails, locked.id)

    return locked


@db_transaction.atomic
def auto_decline_overdue_partial_proposals():
    """
    Tâche planifiée : les propositions de paiement partiel sans réponse après
    la date limite sont refusées d'office et le client est orienté vers un litige.
    """
    overdue = PartialPaymentProposal.objects.select_for_update().filter(
        status=PartialPaymentProposal.Status.PENDING,
        response_deadline__lt=timezone.now(),
    )
    count = 0
    for proposal in overdue:
        proposal.status = PartialPaymentProposal.Status.DECLINED
        proposal.responded_at = timezone.now()
        proposal.save(update_fields=['status', 'responded_at', 'updated_at'])

        Notification.objects.create(
            user=proposal.proposed_by,
            type=Notification.NotificationType.PARTIAL_PAYMENT_DECLINED,
            title='Paiement partiel expiré',
            message=(
                f"Le prestataire n'a pas répondu à votre proposition de paiement "
                f"partiel pour \"{proposal.mission.title}\" dans le délai imparti. "
                f"Vous pouvez ouvrir un litige."
            ),
            link=reverse('dispute_create', kwargs={'mission_id': proposal.mission_id}),
        )
        count += 1
    return count
