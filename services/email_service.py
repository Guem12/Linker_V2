from django.core.mail import send_mail
from django.conf import settings
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from celery import shared_task
import logging
import functools
import threading
import sys
from django.db import close_old_connections, transaction as db_transaction

logger = logging.getLogger(__name__)


def send_email_task_safely(task_func, *args, **kwargs):
    """
    Déclenche une tâche d'envoi d'email sans jamais faire échouer l'action
    appelante (résolution de litige, décision d'annulation, etc.).

    - Celery réel   : la tâche part sur le broker ; un SMTP injoignable ne
      coûtera que des retries puis une erreur loguée dans le worker.
    - ALWAYS_EAGER  : l'exécution synchrone dans la transaction est neutralisée
      si la base n'a pas encore commité (sinon la tâche lirait un état obsolète
      ou expirerait le timeout SMTP et ferait **rollbacker** toute la vue) ; le
      filtre ``transaction.on_commit`` la reporte après le commit.

    Les tâches d'email de ce module attrapent déjà toutes leurs exceptions :
    le risque bloquant vient uniquement de la connexion SMTP synchronisée, ce
    que ``EMAIL_TIMEOUT`` + le report post-commit éliminent.
    """
    try:
        db_transaction.on_commit(lambda: task_func.delay(*args, **kwargs))
    except Exception as e:
        # Aucune circonstance ne justifie de rollbacker la requête pour un email.
        logger.error(f"Impossible de planifier l'email ({task_func.__name__}) : {e}")


def async_if_eager(task_func):
    """
    Décorateur pour exécuter une tâche dans un thread d'arrière-plan
    si CELERY_TASK_ALWAYS_EAGER est activé (évite de bloquer la requête HTTP).
    """
    @functools.wraps(task_func)
    def wrapper(*args, **kwargs):
        if getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
            # En test, exécution synchrone : les assertions sur mail.outbox
            # doivent voir l'email immédiatement (pas de course avec le thread).
            if 'test' in sys.argv:
                return task_func(*args, **kwargs)
            def thread_target():
                try:
                    task_func(*args, **kwargs)
                except Exception as e:
                    logger.error(f"Erreur dans le thread asynchrone d'email : {e}")
                finally:
                    close_old_connections()
            threading.Thread(target=thread_target).start()
        else:
            return task_func(*args, **kwargs)
    return wrapper

class EmailService:
    @staticmethod
    def send_simple_email(recipient_email, subject, message):
        """Envoyer un email simple en texte brut."""
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient_email],
                fail_silently=False
            )
            logger.info(f"Simple email sent to {recipient_email}")
            return True
        except Exception as e:
            logger.error(f"Error sending simple email to {recipient_email}: {e}")
            return False

    @staticmethod
    def send_email_verification(user, code):
        """Envoyer le code de vérification email à l'utilisateur."""
        try:
            subject = "Vérifiez votre adresse email - Linker"
            context = {
                'user': user,
                'code': code,
                'site_url': settings.SITE_URL
            }
            # Tentative d'utilisation d'un template HTML si disponible
            try:
                html_message = render_to_string('registration/emails/verify_email.html', context)
                plain_message = strip_tags(html_message)
            except Exception:
                plain_message = f"Bonjour {user.get_full_name() or user.username},\n\nVotre code de vérification Linker est : {code}\n\nL'équipe Linker"
                html_message = None

            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=False
            )
            logger.info(f"Verification email sent to {user.email}")
            return True
        except Exception as e:
            logger.error(f"Error sending verification email to {user.email}: {e}")
            return False

