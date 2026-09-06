"""
Utilitaires de règlement du séquestre (escrow).

Centralise le mouvement des fonds séquestrés d'une mission payée, utilisé par :
- la résolution admin des litiges (paiement total, remboursement total ou partage),
- l'acceptation d'une proposition de paiement partiel (livraison soumise).

Invariants respectés (identiques aux flux existants de libération) :
- le client perd l'intégralité du séquestre de son wallet,
- le prestataire reçoit sa part NETTE (commission plateforme déduite) sur son solde,
- le solde éventuel est remboursé au client (transaction REFUND d'audit),
- la commission va au wallet plateforme.
"""
from decimal import Decimal
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from .models import (
    ServiceRequest,
    Proposal,
    Transaction,
    Wallet,
    PlatformConfig,
    PlatformWallet,
)


@db_transaction.atomic
def split_escrow(mission, provider_amount=None):
    """
    Règle les fonds séquestrés d'une mission.

    - ``provider_amount=None``  → tout le séquestre est libéré au prestataire
      (commission déduite) ;
    - ``provider_amount=0``     → remboursement intégral au client ;
    - ``provider_amount=X``     → X libéré au prestataire (net de commission),
      le reste remboursé au client.

    Retourne un dict récapitulatif, ou ``None`` si la mission n'a pas de
    séquestre actif (rien à bouger).
    """
    locked_mission = (
        ServiceRequest.objects
        .select_for_update()
        .filter(id=mission.id)
        .first()
    )
    if locked_mission is None:
        raise ValidationError("Mission introuvable.")

    if locked_mission.payment_status != 'escrow':
        return None

    txn = (
        Transaction.objects
        .select_for_update()
        .filter(
            service_request=locked_mission,
            status=Transaction.Status.ESCROW,
        )
        .first()
    )
    if txn is None:
        return None

    total = Decimal(txn.amount)

    if provider_amount is None:
        provider_amount = total
    provider_amount = Decimal(provider_amount)

    if provider_amount < 0 or provider_amount > total:
        raise ValidationError(
            f"Le montant à verser au prestataire doit être compris entre 0 "
            f"et {total} FCFA."
        )

    refund_amount = total - provider_amount

    accepted_proposal = (
        Proposal.objects
        .filter(service_request=locked_mission, status=Proposal.Status.ACCEPTED)
        .select_related('provider')
        .first()
    )
    provider = accepted_proposal.provider if accepted_proposal else None

    # Commission : appliquée uniquement sur la part effectivement payée
    rate = PlatformConfig.get_commission_rate()
    commission = (provider_amount * rate).quantize(Decimal('0.01'))
    net_amount = provider_amount - commission

    # Wallet client : remboursement du solde non versé
    if refund_amount > 0:
        client_wallet, _ = Wallet.objects.get_or_create(user=locked_mission.client)
        client_wallet.balance += refund_amount
        client_wallet.save(update_fields=['balance'])

        Transaction.objects.create(
            user=locked_mission.client,
            amount=refund_amount,
            transaction_type=Transaction.Type.REFUND,
            status=Transaction.Status.SUCCESS,
            payment_id=f'REF-{str(uuid.uuid4())[:20]}',
            service_request=locked_mission,
        )

    # Wallet prestataire : sortie du séquestre + crédit du net
    if provider is not None:
        provider_wallet, _ = Wallet.objects.get_or_create(user=provider)
        provider_wallet.pending_balance -= total
        provider_wallet.balance += net_amount
        provider_wallet.save(update_fields=['pending_balance', 'balance'])

    # Commission plateforme
    if commission > 0:
        platform_wallet = PlatformWallet.get_wallet()
        platform_wallet.balance += commission
        platform_wallet.total_earned += commission
        platform_wallet.save(update_fields=['balance', 'total_earned'])

    # Clôture de la transaction séquestre
    txn.status = Transaction.Status.RELEASED
    txn.commission_rate = rate
    txn.commission_fcfa = commission
    txn.save(update_fields=['status', 'commission_rate', 'commission_fcfa'])

    locked_mission.payment_status = 'paid' if refund_amount == 0 else 'refunded'
    locked_mission.save(update_fields=['payment_status', 'updated_at'])

    return {
        'total': total,
        'provider_amount': provider_amount,
        'provider_net': net_amount,
        'commission': commission,
        'refunded': refund_amount,
    }
