from django.core.mail import send_mail
from django.conf import settings
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from celery import shared_task
import logging
import functools
import threading
from django.db import close_old_connections, transaction as db_transaction

logger = logging.getLogger(__name__)

def async_if_eager(task_func):
    """
    Décorateur pour exécuter une tâche dans un thread d'arrière-plan
    si CELERY_TASK_ALWAYS_EAGER est activé (évite de bloquer la requête HTTP).
    """
    @functools.wraps(task_func)
    def wrapper(*args, **kwargs):
        if getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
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
            user__is_active=True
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
def send_account_manager_assigned_email(subscription_id, manager_id):
    """
    Envoyer un email au client quand un gestionnaire de compte dédié lui est
    assigné, avec ses coordonnées complètes.
    """
    from .models import Subscription, AccountManager
    try:
        subscription = Subscription.objects.select_related('user', 'plan').filter(id=subscription_id).first()
        manager = AccountManager.objects.select_related('user').filter(id=manager_id).first()
        if not subscription or not manager:
            logger.warning(
                f"Email gestionnaire non envoyé : subscription={subscription_id}, manager={manager_id}"
            )
            return

        role = getattr(subscription.user, 'role', None)
        dashboard_name = 'provider_dashboard' if role == 'PRESTATAIRE' else 'client_dashboard'
        from django.urls import reverse
        dashboard_url = f"{settings.SITE_URL}{reverse(dashboard_name)}"

        subject = "👋 Votre gestionnaire de compte dédié Linker"
        context = {
            'user': subscription.user,
            'manager': manager,
            'plan': subscription.plan,
            'site_url': settings.SITE_URL,
            'dashboard_url': dashboard_url,
        }

        html_message = render_to_string('services/emails/account_manager_assigned.html', context)
        plain_message = strip_tags(html_message)

        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[subscription.user.email],
            html_message=html_message,
            fail_silently=False
        )
        logger.info(f"Email gestionnaire de compte envoyé à {subscription.user.email}")
    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email gestionnaire de compte : {e}")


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