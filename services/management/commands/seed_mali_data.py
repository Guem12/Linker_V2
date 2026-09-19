from django.core.management.base import BaseCommand
from services.models import Region, SubscriptionPlan, ensure_default_subscription_plans

class Command(BaseCommand):
    help = 'Seed Mali regions and SaaS subscription plans'

    def handle(self, *args, **kwargs):
        # 1. Seed Regions
        self.stdout.write('Seeding regions...')
        region_count = Region.seed_regions()
        self.stdout.write(self.style.SUCCESS(f'Successfully seeded {region_count} regions.'))

        # 2. Seed Subscription Plans
        self.stdout.write('Seeding subscription plans...')
        
        # Freemium Plan : source de vérité unique (modèles) — crée « Gratuit »
        # (0 FCFA, 30 jours, messagerie incluse) et fusionne tout doublon à
        # 0 FCFA hérité d'anciens seeds (« Offre Gratuite », etc.).
        ensure_default_subscription_plans()
        plan_free = SubscriptionPlan.objects.get(name='Gratuit')
        self.stdout.write(f'Free plan ensured: {plan_free.name}')

        # Premium Plan : noms et prix canoniques (source de vérité unique,
        # services.models) — un nom « Offre Premium » créerait un doublon
        # payant de la famille Premium aux côtés du plan canonique.
        plan_premium, created = SubscriptionPlan.objects.update_or_create(
            name='Premium',
            defaults={
                'price_fcfa': 5000,
                'duration_days': 30,
                'max_proposals_per_month': 10,  # Limité à 10 candidatures/mois
                'max_requests_per_month': -1,   # Illimité
                'max_service_offers_per_month': 15,
                'has_messaging': True,
                'has_real_time_notifications': True,
                'is_featured': True
            }
        )
        self.stdout.write(f'{"Created" if created else "Updated"} plan: {plan_premium.name}')

        # Business Plan : nom et prix canoniques (voir Premium ci-dessus).
        plan_business, created = SubscriptionPlan.objects.update_or_create(
            name='Business',
            defaults={
                'price_fcfa': 15000,
                'duration_days': 30,
                'max_proposals_per_month': -1, # Unlimited
                'max_requests_per_month': -1,  # Unlimited
                'max_service_offers_per_month': -1,
                'has_messaging': True,
                'has_real_time_notifications': True,
                'is_featured': False
            }
        )
        self.stdout.write(f'{"Created" if created else "Updated"} plan: {plan_business.name}')

        # 3. Create Default Admin User
        self.stdout.write('Checking admin user...')
        from accounts.models import User
        if not User.objects.filter(email='admin@linker.ml').exists():
            admin = User.objects.create_superuser(
                email='admin@linker.ml',
                username='admin',
                password='Admin123!',
            )
            admin.role = User.Role.ADMIN
            admin.save()
            self.stdout.write(self.style.SUCCESS('Admin user created (admin@linker.ml / Admin123!)'))
        else:
            admin = User.objects.get(email='admin@linker.ml')
            if admin.role != User.Role.ADMIN or not admin.is_superuser:
                admin.role = User.Role.ADMIN
                admin.is_superuser = True
                admin.is_staff = True
                admin.save()
                self.stdout.write(self.style.SUCCESS('Existing admin user role updated.'))

        self.stdout.write(self.style.SUCCESS('Seeding complete!'))
