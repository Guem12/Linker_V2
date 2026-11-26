import logging

from django.shortcuts import render, redirect, get_object_or_404
from django.views import View
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.urls import reverse
from .models import ServiceRequest, Transaction, Subscription, SubscriptionPlan, Wallet
from django.utils import timezone
from datetime import timedelta
import uuid
from django.contrib import messages
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


class InitiateProjectPaymentView(LoginRequiredMixin, View):
    """
    Client paie pour une mission (mise en séquestre) depuis son portefeuille.

    Sécurité — Verrou pessimiste (select_for_update) :
    La mission et les deux portefeuilles sont verrouillés dans la même
    transaction avant toute lecture de solde ou de statut. Une seconde
    requête (double-clic, deux missions en parallèle) attend la fin du
    débit et relit le solde réel, ce qui empêche un découvert.
    """
    def post(self, request, request_id):
        from django.db import transaction
        from .models import ActivityLog, Notification, Proposal

        service_request = get_object_or_404(ServiceRequest, id=request_id, client=request.user)

        with transaction.atomic():
            locked_request = (
                ServiceRequest.objects
                .select_for_update()
                .filter(id=service_request.id, client=request.user)
                .first()
            )
            if locked_request is None:
                messages.error(request, "Mission introuvable.")
                return redirect('dashboard')

            accepted_proposal = (
                locked_request.proposals
                .select_related('provider')
                .filter(status=Proposal.Status.ACCEPTED)
                .first()
            )
            if not accepted_proposal:
                messages.error(request, "Vous devez d'abord accepter une proposition.")
                return redirect('client_proposals', request_id=request_id)

            # Relu sous verrou : un paiement concurrent a pu déjà séquestrer
            # ou solder les fonds entre le chargement de la page et ce POST.
            if locked_request.funds_settled or locked_request.payment_status == 'escrow':
                messages.error(
                    request,
                    "Les fonds de cette mission sont déjà en séquestre ou ont "
                    "déjà été réglés : impossible de payer à nouveau.",
                )
                return redirect('client_proposals', request_id=request_id)

            existing_escrow = (
                Transaction.objects
                .select_for_update()
                .filter(
                    service_request=locked_request,
                    transaction_type=Transaction.Type.PROJECT_PAYMENT,
                    status=Transaction.Status.ESCROW,
                )
                .first()
            )
            if existing_escrow is not None:
                messages.error(
                    request,
                    "Un paiement en séquestre existe déjà pour cette mission.",
                )
                return redirect('client_proposals', request_id=request_id)

            amount_to_pay = accepted_proposal.price_fcfa

            client_wallet, _ = Wallet.objects.get_or_create(user=request.user)
            provider_wallet, _ = Wallet.objects.get_or_create(user=accepted_proposal.provider)
            # Ordre stable (pk) : évite un interblocage si un autre flux
            # verrouille les deux mêmes lignes.
            locked_wallets = {
                wallet.pk: wallet
                for wallet in Wallet.objects.select_for_update().filter(
                    pk__in=[client_wallet.pk, provider_wallet.pk]
                ).order_by('pk')
            }
            client_wallet = locked_wallets[client_wallet.pk]
            provider_wallet = locked_wallets[provider_wallet.pk]

            if client_wallet.balance < amount_to_pay:
                missing = amount_to_pay - client_wallet.balance
                messages.error(
                    request,
                    f"Solde insuffisant. Il vous manque {missing} FCFA pour démarrer "
                    "cette mission. Veuillez recharger votre portefeuille.",
                )
                return redirect('client_wallet')

# TODO: Disable real balance change for demo. Commented out to avoid actual debit.
#            client_wallet.balance -= amount_to_pay
            client_wallet.save(update_fields=['balance'])

            provider_wallet.pending_balance += amount_to_pay
            provider_wallet.save(update_fields=['pending_balance'])

            merchant_txn_id = str(uuid.uuid4())[:25]
            Transaction.objects.create(
                user=request.user,
                amount=amount_to_pay,
                transaction_type=Transaction.Type.PROJECT_PAYMENT,
                status=Transaction.Status.ESCROW,
                payment_id=merchant_txn_id,
                service_request=locked_request,
            )

            locked_request.payment_status = 'escrow'
            locked_request.save(update_fields=['payment_status', 'updated_at'])

            Notification.objects.create(
                user=accepted_proposal.provider,
                type=Notification.NotificationType.PAYMENT_RECEIVED,
                title="Fonds sécurisés en séquestre !",
                message=f"Le client a déposé les fonds ({amount_to_pay} FCFA) pour '{locked_request.title}'. Vous pouvez commencer !",
                link=reverse('provider_ongoing_missions')
            )

            ActivityLog.objects.create(
                user=request.user,
                action="Paiement Séquestre Validé",
                description=f"Paiement interne validé ({amount_to_pay} FCFA) en séquestre pour la mission #{locked_request.id}"
            )

        messages.success(request, "Paiement validé avec succès ! La mission peut commencer.")
        return redirect('client_proposals', request_id=service_request.id)


