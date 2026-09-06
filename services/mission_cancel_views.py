"""
Vues du flux bilatéral d'annulation d'une mission en cours (modèle Fiverr).

Partagées entre l'espace client et l'espace prestataire :
- ``MissionCancelView`` : page de demande d'annulation (raison) ;
- ``CancellationRequestRespondView`` : réponse (accepter / refuser) à une
  demande reçue, avec orientation vers un litige en cas de refus.
"""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from .cancel_logic import (
    request_mission_cancellation,
    respond_to_cancellation_request,
    CANCELLATION_RESPONSE_HOURS,
)
from .models import ServiceRequest, Proposal, CancellationRequest


def _get_involved_mission(request, mission_id):
    """Retourne la mission si l'utilisateur est impliqué (client ou prestataire assigné)."""
    mission = get_object_or_404(ServiceRequest, id=mission_id)

    if mission.client_id == request.user.id:
        return mission

    involved = Proposal.objects.filter(
        service_request=mission,
        status=Proposal.Status.ACCEPTED,
        provider=request.user,
    ).exists()
    return mission if involved else None


def _get_accepted_provider(mission):
    proposal = mission.proposals.filter(status=Proposal.Status.ACCEPTED)\
        .select_related('provider').first()
    return proposal.provider if proposal else None


def _ongoing_redirect(request):
    """Page « missions en cours » selon le rôle de l'utilisateur."""
    if getattr(request.user, 'role', None) == 'PRESTATAIRE':
        return redirect('provider_ongoing_missions')
    if getattr(request.user, 'role', None) == 'CLIENT':
        return redirect('client_ongoing_missions')
    return redirect('dashboard')


class MissionCancelView(LoginRequiredMixin, View):
    """
    Demande bilatérale d'annulation.
    GET  → formulaire (raison) ou état d'une demande déjà en attente.
    POST → envoi de la demande ; l'autre partie a 48 h pour répondre.
    """

    template_name = 'services/mission_cancel_confirm.html'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        mission = _get_involved_mission(request, kwargs.get('mission_id'))
        if mission is None:
            messages.error(request, "Cette mission ne vous concerne pas ou n'existe pas.")
            return _ongoing_redirect(request)

        if mission.status != ServiceRequest.Status.IN_PROGRESS:
            messages.error(
                request,
                "Seules les missions en cours peuvent faire l'objet d'une demande d'annulation.",
            )
            return _ongoing_redirect(request)

        if mission.funds_settled:
            # Fonds déjà réglés (versés ou remboursés, notamment après une
            # décision de litige) : cohérent avec request_mission_cancellation().
            messages.error(
                request,
                "Les fonds de cette mission ont déjà été réglés (versés ou "
                "remboursés, notamment après une décision de litige) : "
                "contactez le support pour toute réclamation.",
            )
            return _ongoing_redirect(request)

        self.mission = mission
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        pending = CancellationRequest.objects.filter(
            mission=self.mission,
            status=CancellationRequest.Status.PENDING,
        ).first()

        context = {
            'mission': self.mission,
            'accepted_provider': _get_accepted_provider(self.mission),
            'is_funded': self.mission.payment_status == 'escrow',
            'response_hours': CANCELLATION_RESPONSE_HOURS,
        }

        if pending:
            context['pending_request'] = pending
            context['pending_is_mine'] = pending.requested_by_id == request.user.id
            context['can_respond'] = pending.requested_by_id != request.user.id
        else:
            context['has_pending_cancellation'] = False

        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        reason = (request.POST.get('reason') or '').strip()[:500]
        try:
            request_mission_cancellation(
                mission=self.mission,
                user=request.user,
                reason=reason,
            )
        except ValidationError as e:
            messages.error(request, str(e))
            return _ongoing_redirect(request)

        messages.success(
            request,
            "Votre demande d'annulation a été envoyée. L'autre partie a "
            f"{CANCELLATION_RESPONSE_HOURS} h pour répondre ; sans réponse, "
            "la mission sera automatiquement annulée et l'escrow remboursé.",
        )
        return _ongoing_redirect(request)


class CancellationRequestRespondView(LoginRequiredMixin, View):
    """Réponse (accepter / refuser) à une demande d'annulation reçue."""

    template_name = 'services/cancellation_request_respond.html'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        cancellation_request = get_object_or_404(
            CancellationRequest.objects.select_related('mission', 'requested_by'),
            id=kwargs.get('pk'),
        )
        mission = cancellation_request.mission

        provider = _get_accepted_provider(mission)
        is_client = mission.client_id == request.user.id
        is_provider = provider is not None and provider.id == request.user.id

        if not (is_client or is_provider):
            messages.error(request, "Cette demande ne vous concerne pas.")
            return _ongoing_redirect(request)

        self.cancellation_request = cancellation_request
        self.is_requester = cancellation_request.requested_by_id == request.user.id
        self.is_responder = not self.is_requester
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {
            'cancellation_request': self.cancellation_request,
            'mission': self.cancellation_request.mission,
            'is_requester': self.is_requester,
            'is_responder': self.is_responder,
            'response_hours': CANCELLATION_RESPONSE_HOURS,
        })

    def post(self, request, *args, **kwargs):
        if not self.is_responder:
            messages.error(request, "Vous ne pouvez pas répondre à votre propre demande.")
            return _ongoing_redirect(request)

        action = request.POST.get('action')
        accept = action == 'accept'
        if action not in ('accept', 'decline'):
            messages.error(request, "Action inconnue.")
            return _ongoing_redirect(request)

        try:
            respond_to_cancellation_request(
                self.cancellation_request,
                user=request.user,
                accept=accept,
            )
        except ValidationError as e:
            messages.error(request, str(e))
            return _ongoing_redirect(request)

        if accept:
            messages.success(
                request,
                "Demande acceptée : la mission a été annulée et l'escrow "
                "remboursé au client.",
            )
        else:
            messages.success(
                request,
                "Demande refusée. Le demandeur a été invité à ouvrir un litige.",
            )
        return _ongoing_redirect(request)
