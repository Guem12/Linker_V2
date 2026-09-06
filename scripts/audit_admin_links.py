# -*- coding: utf-8 -*-
"""Audit des liens internes de la console admin.

Pour chaque page admin (rendue en 200), on extrait tous les href/action
internes de la console admin et on les requête en GET pour détecter les
liens morts (404/500) et les accès refusés (302 vers login).
"""
import os
import re
import json
from urllib.parse import urljoin

import requests

BASE = 'http://127.0.0.1:8095'
LOGIN = BASE + '/services/admin-panel/login/'
EMAIL = 'admin_demo@linker.test'
PASSWORD = 'AuditPass!2026'

# Pages « racines » servant de point de départ (listes / pages avec liens)
START_PAGES = [
    '/services/admin-panel/dashboard/',
    '/services/admin-panel/clients/',
    '/services/admin-panel/admins/',
    '/services/admin-panel/providers/',
    '/services/admin-panel/requests/',
    '/services/admin-panel/disputes/',
    '/services/admin-panel/deliveries/',
    '/services/admin-panel/reports/',
    '/services/admin-panel/issues/',
    '/services/admin-panel/reviews/',
    '/services/admin-panel/verifications/',
    '/services/admin-panel/users/suspended/',
    '/services/admin-panel/users/deleted/',
    '/services/admin-panel/withdrawals/',
    '/services/admin-panel/subscriptions/dashboard/',
    '/services/admin-panel/subscription-plans/',
    '/services/admin-panel/accounting/',
    '/services/admin-panel/payouts/',
    '/services/admin-panel/notifications/',
    '/services/admin-panel/conversations/',
    '/services/admin-panel/logs/',
    '/services/admin-panel/fraud/',
    '/services/admin-panel/support-tickets/',
    '/services/admin-panel/categories/',
    '/services/admin-panel/moderation/cancellations/',
    '/services/admin-panel/moderation/partial-payments/',
    '/services/admin-panel/analytics/',
    '/services/admin-panel/settings/',
]

POST_MARKERS = [
    'toggle', '/verify/', 'resolve', 'delete/', 'action/', '/read/', 'read-all',
    '/assign/', '/warn/', '/reject/', 'acceptee', 'refusee', 'update-rate',
]


def login(s):
    r = s.get(LOGIN)
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
    tok = m.group(1) if m else ''
    return s.post(LOGIN, data={
        'csrfmiddlewaretoken': tok, 'username': EMAIL, 'password': PASSWORD,
    }, headers={'Referer': LOGIN}, allow_redirects=True)


def norm(u):
    return u.split('?')[0].split('#')[0]


def main():
    s = requests.Session()
    s.headers['User-Agent'] = 'audit-admin-links'
    lr = login(s)
    print('login ->', lr.status_code)

    to_test = set()
    pages = []
    for url in START_PAGES:
        r = s.get(BASE + url)
        pages.append((url, r.status_code))
        html = r.text
        for href in re.findall(r'href="([^"]+)"', html) + re.findall(r'action="([^"]+)"', html):
            full = norm(urljoin(url, href))
            if full.startswith('/services/admin-panel/') and full not in to_test:
                to_test.add(full)

    results = []
    for url in sorted(to_test):
        is_post = any(m in url for m in POST_MARKERS)
        r = s.get(BASE + url, allow_redirects=False, timeout=20)
        status = r.status_code
        redir = r.headers.get('Location', '')
        ok = status in (200, 302, 301, 405) and 'admin-panel/login' not in redir
        results.append({
            'url': url, 'status': status, 'post': is_post,
            'redirect': redir.replace(BASE, '')[:80],
        })
        if not ok:
            print(f"  {status}  {url}   -> {redir[:80]}")
    json.dump({'pages': pages, 'links': results}, open('logs/audit_admin_links.json', 'w'), indent=1, ensure_ascii=False)
    print(f"\n{len(to_test)} liens testés. Rapport: logs/audit_admin_links.json")


if __name__ == '__main__':
    main()
