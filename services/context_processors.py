from .models import Report

def admin_stats(request):
    """
    Context processor pour fournir des statistiques globales aux pages d'administration.
    Inclut aussi les préférences admin (thème, langue) pour application dans admin_base.html.
    """
    if request.user.is_authenticated and (request.user.is_superuser or getattr(request.user, 'role', '') == 'ADMIN'):
        from .models import Notification, AdminPreferences
        prefs, _ = AdminPreferences.objects.get_or_create(user=request.user)
        return {
            'unresolved_reports': Report.objects.filter(status__in=['en_attente', 'en_cours_examen']).count(),
            'unread_admin_notifications': Notification.objects.filter(user=request.user, is_read=False).count(),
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
        count = Notification.objects.filter(user=request.user, is_read=False).count()
        return {'user_unread_count': count}
    return {'user_unread_count': 0}


