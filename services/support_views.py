from django.views.generic import ListView, CreateView, DetailView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.contrib import messages
from .models import SupportTicket
from .forms import SupportTicketForm, SupportMessageForm

class SupportTicketListView(LoginRequiredMixin, ListView):
    model = SupportTicket
    template_name = 'services/support/ticket_list.html'
    context_object_name = 'tickets'

    def get_queryset(self):
        return SupportTicket.objects.filter(user=self.request.user)

class SupportTicketCreateView(LoginRequiredMixin, CreateView):
    model = SupportTicket
    form_class = SupportTicketForm
    template_name = 'services/support/ticket_form.html'
    success_url = reverse_lazy('support_ticket_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.user = self.request.user
        messages.success(self.request, "Votre ticket de support a été créé avec succès. Notre équipe vous répondra dans les plus brefs délais.")
        return super().form_valid(form)

class SupportTicketDetailView(LoginRequiredMixin, DetailView):
    model = SupportTicket
    template_name = 'services/support/ticket_detail.html'
    context_object_name = 'ticket'

    def get_queryset(self):
        return SupportTicket.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['ticket_messages'] = self.object.messages.all().order_by('created_at')
        context['form'] = SupportMessageForm()
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = SupportMessageForm(request.POST, request.FILES)
        if form.is_valid():
            message = form.save(commit=False)
            message.ticket = self.object
            message.sender = request.user
            message.save()
            
            # Mettre à jour le statut du ticket si c'est l'utilisateur qui répond
            if self.object.status == SupportTicket.Status.PENDING_USER:
                self.object.status = SupportTicket.Status.IN_PROGRESS
                self.object.save()
                
            messages.success(request, "Votre message a été envoyé.")
            return redirect('support_ticket_detail', pk=self.object.pk)
        
        context = self.get_context_data()
        context['form'] = form
        return self.render_to_response(context)
