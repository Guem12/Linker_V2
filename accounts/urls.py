from django.contrib.auth.views import LogoutView
from django.urls import path

from .views import (
    SecurePasswordResetView,
    SecurePasswordResetVerifyView,
    SecurePasswordResetConfirmCodeView,
    SecurePasswordResetCompleteView,
)


urlpatterns = [
    path('logout/', LogoutView.as_view(), name='logout'),
    
    path('password-reset/', SecurePasswordResetView.as_view(), name='password_reset'),
    path('password-reset/verify/', SecurePasswordResetVerifyView.as_view(), name='password_reset_verify'),
    path('password-reset/confirm/', SecurePasswordResetConfirmCodeView.as_view(), name='password_reset_confirm_code'),
    path('reset/done/', SecurePasswordResetCompleteView.as_view(), name='password_reset_complete'),
]
