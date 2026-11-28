"""
Checks système de l'app services (exécutées par `manage.py check`, au
démarrage de runserver et lors des déploiements).

W001 — plusieurs plans d'abonnement à 0 FCFA coexistent. L'attribution du
plan gratuit devient ambiguë : get_free_plan() tranche par nom canonique,
mais la vitrine tarifaire affiche plusieurs « plans gratuits » et modifier
un doublon depuis l'admin n'a aucun effet sur les nouveaux inscrits.

W002 — doublons de plans payants : plusieurs plans de la même famille
(premium, business) coexistent sous des noms différents, héritage des
anciens seeds (ex. « Offre Premium » à 10 000 FCFA en doublon du
« Premium » canonique à 5 000). La vitrine tarifaire affiche alors deux
offres concurrentes pour la même famille, aux prix incohérents.
"""
from django.core import checks
from django.db.utils import OperationalError, ProgrammingError

from .models import plan_family


def _load_plans():
    """Plans triés par prix ; [] si la base n'est pas prête (tests, migration)."""
    try:
        from .models import SubscriptionPlan
        return list(SubscriptionPlan.objects.order_by('price_fcfa', 'name'))
    except (OperationalError, ProgrammingError, ImportError):
        return []


@checks.register('services')
def check_single_free_plan(_app_configs=None, **kwargs):
    """services.W001 : alerter si plusieurs plans à 0 FCFA existent."""
    errors = []
    plans = _load_plans()
    free_plans = [p for p in plans if p.price_fcfa == 0]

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
                obj=free_plans[0],
                id='services.W001',
            )
        )
    return errors


@checks.register('services')
def check_duplicate_paid_plans(_app_configs=None, **kwargs):
    """services.W002 : alerter si une famille payante a plusieurs plans."""
    errors = []
    plans = _load_plans()

    # Famille → plans payants (prix > 0). Les variantes annuelles canoniques
    # (« <Plan> Annuel ») appartiennent à la même famille : deux plans d'une
    # même famille ne sont un doublon QUE si aucun n'est une variante annuelle
    # (mensuel + mensuel), sinon chaque famille aurait toujours 2 plans.
    by_family = {}
    for plan in plans:
        if plan.price_fcfa == 0 or plan.is_yearly:
            continue
        family = plan_family(plan.name)
        if family:
            by_family.setdefault(family, []).append(plan)

    for family, family_plans in sorted(by_family.items()):
        if len(family_plans) < 2:
            continue
        names = ', '.join(
            f'« {p.name} » ({p.price_fcfa} FCFA)' for p in family_plans
        )
        errors.append(
            checks.Warning(
                f"Plusieurs plans payants de la famille « {family} » existent : "
                "la vitrine tarifaire affiche des offres concurrentes.",
                hint=(
                    "Gardez le plan canonique et supprimez ou renommez le doublon "
                    "depuis l'admin (les abonnements liés doivent être repointés). "
                    f"Plans concernés : {names}."
                ),
                obj=family_plans[0],
                id='services.W002',
            )
        )
    return errors