class PaymentSimulatorView(LoginRequiredMixin, View):
    """Simulateur de paiement interne ultra-rapide"""
    def get(self, request, transaction_id):
        txn = get_object_or_404(Transaction, payment_id=transaction_id, user=request.user)
        
        # Si la transaction est déjà payée
        if txn.status != Transaction.Status.PENDING:
            messages.info(request, "Ce paiement a déjà été traité.")
            if txn.transaction_type == Transaction.Type.SUBSCRIPTION:
                return redirect('subscription_upgrade')
            return redirect('client_proposals', request_id=txn.service_request.id)
            
        return render(request, 'services/client/payment_simulator.html', {'transaction': txn})

    def post(self, request, transaction_id):
        from django.db import transaction
        from .models import ActivityLog, Notification

        txn = get_object_or_404(Transaction, payment_id=transaction_id, user=request.user, status=Transaction.Status.PENDING)
        
        with transaction.atomic():
            # --- Cas 1 : Paiement de Projet (Séquestre) ---
            if txn.transaction_type == Transaction.Type.PROJECT_PAYMENT:
                txn.status = Transaction.Status.ESCROW
                txn.save()
                
                service_request = txn.service_request
                service_request.payment_status = 'escrow'
                service_request.save()
                
                # Wallet du prestataire
                accepted_proposal = service_request.proposals.filter(status='accepted').first()
                if accepted_proposal:
                    wallet, _ = Wallet.objects.get_or_create(user=accepted_proposal.provider)
                    wallet.pending_balance += txn.amount
                    wallet.save()
                    
                    # Notifier le prestataire
                    Notification.objects.create(
                        user=accepted_proposal.provider,
                        type=Notification.NotificationType.PAYMENT_RECEIVED,
                        title="Fonds sécurisés en séquestre !",
                        message=f"Le client a déposé les fonds ({txn.amount} FCFA) pour '{service_request.title}'. Vous pouvez commencer !",
                        link=reverse('provider_ongoing_missions')
                    )

                ActivityLog.objects.create(
                    user=txn.user,
                    action="Paiement Séquestre Validé",
                    description=f"Paiement validé (Simulateur) ({txn.amount} FCFA) en séquestre pour la mission #{service_request.id}"
                )
                messages.success(request, "Paiement validé avec succès ! La mission peut commencer.")
                return redirect('client_proposals', request_id=service_request.id)

            # --- Cas 2 : Paiement d'Abonnement ---
            elif txn.transaction_type == Transaction.Type.SUBSCRIPTION:
                txn.status = Transaction.Status.SUCCESS
                txn.save()
                
                # Créditer le wallet plateforme (100% = pas de commission sur abonnement)
                if txn.amount and txn.amount > 0:
                    from .models import PlatformWallet
                    platform_wallet = PlatformWallet.get_wallet()
                    platform_wallet.balance += txn.amount
                    platform_wallet.total_earned += txn.amount
                    platform_wallet.save(update_fields=['balance', 'total_earned'])
                
                # Activer l'abonnement
                if txn.subscription_ref:
                    # Désactiver les anciens abonnements
                    Subscription.objects.filter(user=txn.user, is_active=True).update(is_active=False)
                    
                    sub = txn.subscription_ref
                    # Durée choisie à l'initiation (cycle annuel compris) :
                    # l'écart start→end posé par InitiateSubscriptionView fait foi.
                    duration_days = sub.plan.duration_days
                    if sub.start_date and sub.end_date:
                        initiated = (sub.end_date - sub.start_date).days
                        if initiated > 0:
                            duration_days = initiated
                    sub.is_active = True
                    sub.start_date = timezone.now()
                    sub.end_date = timezone.now() + timedelta(days=duration_days)
                    sub.save()
                    
                    Notification.objects.create(
                        user=txn.user,
                        type=Notification.NotificationType.INVOICE_PAID,
                        title="Abonnement activé !",
                        message=f"Votre abonnement {sub.plan.name} est actif jusqu'au {sub.end_date.strftime('%d/%m/%Y')}.",
                        link=reverse('subscription_upgrade')
                    )
                    ActivityLog.objects.create(
                        user=txn.user,
                        action="Paiement Abonnement",
                        description=f"Abonnement activé avec succès (Simulateur) ({txn.amount} FCFA)"
                    )
                messages.success(request, "Votre abonnement a été activé avec succès !")
                return redirect('subscription_upgrade')
                
            # --- Cas 3 : Recharge Portefeuille (Dépôt) ---
            elif txn.transaction_type == Transaction.Type.DEPOSIT:
                txn.status = Transaction.Status.SUCCESS
                txn.save()
                
                wallet, _ = Wallet.objects.get_or_create(user=txn.user)
                wallet.balance += txn.amount
                wallet.save()
                
                ActivityLog.objects.create(
                    user=txn.user,
                    action="Recharge Portefeuille",
                    description=f"Portefeuille rechargé de {txn.amount} FCFA (Simulateur)"
                )
                messages.success(request, f"Votre compte a été rechargé de {txn.amount} FCFA avec succès !")
                return redirect('client_wallet')


