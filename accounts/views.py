from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views import View
from django.template import loader
from django.contrib.auth.views import (
    PasswordResetCompleteView,
    PasswordResetView,
)
from django.urls import reverse_lazy
import logging
from django.core.cache import cache
from .forms import CustomPasswordResetForm, CustomSetPasswordForm, PasswordResetVerifyForm
import random

logger = logging.getLogger(__name__)

User = get_user_model()

# --- Secure Password Reset Flow ---

class SecurePasswordResetView(PasswordResetView):
    form_class = CustomPasswordResetForm
    template_name = 'registration/password_reset_form.html'
    success_url = reverse_lazy('password_reset_verify')

    def form_valid(self, form):
        email = form.cleaned_data.get('email')
        user = User.objects.filter(email=email).first()
        
        if user:
            # Générer un code à 6 chiffres
            code = str(random.randint(100000, 999999))
            cache_key = f'pwd_reset_code_{email}'
            cache.set(cache_key, code, timeout=3600) # Expire en 1h
            
            # Envoyer l'email avec le code
            context = {
                'user': user,
                'code': code,
                'site_url': settings.SITE_URL,
            }
            subject = "Votre code de réinitialisation de mot de passe"
            html_message = loader.render_to_string('registration/emails/password_reset_code.html', context)
            plain_message = f"Bonjour {user.get_full_name() or user.username},\n\nVotre code de réinitialisation est : {code}\n\nL'équipe Linker"
            
            from services.email_service import send_password_reset_email_task
            send_password_reset_email_task.delay(
                subject,
                plain_message,
                html_message,
                [email]
            )
            logger.info(f"Code de réinitialisation envoyé à : {email}")
        
        # On stocke l'email dans la session pour la vue suivante
        self.request.session['reset_email'] = email
        messages.info(self.request, "Vérifiez votre boîte mail. Si un compte existe avec cette adresse, un email contenant un code de réinitialisation vient d'être envoyé.")
        return redirect(self.success_url)

class SecurePasswordResetVerifyView(View):
    template_name = 'registration/password_reset_verify.html'
    
    def get(self, request):
        email = request.session.get('reset_email')
        if not email:
            return redirect('password_reset')
        form = PasswordResetVerifyForm(initial={'email': email})
        return render(request, self.template_name, {'form': form, 'email': email})

    def post(self, request):
        form = PasswordResetVerifyForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            code = form.cleaned_data['code']
            cache_key = f'pwd_reset_code_{email}'
            stored_code = cache.get(cache_key)
            
            if stored_code and stored_code == code:
                # Code valide, on autorise l'étape suivante
                request.session['reset_code_verified'] = True
                return redirect('password_reset_confirm_code')
            else:
                form.add_error('code', "Code invalide ou expiré.")
        
        return render(request, self.template_name, {'form': form})


class SecurePasswordResetConfirmCodeView(View):
    template_name = 'registration/password_reset_confirm.html'
    form_class = CustomSetPasswordForm

    def get(self, request):
        if not request.session.get('reset_code_verified'):
            return redirect('password_reset')
        
        email = request.session.get('reset_email')
        user = get_object_or_404(User, email=email)
        form = self.form_class(user)
        return render(request, self.template_name, {'form': form, 'validlink': True})

    def post(self, request):
        if not request.session.get('reset_code_verified'):
            return redirect('password_reset')
        
        email = request.session.get('reset_email')
        user = get_object_or_404(User, email=email)
        form = self.form_class(user, request.POST)
        
        if form.is_valid():
            form.save()
            logger.info(f"Mot de passe réinitialisé via code pour : {email}")
            # Nettoyage session
            del request.session['reset_email']
            del request.session['reset_code_verified']
            cache.delete(f'pwd_reset_code_{email}')
            return redirect('password_reset_complete')
            
        return render(request, self.template_name, {'form': form, 'validlink': True})


class SecurePasswordResetCompleteView(PasswordResetCompleteView):
    template_name = 'registration/password_reset_complete.html'
