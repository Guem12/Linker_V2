"""
═══════════════════════════════════════════════════════════════════════════════
  AUDIT FONCTIONNEL COMPLET — Plateforme Linker
═══════════════════════════════════════════════════════════════════════════════
"""
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from accounts.models import User, ProviderProfile
from services.models import (
    Transaction, ServiceRequest, ServiceOffer, Proposal, Wallet,
    PlatformConfig, PlatformWallet, PlatformPayout,
    Competence, Delivery, Review, ClientReview, Conversation, Message,
    Notification, ActivityLog, Report, IssueReport, Category, Region,
    Subscription, SubscriptionPlan, SupportTicket, SupportMessage,
)


def make_user(role='CLIENT', **kw):
    defaults = dict(
        username=kw.pop('username', f'{role.lower()}_{User.objects.count()+1}'),
        email=kw.pop('email', f'{role.lower()}_{User.objects.count()+1}@linker.test'),
        password=kw.pop('password', 'TestPass123!'),
        role=role, is_active=True,
    )
    defaults.update(kw)
    return User.objects.create_user(**defaults)

def make_client(**kw):
    return make_user(role='CLIENT', **kw)

def make_provider(**kw):
    u = make_user(role='PRESTATAIRE', **kw)
    Wallet.objects.get_or_create(user=u)
    return u

def make_admin(**kw):
    return User.objects.create_superuser(
        username=kw.pop('username', 'superadmin'),
        email=kw.pop('email', 'superadmin@linker.test'),
        password=kw.pop('password', 'AdminPass123!'),
        role=User.Role.ADMIN,
    )

def make_staff_admin(**kw):
    u = make_user(role='ADMIN', **kw)
    u.is_staff = True
    u.save(update_fields=['is_staff'])
    return u

def make_category(name='IT'):
    cat, _ = Category.objects.get_or_create(name=name, defaults={'description': f'{name} services'})
    return cat

def make_mission(client_user, amount=100000, status='terminee'):
    cat = make_category()
    return ServiceRequest.objects.create(
        client=client_user, title='Mission test', description='Desc test',
        category=cat, status=status, is_active=True,
        budget_fcfa=amount, payment_status='paid',
    )

def make_proposal(mission, provider, amount=100000):
    return Proposal.objects.create(
        service_request=mission, provider=provider, price_fcfa=amount,
        message='Proposition test', delivery_days=7, status='accepted',
    )

def make_wallet(user):
    w, _ = Wallet.objects.get_or_create(user=user)
    return w

def setup_platform():
    PlatformConfig.objects.get_or_create(id=1, defaults={'commission_rate': Decimal('0.10')})
    return PlatformWallet.get_wallet()


# ══════════════════════════════════════════════════════════════════════════════
# 1. AUTHENTIFICATION & COMPTES (8)
# ══════════════════════════════════════════════════════════════════════════════
class TestAuth(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()

    def test_01_signup(self):
        self.assertEqual(self.c.get(reverse('signup')).status_code, 200)

    def test_02_login_page(self):
        self.assertEqual(self.c.get(reverse('login')).status_code, 200)

    def test_03_login_post(self):
        r = self.c.post(reverse('login'), {'username': self.user.username, 'password': 'TestPass123!'})
        self.assertIn(r.status_code, [200, 302])

    def test_04_logout(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('logout')).status_code, [200, 302])

    def test_05_password_reset(self):
        self.assertIn(self.c.get(reverse('password_reset')).status_code, [200, 302])

    def test_06_profile_edit(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('profile_edit')).status_code, 200)

    def test_07_switch_role(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('switch_role')).status_code, [200, 302, 405])

    def test_08_dashboard_redirect(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('dashboard')).status_code, [200, 302])


