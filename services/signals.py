"""
Signaux de l'application services.
"""
from django.db.models.signals import post_save, post_delete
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


@receiver(post_save, sender='services.Review')
@receiver(post_delete, sender='services.Review')
def refresh_provider_reputation_on_review(sender, instance, **kwargs):
    """
    Recalcule automatiquement les statistiques (réputation, taux de succès,
    missions terminées…) du prestataire dès qu'un avis est créé OU supprimé
    (notamment via la modération admin). Évite toute dérive entre le score
    stocké dans ProviderProfile et la moyenne réelle des avis.
    """
    provider = instance.provider
    if provider is None or getattr(provider, 'pk', None) is None:
        return  # prestataire supprimé en cascade : rien à mettre à jour
    from .utils import update_provider_stats
    update_provider_stats(provider)
