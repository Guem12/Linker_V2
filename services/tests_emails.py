"""
Tests des emails transactionnels Linker.

Vérifie que chaque événement métier produit l'email attendu, avec les bons
destinataires (client et/ou prestataire), et sans jamais révéler les
coordonnées de l'autre partie dans le contenu.
"""
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from accounts.models import User


class EmailTriggersTest(TestCase):
    """Les fonctions d'email produisent les bons emails, aux bons destinataires."""

    def setUp(self):
        from services.models import (
            Proposal, ServiceRequest, Subscription,
            ensure_default_subscription_plans,
        )
        plans = {p.name: p for p in ensure_default_subscription_plans()}
        free = plans['Gratuit']
        self.client_user = User.objects.create_user(
            username='cli_email', email='cli_email@example.com', password='pass12345!',
            first_name='Client', last_name='Email', role=User.Role.CLIENT,
        )
        self.provider_user = User.objects.create_user(
            username='prov_email', email='prov_email@example.com', password='pass12345!',
            first_name='Presta', last_name='Email', role=User.Role.PRESTATAIRE,
        )
        for user in (self.client_user, self.provider_user):
            Subscription.objects.create(
                user=user, plan=free, is_active=True,
                end_date=timezone.now() + timezone.timedelta(days=30),
            )
        self.service_request = ServiceRequest.objects.create(
            client=self.client_user,
            title='Mission test email',
            description='Description de la mission',
            budget_fcfa=100000,
            deadline=timezone.now() + timezone.timedelta(days=7),
            status=ServiceRequest.Status.OPEN,
            payment_status='pending',
        )
        self.proposal = Proposal.objects.create(
            provider=self.provider_user,
            service_request=self.service_request,
            price_fcfa=100000,
            message='Ma proposition',
            delivery_days=5,
            status=Proposal.Status.ACCEPTED,
        )

    def _assert_no_coordonnees(self, email):
        """Aucune adresse email d'une partie ne doit apparaître dans le corps."""
        self.assertNotIn('cli_email@example.com', email.body)
        self.assertNotIn('prov_email@example.com', email.body)

    def test_nouvelle_proposition_email_client(self):
        from services.email_service import send_new_proposal_email
        send_new_proposal_email(self.proposal.id)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn('cli_email@example.com', email.to)
        self._assert_no_coordonnees(email)

    def test_proposition_acceptee_email_prestataire(self):
        from services.email_service import send_proposal_accepted_email
        send_proposal_accepted_email(self.proposal.id)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('prov_email@example.com', mail.outbox[0].to)

    def test_proposition_refusee_email_prestataire(self):
        from services.email_service import send_proposal_rejected_email
        send_proposal_rejected_email(self.proposal.id)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('prov_email@example.com', mail.outbox[0].to)

    def test_mission_completed_email_client_et_prestataire(self):
        from services.email_service import send_mission_completed_email
        send_mission_completed_email(self.service_request.id)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn('cli_email@example.com', email.to)
        self.assertIn('prov_email@example.com', email.to)
        self._assert_no_coordonnees(email)

    def test_deadline_alert_email_client_et_prestataire(self):
        from services.email_service import send_mission_deadline_alert_email
        send_mission_deadline_alert_email(self.proposal.id)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertIn('cli_email@example.com', email.to)
        self.assertIn('prov_email@example.com', email.to)
        self._assert_no_coordonnees(email)


class EmailTriggersSchedulingTest(TestCase):
    """Les tâches planifiées et le câblage des événements fonctionnent."""

    def setUp(self):
        from services.models import (
            Proposal, ServiceRequest, Subscription,
            ensure_default_subscription_plans,
        )
        plans = {p.name: p for p in ensure_default_subscription_plans()}
        free = plans['Gratuit']
        self.client_user = User.objects.create_user(
            username='cli_plan', email='cli_plan@example.com', password='pass12345!',
            role=User.Role.CLIENT,
        )
        self.provider_user = User.objects.create_user(
            username='prov_plan', email='prov_plan@example.com', password='pass12345!',
            role=User.Role.PRESTATAIRE,
        )
        for user in (self.client_user, self.provider_user):
            Subscription.objects.create(
                user=user, plan=free, is_active=True,
                end_date=timezone.now() + timezone.timedelta(days=30),
            )
        self.service_request = ServiceRequest.objects.create(
            client=self.client_user, title='Mission échéance',
            description='Desc', budget_fcfa=50000,
            deadline=timezone.now().date(),
            status=ServiceRequest.Status.IN_PROGRESS,
            payment_status='escrow',
        )
        self.proposal = Proposal.objects.create(
            provider=self.provider_user, service_request=self.service_request,
            price_fcfa=50000, message='ok', delivery_days=3,
            status=Proposal.Status.ACCEPTED,
        )

    def test_check_mission_deadlines_declenche_alerte(self):
        from services.email_service import check_mission_deadlines_and_alert
        check_mission_deadlines_and_alert()
        self.assertEqual(len(mail.outbox), 1, "L'alerte d'échéance doit être envoyée")
        email = mail.outbox[0]
        self.assertIn('cli_plan@example.com', email.to)
        self.assertIn('prov_plan@example.com', email.to)

    def test_daily_digest_envoye_aux_users_avec_notifications(self):
        from services.email_service import send_daily_digests
        from services.models import Notification
        Notification.objects.create(
            user=self.client_user,
            type=Notification.NotificationType.NEW_PROPOSAL,
            title='Nouvelle proposition', message='Vous avez une proposition',
            link='/',
        )
        send_daily_digests()
        self.assertEqual(len(mail.outbox), 1, "Le digest doit partir pour l'utilisateur concerné")
        self.assertIn('cli_plan@example.com', mail.outbox[0].to)

    def test_daily_digest_ignore_les_users_sans_notifications(self):
        from services.email_service import send_daily_digests
        send_daily_digests()
        self.assertEqual(len(mail.outbox), 0, "Aucun digest sans notification non lue")