class ReleaseFundsView(LoginRequiredMixin, View):
    """
    Le client libère les fonds après avoir validé la livraison du prestataire.

    Sécurité — Verrou pessimiste (select_for_update) :
    La transaction est verrouillée au niveau base de données AVANT toute lecture
    de son statut. Cela empêche deux requêtes simultanées (double-clic, retry
    réseau) de libérer les mêmes fonds deux fois (double-spend).
    """
    def post(self, request, request_id):
        from django.db import transaction
        from .models import ActivityLog, Notification

        service_request = get_object_or_404(ServiceRequest, id=request_id, client=request.user)

        if service_request.payment_status != 'escrow':
            messages.error(request, "Impossible de libérer les fonds pour le moment.")
            return redirect('client_proposals', request_id=request_id)

        with transaction.atomic():
            # --- Verrou pessimiste : SELECT FOR UPDATE ---
            # Pose un verrou exclusif sur la ligne avant lecture du statut.
            # Toute autre requête concurrente sera bloquée jusqu'à la fin
            # de cette transaction atomique, éliminant le risque de double-spend.
            txn = (
                Transaction.objects
                .select_for_update()  # Verrou exclusif BDD
                .filter(
                    service_request=service_request,
                    status=Transaction.Status.ESCROW
                )
                .first()
            )

            if not txn:
                # La transaction n'est plus en ESCROW : déjà libérée par une
                # requête concurrente (double-clic). On sort proprement.
                messages.warning(
                    request,
                    "Les fonds ont déjà été libérés ou la transaction est introuvable."
                )
                return redirect('client_proposals', request_id=request_id)

            # Marquer comme libérée en premier — aucune autre requête ne peut
            # désormais passer le filtre status=ESCROW ci-dessus.
            txn.status = Transaction.Status.RELEASED
            txn.save(update_fields=['status'])

            service_request.payment_status = 'paid'
            service_request.status = ServiceRequest.Status.COMPLETED
            service_request.save(update_fields=['payment_status', 'status'])

            # Transférer les fonds au prestataire
            accepted_proposal = service_request.proposals.filter(status='accepted').first()
            if accepted_proposal:
                wallet = accepted_proposal.provider.wallet

                # Commission plateforme (taux configurable)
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

                Notification.objects.create(
                    user=accepted_proposal.provider,
                    type=Notification.NotificationType.MISSION_ENDED,
                    title='Mission terminée — Évaluez le client',
                    message=(
                        f'Les fonds ont été libérés pour "{service_request.title}". '
                        f'Montant crédité : {net_amount} FCFA. Laissez un avis !'
                    ),
                    link=reverse('provider_client_review_new', kwargs={'request_id': service_request.id})
                )

                ActivityLog.objects.create(
                    user=request.user,
                    action="Fonds Libérés",
                    description=(
                        f"Fonds libérés pour la mission #{service_request.id}. "
                        f"Net prestataire : {net_amount} FCFA — Commission ({rate*100:.1f}%) : {commission} FCFA."
                    )
                )

        messages.success(request, "Les fonds ont été libérés au prestataire avec succès.")
        return redirect('client_review_create', request_id=request_id)


