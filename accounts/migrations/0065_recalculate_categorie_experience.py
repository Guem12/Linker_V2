"""Recalcule categorie_experience depuis experience_years pour tous les
profils prestataires existants : garantit que la catégorie affichée côté
admin (et utilisée par les filtres) correspond aux années saisies.

Pour les profils sans expérience renseignée (0 an, défaut), la catégorie
reste « junior », ce qui est cohérent.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    ProviderProfile = apps.get_model('accounts', 'ProviderProfile')
    for profile in ProviderProfile.objects.exclude(experience_years=0).iterator():
        years = profile.experience_years or 0
        if years <= 2:
            cat = 'junior'
        elif years <= 5:
            cat = 'intermediaire'
        elif years <= 10:
            cat = 'senior'
        else:
            cat = 'expert'
        if profile.categorie_experience != cat:
            profile.categorie_experience = cat
            # save() du modèle historique : pas de re-dérivation automatique,
            # on met à jour directement le champ.
            profile.save(update_fields=['categorie_experience'])


def backwards(apps, schema_editor):
    # Rien à faire : la valeur précédente était potentiellement incohérente.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0064_alter_clientprofile_identity_document_autre_and_more'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
