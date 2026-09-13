from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Retire les états 'brouillon' (DRAFT) et 'archivee' (ARCHIVED) du champ
    status de ServiceRequest : aucun parcours utilisateur ne les attribuait.

    Les éventuelles données existantes portant ces valeurs sont remappées :
    - 'brouillon'  → 'ouverte'  (une mission jamais publiée redevient ouverte),
    - 'archivee'   → 'terminee' (les archives ne sont que des vues de lecture).
    """

    dependencies = [
        ("services", "0064_clientreview_idx_creview_client_pub_and_more"),
    ]

    operations = [
        # 1. Remappage défensif des données avant la modification des choix.
        migrations.RunSQL(
            sql="""
                UPDATE services_servicerequest SET status = 'ouverte' WHERE status = 'brouillon';
                UPDATE services_servicerequest SET status = 'terminee' WHERE status = 'archivee';
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
        # 2. Retrait des deux choix du champ.
        migrations.AlterField(
            model_name="servicerequest",
            name="status",
            field=models.CharField(
                db_index=True,
                default="ouverte",
                max_length=20,
                choices=[
                    ("ouverte", "Ouverte"),
                    ("en_cours", "En cours"),
                    ("terminee", "Terminée"),
                    ("annulee", "Annulée"),
                ],
            ),
        ),
    ]