class InitiateSubscriptionView(LoginRequiredMixin, View):
    """Achat d'un abonnement Premium"""
    def post(self, request, plan_id):
        from .models import YEARLY_DISCOUNT_RATE, YEARLY_DURATION_DAYS
        plan = get_object_or_404(SubscriptionPlan, id=plan_id)
        merchant_txn_id = str(uuid.uuid4())[:25]

        # Cycle annuel : 365 jours avec remise (comme la vue d'abonnement).
        # Une variante annuelle (« <Plan> Annuel ») impose le cycle annuel et
        # son prix déjà remisé — jamais de remise ni de ×12 en plus.
        billing_cycle = request.POST.get('billing_cycle', 'monthly')
        if plan.is_yearly:
            # Variante annuelle déjà remisée : cycle imposé, prix unique.
            billing_cycle = 'yearly'
            amount = plan.price_fcfa
        elif billing_cycle == 'yearly':
            amount = int(plan.price_fcfa * 12 * YEARLY_DISCOUNT_RATE)
        else:
            amount = plan.price_fcfa
        duration = YEARLY_DURATION_DAYS if billing_cycle == 'yearly' else plan.duration_days

        subscription = Subscription.objects.create(
            user=request.user,
            plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=duration),
            is_active=False
        )

        Transaction.objects.create(
            user=request.user,
            amount=amount,
            transaction_type=Transaction.Type.SUBSCRIPTION,
            status=Transaction.Status.PENDING,
            payment_id=merchant_txn_id,
            subscription_ref=subscription
        )
        return redirect('payment_simulator', transaction_id=merchant_txn_id)


class TransactionHistoryView(LoginRequiredMixin, View):
    """Affiche la liste des transactions financières de l'utilisateur"""
    def get(self, request):
        transactions = Transaction.objects.filter(user=request.user).order_by('-created_at')
        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        return render(request, 'services/transaction_history.html', {
            'transactions': transactions,
            'wallet': wallet
        })


class DemoActivateSubscriptionView(LoginRequiredMixin, View):
    """Permet d'activer instantanément un abonnement en mode démo direct"""
    def post(self, request, plan_id):
        plan = get_object_or_404(SubscriptionPlan, id=plan_id)
        
        Subscription.objects.filter(user=request.user, is_active=True).update(is_active=False)
        
        subscription = Subscription.objects.create(
            user=request.user,
            plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=plan.duration_days),
            is_active=True
        )
        
        Transaction.objects.create(
            user=request.user,
            amount=plan.price_fcfa,
            transaction_type=Transaction.Type.SUBSCRIPTION,
            status=Transaction.Status.SUCCESS,
            payment_id=f"DEMO-{uuid.uuid4().hex[:12].upper()}",
            subscription_ref=subscription
        )
        
        # Créditer le wallet plateforme (100% = pas de commission sur abonnement)
        if plan.price_fcfa and plan.price_fcfa > 0:
            from .models import PlatformWallet
            platform_wallet = PlatformWallet.get_wallet()
            platform_wallet.balance += plan.price_fcfa
            platform_wallet.total_earned += plan.price_fcfa
            platform_wallet.save(update_fields=['balance', 'total_earned'])
        
        from .models import Notification
        Notification.objects.create(
            user=request.user,
            type=Notification.NotificationType.INVOICE_PAID,
            title="Abonnement activé (Démo) !",
            message=f"Félicitations, votre abonnement {plan.name} a été activé en mode démo jusqu'au {subscription.end_date.strftime('%d/%m/%Y')}.",
            link=reverse('subscription_upgrade')
        )
        
        messages.success(request, f"Félicitations ! Votre abonnement {plan.name} a été activé instantanément.")
        return redirect('subscription_upgrade')


