from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from services.models import Notification

class Command(BaseCommand):
    help = 'Supprime les notifications lues de plus de 30 jours pour libérer de l\'espace dans la base de données'

    def handle(self, *args, **options):
        # Calculer la date limite (il y a 30 jours)
        limit_date = timezone.now() - timedelta(days=30)
        
        # Trouver les notifications lues et plus anciennes que la limite
        old_notifications = Notification.objects.filter(
            is_read=True,
            created_at__lt=limit_date
        )
        
        count = old_notifications.count()
        if count > 0:
            old_notifications.delete()
            self.stdout.write(self.style.SUCCESS(f'Succès : {count} notifications obsolètes ont été supprimées.'))
        else:
            self.stdout.write(self.style.SUCCESS('Aucune notification obsolète à supprimer.'))
