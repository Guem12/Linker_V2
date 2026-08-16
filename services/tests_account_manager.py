# -*- coding: utf-8 -*-
"""
Tests de la fonctionnalité « Gestionnaire de compte dédié » :
attribution automatique à l'activation, notification in-app et email.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from services.email_service import send_account_manager_assigned_email
from services.models import (
    AccountManager,
    Notification,
    Subscription,
    SubscriptionPlan,
    ensure_default_subscription_plans,
)
from services.signals import notify_account_manager_assigned

User = get_user_model()


@override_settings(CELERY_TASK_ALWAYS_EAGER=False)
class AccountManagerAssignmentTests(TestCase):
    """Attribution automatique d'un gestionnaire de compte dédié."""

    def setUp(self):
        ensure_default_subscription_plans()
        self.plan_business = SubscriptionPlan.objects.get(name__iexact='Entreprise')
        self.plan_pro = SubscriptionPlan.objects.get(name__iexact='Pro')
        self.plan_free = SubscriptionPlan.objects.get(name__iexact='Gratuit')

        self.manager_user = User.objects.create_user(
            username='mgr1', email='mgr1@linker.test', password='x'
        )
        self.manager = AccountManager.objects.create(
            user=self.manager_user,
            title='Responsable Comptes Entreprises',
            phone_number='+22370000000',
            whatsapp_available=True,
        )

        self.client_user = User.objects.create_user(
            username='cli1', email='cli1@linker.test', password='x', role='CLIENT'
        )

    def _active_subscription(self, user, plan):
        return Subscription.objects.create(
            user=user,
            plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            is_active=True,
        )

    def test_business_subscription_gets_manager_automatically(self):
        sub = self._active_subscription(self.client_user, self.plan_business)
        sub.refresh_from_db()
        self.assertEqual(sub.managed_by, self.manager)

    def test_free_and_pro_plans_get_no_manager(self):
        sub_free = self._active_subscription(self.client_user, self.plan_free)
        sub_pro = self._active_subscription(self.client_user, self.plan_pro)
        sub_free.refresh_from_db()
        sub_pro.refresh_from_db()
        self.assertIsNone(sub_free.managed_by)
        self.assertIsNone(sub_pro.managed_by)

    def test_inactive_manager_is_not_assigned(self):
        self.manager.is_active = False
        self.manager.save()
        sub = self._active_subscription(self.client_user, self.plan_business)
        sub.refresh_from_db()
        self.assertIsNone(sub.managed_by)

    def test_least_loaded_manager_is_chosen(self):
        # Deuxième gestionnaire sans charge.
        other_user = User.objects.create_user(
            username='mgr2', email='mgr2@linker.test', password='x'
        )
        manager2 = AccountManager.objects.create(user=other_user, title='Gestionnaire')

        # Première activation -> le gestionnaire le moins chargé est mgr1 (0 partout, id le plus petit).
        other_client = User.objects.create_user(
            username='cli2', email='cli2@linker.test', password='x', role='CLIENT'
        )
        self._active_subscription(other_client, self.plan_business)

        # Seconde activation : mgr1 a déjà 1 abonnement -> on choisit manager2 (0).
        sub = self._active_subscription(self.client_user, self.plan_business)
        sub.refresh_from_db()
        self.assertEqual(sub.managed_by, manager2)

    def test_reactivation_keeps_existing_manager_without_duplicate(self):
        sub = self._active_subscription(self.client_user, self.plan_business)
        sub.refresh_from_db()
        self.assertEqual(sub.managed_by, self.manager)

        # Une sauvegarde ultérieure ne doit ni retirer ni changer le gestionnaire.
        sub.save()
        sub.refresh_from_db()
        self.assertEqual(sub.managed_by, self.manager)

        notif_count = Notification.objects.filter(
            user=self.client_user, type='gestionnaire_assigne'
        ).count()
        self.assertEqual(notif_count, 1)

    def test_manual_removal_override_is_respected(self):
        sub = self._active_subscription(self.client_user, self.plan_business)
        sub.refresh_from_db()
        self.assertEqual(sub.managed_by, self.manager)

        # Retrait manuel par un admin (flag de suppression du signal).
        sub._skip_manager_auto_assign = True
        sub.managed_by = None
        sub.save(update_fields=['managed_by'])
        sub.refresh_from_db()
        self.assertIsNone(sub.managed_by)


