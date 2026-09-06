from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from services.models import (
    ServiceRequest, Proposal, Transaction, CancellationRequest,
    PartialPaymentProposal, Dispute, Delivery, IssueReport, Wallet,
)


class DjangoAdminSmokeTest(TestCase):

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='dadmin', email='dadmin@linker.test', password='pass12345!',
        )

    def test_changelists_render(self):
        self.client.force_login(self.admin)
        models = [
            ServiceRequest, Proposal, Transaction, CancellationRequest,
            PartialPaymentProposal, Dispute, Delivery, IssueReport, Wallet,
        ]
        for model in models:
            resp = self.client.get(reverse(
                'admin:services_%s_changelist' % model._meta.model_name
            ))
            self.assertEqual(resp.status_code, 200, model._meta.model_name)
