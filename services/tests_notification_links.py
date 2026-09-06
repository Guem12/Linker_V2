# -*- coding: utf-8 -*-
"""
Garde-fou anti-liens morts (régression du bug « /disputes/6/ → 404 ») :
chaque notification créée par la logique métier doit porter un lien qui
**résout** contre l'URLconf du projet.

Le bug historique : les liens de litige étaient stockés sans le préfixe
d'application (« /disputes/<id>/ » au lieu de « /services/disputes/<id>/ »),
donc cliquables mais systématiquement en 404.

Ce module couvre les 3 familles de flux qui notifient avec un lien :
  1. litiges (open_dispute / resolve_dispute),
  2. annulations (cancel, demande bilatérale, réponse, auto-acceptation),
  3. règlements partiels (proposition, réponse, auto-refus).
"""
from datetime import timedelta
from decimal import Decimal

from django.urls import resolve, reverse, Resolver404
from django.test import TestCase
from django.utils import timezone

from accounts.models import User, ProviderProfile
from services.models import (
    ServiceRequest, Proposal, Transaction, Wallet, Dispute,
    Notification, Delivery, PlatformConfig, PlatformWallet,
)
from services.dispute_logic import open_dispute, resolve_dispute
from services.cancel_logic import (
    cancel_in_progress_mission,
    request_mission_cancellation,
    respond_to_cancellation_request,
    auto_accept_overdue_cancellation_requests,
)
from services.partial_settlement_logic import (
    propose_partial_payment,
    respond_to_partial_payment,
    auto_decline_overdue_partial_proposals,
)


# ── Helpers (alignés sur les autres modules de tests) ────────────────────────

def make_user(role, username, **kwargs):
    u = User.objects.create_user(
        username=username, email=f'{username}@linker.test',
        password='pass12345!', role=role, **kwargs,
    )
    Wallet.objects.get_or_create(user=u)
    if role == User.Role.PRESTATAIRE:
        ProviderProfile.objects.get_or_create(user=u)
    return u


class NotificationLinksTestBase(TestCase):
    """Socle commun : un client, un prestataire, une mission séquestrée."""

    @classmethod
    def setUpTestData(cls):
        PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        PlatformWallet.get_wallet()

    def setUp(self):
        self.client_user = make_user(User.Role.CLIENT, 'cli_links')
        self.provider = make_user(User.Role.PRESTATAIRE, 'prov_links')
        self.admin = User.objects.create_user(
            username='admin_links', email='admin_links@linker.test',
            password='pass12345!', role=User.Role.ADMIN,
            is_staff=True, is_superuser=True,
        )
        self.mission = self._make_mission()

    def _make_mission(self, amount=100_000):
        mission = ServiceRequest.objects.create(
            client=self.client_user, title='Mission liens', description='desc',
            status=ServiceRequest.Status.IN_PROGRESS, is_active=True,
            budget_fcfa=amount, payment_status='escrow',
        )
        Proposal.objects.create(
            service_request=mission, provider=self.provider,
            price_fcfa=Decimal(amount), status=Proposal.Status.ACCEPTED,
            message='proposition', delivery_days=7,
        )
        Transaction.objects.create(
            user=self.client_user, amount=Decimal(amount),
            transaction_type=Transaction.Type.PROJECT_PAYMENT,
            status=Transaction.Status.ESCROW,
            service_request=mission, payment_id=f'pay_links_{mission.id}',
        )
        self.provider.wallet.pending_balance = Decimal(amount)
        self.provider.wallet.save(update_fields=['pending_balance'])
        return mission

    # ── Assertions ───────────────────────────────────────────────────────

    def assertAllNotificationLinksResolve(self, context=None):
        """
        Chaque notification créée depuis le début du test doit avoir un lien
        résolvable. Un lien vide ou ancre est toléré (pas cliquable-404) ;
        toute URL non résolue fait échouer le test avec un message détaillé.
        """
        bad = []
        for n in Notification.objects.all():
            link = (n.link or '').strip()
            if not link or link.startswith('#') or link.startswith('http'):
                continue
            try:
                resolve(link)
            except Resolver404:
                bad.append((n.id, n.title, link))
        self.assertEqual(
            bad, [],
            f"Liens de notification en 404{f' ({context})' if context else ''} : "
            + '; '.join(f"#{nid} « {title} » → {link}" for nid, title, link in bad),
        )


# ── 1. Litiges ───────────────────────────────────────────────────────────────

class DisputeNotificationLinksTest(NotificationLinksTestBase):

    def test_open_dispute_link_resolves(self):
        """Le lien « litige ouvert » pointe vers la page du litige (bug /disputes/6/)."""
        dispute = open_dispute(
            mission=self.mission, user=self.client_user,
            reason=Dispute.Reason.OTHER, description='litige de test',
        )
        notif = Notification.objects.get(
            user=self.provider, type=Notification.NotificationType.DISPUTE_OPENED,
        )
        # Le lien cible bien la page de détail du litige
        self.assertEqual(notif.link, reverse('dispute_detail', args=[dispute.id]))
        match = resolve(notif.link)
        self.assertEqual(match.view_name, 'dispute_detail')
        self.assertEqual(match.kwargs['pk'], dispute.id)
        self.assertAllNotificationLinksResolve('ouverture de litige')

    def test_resolve_dispute_links_resolves(self):
        """Les deux parties reçoivent un lien « décision rendue » résolvable."""
        dispute = open_dispute(
            mission=self.mission, user=self.provider,
            reason=Dispute.Reason.OTHER, description='litige de test',
        )
        dispute = resolve_dispute(
            dispute, self.admin, Dispute.Status.RESOLVED_SPLIT,
            split_percentage=50, notes='partage 50/50',
        )
        self.assertAllNotificationLinksResolve('résolution de litige')
        resolved = Notification.objects.filter(
            type=Notification.NotificationType.DISPUTE_RESOLVED,
        )
        self.assertGreaterEqual(resolved.count(), 2)
        for n in resolved:
            self.assertEqual(resolve(n.link).view_name, 'dispute_detail')


