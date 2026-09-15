from django.apps import AppConfig

class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        # Active les signaux (création auto de ClientProfile / ProviderProfile / Wallet).
        # Sans cet import, signals.py n'était jamais chargé : les nouveaux
        # prestataires se retrouvaient sans ProviderProfile jusqu'à la
        # complétion manuelle de leur profil (matching et emails inopérants).
        from . import signals  # noqa: F401
