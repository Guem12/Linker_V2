# -*- coding: utf-8 -*-
"""Audit fonctionnel — actions POST lourdes de la console admin.

Exécuté sous `manage.py shell` pour bénéficier du contexte Django (création +
vérifications + nettoyage), tout en passant par le vrai serveur HTTP pour les
POST (CSRF, sessions, redirects).

Actions testées sur des données jetables :
  1. Décision d'annulation de mission        (acceptee / refusee)
  2. Résolution d'un litige                  (faveur client)
  3. Revue d'une demande de vérification     (approuver / refuser)

À la fin, toutes les données créées pour ce test sont supprimées.
"""
import re
import requests

BASE = 'http://127.0.0.1:8095'
LOGIN = BASE + '/services/admin-panel/login/'
ADMIN = 'admin_demo@linker.test'
PWD = 'AuditPass!2026'

# ───────────────────────── 1. Données jetables ─────────────────────────
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core import management  # noqa

from services.models import (
    ServiceRequest, Proposal, Transaction, Wallet, Dispute,
    CancellationRequest, VerificationRequest, Notification, ActivityLog,
    PlatformConfig, PlatformWallet,
)
from services.cancel_logic import request_mission_cancellation

User = get_user_model()
now = timezone.now()
stamp = 'jet' + now.strftime('%H%M%S')
T0 = now

results = []


def mk_user(tag, role):
    u = User.objects.create_user(
        username=f'{stamp}_{tag}', email=f'{stamp}_{tag}@linker.test',
        password='PassJet!2026', role=role, is_active=True,
    )
    Wallet.objects.get_or_create(user=u)
    return u


def mk_mission(client, status='en_cours', payment='escrow', title=None):
    return ServiceRequest.objects.create(
        client=client, title=title or f'{stamp} mission',
        description='donnée jetable audit admin', status=status,
        is_active=True, budget_fcfa=150_000, payment_status=payment,
    )


admin = User.objects.get(username='admin_demo')
clients = [mk_user(f'cli{i}', 'CLIENT') for i in range(3)]
provider = mk_user('prov', 'PRESTATAIRE')

mission_ok = mk_mission(clients[0], title='[jet] annulation acceptee')
mission_ref = mk_mission(clients[1], title='[jet] annulation refusee')
mission_disp = mk_mission(clients[2], title='[jet] litige')

cr_ok = request_mission_cancellation(mission_ok, clients[0], reason='jet accept')
cr_ref = request_mission_cancellation(mission_ref, clients[1], reason='jet refuse')

dispute = Dispute.objects.create(
    mission=mission_disp, opened_by=clients[2],
    reason=Dispute.Reason.OTHER, description='litige jetable audit',
    status=Dispute.Status.IN_ARBITRATION,
)

ver_ok_user = mk_user('vok', 'CLIENT')
ver_ref_user = mk_user('vref', 'PRESTATAIRE')
ver_ok = VerificationRequest.objects.create(
    user=ver_ok_user, document_type=VerificationRequest.DocumentType.CNI,
    status=VerificationRequest.Status.PENDING,
)
ver_ref = VerificationRequest.objects.create(
    user=ver_ref_user, document_type=VerificationRequest.DocumentType.CNI,
    status=VerificationRequest.Status.PENDING,
)

# ───────────────────────── 2. Session admin HTTP ─────────────────────────
s = requests.Session()
s.headers['User-Agent'] = 'audit-post-actions'
r = s.get(LOGIN)
tok = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text).group(1)
s.post(LOGIN, data={'csrfmiddlewaretoken': tok, 'username': ADMIN, 'password': PWD},
       headers={'Referer': LOGIN})
csrf = s.cookies.get('csrftoken')
hdr = {'X-CSRFToken': csrf, 'Referer': BASE + '/services/admin-panel/'}

print(f"Connexion admin : {s.get(BASE + '/services/admin-panel/dashboard/').status_code}")


def check(label, ok, detail=''):
    results.append((label, bool(ok), detail))
    print(('  [OK]   ' if ok else '  [ECHEC] ') + label + (f' — {detail}' if detail else ''))


# ── A. Annulation ACCEPTÉE ──
r = s.post(BASE + f"/services/admin-panel/moderation/cancellations/{cr_ok.id}/acceptee/",
           data={}, headers=hdr, allow_redirects=False)
