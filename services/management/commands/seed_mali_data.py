from django.core.management.base import BaseCommand
from services.models import Region, SubscriptionPlan

class Command(BaseCommand):
    help = 'Seed Mali regions and SaaS subscription plans'

    def handle(self, *args, **kwargs):
        # 1. Seed Regions
        self.stdout.write('Seeding regions...')
        region_count = Region.seed_regions()
        self.stdout.write(self.style.SUCCESS(f'Successfully seeded {region_count} regions.'))

        # 2. Seed Subscription Plans
        self.stdout.write('Seeding subscription plans...')
        
        # Freemium Plan
        plan_free, created = SubscriptionPlan.objects.update_or_create(
            name='Offre Gratuite',
            defaults={
                'price_fcfa': 0,
                'max_proposals_per_month': 5,
                'max_requests_per_month': 3,
                'max_service_offers_per_month': 0,
                'has_messaging': False,
                'has_real_time_notifications': False,
                'is_featured': False
            }
        )
        self.stdout.write(f'{"Created" if created else "Updated"} plan: {plan_free.name}')

        # Premium Plan
        plan_premium, created = SubscriptionPlan.objects.update_or_create(
            name='Offre Premium',
            defaults={
                'price_fcfa': 10000,
                'max_proposals_per_month': 10,  # Limité à 10 candidatures/mois
                'max_requests_per_month': -1,   # Illimité
                'max_service_offers_per_month': 15,
                'has_messaging': True,
                'has_real_time_notifications': True,
                'is_featured': True
            }
        )
        self.stdout.write(f'{"Created" if created else "Updated"} plan: {plan_premium.name}')

        # Business Plan
        plan_business, created = SubscriptionPlan.objects.update_or_create(
            name='Offre Business',
            defaults={
                'price_fcfa': 25000,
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
