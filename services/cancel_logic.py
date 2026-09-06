"""
Logique métier d'annulation des missions en cours.

Permet au client ou au prestataire assigné (proposition acceptée) d'annuler
une mission au statut 'en_cours'. Si les fonds sont en séquestre (escrow),
ils sont intégralement remboursés au wallet du client, la transaction est
annulée et une transaction REFUND est créée pour l'audit. La mission passe
au statut 'annulee', l'autre partie est notifiée et les statistiques du
prestataire sont recalculées.
"""
from decimal import Decimal
from datetime import timedelta
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.urls import reverse
from django.utils import timezone

from .models import (
    ServiceRequest,
    Proposal,
    Transaction,
    Wallet,
    Notification,
    ActivityLog,
    Dispute,
    CancellationRequest,
)
from .partial_settlement_logic import auto_decline_overdue_partial_proposals
from .utils import update_provider_stats


# Statuts de litige considérés comme « actifs » (gel des fonds en cours)
_ACTIVE_DISPUTE_STATUSES = [
    Dispute.Status.OPEN,
    Dispute.Status.PENDING_RESPONSE,
    Dispute.Status.IN_ARBITRATION,
]

# Délai de réponse d'une demande d'annulation (modèle Fiverr : 48 h)
CANCELLATION_RESPONSE_HOURS = 48


@db_transaction.atomic
def cancel_in_progress_mission(mission, user, reason=""):
    """
    Annule une mission en cours.

    Conditions :
    - la mission doit être au statut 'en_cours' ;
    - l'utilisateur doit être le client ou le prestataire de la proposition
      acceptée ;
    - aucun litige actif ne doit être ouvert sur la mission (fonds gelés).

    Effets :
    - remboursement intégral de l'escrow au wallet du client (si payé) ;
    - transaction escrow annulée + transaction REFUND créée pour l'audit ;
    - proposition acceptée passée au statut 'cancelled' ;
    - mission passée au statut 'annulee' ;
    - notification de l'autre partie + ActivityLog ;
    - recalcul des statistiques du prestataire (missions annulées, taux de
      succès, etc.).
    """
    # Verrou pessimiste sur la mission pour éviter les doubles annulations
    locked_mission = (
        ServiceRequest.objects
        .select_for_update()
        .select_related('client')
        .filter(id=mission.id)
        .first()
    )
    if locked_mission is None:
        raise ValidationError("Mission introuvable.")

    if locked_mission.status != ServiceRequest.Status.IN_PROGRESS:
        raise ValidationError(
            "Seules les missions en cours peuvent être annulées via ce parcours."
        )

    accepted_proposal = (
        Proposal.objects
        .select_for_update()
        .filter(service_request=locked_mission, status=Proposal.Status.ACCEPTED)
        .select_related('provider')
        .first()
    )
    provider = accepted_proposal.provider if accepted_proposal else None

    is_client = user == locked_mission.client
    is_provider = provider is not None and user == provider
    if not (is_client or is_provider):
        raise ValidationError("Vous n'êtes pas impliqué dans cette mission.")

    has_active_dispute = locked_mission.disputes.filter(
        status__in=_ACTIVE_DISPUTE_STATUSES
    ).exists()
    if locked_mission.is_frozen or has_active_dispute:
        raise ValidationError(
            "Un litige est en cours sur cette mission : les fonds sont gelés. "
            "Résolvez d'abord le litige avant d'annuler la mission."
        )

    other_party = provider if is_client else locked_mission.client
    canceller_name = (
        user.get_full_name() or user.display_name or user.username
    )

    # ─── Remboursement du séquestre (si la mission a été payée) ──────────────
    refund_amount = Decimal('0')
    if locked_mission.payment_status == 'escrow':
        escrow_txn = (
            Transaction.objects
            .select_for_update()
            .filter(
                service_request=locked_mission,
                status=Transaction.Status.ESCROW,
            )
            .first()
        )
        if escrow_txn is not None:
            amount = escrow_txn.amount
            refund_amount = Decimal(amount)

            # Rendre les fonds au wallet du client
            client_wallet, _ = Wallet.objects.get_or_create(
                user=locked_mission.client
            )
            client_wallet.balance += amount
            client_wallet.save(update_fields=['balance'])

            # Retirer les fonds du séquestre du prestataire
            if provider is not None:
                provider_wallet, _ = Wallet.objects.get_or_create(user=provider)
                provider_wallet.pending_balance -= amount
                provider_wallet.save(update_fields=['pending_balance'])

            # Annuler la transaction escrow + tracer le remboursement
            escrow_txn.status = Transaction.Status.CANCELLED
            escrow_txn.save(update_fields=['status'])

            Transaction.objects.create(
                user=locked_mission.client,
                amount=amount,
                transaction_type=Transaction.Type.REFUND,
                status=Transaction.Status.SUCCESS,
                payment_id=f'REF-{str(uuid.uuid4())[:20]}',
                service_request=locked_mission,
            )

            locked_mission.payment_status = 'refunded'

    # ─── Clôture de la proposition acceptée ──────────────────────────────────
    if accepted_proposal is not None:
        accepted_proposal.status = Proposal.Status.CANCELLED
        accepted_proposal.save(update_fields=['status', 'updated_at'])

    # ─── Annulation de la mission ────────────────────────────────────────────
    locked_mission.status = ServiceRequest.Status.CANCELLED
    locked_mission.save(update_fields=['status', 'payment_status', 'updated_at'])

    # ─── Notification de l'autre partie ──────────────────────────────────────
    if other_party is not None:
        if other_party.role == 'PRESTATAIRE':
            link = reverse('provider_proposals')
        else:
            link = reverse('client_archives')

        refund_note = (
            f" Les fonds séquestrés ({refund_amount} FCFA) ont été remboursés au client."
            if refund_amount > 0
            else ""
        )
        Notification.objects.create(
            user=other_party,
            type=Notification.NotificationType.MISSION_CANCELLED,
            title="Mission annulée",
            message=(
                f"{canceller_name} a annulé la mission \"{locked_mission.title}\"."
                f"{refund_note}"
                + (f" Raison : {reason}" if reason else "")
            ),
            link=link,
        )

    # ─── Journalisation (audit) ──────────────────────────────────────────────
    reason_note = f" — Raison : {reason}" if reason else ""
    refund_note_audit = (
        f" — Remboursé au client : {refund_amount} FCFA"
        if refund_amount > 0
        else ""
    )
    ActivityLog.objects.create(
        user=user,
        action="Mission Annulée",
        description=(
            f"Mission #{locked_mission.id} \"{locked_mission.title}\" annulée "
            f"par {canceller_name}.{refund_note_audit}{reason_note}"
        ),
        ip_address="Système",
    )

    # ─── Mise à jour des statistiques du prestataire ─────────────────────────
    if provider is not None:
        update_provider_stats(provider)

    return {
        'refunded': refund_amount,
        'cancelled_by': user,
    }


