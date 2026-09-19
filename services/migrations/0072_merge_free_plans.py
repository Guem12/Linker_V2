"""
Fusionne les plans d'abonnement à 0 FCFA en un plan gratuit canonique unique.

Contexte : trois définitions du plan gratuit coexistaient selon l'outil de
seed (« Gratuit » 30 jours avec messagerie via ensure_default_subscription_plans,
« Offre Gratuite » 36500 jours sans messagerie via seed_all_data, etc.).
L'attribution aux nouveaux inscrits via filter(price_fcfa=0).first() était
alors dépendante de la base : 30 jours ou 100 ans, messagerie ou non.

Cette migration :
  1. garantit l'existence du plan canonique « Gratuit » (0 FCFA, 30 jours,
     messagerie incluse) — source de vérité : services.models ;
  2. repointe tous les abonnements liés à un doublon à 0 FCFA vers le plan
     canonique, puis supprime les doublons.

Idempotente : sans doublon, elle ne modifie rien de plus que l'étape 1.
"""

from django.db import migrations

CANONICAL_NAME = "Gratuit"
CANONICAL_FIELDS = {
    "price_fcfa": 0,
    "duration_days": 30,
    "max_proposals_per_month": 5,
    "max_requests_per_month": 3,
    "max_service_offers_per_month": 0,
    "has_messaging": True,
    "has_real_time_notifications": False,
    "is_featured": False,
}
ALIASES = ["Gratuit", "Offre Gratuite", "Free"]


def _find_canonical(apps):
    """Plan canonique par nom (insensible à la casse) parmi les alias connus."""
    SubscriptionPlan = apps.get_model("services", "SubscriptionPlan")
    for alias in ALIASES:
        plan = SubscriptionPlan.objects.filter(name__iexact=alias).first()
        if plan:
            return plan
    return None


def merge_free_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model("services", "SubscriptionPlan")
    Subscription = apps.get_model("services", "Subscription")

    canonical = _find_canonical(apps)
    if canonical is None:
        canonical = SubscriptionPlan.objects.create(
            name=CANONICAL_NAME, **CANONICAL_FIELDS
        )

    # Le plan trouvé sous un ancien alias reprend le nom et les valeurs
    # canoniques (30 jours, messagerie incluse) — c'est la correction demandée.
    for field, value in CANONICAL_FIELDS.items():
        setattr(canonical, field, value)
    canonical.name = CANONICAL_NAME
    canonical.save()

    # Fusion des doublons : abonnements repointés puis doublons supprimés.
    duplicates = SubscriptionPlan.objects.filter(price_fcfa=0).exclude(
        pk=canonical.pk
    )
    for duplicate in duplicates:
        Subscription.objects.filter(plan=duplicate).update(plan=canonical)
        duplicate.delete()


def unmerge_free_plans(apps, schema_editor):
    """Reverse : recrée un plan « Offre Gratuite » si l'unique gratuit est canonique."""
    SubscriptionPlan = apps.get_model("services", "SubscriptionPlan")
    canonical = _find_canonical(apps)
    if canonical and canonical.name == CANONICAL_NAME:
        SubscriptionPlan.objects.create(
            name="Offre Gratuite",
            price_fcfa=0,
            duration_days=36500,
            max_proposals_per_month=5,
            max_requests_per_month=3,
            max_service_offers_per_month=0,
            has_messaging=False,
            has_real_time_notifications=False,
            is_featured=False,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("services", "0071_alter_dispute_reason"),
    ]

    operations = [
        migrations.RunPython(merge_free_plans, unmerge_free_plans),
    ]
