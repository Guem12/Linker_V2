"""
Signaux de l'application services.

Attribution automatique d'un gestionnaire de compte dédié aux abonnés
Business / Entreprise, dès qu'un abonnement concerné est activé
(paiement simulé, activation démo, activation admin, seed, etc.).
"""
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse

from .models import AccountManager, Notification, Subscription, SupportMessage, SupportTicket


def _is_business_plan(plan):
    name = (plan.name or '').lower() if plan else ''
    return 'business' in name or 'entreprise' in name


@receiver(post_save, sender=Subscription)
def assign_account_manager_on_activation(sender, instance, **kwargs):
    """
    À l'activation d'un abonnement Business/Entreprise, assigne automatiquement
    le gestionnaire actif le moins chargé, s'il n'y en a pas encore.

    Un gestionnaire déjà assigné (manuellement par un admin, ou
    automatiquement) est toujours conservé.

    Utilise QuerySet.update() pour ne pas redéclencher le signal (pas de
    récursion) et pour ne pas re-sauvegarder l'objet.
    """
    # Attribution manuelle effectuée par un admin : on ne la modifie pas.
    if getattr(instance, '_skip_manager_auto_assign', False):
        return

    if not instance.is_active:
        return

    if not _is_business_plan(instance.plan):
        return

    if instance.managed_by_id:
        return

    manager = AccountManager.get_next_available()
    if manager:
        Subscription.objects.filter(pk=instance.pk).update(managed_by=manager)
        # Synchroniser l'instance en mémoire pour qu'une future save() ne
        # reparte pas d'un état vide et ne re-déclenche pas l'assignation.
        instance.managed_by = manager
        notify_account_manager_assigned(instance, manager)


def notify_account_manager_assigned(subscription, manager):
    """
    Crée une notification pour l'utilisateur d'un abonnement quand un
    gestionnaire de compte dédié lui est assigné, avec ses coordonnées.
    """
    if not subscription or not manager or not subscription.user_id:
        return

    # Ne pas spammer : pas de nouvelle notification si une notification de ce
    # type est encore non lue (ex : réactivation répétée du même abonnement).
    if Notification.objects.filter(
        user_id=subscription.user_id,
        type=Notification.NotificationType.ACCOUNT_MANAGER_ASSIGNED,
        is_read=False,
    ).exists():
        return

    contact = []
    if manager.email:
        contact.append(f"Email : {manager.email}")
    if manager.phone_number:
        contact.append(f"Tél : {manager.phone_number}")
    if manager.whatsapp_available and manager.phone_number:
        contact.append("WhatsApp : disponible")
    details = " — ".join(contact) if contact else "Contactez-nous pour plus d'informations."

    role = getattr(subscription.user, 'role', None)
    link = reverse('provider_dashboard') if role == 'PRESTATAIRE' else reverse('client_dashboard')

    Notification.objects.create(
        user_id=subscription.user_id,
        type=Notification.NotificationType.ACCOUNT_MANAGER_ASSIGNED,
        title="Votre gestionnaire de compte dédié",
        message=(
            f"Votre gestionnaire {manager.display_name} ({manager.title or 'Gestionnaire de compte'}) "
            f"est à votre disposition pour vous accompagner. {details}"
        ),
        link=link,
    )

    # Email avec les coordonnées complètes du gestionnaire.
    from .email_service import send_account_manager_assigned_email
    send_account_manager_assigned_email.delay(subscription.pk, manager.pk)


@receiver(post_save, sender=SupportMessage)
def record_first_support_response(sender, instance, **kwargs):
    """
    Enregistre l'heure de la première réponse de l'équipe (is_admin_reply=True)
    sur le ticket, pour mesurer le SLA « réponse en moins de 2 heures ».
    """
    if not instance.is_admin_reply:
        return
    if instance.ticket.first_response_at is not None:
        return
    SupportTicket.objects.filter(pk=instance.ticket_id).update(
        first_response_at=instance.created_at
    )