def _other_party(mission, user, provider=None):
    """Retourne l'autre partie impliquée dans la mission."""
    if provider is None:
        accepted = mission.proposals.filter(status=Proposal.Status.ACCEPTED).first()
        provider = accepted.provider if accepted else None
    if user == mission.client:
        return provider
    return mission.client


def _notify_cancellation_accepted(requester, mission):
    """Notification de fin (demande acceptée / auto-acceptée) au demandeur."""
    if requester.role == 'PRESTATAIRE':
        link = reverse('provider_proposals')
    else:
        link = reverse('client_archives')
    Notification.objects.create(
        user=requester,
        type=Notification.NotificationType.CANCELLATION_ACCEPTED,
        title="Demande d'annulation acceptée",
        message=(
            f"Votre demande d'annulation de la mission \"{mission.title}\" "
            f"a été acceptée : la mission est annulée et l'escrow a été "
            f"remboursé au client."
        ),
        link=link,
    )


@db_transaction.atomic
def request_mission_cancellation(mission, user, reason=""):
    """
    Crée une demande bilatérale d'annulation (48 h pour répondre).

    Le demandeur doit être le client ou le prestataire assigné. La mission
    doit être en cours et sans litige actif. Un seul PENDING est autorisé.
    """
    locked_mission = (
        ServiceRequest.objects
        .select_for_update()
        .select_related('client')
        .filter(id=mission.id)
        .first()
    )
    if locked_mission is None:
        raise ValidationError("Mission introuvable.")

    if locked_mission.status != ServiceRequest.Status.IN_PROGRESS:
        raise ValidationError(
            "Seules les missions en cours peuvent faire l'objet d'une demande d'annulation."
        )
    if locked_mission.payment_status in ('paid', 'refunded'):
        raise ValidationError(
            "Les fonds de cette mission ont déjà été réglés (versés ou remboursés, "
            "notamment après une décision de litige) : contactez le support pour "
            "toute réclamation."
        )

    accepted = (
        Proposal.objects
        .filter(service_request=locked_mission, status=Proposal.Status.ACCEPTED)
        .select_related('provider')
        .first()
    )
    provider = accepted.provider if accepted else None

    if user != locked_mission.client and not (provider and user == provider):
        raise ValidationError("Vous n'êtes pas impliqué dans cette mission.")

    has_active_dispute = locked_mission.disputes.filter(
        status__in=_ACTIVE_DISPUTE_STATUSES
    ).exists()
    if locked_mission.is_frozen or has_active_dispute:
        raise ValidationError(
            "Un litige est en cours sur cette mission : retirez d'abord le litige "
            "avant de demander une annulation."
        )

    if CancellationRequest.objects.filter(
        mission=locked_mission,
        status=CancellationRequest.Status.PENDING,
    ).exists():
        raise ValidationError("Une demande d'annulation est déjà en attente sur cette mission.")

    cancellation_request = CancellationRequest.objects.create(
        mission=locked_mission,
        requested_by=user,
        reason=reason,
        status=CancellationRequest.Status.PENDING,
        response_deadline=timezone.now() + timedelta(hours=CANCELLATION_RESPONSE_HOURS),
    )

    opposing = _other_party(locked_mission, user, provider=provider)
    if opposing is not None:
        requester_name = user.get_full_name() or user.display_name or user.username
        Notification.objects.create(
            user=opposing,
            type=Notification.NotificationType.CANCELLATION_REQUESTED,
            title='Demande d\'annulation de mission',
            message=(
                f"{requester_name} souhaite annuler la mission "
                f"\"{locked_mission.title}\". Vous avez {CANCELLATION_RESPONSE_HOURS} h "
                f"pour accepter ou refuser (sans réponse, la mission sera "
                f"automatiquement annulée et l'escrow remboursé)."
                + (f" Raison : {reason}" if reason else "")
            ),
            link=reverse('cancellation_request_respond', kwargs={'pk': cancellation_request.id}),
        )

    return cancellation_request


