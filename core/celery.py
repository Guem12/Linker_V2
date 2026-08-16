import os
from celery import Celery

# Définir le module de paramètres par défaut de Django pour le programme 'celery'
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')

app = Celery('core')

# Utiliser une chaîne ici signifie que le worker n'a pas à sérialiser
# l'objet de configuration pour les processus enfants.
# - namespace='CELERY' signifie que toutes les clés de configuration liées à celery
#   doivent avoir le préfixe `CELERY_`.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Charger les modules de tâches à partir de toutes les configurations d'applications Django enregistrées.
app.autodiscover_tasks()

@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f'Request: {self.request!r}')
