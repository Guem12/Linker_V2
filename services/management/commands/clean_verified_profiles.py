"""
Management command: Disable "Verified Profile" badges for accounts
that don't meet the verification criteria.
"""
import sys
import io
from django.core.management.base import BaseCommand
from accounts.models import User
from services.utils import compute_verification_eligibility


class Command(BaseCommand):
    help = "Clean verification badges for accounts that don't meet criteria."

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show accounts that would be unverified without modifying them.',
        )

    def handle(self, *args, **options):
        # Fix encoding on Windows
        if sys.platform == 'win32':
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

        dry_run = options['dry_run']
        verified_users = User.objects.filter(is_verified_profile=True)
        unverified_count = 0

        for user in verified_users:
            eligibility = compute_verification_eligibility(user)
            if not eligibility['eligible']:
                failed = [c['label'] for c in eligibility['conditions'] if not c['ok']]
                failed_str = ', '.join(failed)

                if dry_run:
                    self.stdout.write(
                        self.style.WARNING(
                            f"  [DRY-RUN] {user.username} ({user.role}) - "
                            f"missing: {failed_str}"
                        )
                    )
                else:
                    user.is_verified_profile = False
                    user.save(update_fields=['is_verified_profile'])
                    self.stdout.write(
                        self.style.WARNING(
                            f"  UNVERIFIED: {user.username} ({user.role}) - "
                            f"missing: {failed_str}"
                        )
                    )
                unverified_count += 1

        if dry_run:
            self.stdout.write(
                self.style.NOTICE(
                    f"\n[DRY-RUN] {unverified_count} account(s) would be unverified. "
                    f"Run without --dry-run to apply."
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"\nDone: {unverified_count} account(s) unverified successfully."
                )
            )
