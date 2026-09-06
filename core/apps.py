from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        """
        Performances SQLite (développement) : activer WAL + synchronous=NORMAL
        sur chaque nouvelle connexion. WAL autorise lectures et écritures
        concurrentes et réduit fortement la latence des écritures locales.
        Sans effet lorsque PostgreSQL est utilisé (DATABASE_URL défini).
        """
        import os
        from django.conf import settings
        from django.db.backends.signals import connection_created
        from django.dispatch import receiver

        if os.getenv('DATABASE_URL'):
            return  # PostgreSQL : rien à faire

        @receiver(connection_created)
        def set_sqlite_pragmas(sender, connection, **kwargs):
            if connection.vendor != 'sqlite':
                return
            with connection.cursor() as cursor:
                cursor.execute('PRAGMA journal_mode=WAL;')
                cursor.execute('PRAGMA synchronous=NORMAL;')
                cursor.execute('PRAGMA busy_timeout=20000;')
