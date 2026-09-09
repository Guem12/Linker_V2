"""
Tâches Celery de l'application services.

Filets de sécurité périodiques (Celery Beat, voir core/celery.py) :
- process_stuck_withdrawals : finalise les retraits auto-approuvés restés
  bloqués en AUTO_APPROVED (statut TRAITÉE + transaction de suivi).
- purge_expired_sessions : supprime les sessions expirées de django_session
  (indispensable en production où les sessions vivent aussi en base via
  cached_db, et utile même en cached_db pur pour la table de repli).
"""
from celery import shared_task
from django.db import transaction as db_transaction

from .models import WithdrawalRequest


@shared_task(ignore_result=True)
def process_stuck_withdrawals():
    """Finalise les retraits auto-approuvés restés en AUTO_APPROVED.

    Un retrait sous le seuil d'auto-approbation est normalement traité
    automatiquement à la création (WithdrawalRequest.apply_auto_processing).
    Cette tâche rattrape toute demande encore bloquée en AUTO_APPROVED
    (échec applicatif, ligne antérieure à l'automatisation) et la marque
    comme payée avec sa transaction de suivi. Les retraits PENDING ne sont
    jamais touchés : ils attendent une décision admin.
    """
    stuck = WithdrawalRequest.objects.filter(
        status=WithdrawalRequest.Status.AUTO_APPROVED
    ).select_related('provider')

    processed = 0
    for withdrawal in stuck:
        with db_transaction.atomic():
            # Idempotent : statut PROCESSED + transaction de suivi unique.
            if withdrawal.apply_auto_processing():
                processed += 1
    return processed


@shared_task(ignore_result=True)
def purge_expired_sessions():
    """Purge les sessions expirées de la table django_session.

    La table sinon grossit indéfiniment (chaque requête anonyme y crée une
    ligne si la session est réécrite). Planifiée chaque nuit dans
    CELERY_BEAT_SCHEDULE ; en mode CELERY_TASK_ALWAYS_EAGER (dev) elle
    s'exécute aussi inline si appelée directement.
    """
    from django.core.management import call_command

    call_command("clearsessions", verbosity=0)
    return True
