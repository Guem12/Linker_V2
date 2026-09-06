from .models import Report
from django.core.cache import cache


def admin_stats(request):
    """
    Context processor pour fournir des statistiques globales aux pages d'administration.
    Inclut aussi les préférences admin (thème, langue) pour application dans admin_base.html.
    """
    if request.user.is_authenticated and (request.user.is_superuser or getattr(request.user, 'role', '') == 'ADMIN'):
        from .models import Notification, AdminPreferences
        prefs, _ = AdminPreferences.objects.get_or_create(user=request.user)
        # Cache 60s pour les stats admin (non critique)
        cache_key = 'admin_stats_global'
        cached = cache.get(cache_key)
        if cached is None:
            cached = {
                'unresolved_reports': Report.objects.filter(status__in=['en_attente', 'en_cours_examen']).count(),
            }
            cache.set(cache_key, cached, 60)
        from .models import CancellationRequest, PartialPaymentProposal
        # Modération en attente (léger, non mis en cache : doit rester à jour)
        pending_cancellations = CancellationRequest.objects.filter(
            status=CancellationRequest.Status.PENDING
        ).count()
        pending_partial_payments = PartialPaymentProposal.objects.filter(
            status=PartialPaymentProposal.Status.PENDING
        ).count()
        return {
            'unresolved_reports': cached['unresolved_reports'],
            'unread_admin_notifications': Notification.objects.filter(user=request.user, is_read=False).count(),
            'pending_cancellations': pending_cancellations,
            'pending_partial_payments': pending_partial_payments,
            'prefs': prefs,
        }
    return {}


def user_notifications(request):
    """
    Context processor global qui injecte le nombre de notifications non lues
    pour chaque utilisateur connecté (client ou prestataire).
    """
    if request.user.is_authenticated:
        from .models import Notification
        # Cache par utilisateur, 30 secondes
        cache_key = f'notif_count_{request.user.id}'
        count = cache.get(cache_key)
        if count is None:
            count = Notification.objects.filter(user=request.user, is_read=False).count()
            cache.set(cache_key, count, 30)
        return {'user_unread_count': count}
    return {'user_unread_count': 0}