cr_ok.refresh_from_db(); mission_ok.refresh_from_db()
check('Annulation acceptee -> redirect', r.status_code == 302 and 'cancellations' in (r.headers.get('Location') or ''))
check('Annulation acceptee -> statut ACCEPTED', cr_ok.status == CancellationRequest.Status.ACCEPTED)
check('Annulation acceptee -> mission annulée', mission_ok.status == ServiceRequest.Status.CANCELLED)
check('Annulation acceptee -> notification demandeur',
      Notification.objects.filter(user=clients[0],
        type=Notification.NotificationType.CANCELLATION_ACCEPTED,
        created_at__gte=T0).exists())

# ── B. Annulation REFUSÉE ──
r = s.post(BASE + f"/services/admin-panel/moderation/cancellations/{cr_ref.id}/refusee/",
           data={}, headers=hdr, allow_redirects=False)
cr_ref.refresh_from_db(); mission_ref.refresh_from_db()
check('Annulation refusee -> redirect', r.status_code == 302 and 'cancellations' in (r.headers.get('Location') or ''))
check('Annulation refusee -> statut DECLINED', cr_ref.status == CancellationRequest.Status.DECLINED)
check('Annulation refusee -> mission inchangée', mission_ref.status == ServiceRequest.Status.IN_PROGRESS)

# ── C. Résolution de litige (faveur client) ──
r = s.post(BASE + f'/services/admin-panel/disputes/{dispute.id}/resolve/',
           data={'decision': Dispute.Status.RESOLVED_CLIENT, 'notes': 'audit jetable'},
           headers=hdr, allow_redirects=False)
dispute.refresh_from_db(); mission_disp.refresh_from_db()
check('Litige résolu -> redirect', r.status_code == 302 and 'disputes' in (r.headers.get('Location') or ''))
check('Litige résolu -> statut resolu_client', dispute.status == Dispute.Status.RESOLVED_CLIENT)
check('Litige résolu -> mission dégelée', mission_disp.is_frozen is False)
check('Litige résolu -> notifications parties',
      Notification.objects.filter(type=Notification.NotificationType.DISPUTE_RESOLVED,
        created_at__gte=T0).count() >= 1)

# ── D. Vérification de profil : APPROUVER ──
r = s.post(BASE + f'/services/admin-panel/users/{ver_ok_user.id}/verification/{ver_ok.id}/review/',
           data={'action': 'approve', 'admin_comment': 'audit jetable ok'},
           headers=hdr, allow_redirects=False)
ver_ok.refresh_from_db(); ver_ok_user.refresh_from_db()
check('Vérification approuvée -> redirect fiche user',
      r.status_code == 302 and f'/users/{ver_ok_user.id}/' in (r.headers.get('Location') or ''))
check('Vérification approuvée -> statut APPROVED', ver_ok.status == VerificationRequest.Status.APPROVED)
check('Vérification approuvée -> badge vérifié', ver_ok_user.is_verified_profile is True)

# ── E. Vérification de profil : REFUSER ──
r = s.post(BASE + f'/services/admin-panel/users/{ver_ref_user.id}/verification/{ver_ref.id}/review/',
           data={'action': 'reject', 'admin_comment': 'audit jetable refusé'},
           headers=hdr, allow_redirects=False)
ver_ref.refresh_from_db()
check('Vérification refusée -> statut REJECTED', ver_ref.status == VerificationRequest.Status.REJECTED)
check('Vérification refusée -> notification rejet',
      Notification.objects.filter(user=ver_ref_user,
        type=Notification.NotificationType.VERIFICATION_REJECTED,
        created_at__gte=T0).exists())

print('\nRÉSULTATS :', f"{sum(1 for _, ok, _ in results if ok)}/{len(results)} actions conformes")

# ───────────────────────── 3. Nettoyage ─────────────────────────
ActivityLog.objects.filter(user=admin, created_at__gte=T0).delete()
# cascade : users -> missions -> disputes/cr/proposals/txns/notifications...
for u in [clients[0], clients[1], clients[2], provider, ver_ok_user, ver_ref_user]:
    u.delete()
print('Nettoyage terminé.')
