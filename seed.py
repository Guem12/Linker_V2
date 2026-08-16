import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")
django.setup()

from services.models import Region, Quartier, Competence, Category, SubCategory
from accounts.models import User, ClientProfile, ProviderProfile

print("Seeding Regions...")
c1 = Region.seed_regions()
print(f"Added {c1} regions.")

print("Seeding Quartiers...")
c2 = Region.create_quartiers_bamako()
print(f"Added {c2} quartiers.")

print("Seeding Competences...")
c3 = Competence.create_competences_predeterminees()
print(f"Added {c3} competences.")

print("Seeding Categories...")
categories = [
    ('Développement & Tech', 'Services de développement web, mobile, et tech en général'),
    ('Design & Créatif', 'Design graphique, UI/UX, vidéo, et photo'),
    ('Business & Support', 'Assistance virtuelle, traduction, rédaction, marketing'),
    ('Data & IA', 'Analyse de données, intelligence artificielle, machine learning'),
    ('Sécurité', 'Cybersécurité, audit, réseaux sécurisés'),
]
for cat_name, desc in categories:
    Category.objects.get_or_create(name=cat_name, defaults={'description': desc})
print("Categories done.")

print("Seeding Users...")
# create a client
client, created = User.objects.get_or_create(email="client@mali.com", defaults={
    "username": "client_mali",
    "role": User.Role.CLIENT,
    "first_name": "Amadou",
    "last_name": "Traoré",
    "city": "Bamako",
    "country": "Mali",
    "is_active": True,
})
if created:
    client.set_password("password123")
    client.save()
    ClientProfile.objects.get_or_create(user=client)
    print("Created client: client@mali.com / password123")

# create a provider
provider, created = User.objects.get_or_create(email="prestataire@mali.com", defaults={
    "username": "prestataire_mali",
    "role": User.Role.PRESTATAIRE,
    "first_name": "Fatoumata",
    "last_name": "Diallo",
    "city": "Bamako",
    "country": "Mali",
    "is_active": True,
})
if created:
    provider.set_password("password123")
    provider.save()
    ProviderProfile.objects.get_or_create(user=provider, defaults={
        "title": "Développeur Fullstack"
    })
    print("Created provider: prestataire@mali.com / password123")

print("Seeding Complete!")
