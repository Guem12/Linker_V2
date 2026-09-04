"""
Recalcule les commissions des transactions RELEASED qui ont commission_rate=0.

Ces transactions ont été libérées avant le correctif qui ajoutait
la déduction de commission automatique. Cette commande recalcule
et met à jour :
  - commission_rate
  - commission_fcfa sur la transaction
  - wallet plateforme (balance + total_earned)

Usage :
  python manage.py recalculate_commissions          # Dry-run
  python manage.py recalculate_commissions --apply   # Appliquer
"""
from decimal import Decimal
from django.core.management.base import BaseCommand
from services.models import Transaction, PlatformConfig, PlatformWallet


class Command(BaseCommand):
    help = 'Recalcule les commissions des transactions RELEASED sans commission'

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply', action='store_true',
            help='Applique les modifications',
        )

    def handle(self, *args, **options):
        apply = options['apply']
        self.stdout.write(self.style.WARNING(
            f"Mode : {'APPLY' if apply else 'DRY-RUN'}"
        ))
        self.stdout.write('=' * 60)

        # Taux de commission actuel
        config = PlatformConfig.objects.first()
        rate = config.commission_rate if config else Decimal('0.1000')
        self.stdout.write(f"Taux de commission : {rate * 100:.1f} %")

        # Trouver les transactions RELEASED sans commission
        zero_commissions = Transaction.objects.filter(
            status=Transaction.Status.RELEASED,
            commission_fcfa=0,
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
        )

        count = zero_commissions.count()
        if count == 0:
            self.stdout.write(self.style.SUCCESS(
                "\nAucune transaction à corriger. Tout est en ordre."
            ))
            return

        self.stdout.write(self.style.WARNING(
            f"\n{count} transaction(s) à corriger :"
        ))

        total_commission = Decimal('0')

        for txn in zero_commissions:
            commission = txn.amount * rate
            net = txn.amount - commission

            self.stdout.write(
                f"  #{txn.id} | {txn.amount} FCFA | "
                f"Commission : {commission} FCFA | Net : {net} FCFA | "
                f"{txn.service_request.title if txn.service_request else 'N/A'}"
            )

            if apply:
                txn.commission_rate = rate
                txn.commission_fcfa = commission
                txn.save(update_fields=['commission_rate', 'commission_fcfa'])

            total_commission += commission

        self.stdout.write(f"\nCommission totale à créditer : {total_commission} FCFA")

        if apply:
            # Mettre à jour le wallet plateforme
            platform_wallet = PlatformWallet.get_wallet()
            platform_wallet.balance += total_commission
            platform_wallet.total_earned += total_commission
            platform_wallet.save(update_fields=['balance', 'total_earned'])

            self.stdout.write(self.style.SUCCESS(
                f"\n{count} transaction(s) corrigée(s)."
            ))
            self.stdout.write(self.style.SUCCESS(
                f"Wallet plateforme : {platform_wallet.balance} FCFA "
                f"(total gagné : {platform_wallet.total_earned} FCFA)"
            ))
        else:
            self.stdout.write(self.style.WARNING(
                "\nPour appliquer, relancez avec : --apply"
            ))
