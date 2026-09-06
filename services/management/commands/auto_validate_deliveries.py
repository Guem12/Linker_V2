from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from services.models import Delivery, Transaction, ServiceRequest, ActivityLog, Notification
from django.db import transaction
from decimal import Decimal

class Command(BaseCommand):
    help = 'Valide automatiquement les livraisons en attente depuis plus de 7 jours'

    def handle(self, *args, **kwargs):
        # 7 jours en arrière
        threshold_date = timezone.now() - timedelta(days=7)
        
        # Trouver toutes les livraisons non acceptées, créées il y a plus de 7 jours
        # et dont la mission n'est pas en litige (issue existante non résolue)
        pending_deliveries = Delivery.objects.filter(
            is_accepted=False,
            created_at__lte=threshold_date
        )

        validated_count = 0

        for delivery in pending_deliveries:
            service_request = delivery.service_request
            
            # Si le client a ouvert un litige, on ignore cette livraison
            # On vérifie si un IssueReport existe et n'est pas résolu (status != 'resolved')
            has_active_issue = service_request.issuereport_set.exclude(status='resolved').exists()
            
            if has_active_issue:
                self.stdout.write(self.style.WARNING(f"Mission #{service_request.id} ignorée (Litige en cours)."))
                continue

            # Une proposition de paiement partiel en attente suspend l'auto-validation
            if service_request.partial_payment_proposals.filter(status='en_attente').exists():
                self.stdout.write(self.style.WARNING(
                    f"Mission #{service_request.id} ignorée (paiement partiel en attente)."
                ))
                continue
            
            # Valider automatiquement
            try:
                with transaction.atomic():
                    # Marquer la livraison comme acceptée
                    delivery.is_accepted = True
                    delivery.save()
                    
                    # Libérer les fonds
                    if service_request.payment_status == 'escrow':
                        txn = Transaction.objects.filter(
                            service_request=service_request, 
                            status=Transaction.Status.ESCROW
                        ).first()
                        
                        if txn:
                            txn.status = Transaction.Status.RELEASED
                            txn.save()
                            
                            service_request.payment_status = 'paid'
                            service_request.status = ServiceRequest.Status.COMPLETED
                            service_request.save()
                            
                            accepted_proposal = service_request.proposals.filter(status='accepted').first()
                            if accepted_proposal:
                                wallet = accepted_proposal.provider.wallet
                                
                                from services.models import PlatformConfig
                                rate = PlatformConfig.get_commission_rate()
                                commission = txn.amount * rate
                                net_amount = txn.amount - commission

                                # Enregistrer la commission sur la transaction
                                txn.commission_rate = rate
                                txn.commission_fcfa = commission
                                txn.save(update_fields=['commission_rate', 'commission_fcfa'])

                                # Créditer le wallet de la plateforme
                                from services.models import PlatformWallet
                                platform_wallet = PlatformWallet.get_wallet()
                                platform_wallet.balance += commission
                                platform_wallet.total_earned += commission
                                platform_wallet.save(update_fields=['balance', 'total_earned'])

                                wallet.pending_balance -= txn.amount
                                wallet.balance += net_amount
                                wallet.save(update_fields=['pending_balance', 'balance'])
                                
                                # Notifications
                                Notification.objects.create(
                                    user=accepted_proposal.provider,
                                    type=Notification.NotificationType.MISSION_ENDED,
                                    title='Mission terminée automatiquement',
                                    message=f'Les fonds pour "{service_request.title}" ont été libérés (Délai de 7j écoulé).',
                                    link='#'
                                )
                                Notification.objects.create(
                                    user=service_request.client,
                                    type=Notification.NotificationType.MISSION_ENDED,
                                    title='Mission validée automatiquement',
                                    message=f'La livraison pour "{service_request.title}" a été validée automatiquement après 7 jours.',
                                    link='#'
                                )

                                ActivityLog.objects.create(
                                    user=service_request.client,
                                    action="Validation Automatique",
                                    description=f"Validation automatique après 7j pour la mission #{service_request.id}. Net: {net_amount} FCFA"
                                )
                                
                                validated_count += 1
                                self.stdout.write(self.style.SUCCESS(f"Mission #{service_request.id} validée automatiquement."))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Erreur lors de la validation de la mission #{service_request.id}: {str(e)}"))

        self.stdout.write(self.style.SUCCESS(f"Validation terminée. {validated_count} mission(s) validée(s)."))