class DownloadReceiptView(LoginRequiredMixin, View):
    """Génère et renvoie le reçu PDF d'une transaction.

    Accessible au propriétaire de la transaction (le client qui a payé)
    OU au prestataire de la mission concernée (paiements liés à ses missions).
    """
    def get(self, request, transaction_id):
        from django.db.models import Q
        user_filter = Q(user=request.user)
        if getattr(request.user, 'role', '') == 'PRESTATAIRE':
            # Le prestataire peut télécharger les reçus des paiements de SES missions
            user_filter |= Q(
                service_request__proposals__provider=request.user,
                service_request__proposals__status='accepted',
            )
        transaction = get_object_or_404(
            Transaction.objects.filter(user_filter).distinct(), id=transaction_id
        )
        
        if transaction.status not in [Transaction.Status.SUCCESS, Transaction.Status.ESCROW, Transaction.Status.RELEASED]:
            messages.error(request, "Reçu non disponible pour ce statut de transaction.")
            return redirect('transaction_history')

        html_string = render_to_string('services/invoice_pdf.html', {
            'transaction': transaction,
            'user': request.user,
        })
        
        try:
            from io import BytesIO
            from xhtml2pdf import pisa
            
            result = BytesIO()
            pdf = pisa.pisaDocument(
                src=BytesIO(html_string.encode('utf-8')),
                dest=result,
                encoding='utf-8'
            )
            
            if pdf.err:
                messages.error(request, "Erreur lors de la génération du PDF.")
                return redirect('transaction_history')
            
            response = HttpResponse(result.getvalue(), content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="Recu_Linker_{transaction.payment_id or transaction.id}.pdf"'
            return response
            
        except Exception as e:
            import traceback
            logger.error("Erreur de génération PDF : %s", traceback.format_exc())
            messages.error(request, f"Erreur de génération PDF: {str(e)}")
            return redirect('transaction_history')


class ClientWithdrawalCreateView(LoginRequiredMixin, View):
    """Permet au client de demander un retrait de ses fonds disponibles."""
    def get(self, request):
        from .models import WithdrawalRequest
        from .forms import WithdrawalRequestForm
        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        form = WithdrawalRequestForm()
        return render(request, 'services/client/withdrawal_form.html', {
            'form': form,
            'wallet': wallet
        })

    def post(self, request):
        from .models import WithdrawalRequest, ActivityLog, Notification, PlatformConfig
        from .forms import WithdrawalRequestForm
        wallet, _ = Wallet.objects.get_or_create(user=request.user)
        form = WithdrawalRequestForm(request.POST)
        
        if form.is_valid():
            amount = form.cleaned_data['amount']
            
            if amount > wallet.balance:
                messages.error(request, "Fonds insuffisants pour ce retrait.")
                return render(request, 'services/client/withdrawal_form.html', {
                    'form': form,
                    'wallet': wallet
                })
            
            # Déduire du solde
            wallet.balance -= amount
            wallet.save()
            
            # Créer la demande de retrait
            withdrawal = form.save(commit=False)
            withdrawal.provider = request.user
            
            # Mode hybride : traitement automatique complet si < seuil configurable
            # (PlatformConfig) : statut TRAITÉE + transaction de suivi, sans admin.
            if amount < PlatformConfig.get_withdrawal_auto_approval_threshold():
                withdrawal.status = WithdrawalRequest.Status.AUTO_APPROVED
                withdrawal.is_auto_approved = True
                withdrawal.processed_at = timezone.now()
                msg = f"Votre retrait de {amount} FCFA a été approuvé et traité automatiquement."
                action_log = "Retrait auto-approuvé"
            else:
                withdrawal.status = WithdrawalRequest.Status.PENDING
                msg = f"Votre demande de retrait de {amount} FCFA est en attente d'approbation par l'administrateur."
                action_log = "Demande de retrait client"
            
            withdrawal.save()
            # Traitement automatique complet : statut TRAITÉE + transaction de suivi.
            withdrawal.apply_auto_processing()
            
            ActivityLog.objects.create(
                user=request.user,
                action=action_log,
                description=f"A demandé un retrait de {amount} FCFA via {withdrawal.get_payment_method_display()}."
            )
            
            Notification.objects.create(
                user=request.user,
                type=Notification.NotificationType.PAYMENT_RECEIVED,
                title="Demande de retrait enregistrée",
                message=msg,
                link=reverse('transaction_history')
            )
            
            messages.success(request, msg)
            return redirect('transaction_history')
        
        return render(request, 'services/client/withdrawal_form.html', {
            'form': form,
            'wallet': wallet
        })
