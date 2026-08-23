from django.core.management.base import BaseCommand
from services.models import Category, SubCategory

class Command(BaseCommand):
    help = 'Peuple la base de données avec les catégories et sous-catégories Linker'

    def handle(self, *args, **options):
        data = {
            'Développement Web': ['Frontend', 'Backend', 'Fullstack', 'WordPress', 'CMS'],
            'Développement & IT': ['Développement Web Fullstack', 'Applications Mobiles', 'Sites Web', 'E-commerce', 'Logiciels SaaS', 'Cybersécurité', 'Blockchain'],
            'Développement Mobile': ['Applications Android', 'Applications iOS', 'Flutter', 'React Native', 'Applications hybrides'],
            'Développement Logiciel': ['Applications de gestion', 'Logiciels métiers', 'ERP (Odoo, Sage)', 'Automatisation des processus', 'Systèmes embarqués'],
            'Cybersécurité': ["Audit & Test d'intrusion (Pentest)", 'Sécurité des systèmes & réseaux', 'Analyse des menaces (Forensic)', 'Sensibilisation & Formation sécurité'],
            'Base de données': ['Administration (DBA)', 'Modélisation & Conception', 'SQL / NoSQL', 'Optimisation & Performance', 'Migration de données'],
            'Data & Intelligence Artificielle': ['Data Analysis', 'Data Science', 'Machine Learning / Deep Learning', 'Business Intelligence (Power BI, Tableau)', 'Chatbots & IA générative'],
            'Business & Conseil IT': ['Conseil IT', 'Support Technique', 'CRM/ERP', 'Maintenance Informatique', 'Formation IT'],
            'Support & Maintenance Informatique': ['Support Helpdesk', 'Maintenance du parc informatique', 'Installation & Configuration', 'Dépannage à distance'],
            'UI/UX Design': ["Design d'interfaces (UI)", 'Expérience utilisateur (UX)', 'Prototypage (Figma)', 'Design System'],
            'Designer Graphique': ['Logo & Identité visuelle', 'Charte graphique & Branding', 'Illustration numérique', 'Flyers, affiches & supports print', 'Motion Design & Animation', 'Packaging & PLV'],
            'Réseau Informatique': ['Administration Réseau', 'Télécoms', 'Sécurité Réseau'],
            'Cloud & DevOps': ['Docker', 'Kubernetes', 'CI/CD', 'AWS/Azure/GCP'],
        }

        for cat_name, subcats in data.items():
            category, created = Category.objects.get_or_create(name=cat_name)
            if created:
                self.stdout.write(self.style.SUCCESS(f'Catégorie créée : {cat_name}'))
            
            for sub_name in subcats:
                SubCategory.objects.get_or_create(category=category, name=sub_name)
        
        self.stdout.write(self.style.SUCCESS('Taxonomie Linker peuplée avec succès !'))
