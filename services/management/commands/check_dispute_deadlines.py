from django.core.management.base import BaseCommand
from django.utils import timezone
from services.models import Dispute

class Command(BaseCommand):
    help = 'Vérifie les délais de réponse des litiges et les passe en arbitrage si dépassés.'

    def handle(self, *args, **kwargs):
        now = timezone.now()
        
        # Trouver les litiges en attente de réponse dont le délai est dépassé
        overdue_disputes = Dispute.objects.filter(
            status=Dispute.Status.PENDING_RESPONSE,
            response_deadline__lt=now
        )
        
        count = overdue_disputes.count()
        if count == 0:
            self.stdout.write(self.style.SUCCESS("Aucun litige dépassé trouvé."))
            return

        for dispute in overdue_disputes:
            dispute.status = Dispute.Status.IN_ARBITRATION
            dispute.opposing_response = "*Réponse non reçue dans les délais. Passage automatique en arbitrage.*"
            dispute.save(update_fields=['status', 'opposing_response', 'updated_at'])
            
            # Optionnel: Notifier l'admin
            self.stdout.write(self.style.SUCCESS(f"Litige #{dispute.id} passé en arbitrage (délai dépassé)."))

        self.stdout.write(self.style.SUCCESS(f"{count} litige(s) mis à jour."))
