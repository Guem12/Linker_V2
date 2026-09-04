"""
Commande de nettoyage : détecte et supprime les comptes prestataires
doublons, profils orphelins (sans User), et Wallets sans utilisateur.

Usage :
  python manage.py cleanup_duplicate_providers          # Mode dry-run (affiche uniquement)
  python manage.py cleanup_duplicate_providers --apply   # Applique les suppressions
"""
from django.core.management.base import BaseCommand
from django.db.models import Count
from accounts.models import User, ProviderProfile
from services.models import Wallet


class Command(BaseCommand):
    help = 'Détecte et supprime les comptes prestataires doublons et profils orphelins'

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply', action='store_true',
            help='Applique les suppressions (sinon dry-run)',
        )

    def handle(self, *args, **options):
        apply = options['apply']
        self.stdout.write(self.style.WARNING(
            f"Mode : {'APPLY' if apply else 'DRY-RUN (aucune modification)'}"
        ))
        self.stdout.write('=' * 60)

        cleaned = 0

        # ── 1. Profils ProviderProfile orphelins (sans User associé) ────
        orphans = ProviderProfile.objects.filter(user__isnull=True)
        count = orphans.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[1] {count} ProviderProfile(s) orphelin(s) (sans User)"
            ))
            if apply:
                orphans.delete()
                cleaned += count
                self.stdout.write(self.style.SUCCESS(f"   > {count} supprimé(s)"))
            else:
                for p in orphans[:10]:
                    self.stdout.write(f"   #ID={p.id} user_id={p.user_id}")

        # ── 2. Wallets orphelins (sans User associé) ──────────────────────
        orphan_wallets = Wallet.objects.filter(user__isnull=True)
        count = orphan_wallets.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[2] {count} Wallet(s) orphelin(s) (sans User)"
            ))
            if apply:
                orphan_wallets.delete()
                cleaned += count
                self.stdout.write(self.style.SUCCESS(f"   > {count} supprimé(s)"))
            else:
                for w in orphan_wallets[:10]:
                    self.stdout.write(f"   #ID={w.id} balance={w.balance}")

        # ── 3. Users PRESTATAIRE sans ProviderProfile ─────────────────────
        providers_no_profile = User.objects.filter(
            role=User.Role.PRESTATAIRE,
            provider_profile__isnull=True,
        )
        count = providers_no_profile.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[3] {count} User(s) PRESTATAIRE sans ProviderProfile"
            ))
            if apply:
                for user in providers_no_profile:
                    ProviderProfile.objects.get_or_create(user=user)
                    cleaned += 1
                self.stdout.write(self.style.SUCCESS(
                    f"   > {count} ProviderProfile(s) créé(s)"
                ))
            else:
                for u in providers_no_profile[:10]:
                    self.stdout.write(f"   #{u.id} {u.email} ({u.first_name} {u.last_name})")

        # ── 4. Users PRESTATAIRE sans Wallet ──────────────────────────────
        providers_no_wallet = User.objects.filter(
            role=User.Role.PRESTATAIRE,
            wallet__isnull=True,
        )
        count = providers_no_wallet.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[4] {count} User(s) PRESTATAIRE sans Wallet"
            ))
            if apply:
                for user in providers_no_wallet:
                    Wallet.objects.get_or_create(user=user)
                    cleaned += 1
                self.stdout.write(self.style.SUCCESS(
                    f"   > {count} Wallet(s) créé(s)"
                ))
            else:
                for u in providers_no_wallet[:10]:
                    self.stdout.write(f"   #{u.id} {u.email}")

        # ── 5. Users CLIENT sans ClientProfile ────────────────────────────
        from accounts.models import ClientProfile
        clients_no_profile = User.objects.filter(
            role=User.Role.CLIENT,
            client_profile__isnull=True,
        )
        count = clients_no_profile.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[5] {count} User(s) CLIENT sans ClientProfile"
            ))
            if apply:
                for user in clients_no_profile:
                    ClientProfile.objects.get_or_create(user=user)
                    cleaned += 1
                self.stdout.write(self.style.SUCCESS(
                    f"   > {count} ClientProfile(s) créé(s)"
                ))
            else:
                for u in clients_no_profile[:10]:
                    self.stdout.write(f"   #{u.id} {u.email}")

        # ── 6. Users CLIENT sans Wallet ───────────────────────────────────
        clients_no_wallet = User.objects.filter(
            role=User.Role.CLIENT,
            wallet__isnull=True,
        )
        count = clients_no_wallet.count()
        if count:
            self.stdout.write(self.style.WARNING(
                f"\n[6] {count} User(s) CLIENT sans Wallet"
            ))
            if apply:
                for user in clients_no_wallet:
                    Wallet.objects.get_or_create(user=user)
                    cleaned += 1
                self.stdout.write(self.style.SUCCESS(
                    f"   > {count} Wallet(s) créé(s)"
                ))
            else:
                for u in clients_no_wallet[:10]:
                    self.stdout.write(f"   #{u.id} {u.email}")

        # ── 7. ProviderProfiles doublons (même user — ne devrait pas arriver) ──
        dup_profiles = (
            ProviderProfile.objects
            .values('user_id')
            .annotate(cnt=Count('id'))
            .filter(cnt__gt=1)
        )
        count = dup_profiles.count()
        if count:
            self.stdout.write(self.style.ERROR(
                f"\n[7] {count} User(s) avec PLUSIEURS ProviderProfile !"
            ))
            if apply:
                for entry in dup_profiles:
                    user_id = entry['user_id']
                    profiles = ProviderProfile.objects.filter(user_id=user_id).order_by('id')
                    # Garder le premier, supprimer les doublons
                    keep = profiles.first()
                    to_delete = profiles.exclude(id=keep.id)
                    n = to_delete.count()
                    to_delete.delete()
                    cleaned += n
                    self.stdout.write(self.style.SUCCESS(
                        f"   User #{user_id} : {n} doublon(s) supprimé(s)"
                    ))
            else:
                for entry in dup_profiles:
                    self.stdout.write(f"   user_id={entry['user_id']} > {entry['cnt']} profils")

        # ── Résumé ────────────────────────────────────────────────────────
        self.stdout.write('\n' + '=' * 60)
        total_users = User.objects.count()
        total_providers = User.objects.filter(role=User.Role.PRESTATAIRE).count()
        total_clients = User.objects.filter(role=User.Role.CLIENT).count()
        total_profiles = ProviderProfile.objects.count()
        total_wallets = Wallet.objects.count()

        self.stdout.write(self.style.SUCCESS(
            f"ÉTAT ACTUEL :\n"
            f"  Users total       : {total_users}\n"
            f"  Prestataires      : {total_providers}\n"
            f"  Clients           : {total_clients}\n"
            f"  ProviderProfiles  : {total_profiles}\n"
            f"  Wallets           : {total_wallets}"
        ))

        if not apply:
            self.stdout.write(self.style.WARNING(
                "\nPour appliquer les corrections, relancez avec : --apply"
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"\n{cleaned} action(s) de nettoyage effectuée(s)."
            ))
