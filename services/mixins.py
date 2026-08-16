from django.contrib.auth.mixins import UserPassesTestMixin
from django.shortcuts import redirect
from django.contrib import messages

class ClientRequiredMixin(UserPassesTestMixin):
    """Vérifie que l'utilisateur a le rôle CLIENT"""
    def test_func(self):
        user = self.request.user
        return user.is_authenticated and user.role == 'CLIENT'
    
    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            messages.warning(self.request, "Cet espace est réservé aux clients.")
            if self.request.user.role == 'ADMIN':
                return redirect('admin_dashboard')
            elif self.request.user.role == 'PRESTATAIRE':
                return redirect('provider_dashboard')
        return redirect('login')

class ProviderRequiredMixin(UserPassesTestMixin):
    """Vérifie que l'utilisateur a le rôle PRESTATAIRE"""
    def test_func(self):
        user = self.request.user
        return user.is_authenticated and user.role == 'PRESTATAIRE'
    
    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            messages.warning(self.request, "Cet espace est réservé aux prestataires.")
            if self.request.user.role == 'ADMIN':
                return redirect('admin_dashboard')
            elif self.request.user.role == 'CLIENT':
                return redirect('client_dashboard')
        return redirect('login')

class AdminForbiddenMixin(UserPassesTestMixin):
    """Interdit l'accès aux comptes ADMIN sur les pages métier"""
    def test_func(self):
        return self.request.user.is_authenticated and self.request.user.role != 'ADMIN'
    
    def handle_no_permission(self):
        if self.request.user.is_authenticated and self.request.user.role == 'ADMIN':
            messages.error(self.request, "Les administrateurs doivent utiliser le panel d'administration.")
            return redirect('admin_dashboard')
        return redirect('login')