@override_settings(CELERY_TASK_ALWAYS_EAGER=False)
class AccountManagerNotificationTests(TestCase):
    """Notification in-app envoyée à l'assignation d'un gestionnaire."""

    def setUp(self):
        ensure_default_subscription_plans()
        self.plan_business = SubscriptionPlan.objects.get(name__iexact='Entreprise')
        self.manager_user = User.objects.create_user(
            username='mgr_notif', email='mgr_n@linker.test', password='x'
        )
        self.manager = AccountManager.objects.create(
            user=self.manager_user,
            title='Responsable Comptes Entreprises',
            phone_number='+22370000000',
            whatsapp_available=True,
        )
        self.client_user = User.objects.create_user(
            username='cli_notif', email='cli_n@linker.test', password='x', role='CLIENT'
        )

    def _active_subscription(self, user, plan):
        return Subscription.objects.create(
            user=user,
            plan=plan,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            is_active=True,
        )

    def test_notification_created_with_manager_contact(self):
        self._active_subscription(self.client_user, self.plan_business)
        notif = Notification.objects.filter(
            user=self.client_user, type='gestionnaire_assigne'
        ).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.title, 'Votre gestionnaire de compte dédié')
        self.assertIn('mgr_n@linker.test', notif.message)
        self.assertIn('+22370000000', notif.message)
        self.assertIn('WhatsApp', notif.message)
        self.assertEqual(notif.link, reverse('client_dashboard'))

    def test_notification_link_points_to_provider_dashboard_for_providers(self):
        provider_user = User.objects.create_user(
            username='prov_notif', email='prov_n@linker.test', password='x', role='PRESTATAIRE'
        )
        self._active_subscription(provider_user, self.plan_business)
        notif = Notification.objects.filter(
            user=provider_user, type='gestionnaire_assigne'
        ).first()
        self.assertIsNotNone(notif)
        self.assertEqual(notif.link, reverse('provider_dashboard'))

    def test_no_duplicate_notification_while_unread(self):
        self._active_subscription(self.client_user, self.plan_business)
        sub = Subscription.objects.get(user=self.client_user)

        notify_account_manager_assigned(sub, self.manager)

        count = Notification.objects.filter(
            user=self.client_user, type='gestionnaire_assigne'
        ).count()
        self.assertEqual(count, 1)

    def test_new_notification_allowed_after_read_when_manager_changes(self):
        self._active_subscription(self.client_user, self.plan_business)
        Notification.objects.filter(
            user=self.client_user, type='gestionnaire_assigne'
        ).update(is_read=True)

        sub = Subscription.objects.get(user=self.client_user)
        notify_account_manager_assigned(sub, self.manager)

        count = Notification.objects.filter(
            user=self.client_user, type='gestionnaire_assigne'
        ).count()
        self.assertEqual(count, 2)


@override_settings(CELERY_TASK_ALWAYS_EAGER=False)
class AccountManagerEmailTests(TestCase):
    """Email envoyé au client avec les coordonnées du gestionnaire."""

    def setUp(self):
        ensure_default_subscription_plans()
        self.plan_business = SubscriptionPlan.objects.get(name__iexact='Entreprise')
        self.manager_user = User.objects.create_user(
            username='mgr_mail', email='mgr_m@linker.test', password='x'
        )
        self.manager = AccountManager.objects.create(
            user=self.manager_user,
            title='Responsable Comptes Entreprises',
            phone_number='+22370000000',
            whatsapp_available=True,
            bio='Je vous accompagne au quotidien.',
        )
        self.client_user = User.objects.create_user(
            username='cli_mail', email='client.mail@linker.test', password='x', role='CLIENT'
        )

    def test_assignment_email_contains_manager_contact(self):
        sub = Subscription.objects.create(
            user=self.client_user,
            plan=self.plan_business,
            start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=30),
            is_active=True,
        )
        sub.refresh_from_db()

        with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'
        ):
            send_account_manager_assigned_email(sub.pk, self.manager.pk)

        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, [self.client_user.email])
        self.assertIn('Votre gestionnaire de compte dédié', email.subject)

        html = email.alternatives[0][0]
        self.assertIn('mgr_m@linker.test', html)
        self.assertIn('+22370000000', html)
        self.assertIn('WhatsApp', html)
        self.assertIn('/services/client/dashboard/', html)

    def test_assignment_email_handles_missing_objects(self):
        # Aucune erreur si l'abonnement ou le gestionnaire n'existe plus.
        with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'
        ):
            send_account_manager_assigned_email(999999, self.manager.pk)
            send_account_manager_assigned_email(999998, 999999)
        self.assertEqual(len(mail.outbox), 0)