@shared_task
@async_if_eager
def send_new_proposal_email(proposal_id):
    """Envoyer un email au client lorsqu'un prestataire fait une nouvelle proposition"""
    from .models import Proposal
    try:
        proposal = Proposal.objects.select_related('service_request', 'service_request__client', 'provider').get(id=proposal_id)
        subject = f"🎉 Nouvelle proposition pour votre mission : {proposal.service_request.title}"
        
        context = {
            'proposal': proposal,
            'service_request': proposal.service_request,
            'provider': proposal.provider,
            'client': proposal.service_request.client,
            'site_url': settings.SITE_URL
        }
        
        html_message = render_to_string('services/emails/new_proposal.html', context)
        plain_message = strip_tags(html_message)
        
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[proposal.service_request.client.email],
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email de nouvelle proposition envoyé à {proposal.service_request.client.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de nouvelle proposition: {e}")

@shared_task
@async_if_eager
def send_proposal_accepted_email(proposal_id):
    """Envoyer un email au prestataire lorsque sa proposition est acceptée"""
    from .models import Proposal
    try:
        proposal = Proposal.objects.select_related('service_request', 'service_request__client', 'provider').get(id=proposal_id)
        subject = f"✅ Proposition acceptée pour : {proposal.service_request.title}"
        
        context = {
            'proposal': proposal,
            'service_request': proposal.service_request,
            'provider': proposal.provider,
            'client': proposal.service_request.client,
            'site_url': settings.SITE_URL
        }
        
        html_message = render_to_string('services/emails/proposal_accepted.html', context)
        plain_message = strip_tags(html_message)
        
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[proposal.provider.email],
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email de proposition acceptée envoyé à {proposal.provider.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de proposition acceptée: {e}")

@shared_task
@async_if_eager
def send_proposal_rejected_email(proposal_id):
    """Envoyer un email au prestataire lorsque sa proposition est refusée"""
    from .models import Proposal
    try:
        proposal = Proposal.objects.select_related('service_request', 'service_request__client', 'provider').get(id=proposal_id)
        subject = f"❌ Proposition refusée pour : {proposal.service_request.title}"
        
        context = {
            'proposal': proposal,
            'service_request': proposal.service_request,
            'provider': proposal.provider,
            'client': proposal.service_request.client,
            'site_url': settings.SITE_URL
        }
        
        html_message = render_to_string('services/emails/proposal_rejected.html', context)
        plain_message = strip_tags(html_message)
        
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[proposal.provider.email],
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email de proposition refusée envoyé à {proposal.provider.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de proposition refusée: {e}")

@shared_task
@async_if_eager
def send_new_request_email(service_request_id):
    """Envoyer un email aux prestataires qualifiés pour une nouvelle demande"""
    from .models import ServiceRequest
    from accounts.models import ProviderProfile
    try:
        service_request = ServiceRequest.objects.get(id=service_request_id)
        from accounts.models import ProviderProfile
        from django.db.models import Q
        from django.core.mail import get_connection, EmailMultiAlternatives
        
        providers = ProviderProfile.objects.filter(
            disponibilite='immediate',
            user__is_active=True,
            user__is_deleted=False,
        ).filter(
            Q(competences__in=service_request.competences_requises.all()) |
            Q(categorie_experience=service_request.category.name) if service_request.category else Q()
        ).distinct()
        
        subject = f"🔔 Nouvelle mission correspondant à votre profil : {service_request.title}"
        
        if providers.exists():
            with get_connection() as connection:
                for profile in providers:
                    context = {
                        'service_request': service_request,
                        'provider': profile.user,
                        'profile': profile,
                        'site_url': settings.SITE_URL
                    }
                    
                    html_message = render_to_string('services/emails/new_matching_request.html', context)
                    plain_message = strip_tags(html_message)
                    
                    email = EmailMultiAlternatives(
                        subject=subject,
                        body=plain_message,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to=[profile.user.email],
                        connection=connection
                    )
                    email.attach_alternative(html_message, "text/html")
                    email.send(fail_silently=False)
        logger.info(f"Emails de nouvelle demande envoyés à {providers.count()} prestataires")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi des emails de nouvelle demande: {e}")

@shared_task
@async_if_eager
def send_mission_completed_email(service_request_id):
    """Envoyer un email lorsque une mission est marquée comme terminée"""
    from .models import ServiceRequest, Proposal
    try:
        service_request = ServiceRequest.objects.select_related('client').get(id=service_request_id)
        subject = f"🎯 Mission terminée : {service_request.title}"
        
        accepted_proposal = Proposal.objects.filter(service_request=service_request, status='accepted').select_related('provider').first()
        provider = accepted_proposal.provider if accepted_proposal else None
        
        context = {
            'service_request': service_request,
            'client': service_request.client,
            'provider': provider,
            'site_url': settings.SITE_URL
        }
        
        html_message = render_to_string('services/emails/mission_completed.html', context)
        plain_message = strip_tags(html_message)
        
        recipients = [service_request.client.email]
        if provider:
            recipients.append(provider.email)
        
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email de mission terminée envoyé à {', '.join(recipients)}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de mission terminée: {e}")

@shared_task
@async_if_eager
def send_digest_email(user, notifications):
    """Envoyer un email digest récapitulatif des notifications"""
    try:
        subject = "📊 Votre résumé hebdomadaire Linker"
        context = {
            'user': user,
            'notifications': notifications,
            'site_url': settings.SITE_URL
        }
        html_message = render_to_string('services/emails/digest.html', context)
        plain_message = strip_tags(html_message)
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email digest envoyé à {user.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email digest: {e}")


@shared_task
@async_if_eager
def send_daily_digests():
    """
    Tâche planifiée (Celery Beat) : envoie chaque jour un email récapitulatif
    aux utilisateurs ayant des notifications non lues.
    """
    from .models import Notification
    from django.contrib.auth import get_user_model
    from django.db.models import Count
    try:
        User = get_user_model()
        user_ids = list(
            Notification.objects.filter(is_read=False)
            .values('user_id')
            .annotate(total=Count('id'))
            .filter(total__gt=0)
            .values_list('user_id', flat=True)
        )
        sent = 0
        for user_id in user_ids:
            user = User.objects.filter(id=user_id).first()
            if not user or not user.email:
                continue
            notifications = list(
                Notification.objects.filter(user_id=user_id, is_read=False)
                .order_by('-created_at')[:20]
            )
            if notifications:
                send_digest_email(user, notifications)
                sent += 1
        logger.info(f"Digest quotidien : {sent} email(s) envoyé(s).")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi des digests : {e}")


@shared_task
@async_if_eager
def send_password_reset_email_task(subject, message, html_message, recipient_list):
    """Tâche Celery pour l'envoi asynchrone des emails de réinitialisation de mot de passe."""
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipient_list,
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email de réinitialisation envoyé à {recipient_list}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de réinitialisation: {e}")

@shared_task
@async_if_eager
def send_mission_deadline_alert_email(proposal_id):
    """Envoyer un email d'alerte lorsque la mission arrive à échéance"""
    from .models import Proposal
    try:
        proposal = Proposal.objects.select_related('service_request', 'service_request__client', 'provider').get(id=proposal_id)
        service_request = proposal.service_request
        
        subject = f"⚠️ Échéance atteinte pour la mission : {service_request.title}"
        
        context = {
            'proposal': proposal,
            'service_request': service_request,
            'provider': proposal.provider,
            'client': service_request.client,
            'site_url': settings.SITE_URL
        }
        
        html_message = render_to_string('services/emails/mission_deadline_alert.html', context)
        plain_message = strip_tags(html_message)
        
        recipients = [service_request.client.email, proposal.provider.email]
        
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email d'alerte d'échéance envoyé à {', '.join(recipients)}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email d'alerte d'échéance: {e}")

@shared_task
def check_mission_deadlines_and_alert():
    """Tâche planifiée pour vérifier les échéances des missions et alerter"""
    from .models import Proposal
    from django.utils import timezone
    try:
        today = timezone.now().date()
        
        # Récupérer les propositions acceptées pour les missions en cours dont le délai est aujourd'hui
        proposals_due_today = Proposal.objects.filter(
            status='accepted',
            service_request__status='en_cours',
            service_request__deadline=today
        ).values_list('id', flat=True)
        
        for proposal_id in proposals_due_today:
            send_mission_deadline_alert_email.delay(proposal_id)
            
        logger.info(f"Vérification des échéances terminée: {len(proposals_due_today)} alertes déclenchées.")
    except Exception as e:
        logger.error(f"Erreur lors de la vérification des échéances: {e}")


# ---------------------------------------------------------------------------
# Décisions d'annulation & de paiement partiel
# (réponses utilisateur, forçage admin ou décisions automatiques)
# ---------------------------------------------------------------------------

@shared_task
@async_if_eager
def send_cancellation_decision_emails(cancellation_request_id, other_party_id=None, actor_label=None, auto=False, notify_other=True):
    """
    Envoie un email aux parties impliquées dans une décision de demande
    d'annulation (acceptée → mission annulée / refusée → litige).

    - ``other_party_id`` : partie adverse (le demandeur est lu depuis la demande) ;
    - ``actor_label``    : nom de celui qui tranche (``None`` → « L'administration ») ;
    - ``auto``           : décision automatique (délai de 48 h expiré) ;
    - ``notify_other``   : envoyer aussi un email à la partie adverse.
    """
    from .models import CancellationRequest, Proposal
    from django.contrib.auth import get_user_model
    try:
        cr = CancellationRequest.objects.select_related(
            'mission', 'requested_by'
        ).get(id=cancellation_request_id)
        mission = cr.mission
        decision = cr.status

        if decision not in (
            CancellationRequest.Status.ACCEPTED,
            CancellationRequest.Status.DECLINED,
        ):
            # Encore en attente (course avec la transaction) : rien à envoyer
            return

        accepted = decision == CancellationRequest.Status.ACCEPTED
        is_admin = actor_label is None and not auto
        if is_admin:
            actor_label = "L'administration"

        requester = cr.requested_by
        requester_name = (
            requester.get_full_name() or requester.display_name or requester.username
        )

        other_party = None
        if notify_other:
            if other_party_id is not None:
                User = get_user_model()
                other_party = User.objects.filter(id=other_party_id).first()
            if other_party is None:
                # Repli : déduction depuis la proposition acceptée / annulée
                proposal = Proposal.objects.filter(
                    service_request=mission,
                    status__in=[Proposal.Status.ACCEPTED, Proposal.Status.CANCELLED],
                ).select_related('provider').first()
                provider = proposal.provider if proposal else None
                other_party = provider if requester == mission.client else mission.client

        refunded = mission.payment_status == 'refunded'

        recipients = [(requester, True)]
        if other_party is not None:
            recipients.append((other_party, False))

        for party, is_requester in recipients:
            if not party.email:
                continue
            context = {
                'recipient': party,
                'is_requester': is_requester,
                'is_admin': is_admin,
                'actor_label': actor_label,
                'auto': auto,
                'mission': mission,
                'requester_name': requester_name,
                'decision': decision,
                'accepted': accepted,
                'refunded': refunded,
                'reason': cr.reason,
                'site_url': settings.SITE_URL,
            }
            html_message = render_to_string(
                'services/emails/cancellation_decision.html', context
            )
            plain_message = strip_tags(html_message)

            if is_requester:
                subject = (
                    "✅ Demande d'annulation acceptée"
                    if accepted
                    else "Demande d'annulation refusée"
                )
            else:
                if accepted:
                    subject = (
                        "Mission annulée par l'administration"
                        if is_admin
                        else ("Mission annulée automatiquement" if auto else "Mission annulée")
                    )
                else:
                    subject = "Demande d'annulation refusée par l'administration"

            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[party.email],
                html_message=html_message,
                fail_silently=False,
            )
            logger.info(f"Email de décision d'annulation envoyé à {party.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de décision d'annulation : {e}")


@shared_task
@async_if_eager
def send_partial_payment_decision_emails(proposal_id, actor_label=None, auto=False, notify_provider=True):
    """
    Envoie un email au client (et au prestataire si demandé) lors d'une décision
    de proposition de paiement partiel (acceptée → règlement du séquestre /
    refusée → litige).

    - ``actor_label``    : nom de celui qui tranche (``None`` → « L'administration ») ;
    - ``auto``           : décision automatique (délai de 72 h expiré) ;
    - ``notify_provider``: envoyer aussi un email au prestataire.
    """
    from .models import PartialPaymentProposal, Proposal, Transaction
    from decimal import Decimal
    try:
        pp = PartialPaymentProposal.objects.select_related(
            'mission', 'proposed_by'
        ).get(id=proposal_id)
        mission = pp.mission
        decision = pp.status

        if decision not in (
            PartialPaymentProposal.Status.ACCEPTED,
            PartialPaymentProposal.Status.DECLINED,
        ):
            # Encore en attente (course avec la transaction) : rien à envoyer
            return

        accepted = decision == PartialPaymentProposal.Status.ACCEPTED
        is_admin = actor_label is None and not auto
        if is_admin:
            actor_label = "L'administration"

        client = pp.proposed_by
        proposed_amount = pp.proposed_amount

        proposal = Proposal.objects.filter(
            service_request=mission,
            status=Proposal.Status.ACCEPTED,
        ).select_related('provider').first()
        provider = proposal.provider if proposal else None

        total = commission = provider_net = refunded = None
        if accepted:
            released = Transaction.objects.filter(
                service_request=mission,
                status=Transaction.Status.RELEASED,
            ).first()
            if released is not None:
                total = released.amount
                commission = released.commission_fcfa or Decimal('0')
                provider_net = proposed_amount - commission
                refunded = total - proposed_amount
        else:
            escrow = Transaction.objects.filter(
                service_request=mission,
                status=Transaction.Status.ESCROW,
            ).first()
            if escrow is not None:
                total = escrow.amount

        def _fmt(value):
            return f"{value:,.0f}" if value is not None else None

        context_base = {
            'mission': mission,
            'decision': decision,
            'accepted': accepted,
            'is_admin': is_admin,
            'actor_label': actor_label,
            'auto': auto,
            'proposed_amount': _fmt(proposed_amount),
            'total': _fmt(total),
            'provider_net': _fmt(provider_net),
            'commission': _fmt(commission),
            'refunded': _fmt(refunded),
            'note': pp.note,
            'site_url': settings.SITE_URL,
        }

        recipients = [(client, True)]
        if provider is not None and notify_provider:
            recipients.append((provider, False))

        for party, is_client in recipients:
            if not party.email:
                continue
            context = dict(context_base)
            context.update({'recipient': party, 'is_client': is_client})
            html_message = render_to_string(
                'services/emails/partial_payment_decision.html', context
            )
            plain_message = strip_tags(html_message)

            if is_client:
                subject = (
                    "Paiement partiel accepté"
                    if accepted
                    else "Paiement partiel refusé"
                )
            else:
                subject = (
                    "Fonds partiellement libérés"
                    if accepted
                    else "Paiement partiel refusé par l'administration"
                )

            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[party.email],
                html_message=html_message,
                fail_silently=False,
            )
            logger.info(
                f"Email de décision de paiement partiel envoyé à {party.email}"
            )
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email de paiement partiel : {e}")


# ---------------------------------------------------------------------------
# Sécurité transactionnelle — Nettoyage des PENDING bloqués
# ---------------------------------------------------------------------------

@shared_task
def cancel_stale_pending_transactions():
    """
    Annule automatiquement les transactions restées en statut PENDING depuis
    plus de 30 minutes.

    Contexte de sécurité :
    Une perte de connexion pendant l'initiation d'un paiement peut laisser une
    transaction en état PENDING indéfiniment, empêchant l'utilisateur de relancer
    le paiement (la vue d'idempotence redirige vers la transaction existante).
    Cette tâche planifiée (Celery Beat, toutes les 30 min) détecte ces transactions
    orphelines, les annule proprement et notifie l'utilisateur pour qu'il puisse
    initier un nouveau paiement.

    Machine à états :
        PENDING (> 30 min) → FAILED  +  Notification utilisateur
    """
    from .models import Transaction, Notification
    from django.utils import timezone
    from datetime import timedelta

    threshold = timezone.now() - timedelta(minutes=30)

    stale_txns = Transaction.objects.filter(
        status=Transaction.Status.PENDING,
        created_at__lt=threshold
    ).select_related('user')

    cancelled_count = 0

    for txn in stale_txns:
        try:
            with db_transaction.atomic():
                # Re-vérifier le statut sous verrou pour éviter une race condition
                # avec une confirmation simultanée de l'utilisateur.
                locked_txn = (
                    Transaction.objects
                    .select_for_update()
                    .filter(id=txn.id, status=Transaction.Status.PENDING)
                    .first()
                )

                if locked_txn is None:
                    # Déjà traitée entre-temps — on ignore
                    continue

                locked_txn.status = Transaction.Status.FAILED
                locked_txn.save(update_fields=['status'])

                Notification.objects.create(
                    user=txn.user,
                    type=Notification.NotificationType.PAYMENT_RECEIVED,
                    title="Paiement expiré — Session interrompue",
                    message=(
                        f"Votre paiement de {txn.amount:,.0f} FCFA a expiré suite à une "
                        f"interruption de connexion. Vous pouvez relancer le paiement depuis "
                        f"votre tableau de bord."
                    ),
                )

                cancelled_count += 1

        except Exception as e:
            logger.error(
                f"Erreur lors de l'annulation de la transaction PENDING #{txn.id} : {e}"
            )

    if cancelled_count > 0:
        logger.warning(
            f"[Sécurité] {cancelled_count} transaction(s) PENDING bloquée(s) annulée(s) "
            f"après 30 min d'inactivité."
        )
    else:
        logger.info("[Sécurité] Aucune transaction PENDING bloquée détectée.")

    return cancelled_count


@shared_task
def auto_validate_deliveries():
    """
    Valide automatiquement les livraisons en attente depuis plus de 7 jours.

    Cette tâche planifiée (Celery Beat, tous les jours à 2h00) reproduit
    le comportement décrit dans le cahier des charges : « En l'absence de
    validation ou de contestation, les fonds sont automatiquement libérés
    au prestataire après un délai de sept jours. »

    Logique :
    1. Sélectionne les livraisons non acceptées (is_accepted=False)
       créées il y a plus de 7 jours.
    2. Ignore les missions ayant un litige actif (IssueReport non résolu).
    3. Pour chaque livraison éligible :
       a. Marque la livraison comme acceptée.
       b. Libère les fonds ESCROW : déduction de la commission,
          transfert du net au wallet du prestataire.
       c. Notifie le prestataire et le client.
       d. Enregistre un ActivityLog.
    """
    from .models import (
        Delivery, Transaction, ServiceRequest, ActivityLog, Notification,
        PlatformConfig, PlatformWallet
    )
    from django.utils import timezone
    from datetime import timedelta

    threshold_date = timezone.now() - timedelta(days=7)

    pending_deliveries = Delivery.objects.filter(
        is_accepted=False,
        created_at__lte=threshold_date
    )

    validated_count = 0

    for delivery in pending_deliveries:
        service_request = delivery.service_request

        # Ignorer les missions avec un litige actif
        has_active_issue = (
            service_request.issue_reports
            .exclude(status='resolu')
            .exists()
        )
        if has_active_issue:
            logger.info(
                f"[Auto-Validation] Mission #{service_request.id} ignorée "
                f"(litige en cours)."
            )
            continue

        # Ignorer les missions avec une proposition de paiement partiel en attente
        # (le client peut vouloir un règlement réduit avant la libération auto).
        if service_request.partial_payment_proposals.filter(
            status='en_attente'
        ).exists():
            logger.info(
                f"[Auto-Validation] Mission #{service_request.id} ignorée "
                f"(proposition de paiement partiel en attente)."
            )
            continue

        try:
            with db_transaction.atomic():
                # Verrou pessimiste sur la livraison
                locked_delivery = (
                    Delivery.objects
                    .select_for_update()
                    .filter(id=delivery.id, is_accepted=False)
                    .first()
                )
                if locked_delivery is None:
                    continue

                locked_delivery.is_accepted = True
                locked_delivery.save(update_fields=['is_accepted'])

                if service_request.payment_status != 'escrow':
                    continue

                txn = (
                    Transaction.objects
                    .select_for_update()
                    .filter(
                        service_request=service_request,
                        status=Transaction.Status.ESCROW
                    )
                    .first()
                )
                if txn is None:
                    continue

                txn.status = Transaction.Status.RELEASED
                txn.save(update_fields=['status'])

                service_request.payment_status = 'paid'
                service_request.status = ServiceRequest.Status.COMPLETED
                service_request.save(
                    update_fields=['payment_status', 'status']
                )

                accepted_proposal = (
                    service_request.proposals
                    .filter(status='accepted')
                    .first()
                )
                if accepted_proposal:
                    wallet = accepted_proposal.provider.wallet

                    rate = PlatformConfig.get_commission_rate()
                    commission = txn.amount * rate
                    net_amount = txn.amount - commission

                    txn.commission_rate = rate
                    txn.commission_fcfa = commission
                    txn.save(
                        update_fields=['commission_rate', 'commission_fcfa']
                    )

                    platform_wallet = PlatformWallet.get_wallet()
                    platform_wallet.balance += commission
                    platform_wallet.total_earned += commission
                    platform_wallet.save(
                        update_fields=['balance', 'total_earned']
                    )

                    wallet.pending_balance -= txn.amount
                    wallet.balance += net_amount
                    wallet.save(
                        update_fields=['pending_balance', 'balance']
                    )

                    # Notifications
                    Notification.objects.create(
                        user=accepted_proposal.provider,
                        type=Notification.NotificationType.MISSION_ENDED,
                        title='Mission terminée automatiquement',
                        message=f'Les fonds pour {service_request.title} ont été libérés (délai de 7j écoulé).',
                        link='#'
                    )
                    Notification.objects.create(
                        user=service_request.client,
                        type=Notification.NotificationType.MISSION_ENDED,
                        title='Mission validée automatiquement',
                        message=f'La livraison pour {service_request.title} a été validée automatiquement après 7 jours.',
                        link='#'
                    )

                    ActivityLog.objects.create(
                        user=service_request.client,
                        action="Validation Automatique",
                        description=(
                            f"Validation automatique après 7j pour la "
                            f"mission #{service_request.id}. "
                            f"Net: {net_amount} FCFA"
                        )
                    )

                validated_count += 1
                logger.info(
                    f"[Auto-Validation] Mission #{service_request.id} "
                    f"validée automatiquement."
                )

        except Exception as e:
            logger.error(
                f"[Auto-Validation] Erreur pour la mission "
                f"#{service_request.id} : {e}"
            )

    if validated_count > 0:
        logger.warning(
            f"[Auto-Validation] {validated_count} mission(s) validée(s) "
            f"automatiquement."
        )
    else:
        logger.info("[Auto-Validation] Aucune livraison à valider.")

    return validated_count


@shared_task
def process_overdue_cancellation_requests():
    """
    Tâche planifiée : traite les demandes d'annulation expirées (auto-
    acceptation après 48 h) et les propositions de paiement partiel expirées
    (auto-refus). Délègue à services.cancel_logic.process_overdue_requests.
    """
    from services.cancel_logic import process_overdue_requests
    return process_overdue_requests()