# ══════════════════════════════════════════════════════════════════════════════
# 2. ESPACE CLIENT (18)
# ══════════════════════════════════════════════════════════════════════════════
class TestClient(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.user)
        self.proposal = make_proposal(self.mission, self.provider)
        self.wallet = make_wallet(self.user)
        self.wallet.balance = Decimal('500000')
        self.wallet.save(update_fields=['balance'])

    def test_09_dashboard(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_dashboard')).status_code, 200)

    def test_10_dashboard_api(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('client_dashboard_stats_api')).status_code, [200, 404])

    def test_11_request_create(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_request_create')).status_code, 200)

    def test_12_request_list(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_request_list')).status_code, 200)

    def test_13_ongoing_missions(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_ongoing_missions')).status_code, 200)

    def test_14_proposals_list(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('client_proposals', kwargs={'request_id': self.mission.id})).status_code, [200, 302, 404])

    def test_15_proposal_accept(self):
        self.proposal.status = 'pending'
        self.proposal.save(update_fields=['status'])
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_proposal_accept', kwargs={'proposal_id': self.proposal.id})).status_code, [200, 302])

    def test_16_proposal_reject(self):
        self.proposal.status = 'pending'
        self.proposal.save(update_fields=['status'])
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_proposal_reject', kwargs={'proposal_id': self.proposal.id})).status_code, [200, 302])

    def test_17_wallet(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_wallet')).status_code, 200)

    def test_18_deposit(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('client_deposit')).status_code, [200, 405])

    def test_19_transactions(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('transaction_history')).status_code, 200)

    def test_20_withdrawal(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_withdrawal_create')).status_code, 200)

    def test_21_favorites(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('favorites')).status_code, 200)

    def test_22_notifications(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_notifications')).status_code, 200)

    def test_23_notification_count(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('notification_count')).status_code, [200, 404])

    def test_24_history(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_history')).status_code, 200)

    def test_25_all_proposals(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_all_proposals')).status_code, 200)

    def test_26_reviews(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_reviews')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 3. RECHERCHE & DÉCOUVERTE (5)
# ══════════════════════════════════════════════════════════════════════════════
class TestSearch(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.provider = make_provider()

    def test_27_provider_search(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_provider_search')).status_code, 200)

    def test_28_provider_profile(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('client_provider_profile', kwargs={'provider_id': self.provider.id})).status_code, [200, 404])

    def test_29_provider_compare(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_provider_compare')).status_code, 200)

    def test_30_service_offers(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_service_offers')).status_code, 200)

    def test_31_public_plans(self):
        self.assertEqual(self.c.get(reverse('public_plans')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 4. AVIS (3)
# ══════════════════════════════════════════════════════════════════════════════
class TestReviews(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.user)

    def test_32_create_review(self):
        self.c.force_login(self.user)
        r = self.c.post(reverse('client_review_create', kwargs={'request_id': self.mission.id}), {'rating': 5, 'comment': 'Top'})
        self.assertIn(r.status_code, [200, 302])

    def test_33_review_list(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_reviews')).status_code, 200)

    def test_34_subscription_plans(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('subscription_upgrade')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 5. MESSAGERIE (4)
# ══════════════════════════════════════════════════════════════════════════════
class TestMessaging(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.user)
        self.convo = Conversation.objects.create(client=self.user, provider=self.provider, service_request=self.mission)

    def test_35_conversation_list(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_conversation_list')).status_code, 200)

    def test_36_conversation_detail(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_conversation_detail', kwargs={'pk': self.convo.id})).status_code, 200)

    def test_37_chat_api(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('chat_messages_api', kwargs={'pk': self.convo.id})).status_code, [200, 404])

    def test_38_support_tickets(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('support_ticket_list')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 6. NOTIFICATIONS (6)
# ══════════════════════════════════════════════════════════════════════════════
class TestNotifications(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.notif = Notification.objects.create(user=self.user, type='nouvelle_proposition', title='Test', message='Msg')

    def test_39_list(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('client_notifications')).status_code, 200)

    def test_40_mark_read(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_notification_read', kwargs={'notification_id': self.notif.id})).status_code, [200, 302])

    def test_41_mark_all_read(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_notifications_read_all')).status_code, [200, 302])

    def test_42_delete(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_notification_delete', kwargs={'notification_id': self.notif.id})).status_code, [200, 302])

    def test_43_clear_read(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('client_notifications_clear_read')).status_code, [200, 302])

    def test_44_count(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('notification_count')).status_code, [200, 404])


# ══════════════════════════════════════════════════════════════════════════════
# 7. ESPACE PRESTATAIRE (20)
# ══════════════════════════════════════════════════════════════════════════════
class TestProvider(TestCase):
    def setUp(self):
        self.c = Client()
        self.provider = make_provider()
        self.client_user = make_client()
        self.mission = make_mission(self.client_user)
        self.proposal = make_proposal(self.mission, self.provider)

    def test_45_dashboard(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_dashboard')).status_code, 200)

    def test_46_requests(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_requests')).status_code, 200)

    def test_47_propose(self):
        self.c.force_login(self.provider)
        self.assertIn(self.c.get(reverse('provider_propose', kwargs={'request_id': self.mission.id})).status_code, [200, 404])

    def test_48_proposals(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_proposals')).status_code, 200)

    def test_49_ongoing(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_ongoing_missions')).status_code, 200)

    def test_50_delivery_new(self):
        self.c.force_login(self.provider)
        self.assertIn(self.c.get(reverse('provider_delivery_new', kwargs={'request_id': self.mission.id})).status_code, [200, 302, 404])

    def test_51_deliveries(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_deliveries')).status_code, 200)

    def test_52_archives(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_archives')).status_code, 200)

    def test_53_earnings_api(self):
        self.c.force_login(self.provider)
        self.assertIn(self.c.get(reverse('provider_earnings_analytics_api')).status_code, [200, 404])

    def test_54_transactions(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_transaction_history')).status_code, 200)

    def test_55_withdrawal(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_withdrawal_create')).status_code, 200)

    def test_56_verification(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_verification_request')).status_code, 200)

    def test_57_portfolio(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_portfolio')).status_code, 200)

    def test_58_portfolio_new(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_portfolio_new')).status_code, 200)

    def test_59_services(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_services')).status_code, 200)

    def test_60_service_new(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_service_new')).status_code, 200)

    def test_61_reviews(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_reviews')).status_code, 200)

    def test_62_educations(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_educations')).status_code, 200)

    def test_63_education_new(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_education_new')).status_code, 200)

    def test_64_conversations(self):
        self.c.force_login(self.provider)
        self.assertEqual(self.c.get(reverse('provider_conversation_list')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 8. PAIEMENT & FINANCE (8)
# ══════════════════════════════════════════════════════════════════════════════
class TestPayments(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.provider = make_provider()
        self.wallet = make_wallet(self.user)
        self.wallet.balance = Decimal('500000')
        self.wallet.save(update_fields=['balance'])
        self.mission = make_mission(self.user)
        self.proposal = make_proposal(self.mission, self.provider)
        self.platform_wallet = setup_platform()

    def test_65_initiate_payment(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('payment_project_initiate', kwargs={'request_id': self.mission.id})).status_code, [200, 302])

    def test_66_simulator(self):
        txn = Transaction.objects.create(user=self.user, amount=Decimal('100000'), transaction_type='project_payment', status='pending', payment_id='sim_001', service_request=self.mission)
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('payment_simulator', kwargs={'transaction_id': txn.payment_id})).status_code, [200, 302])

    def test_67_release(self):
        self.mission.payment_status = 'escrow'
        self.mission.save(update_fields=['payment_status'])
        Transaction.objects.create(user=self.user, amount=Decimal('100000'), transaction_type='project_payment', status='escrow', payment_id='rel_001', service_request=self.mission)
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('payment_project_release', kwargs={'request_id': self.mission.id})).status_code, [200, 302])

    def test_68_history(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('transaction_history')).status_code, 200)

    def test_69_receipt(self):
        txn = Transaction.objects.create(user=self.user, amount=Decimal('50000'), transaction_type='subscription', status='success', payment_id='rcpt_001')
        self.c.force_login(self.user)
        self.assertIn(self.c.get(reverse('download_receipt', kwargs={'transaction_id': txn.id})).status_code, [200, 404])

    def test_70_admin_withdrawals(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_withdrawals')).status_code, 200)

    def test_71_admin_payouts(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_platform_payouts')).status_code, 200)

    def test_72_initiate_subscription(self):
        plan, _ = SubscriptionPlan.objects.get_or_create(name='Premium', defaults={'price_fcfa': 5000, 'duration_days': 30})
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('payment_subscription_initiate', kwargs={'plan_id': plan.id})).status_code, [200, 302])


# ══════════════════════════════════════════════════════════════════════════════
# 9. ABONNEMENTS (4)
# ══════════════════════════════════════════════════════════════════════════════
class TestSubscriptions(TestCase):
    def setUp(self):
        self.c = Client()
        self.user = make_client()
        self.plan, _ = SubscriptionPlan.objects.get_or_create(name='Pro', defaults={'price_fcfa': 15000, 'duration_days': 30})

    def test_73_plans(self):
        self.c.force_login(self.user)
        self.assertEqual(self.c.get(reverse('subscription_upgrade')).status_code, 200)

    def test_74_demo_activate(self):
        self.c.force_login(self.user)
        self.assertIn(self.c.post(reverse('payment_subscription_demo_activate', kwargs={'plan_id': self.plan.id})).status_code, [200, 302])

    def test_75_public_plans(self):
        self.assertEqual(self.c.get(reverse('public_plans')).status_code, 200)

    def test_76_admin_plans(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_subscription_plans')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 10. ESPACE ADMIN (30+)
# ══════════════════════════════════════════════════════════════════════════════
class TestAdmin(TestCase):
    def setUp(self):
        self.c = Client()
        self.admin = make_admin()
        self.user = make_client()
        self.provider = make_provider()
        self.mission = make_mission(self.user)
        setup_platform()

    def test_77_dashboard(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_dashboard')).status_code, 200)

    def test_78_login(self):
        self.assertEqual(self.c.get(reverse('admin_login')).status_code, 200)

    def test_79_clients(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_users')).status_code, 200)

    def test_80_providers(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_providers')).status_code, 200)

    def test_81_user_detail(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_user_detail', kwargs={'pk': self.user.id})).status_code, 200)

    def test_82_user_create(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.get(reverse('admin_user_create')).status_code, [200, 302])

    def test_83_admins_list(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_admins')).status_code, 200)

    def test_84_admin_create(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.get(reverse('admin_admin_create')).status_code, [200, 302])

    def test_85_toggle_active(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.post(reverse('admin_user_toggle', kwargs={'user_id': self.user.id})).status_code, [200, 302])

    def test_86_verify_profile(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.post(reverse('admin_user_verify', kwargs={'user_id': self.user.id})).status_code, [200, 302])

    def test_87_verification_requests(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.get(reverse('admin_verifications')).status_code, [200, 404])

    def test_88_reports(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_reports')).status_code, 200)

    def test_89_disputes(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_dispute_list')).status_code, 200)

    def test_90_reviews(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_reviews')).status_code, 200)

    def test_91_requests(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_requests')).status_code, 200)

    def test_92_request_detail(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.get(reverse('admin_request_detail', kwargs={'pk': self.mission.id})).status_code, [200, 404])

    def test_93_deliveries(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_deliveries')).status_code, 200)

    def test_94_conversations(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_conversations')).status_code, 200)

    def test_95_notifications(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_notifications')).status_code, 200)

    def test_96_accounting(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_accounting')).status_code, 200)

    def test_97_export_csv(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_accounting_export')).status_code, 200)

    def test_98_update_rate(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.post(reverse('admin_update_commission_rate'), {'commission_rate': '0.15'}).status_code, [200, 302])

    def test_99_payouts(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_platform_payouts')).status_code, 200)

    def test_100_payout_create(self):
        self.c.force_login(self.admin)
        self.assertIn(self.c.get(reverse('admin_platform_payout_create')).status_code, [200, 302])

    def test_101_sub_dashboard(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_subscription_dashboard')).status_code, 200)

    def test_102_sub_plans(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_subscription_plans')).status_code, 200)

    def test_103_subscriptions(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_subscriptions')).status_code, 200)

    def test_104_analytics(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_analytics')).status_code, 200)

    def test_105_categories(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_categories')).status_code, 200)

    def test_106_activity_logs(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_logs')).status_code, 200)

    def test_107_fraud(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_fraud')).status_code, 200)

    def test_108_sla(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_sla_performance')).status_code, 200)

    def test_109_settings(self):
        self.c.force_login(self.admin)
        self.assertEqual(self.c.get(reverse('admin_settings')).status_code, 200)


# ══════════════════════════════════════════════════════════════════════════════
# 11. DIVERS (12)
# ══════════════════════════════════════════════════════════════════════════════
class TestMisc(TestCase):
    def setUp(self):
        self.c = Client()

    def test_110_home(self):
        self.assertEqual(self.c.get(reverse('home')).status_code, 200)

    def test_111_terms(self):
        self.assertEqual(self.c.get(reverse('terms')).status_code, 200)

    def test_112_privacy(self):
        self.assertEqual(self.c.get(reverse('privacy')).status_code, 200)

    def test_113_platform_config(self):
        config = PlatformConfig.objects.create(id=1, commission_rate=Decimal('0.10'))
        self.assertEqual(PlatformConfig.get_commission_rate(), Decimal('0.10'))

    def test_114_platform_wallet(self):
        w = PlatformWallet.get_wallet()
        self.assertEqual(PlatformWallet.objects.count(), 1)

    def test_115_wallet_model(self):
        u = make_client()
        w = make_wallet(u)
        self.assertEqual(w.balance, Decimal('0'))

    def test_116_plan_seed(self):
        from services.models import ensure_default_subscription_plans
        ensure_default_subscription_plans()
        self.assertGreaterEqual(SubscriptionPlan.objects.count(), 3)

    def test_117_support_create(self):
        u = make_client()
        self.c.force_login(u)
        self.assertEqual(self.c.get(reverse('support_ticket_create')).status_code, 200)

    def test_118_admin_support(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_support_tickets')).status_code, 200)

    def test_119_user_edit(self):
        admin = make_admin()
        u = make_client()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_user_edit', kwargs={'user_id': u.id})).status_code, 200)

    def test_120_category_create(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertIn(self.c.post(reverse('admin_category_create'), {'name': 'NouvelleCat', 'description': 'Test'}).status_code, [200, 302])

    def test_121_withdrawals(self):
        admin = make_admin()
        self.c.force_login(admin)
        self.assertEqual(self.c.get(reverse('admin_withdrawals')).status_code, 200)