@db_transaction.atomic
def respond_to_cancellation_request(cancellation_request, user, accept, admin_user=None):
    """
    Réponse (acceptation ou refus) à une demande d'annulation.

    - accept=True  → la mission est annulée (moteur unilatéral) : escrow
      remboursé au client, proposition clôturée, notifications + stats.
    - accept=False → refus : le demandeur est orienté vers un litige.

    Si ``admin_user`` est fourni (forçage back-office), l'administrateur
    tranche à la place de la partie adverse : les vérifications d'appartenance
    sont levées, mais le reste du traitement est identique.
    """
    locked = (
        CancellationRequest.objects
        .select_for_update()
        .select_related('mission', 'requested_by')
        .filter(id=cancellation_request.id)
        .first()
    )
    if locked is None:
        raise ValidationError("Demande introuvable.")
    if locked.status != CancellationRequest.Status.PENDING:
        raise ValidationError("Cette demande a déjà reçu une réponse.")
    if admin_user is None and user == locked.requested_by:
        raise ValidationError("Vous ne pouvez pas répondre à votre propre demande.")

    mission = locked.mission
    accepted = Proposal.objects.filter(
        service_request=mission,
        status=Proposal.Status.ACCEPTED,
    ).select_related('provider').first()
    provider = accepted.provider if accepted else None

    if admin_user is None:
        if user != mission.client and not (provider and user == provider):
            raise ValidationError("Vous n'êtes pas impliqué dans cette mission.")

    responder = admin_user or user

    if not accept:
        locked.status = CancellationRequest.Status.DECLINED
        locked.responded_by = responder
        locked.responded_at = timezone.now()
        locked.save(update_fields=['status', 'responded_by', 'responded_at', 'updated_at'])

        actor_label = (
            admin_user.display_name or admin_user.username
            if admin_user is not None
            else (user.display_name or user.username)
        )
        Notification.objects.create(
            user=locked.requested_by,
            type=Notification.NotificationType.CANCELLATION_DECLINED,
            title='Demande d\'annulation refusée',
            message=(
                f"{actor_label} a refusé votre demande d'annulation de la "
                f"mission \"{mission.title}\". Vous pouvez ouvrir un litige pour "
                f"trancher le différend."
            ),
            link=reverse('dispute_create', kwargs={'mission_id': mission.id}),
        )
        if admin_user is not None:
            # La partie adverse est aussi informée de la décision de l'administration
            other_party = _other_party(mission, locked.requested_by, provider=provider)
            if other_party is not None:
                Notification.objects.create(
                    user=other_party,
                    type=Notification.NotificationType.CANCELLATION_DECLINED,
                    title="Demande d'annulation refusée",
                    message=(
                        f"L'administration a refusé la demande d'annulation de la "
                        f"mission \"{mission.title}\" : la mission reste en cours "
                        f"et les fonds séquestrés sont conservés."
                    ),
                    link=(
                        reverse('provider_proposals')
                        if other_party.role == 'PRESTATAIRE'
                        else reverse('client_archives')
                    ),
                )
            ActivityLog.objects.create(
                user=admin_user,
                action="Annulation refusée (admin)",
                description=(
                    f"L'administration a refusé la demande d'annulation "
                    f"#{locked.id} sur la mission #{mission.id} \"{mission.title}\"."
                ),
                ip_address="Système",
            )
            # Email aux deux parties (décision forcée de l'administration) —
            # non bloquant : un SMTP injoignable ne doit pas rollbacker l'action.
            if other_party is not None:
                from .email_service import send_cancellation_decision_emails, send_email_task_safely
                send_email_task_safely(
                    send_cancellation_decision_emails,
                    locked.id,
                    other_party_id=other_party.id,
                )
        return locked

    # Acceptation : on exécute l'annulation (le moteur valide l'état de la mission)
    result = cancel_in_progress_mission(
        mission=mission,
        user=locked.requested_by,
        reason=locked.reason,
    )

    locked.status = CancellationRequest.Status.ACCEPTED
    locked.responded_by = responder
    locked.responded_at = timezone.now()
    locked.save(update_fields=['status', 'responded_by', 'responded_at', 'updated_at'])

    _notify_cancellation_accepted(locked.requested_by, mission)

    if admin_user is not None:
        ActivityLog.objects.create(
            user=admin_user,
            action="Annulation acceptée (admin)",
            description=(
                f"L'administration a accepté la demande d'annulation #{locked.id} "
                f"de la mission #{mission.id} \"{mission.title}\" "
                f"(remboursement escrow : {result['refunded']} FCFA)."
            ),
            ip_address="Système",
        )
        # Email aux deux parties (décision forcée de l'administration) —
        # non bloquant : un SMTP injoignable ne doit pas rollbacker l'action.
        other_party = _other_party(mission, locked.requested_by, provider=provider)
        if other_party is not None:
            from .email_service import send_cancellation_decision_emails, send_email_task_safely
            send_email_task_safely(
                send_cancellation_decision_emails,
                locked.id,
                other_party_id=other_party.id,
            )
    return locked


