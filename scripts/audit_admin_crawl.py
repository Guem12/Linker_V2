# -*- coding: utf-8 -*-
"""Audit fonctionnel complet de la console admin.

Se connecte en super-admin puis GET sur l'ensemble des routes admin afin de
détecter les erreurs 500, les accès refusés et les assets CSS manquants.
"""
import os
import re
import json

import requests

BASE = 'http://127.0.0.1:8095'
LOGIN = BASE + '/services/admin-panel/login/'
STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static')

EMAIL = 'admin_demo@linker.test'
PASSWORD = 'AuditPass!2026'

PAGES = [
    # général
    '/services/admin-panel/',
    '/services/admin-panel/dashboard/',
    '/services/admin-panel/forgot-password/',
    # utilisateurs
    '/services/admin-panel/clients/',
    '/services/admin-panel/admins/',
    '/services/admin-panel/admins/create/',
    '/services/admin-panel/users/suspended/',
    '/services/admin-panel/users/deleted/',
    '/services/admin-panel/users/create/',
    '/services/admin-panel/users/2/',
    '/services/admin-panel/users/2/toggle/',
    '/services/admin-panel/users/2/verify/',
    '/services/admin-panel/users/2/edit/',
    '/services/admin-panel/users/2/delete/',
    '/services/admin-panel/verifications/',
    '/services/admin-panel/users/2/verification/5/review/',
    # prestataires / clients spéciaux
    '/services/admin-panel/providers/',
    '/services/admin-panel/providers/influents/',
    '/services/admin-panel/clients/hyperactifs/',
    # missions / litiges / livraisons
    '/services/admin-panel/requests/',
    '/services/admin-panel/requests/1/',
    '/services/admin-panel/requests/1/delete/',
    '/services/admin-panel/disputes/',
    '/services/admin-panel/disputes/4/resolve/',
    '/services/admin-panel/deliveries/',
    '/services/admin-panel/delivery/11/',
    '/services/admin-panel/requests/1/assign/',
    # modération (annulations / paiements partiels)
    '/services/admin-panel/moderation/cancellations/',
    '/services/admin-panel/moderation/cancellations/1/acceptee/',
    '/services/admin-panel/moderation/cancellations/1/refusee/',
    '/services/admin-panel/moderation/partial-payments/',
    # signalements / litiges rapport
    '/services/admin-panel/reports/',
    '/services/admin-panel/reports/10/',
    '/services/admin-panel/issues/',
    # logs / fraude / avis
    '/services/admin-panel/logs/',
    '/services/admin-panel/fraud/',
    '/services/admin-panel/reviews/',
    '/services/admin-panel/reviews/164/delete/',
    # analytics / catégories / réglages
    '/services/admin-panel/analytics/',
    '/services/admin-panel/categories/',
    '/services/admin-panel/categories/new/',
    '/services/admin-panel/categories/77/delete/',
    '/services/admin-panel/settings/',
    '/services/admin-panel/export/providers/',
    # finances
    '/services/admin-panel/accounting/',
    '/services/admin-panel/accounting/export/',
    '/services/admin-panel/payouts/',
    '/services/admin-panel/payouts/new/',
    '/services/admin-panel/payouts/direct/',
    '/services/admin-panel/payouts/2/action/valider/',
    '/services/admin-panel/withdrawals/',
    '/services/admin-panel/withdrawals/12/action/approve/',
    # abonnements
    '/services/admin-panel/subscriptions/dashboard/',
    '/services/admin-panel/subscriptions/',
    '/services/admin-panel/subscriptions/32/',
    '/services/admin-panel/subscription-plans/',
    '/services/admin-panel/subscription-plans/1/edit/',
    '/services/admin-panel/users/2/subscriptions/',
    # notifications / conversations
    '/services/admin-panel/notifications/',
    '/services/admin-panel/notification/221/read/',
    '/services/admin-panel/notifications/read-all/',
    '/services/admin-panel/conversations/',
    '/services/admin-panel/conversation/46/',
    # support
    '/services/admin-panel/support-tickets/',
    '/services/admin-panel/support/sla/',
]


def login(s):
    r = s.get(LOGIN)
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
    tok = m.group(1) if m else ''
    r = s.post(LOGIN, data={
        'csrfmiddlewaretoken': tok,
        'username': EMAIL,
        'password': PASSWORD,
        'remember_me': 'on',
    }, headers={'Referer': LOGIN}, allow_redirects=True)
    return r


def main():
    s = requests.Session()
    s.headers['User-Agent'] = 'audit-admin-crawl'
    lr = login(s)
    print('POST login ->', lr.status_code, lr.url)
    if 'admin-panel/login' in lr.url and lr.status_code == 200:
        print('LOGIN FAILED')
        return

    results = []
    for url in PAGES:
        try:
            r = s.get(BASE + url, allow_redirects=True, timeout=25)
        except Exception as e:
            results.append({'url': url, 'status': 'ERR', 'err': str(e)[:100]})
            continue
        missing = []
        if r.status_code == 200 and 'text/html' in r.headers.get('Content-Type', ''):
            for href in re.findall(r'href="(/static/css/[^"]+\.css[^"]*)"', r.text):
                p = href.split('?')[0].replace('/static/', '')
                if not os.path.exists(os.path.join(STATIC_DIR, p)):
                    missing.append(p)
        results.append({
            'url': url, 'status': r.status_code,
            'final': r.url.replace(BASE, ''), 'missing_css': missing[:4],
            'len': len(r.content),
        })

    for res in results:
        flag = ''
        if res['status'] not in (200, 302) or 'missing_css' in res and res['missing_css']:
            if res['status'] not in (200, 405, 302):
                flag = '   <<< PROBLEME'
            if res.get('missing_css'):
                flag += '   <<< CSS MANQUANT: ' + ','.join(res['missing_css'])
        print(f"  {res['status']:>3}  {res['url']}{flag}")
    json.dump(results, open('logs/audit_admin_crawl.json', 'w'), indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
