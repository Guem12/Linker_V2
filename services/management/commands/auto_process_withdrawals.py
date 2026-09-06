"""
Commande : marque comme payés les retraits auto-approuvés restés en suspens.

Contexte : un retrait sous le seuil d'auto-approbation (PlatformConfig) est
traité automatiquement à la création (statut TRAITÉE + transaction de suivi,
voir WithdrawalRequest.apply_auto_processing). Cette commande est un filet de
sécurité : elle finalise toute demande encore bloquée en AUTO_APPROVED
(ex. échec applicatif entre la création et le traitement automatique, ou
lignes créées avant l'automatisation). Aucun retrait PENDING n'est touché :
ceux-là attendent légitimement une décision admin.

Usage :
    python manage.py auto_process_withdrawals            # traite + affiche le bilan
    python manage.py auto_process_withdrawals --dry-run  # liste sans modifier
"""
from django.core.management.base import BaseCommand
from django.db import transaction as db_transaction

from services.models import WithdrawalRequest


class Command(BaseCommand):
    help = (
        "Marque comme payés les retraits auto-approuvés restés en statut "
        "AUTO_APPROVED (statut TRAITÉE + transaction de suivi), sans "
        "intervention admin. Les retraits PENDING ne sont jamais touchés."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help="Affiche ce qui serait traité sans modifier la base.",
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']

        stuck = WithdrawalRequest.objects.filter(
            status=WithdrawalRequest.Status.AUTO_APPROVED
        ).select_related('provider')

        count = stuck.count()
        if count == 0:
            self.stdout.write(self.style.SUCCESS(
                "Aucun retrait auto-approuvé en attente de finalisation. Rien à faire."
            ))
            return

        total_fcfa = 0
        processed = 0
        for withdrawal in stuck:
            if dry_run:
                self.stdout.write(self.style.WARNING(
                    f"[DRY-RUN] Serait finalisé : WDR-{withdrawal.id} — "
                    f"{withdrawal.provider.username} — {withdrawal.amount} FCFA"
                ))
            else:
                with db_transaction.atomic():
                    # Idempotent : passe en PROCESSED + crée la transaction
                    # de suivi (une seule fois).
                    withdrawal.apply_auto_processing()
                self.stdout.write(self.style.SUCCESS(
                    f"Finalisé : WDR-{withdrawal.id} — "
                    f"{withdrawal.provider.username} — {withdrawal.amount} FCFA "
                    f"(transaction de suivi créée)"
                ))
            processed += 1
            total_fcfa += int(withdrawal.amount)

        if dry_run:
            self.stdout.write(self.style.WARNING(
                f"[DRY-RUN] {processed} retrait(s) serait(sont) finalisé(s) "
                f"pour un total de {total_fcfa:,} FCFA.".replace(',', ' ')
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Terminé : {processed} retrait(s) auto-approuvé(s) marqué(s) "
                f"comme payé(s) pour un total de {total_fcfa:,} FCFA.".replace(',', ' ')
            ))
