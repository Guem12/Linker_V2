"""
Checks système de l'app services (exécutées par `manage.py check`, au
démarrage de runserver et lors des déploiements).

W001 — plusieurs plans d'abonnement à 0 FCFA coexistent. L'attribution du
plan gratuit devient ambiguë : get_free_plan() tranche par nom canonique,
mais la vitrine tarifaire affiche plusieurs « plans gratuits » et modifier
un doublon depuis l'admin n'a aucun effet sur les nouveaux inscrits.
"""
from django.core import checks
from django.db.utils import OperationalError, ProgrammingError


@checks.register('services')
def check_single_free_plan(app_configs=None, **kwargs):
    """services.W001 : alerter si plusieurs plans à 0 FCFA existent."""
    errors = []
    try:
        from .models import SubscriptionPlan
        free_plans = list(
            SubscriptionPlan.objects.filter(price_fcfa=0).order_by('name')
        )
    except (OperationalError, ProgrammingError, ImportError):
        # Base non migrée (premier lancement, tests) : rien à vérifier.
        return errors

    if len(free_plans) > 1:
        names = ', '.join(
            f'« {p.name} » ({p.duration_days} j)' for p in free_plans
        )
        errors.append(
            checks.Warning(
                "Plusieurs plans d'abonnement à 0 FCFA existent : "
                "l'attribution du plan gratuit est ambiguë.",
                hint=(
                    "Fusionnez-les via services.models.merge_duplicate_free_plans() "
                    f"ou supprimez le doublon depuis l'admin. Plans concernés : {names}."
                ),
                obj=SubscriptionPlan,
                id='services.W001',
            )
        )
    return errors
