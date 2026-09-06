from django.core.management.base import BaseCommand

from services.cancel_logic import process_overdue_requests


class Command(BaseCommand):
    help = (
        "Traite les demandes d'annulation expirées (auto-acceptation après "
        "48 h) et les propositions de paiement partiel expirées (auto-refus)."
    )

    def handle(self, *args, **kwargs):
        result = process_overdue_requests()
        self.stdout.write(self.style.SUCCESS(
            f"Traitement terminé : {result['auto_cancelled']} annulation(s) "
            f"auto-acceptée(s), {result['auto_declined_partial']} proposition(s) "
            f"de paiement partiel auto-refusée(s)."
        ))
