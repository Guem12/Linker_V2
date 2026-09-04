from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import User, ClientProfile, ProviderProfile

@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        if instance.role == User.Role.CLIENT:
            ClientProfile.objects.get_or_create(user=instance)
        elif instance.role == User.Role.PRESTATAIRE:
            ProviderProfile.objects.get_or_create(user=instance)

        # Création du portefeuille pour chaque nouvel utilisateur (Client ou Prestataire)
        from django.apps import apps
        Wallet = apps.get_model('services', 'Wallet')
        Wallet.objects.get_or_create(user=instance)