@db_transaction.atomic
def auto_accept_overdue_cancellation_requests():
    """
    Tâche planifiée : toute demande d'annulation sans réponse après 48 h est
    automatiquement acceptée (modèle Fiverr) si la mission est toujours
    annulable, sinon elle est clôturée comme refusée.
    """
    now = timezone.now()
    overdue = CancellationRequest.objects.select_for_update().filter(
        status=CancellationRequest.Status.PENDING,
        response_deadline__lt=now,
    )
    auto_accepted = 0

    for cancellation_request in overdue:
        mission = cancellation_request.mission
        try:
            if mission.status != ServiceRequest.Status.IN_PROGRESS:
                raise ValidationError("La mission n'est plus en cours.")
            cancel_in_progress_mission(
                mission=mission,
                user=cancellation_request.requested_by,
                reason=cancellation_request.reason,
            )
            cancellation_request.status = CancellationRequest.Status.ACCEPTED
            cancellation_request.responded_at = now
            cancellation_request.save(
                update_fields=['status', 'responded_at', 'updated_at']
            )
            _notify_cancellation_accepted(cancellation_request.requested_by, mission)
            auto_accepted += 1
        except ValidationError:
            cancellation_request.status = CancellationRequest.Status.DECLINED
            cancellation_request.responded_at = now
            cancellation_request.save(
                update_fields=['status', 'responded_at', 'updated_at']
            )

    return auto_accepted


def process_overdue_requests():
    """
    Point d'entrée de la tâche planifiée : traite les demandes d'annulation
    expirées (auto-acceptation) et les propositions de paiement partiel
    expirées (auto-refus).
    """
    auto_cancelled = auto_accept_overdue_cancellation_requests()
    auto_declined_partial = auto_decline_overdue_partial_proposals()
    return {
        'auto_cancelled': auto_cancelled,
        'auto_declined_partial': auto_declined_partial,
    }
