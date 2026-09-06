"""
Vues du paiement partiel (livraison soumise).

- ``PartialPaymentProposeView`` : POST du client — propose un montant réduit
  au prestataire (le séquestre complet reste sinon le cas standard).
- ``PartialPaymentRespondView`` : le prestataire accepte (règlement effectif,
  mission terminée) ou refuse (le client est orienté vers un litige).
"""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from .models import ServiceRequest, Proposal, PartialPaymentProposal
from .partial_settlement_logic import (
    propose_partial_payment,
    respond_to_partial_payment,
)


def _redirect_for(request):
    if getattr(request.user, 'role', None) == 'PRESTATAIRE':
        return redirect('provider_ongoing_missions')
    return redirect('client_ongoing_missions')


class PartialPaymentProposeView(LoginRequiredMixin, View):
    """Le client propose un montant partiel à verser au prestataire."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        mission = get_object_or_404(ServiceRequest, id=kwargs.get('mission_id'))
        if mission.client_id != request.user.id:
            messages.error(request, "Seul le client de la mission peut faire cette proposition.")
            return _redirect_for(request)
        self.mission = mission
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        raw_amount = (request.POST.get('amount') or '').strip().replace(' ', '')
        note = (request.POST.get('note') or '').strip()[:500]
        delivery_id = request.POST.get('delivery_id')

        try:
            amount = Decimal(raw_amount)
            delivery = None
            if delivery_id:
                delivery = get_object_or_404(
                    self.mission.deliveries, id=delivery_id, is_accepted=False,
                )
            proposal = propose_partial_payment(
                mission=self.mission,
                client_user=request.user,
                amount=amount,
                delivery=delivery,
                note=note,
            )
        except (ValidationError, InvalidOperation) as e:
            messages.error(request, str(e))
            return redirect('client_request_deliveries', request_id=self.mission.id)

        messages.success(
            request,
            f"Proposition envoyée au prestataire ({proposal.proposed_amount} FCFA). "
            "Il dispose de 72 h pour l'accepter ou la refuser.",
        )
        return redirect('client_request_deliveries', request_id=self.mission.id)


class PartialPaymentRespondView(LoginRequiredMixin, View):
    """Le prestataire accepte ou refuse la proposition de paiement partiel."""

    template_name = 'services/partial_payment_respond.html'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        proposal = get_object_or_404(
            PartialPaymentProposal.objects.select_related('mission', 'proposed_by', 'delivery'),
            id=kwargs.get('pk'),
        )
        mission = proposal.mission
        accepted = mission.proposals.filter(
            status=Proposal.Status.ACCEPTED,
            provider=request.user,
        ).exists()

        # Le demandeur peut consulter, seul le prestataire assigné peut répondre
        if mission.client_id == request.user.id:
            self.can_respond = False
        elif accepted:
            self.can_respond = True
        else:
            messages.error(request, "Cette proposition ne vous concerne pas.")
            return _redirect_for(request)

        self.proposal = proposal
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {
            'proposal': self.proposal,
            'mission': self.proposal.mission,
            'can_respond': getattr(self, 'can_respond', False),
        })

    def post(self, request, *args, **kwargs):
        if not getattr(self, 'can_respond', False):
            messages.error(request, "Seul le prestataire assigné peut répondre à cette proposition.")
            return _redirect_for(request)

        action = request.POST.get('action')
        if action not in ('accept', 'decline'):
            messages.error(request, "Action inconnue.")
            return _redirect_for(request)

        try:
            respond_to_partial_payment(
                self.proposal,
                user=request.user,
                accept=action == 'accept',
            )
        except ValidationError as e:
            messages.error(request, str(e))
            return _redirect_for(request)

        if action == 'accept':
            messages.success(
                request,
                "Proposition acceptée : le montant convenu vous a été crédité "
                "(commission déduite) et le solde a été remboursé au client.",
            )
        else:
            messages.success(
                request,
                "Proposition refusée. Le client a été invité à ouvrir un litige "
                "s'il le souhaite.",
            )
        return _redirect_for(request)
