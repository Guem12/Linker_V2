import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')
django.setup()

from services.models import SubscriptionPlan

def seed_plans():
    plans = [
        {
            "name": "Gratuit",
            "price_fcfa": 0,
            "duration_days": 30,
            "max_proposals_per_month": 5,
            "max_requests_per_month": 3,
            "has_messaging": True,
            "has_real_time_notifications": False,
            "is_featured": False
        },
        {
            "name": "Premium",
            "price_fcfa": 5000,
            "duration_days": 30,
            "max_proposals_per_month": 20,
            "max_requests_per_month": 15,
            "has_messaging": True,
            "has_real_time_notifications": True,
            "is_featured": True
        },
        {
            "name": "Business",
            "price_fcfa": 15000,
            "duration_days": 30,
            "max_proposals_per_month": -1,
            "max_requests_per_month": -1,  # Illimité
            "has_messaging": True,
            "has_real_time_notifications": True,
            "is_featured": True
        }
    ]
    
    for p in plans:
        obj, created = SubscriptionPlan.objects.get_or_create(
            name=p["name"],
            defaults={
                "price_fcfa": p["price_fcfa"],
                "duration_days": p["duration_days"],
                "max_proposals_per_month": p["max_proposals_per_month"],
                "max_requests_per_month": p["max_requests_per_month"],
                "has_messaging": p["has_messaging"],
                "has_real_time_notifications": p["has_real_time_notifications"],
                "is_featured": p["is_featured"],
            }
        )
        if created:
            print(f"Plan '{p['name']}' créé avec succès.")
        else:
            print(f"Plan '{p['name']}' existe déjà.")

if __name__ == '__main__':
    seed_plans()
