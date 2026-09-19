"""Variants annuels des plans d'abonnement (remise de 20 % vs 12 mois).

Contexte : le mémoire décrit une offre annuelle à −20 % ; le modal de
paiement l'affichait déjà mais aucune variante annuelle n'existait ni n'était
proposée sur la page tarifs. Cette migration crée les variantes « <Plan>
Annuel » (365 jours, prix = mensuel × 12 × 0,8) via
ensure_default_subscription_plans(), qui reste idempotente et la source de
vérité (le check des plans à 0 FCFA est appelé au passage).
"""

from django.db import migrations


def create_yearly_variants(apps, schema_editor):
    SubscriptionPlan = apps.get_model("services", "SubscriptionPlan")
    # Vérification de sureté : un seul plan gratuit doit rester en base.
    free_plans = SubscriptionPlan.objects.filter(price_fcfa=0)
    if free_plans.count() > 1:
        raise RuntimeError(
            "Plusieurs plans a 0 FCFA : fusionnez-les (merge_duplicate_free_plans) "
            "avant d'appliquer cette migration."
        )

    # Import du projet (fonction pure, pas de dépendance schema) :
    from services.models import ensure_default_subscription_plans

    ensure_default_subscription_plans()


class Migration(migrations.Migration):

    dependencies = [
        ("services", "0072_merge_free_plans"),
    ]

    operations = [
        migrations.RunPython(create_yearly_variants, migrations.RunPython.noop),
    ]
