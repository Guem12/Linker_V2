from django.core.management.base import BaseCommand
from services.models import Category, SubCategory

class Command(BaseCommand):
    help = 'Peuple la base de données avec les catégories et sous-catégories Linker'

    def handle(self, *args, **options):
        data = {
            'Développement & IT': ['Développement Web Fullstack', 'Applications Mobiles', 'Sites Web', 'E-commerce', 'Logiciels SaaS', 'Cybersécurité', 'Blockchain'],
            'Data & Systèmes': ['Analyse de Données', 'Automatisation', 'Big Data', 'Data Science', 'Cloud Computing'],
            'Design & Création': ['Identité Visuelle', 'Logo & Branding', 'UI/UX Mobile/Web', 'Illustration 3D', 'Montage Vidéo', 'Motion Design'],
            'Marketing & Vente': ['Stratégie SEO', 'Growth Hacking', 'Community Management', 'Publicité Ads', 'Marketing d\'Influence'],
            'Rédaction & Langues': ['Copywriting', 'Traduction Pro', 'Rédaction SEO', 'Transcription', 'Corrections'],
            'Business & Conseil': ['Gestion de Projet', 'Business Plan', 'Conseil Juridique', 'Comptabilité', 'Recrutement'],
            'Événementiel & Audiovisuel': ['Photographie', 'Captation Vidéo', 'Son & Podcast', 'Organisation Event'],
        }

        for cat_name, subcats in data.items():
            category, created = Category.objects.get_or_create(name=cat_name)
            if created:
                self.stdout.write(self.style.SUCCESS(f'Catégorie créée : {cat_name}'))
            
            for sub_name in subcats:
                SubCategory.objects.get_or_create(category=category, name=sub_name)
        
        self.stdout.write(self.style.SUCCESS('Taxonomie Linker peuplée avec succès !'))
