"""
Signaux de l'application services.
"""
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Notification, SupportMessage, SupportTicket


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