# ── 2. Annulations ───────────────────────────────────────────────────────────

class CancellationNotificationLinksTest(NotificationLinksTestBase):

    def test_cancel_mission_links_resolve(self):
        """Annulation unilatérale : le lien de l'autre partie résout."""
        cancel_in_progress_mission(self.mission, self.client_user, reason='test')
        self.assertAllNotificationLinksResolve('annulation unilatérale')

    def test_cancellation_request_and_accept_links_resolve(self):
        """Demande bilatérale : notification + réponse acceptée, tous liens bons."""
        cr = request_mission_cancellation(self.mission, self.client_user, reason='test')
        notif = Notification.objects.get(
            type=Notification.NotificationType.CANCELLATION_REQUESTED,
        )
        self.assertEqual(
            notif.link,
            reverse('cancellation_request_respond', args=[cr.id]),
        )
        respond_to_cancellation_request(cr, self.provider, accept=True)
        self.assertAllNotificationLinksResolve('annulation bilatérale acceptée')

    def test_cancellation_decline_links_resolve(self):
        """Refus de la demande : le demandeur est orienté vers le litige."""
        cr = request_mission_cancellation(self.mission, self.client_user, reason='test')
        respond_to_cancellation_request(cr, self.provider, accept=False)
        self.assertAllNotificationLinksResolve('annulation bilatérale refusée')

    def test_auto_accept_overdue_links_resolve(self):
        """Auto-acceptation planifiée (48 h dépassées) : liens valides."""
        cr = request_mission_cancellation(self.mission, self.client_user, reason='test')
        cr.response_deadline = timezone.now() - timedelta(hours=1)
        cr.save(update_fields=['response_deadline'])
        auto_accept_overdue_cancellation_requests()
        self.assertAllNotificationLinksResolve('auto-acceptation annulation')


# ── 3. Règlements partiels ───────────────────────────────────────────────────

class PartialPaymentNotificationLinksTest(NotificationLinksTestBase):

    def setUp(self):
        super().setUp()
        self.delivery = Delivery.objects.create(
            service_request=self.mission, provider=self.provider,
            description='Livraison partielle en attente',
        )

    def _propose(self):
        return propose_partial_payment(
            self.mission, self.client_user, Decimal('40000'), note='partiel',
        )

    def test_propose_link_resolves(self):
        """La proposition de paiement partiel notifie avec un lien résolvable."""
        self._propose()
        self.assertAllNotificationLinksResolve('proposition paiement partiel')

    def test_decline_links_resolve(self):
        """Refus du prestataire : le client est orienté vers le litige."""
        proposal = self._propose()
        respond_to_partial_payment(proposal, self.provider, accept=False)
        self.assertAllNotificationLinksResolve('refus paiement partiel')

    def test_accept_links_resolve(self):
        """Acceptation : les deux parties reçoivent des liens valides."""
        proposal = self._propose()
        respond_to_partial_payment(proposal, self.provider, accept=True)
        self.assertAllNotificationLinksResolve('acceptation paiement partiel')

    def test_auto_decline_overdue_links_resolve(self):
        """Auto-refus planifié (72 h dépassées) : lien litige valide."""
        proposal = self._propose()
        proposal.response_deadline = timezone.now() - timedelta(hours=1)
        proposal.save(update_fields=['response_deadline'])
        auto_decline_overdue_partial_proposals()
        self.assertAllNotificationLinksResolve('auto-refus paiement partiel')


# ── Balayage global des URLconf codées en dur ────────────────────────────────

class HardcodedNotificationLinksTest(TestCase):
    """
    Filet de sécurité statique : aucun `link=f"/..."` codé en dur dans la
    logique métier ne doit échapper au préfixe d'application. reverse() est
    le seul passage autorisé hors de /services/ (rien ne l'utilise aujourd'hui).
    """

    def test_no_root_level_hardcoded_links(self):
        import re
        from pathlib import Path

        base = Path(__file__).parent
        logic_files = [
            'dispute_logic.py', 'cancel_logic.py',
            'partial_settlement_logic.py', 'escrow_utils.py',
        ]
        pattern = re.compile(r'link=f?\(\s*[\'"]/(?!services/)[^\'"]*[\'"]')
        offenders = []
        for name in logic_files:
            source = (base / name).read_text(encoding='utf-8')
            for lineno, line in enumerate(source.splitlines(), start=1):
                if pattern.search(line):
                    offenders.append(f'{name}:{lineno}')
        self.assertEqual(
            offenders, [],
            "Liens codés en dur hors préfixe /services/ : " + ', '.join(offenders),
        )
