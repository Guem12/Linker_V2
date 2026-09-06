"""
Tâches Celery de l'application services.

Filets de sécurité périodiques (Celery Beat, voir core/celery.py) :
- process_stuck_withdrawals : finalise les retraits auto-approuvés restés
  bloqués en AUTO_APPROVED (statut TRAITÉE + transaction de suivi).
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
