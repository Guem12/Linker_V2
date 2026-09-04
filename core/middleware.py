import logging
import traceback
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger('django.request')

class ErrorLoggingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        """
        Log detailed information about the exception, including the request path,
        user, and full traceback.
        """
        user = request.user if request.user.is_authenticated else "Anonymous"
        path = request.path
        method = request.method
        
        logger.error(
            f"ERROR: Exception occurred for user {user} on {method} {path}\n"
            f"Exception: {str(exception)}\n"
            f"Traceback: {traceback.format_exc()}"
        )
        
        # We return None so Django's default exception handling continues
        return None



class ActiveUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = timezone.now()
            # We store that the user has been seen. Timeout is 300 seconds (5 minutes).
            cache.set(f"seen_{request.user.id}", True, 300)
            # Store last seen timestamp with a long timeout (7 days)
            cache.set(f"last_seen_{request.user.id}", now, 604800)
        return self.get_response(request)


class NoCacheMiddleware:
    """
    Pages HTML dynamiques : revalidation à chaque navigation, mais pas de
    no-store (qui empêche aussi les revalidations conditionnelles rapides).
    Les fichiers statiques gardent leur propre cache via WhiteNoise.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.get("Content-Type", "").startswith("text/html"):
            # no-cache = le navigateur doit revalider (If-None-Match/If-Modified-Since)
            # ce qui est plus rapide que no-store qui force le re-téléchargement complet
            response["Cache-Control"] = "no-cache, must-revalidate"
            response["Pragma"] = "no-cache"
        return response
