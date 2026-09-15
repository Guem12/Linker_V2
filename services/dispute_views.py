from django.views.generic import CreateView, ListView, DetailView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.db.models import Q

from .models import ServiceRequest, Dispute, Report
from .dispute_logic import open_dispute, respond_to_dispute, resolve_dispute

# ---------------------------------------------------------
# VUES UTILISATEURS (CLIENT / PRESTATAIRE)
# ---------------------------------------------------------

class DisputeListView(LoginRequiredMixin, ListView):
    model = Dispute
    template_name = 'disputes/dispute_list.html'
    context_object_name = 'disputes'

    def get_queryset(self):
        user = self.request.user
        # Litiges où l'utilisateur est soit celui qui a ouvert, soit le prestataire/client de la mission associée
        return Dispute.objects.filter(
            Q(opened_by=user) | 
            Q(mission__client=user) | 
            Q(mission__proposals__provider=user, mission__proposals__status='accepted')
        ).distinct().order_by('-created_at')

class DisputeCreateView(LoginRequiredMixin, CreateView):
    model = Dispute
    template_name = 'disputes/dispute_form.html'
    fields = ['reason', 'description']

    def dispatch(self, request, *args, **kwargs):
        self.mission = get_object_or_404(ServiceRequest, id=kwargs['mission_id'])
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        # Raisons cohérentes avec la partie qui ouvre le litige : le client
        # se plaint de la prestation, le prestataire du client.
        form.fields['reason'].choices = Dispute.reasons_for_party(self.request.user, self.mission)
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['mission'] = self.mission
        return context

    def form_valid(self, form):
        files = self.request.FILES.getlist('evidence_files')
        try:
            dispute = open_dispute(
                mission=self.mission,
                user=self.request.user,
                reason=form.cleaned_data['reason'],
                description=form.cleaned_data['description'],
                files=files
            )
            messages.success(self.request, "Votre litige a été ouvert avec succès.")
            return redirect('dispute_detail', pk=dispute.id)
        except Exception as e:
            messages.error(self.request, str(e))
            return self.form_invalid(form)

class DisputeDetailView(LoginRequiredMixin, DetailView):
    model = Dispute
    template_name = 'disputes/dispute_detail.html'
    context_object_name = 'dispute'

    def get_queryset(self):
        user = self.request.user
        if user.is_staff or user.is_superuser:
            return Dispute.objects.all()
        return Dispute.objects.filter(
            Q(opened_by=user) | 
            Q(mission__client=user) | 
            Q(mission__proposals__provider=user, mission__proposals__status='accepted')
        ).distinct()

    def post(self, request, *args, **kwargs):
        dispute = self.get_object()
        response_text = request.POST.get('response_text')
        files = request.FILES.getlist('evidence_files')
        try:
            respond_to_dispute(
                dispute=dispute,
                user=request.user,
                response_text=response_text,
                files=files
            )
            messages.success(request, "Votre réponse a été soumise.")
        except Exception as e:
            messages.error(request, str(e))
        return redirect('dispute_detail', pk=dispute.id)


class ReportCreateView(LoginRequiredMixin, CreateView):
    model = Report
    template_name = 'reports/report_form.html'
    fields = ['reason', 'description']

    def form_valid(self, form):
        form.instance.reporter = self.request.user
        
        reported_user_id = self.request.GET.get('user_id')
        mission_id = self.request.GET.get('mission_id')
        conversation_id = self.request.GET.get('conversation_id')

        if reported_user_id:
            form.instance.reported_user_id = reported_user_id
        if mission_id:
            form.instance.reported_request_id = mission_id
        if conversation_id:
            form.instance.reported_conversation_id = conversation_id

        # Si l'utilisateur n'est pas spécifié, on essaie de le déduire
        if not form.instance.reported_user_id:
            if form.instance.reported_conversation_id:
                conv = form.instance.reported_conversation
                form.instance.reported_user = conv.provider if conv.client == self.request.user else conv.client
            elif form.instance.reported_request_id:
                req = form.instance.reported_request
                # Si le reporter est le client, on signale le prestataire, sinon l'inverse
                form.instance.reported_user = req.provider if req.client == self.request.user else req.client

        messages.success(self.request, "Votre signalement a bien été reçu et sera examiné par notre équipe.")
        return super().form_valid(form)

    def get_success_url(self):
        # Redirect to a generic success page or back to the referrer
        return self.request.META.get('HTTP_REFERER', '/')


# ---------------------------------------------------------
# VUES ADMINISTRATEUR
# ---------------------------------------------------------

class AdminDisputeListView(UserPassesTestMixin, ListView):
    model = Dispute
    template_name = 'services/admin/dispute_list.html'
    context_object_name = 'disputes'

    def test_func(self):
        return self.request.user.is_staff or self.request.user.is_superuser

    def get_queryset(self):
        status_filter = self.request.GET.get('status')
        qs = Dispute.objects.all().order_by('-created_at')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

class AdminDisputeResolveView(UserPassesTestMixin, DetailView):
    model = Dispute
    template_name = 'services/admin/dispute_resolve.html'
    context_object_name = 'dispute'

    def test_func(self):
        return self.request.user.is_staff or self.request.user.is_superuser

    def post(self, request, *args, **kwargs):
        dispute = self.get_object()
        decision = request.POST.get('decision')
        notes = request.POST.get('notes', '')

        # Champ optionnel : '' ou absent → None. À défaut, l'enregistrement du
        # champ entier resolution_split_percentage lève ValueError (bug du
        # bouton « Valider la décision » qui semblait ne rien faire).
        split_percentage = request.POST.get('split_percentage') or None
        if split_percentage is not None:
            try:
                split_percentage = int(split_percentage)
            except (TypeError, ValueError):
                messages.error(request, "La part du client doit être un pourcentage valide (1-99).")
                return redirect('admin_dispute_resolve', pk=dispute.id)

        if not decision:
            messages.error(request, "Veuillez choisir une décision finale.")
            return redirect('admin_dispute_resolve', pk=dispute.id)

        if decision == 'resolu_partage' and split_percentage is None:
            split_percentage = 50  # partage par défaut si le champ est vide

        try:
            resolve_dispute(
                dispute=dispute,
                admin_user=request.user,
                decision=decision,
                split_percentage=split_percentage,
                notes=notes
            )
            messages.success(request, "Le litige a été résolu.")
            return redirect('admin_dispute_list')
        except Exception as e:
            messages.error(request, str(e))
            return redirect('admin_dispute_resolve', pk=dispute.id)

