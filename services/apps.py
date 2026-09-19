from django.apps import AppConfig


class ServicesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'services'
    
    def ready(self):
        from . import signals  # noqa: F401  (enregistre les signaux)
        from . import checks  # noqa: F401  (enregistre le check services.W001)
