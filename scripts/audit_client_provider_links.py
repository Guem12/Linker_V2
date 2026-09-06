# -*- coding: utf-8 -*-
"""Audit des liens internes des côtés client et prestataire.

Se connecte avec un compte CLIENT et un compte PRESTATAIRE, extrait tous les
liens internes des pages principales de chaque rôle, puis les teste (GET).
Rapport : nombre de liens testés et liste des liens non conformes
(tout sauf 200/302/405 — le 405 est valide pour les routes POST-only).
"""
import re
import requests
from urllib.parse import urljoin

BASE = 'http://127.0.0.1:8095'
LOGIN = BASE + '/services/login/'

ACCOUNTS = [
    ('client', 'clienttest1@example.com'),
    ('provider', 'mamadoutraore@gmail.com'),
]

SEED_PAGES = {
    'client': [
        '/services/client/dashboard/', '/services/client/wallet/',
        '/services/client/requests/', '/services/client/missions/ongoing/',
        '/services/client/proposals/', '/services/client/analytics/',
        '/services/client/archives/', '/services/client/history/',
        '/services/client/reviews/', '/services/client/notifications/',
        '/services/client/conversations/', '/services/disputes/',
        '/services/transactions/', '/services/support/',
        '/services/client/verification/',
    ],
    'provider': [
        '/services/provider/dashboard/', '/services/provider/requests/',
        '/services/provider/proposals/', '/services/provider/ongoing-missions/',
        '/services/provider/archives/', '/services/provider/deliveries/',
        '/services/provider/transactions/', '/services/provider/services/',
        '/services/provider/portfolio/', '/services/provider/reviews/',
        '/services/provider/conversations/', '/services/provider/verification/',
        '/services/disputes/', '/services/transactions/', '/services/support/',
    ],
}


def login(email, pwd='AuditPass!2026'):
    s = requests.Session()
    s.headers['User-Agent'] = 'audit-links'
    r = s.get(LOGIN)
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
    r = s.post(LOGIN, data={'csrfmiddlewaretoken': m.group(1), 'username': email,
                            'password': pwd, 'remember_me': 'on'},
               headers={'Referer': LOGIN}, allow_redirects=True)
    return s, ('/services/login' not in r.url)


def main():
    total_bad = 0
    for label, email in ACCOUNTS:
        s, ok = login(email)
        if not ok:
            print(f'[{label}] LOGIN FAILED — test ignoré')
            continue
        links = set()
        for page in SEED_PAGES[label]:
            r = s.get(BASE + page, timeout=20)
            if r.status_code != 200:
                continue
            for href in re.findall(r'href="([^"#]+)"', r.text):
                if href.startswith('/'):
                    links.add(href.split('?')[0])
                elif href.startswith('http') and BASE in href:
                    links.add(urljoin(BASE, href).replace(BASE, '').split('?')[0])
        # Retirer les non-HTML évidents
        links = {l for l in links if not re.search(r'\.(css|js|png|jpg|svg|ico|woff2?)$', l)}
        bad = []
        for l in sorted(links):
            try:
                r = s.get(BASE + l, allow_redirects=False, timeout=20)
            except Exception as e:
                bad.append((l, 'ERR', str(e)[:80]))
                continue
            if r.status_code not in (200, 302, 405, 301):
                bad.append((l, r.status_code, ''))
        print(f'== {label} ({email}) ==')
        print(f'   {len(links)} liens testés, {len(bad)} non conformes')
        for b in bad[:15]:
            print('   ', b)
        total_bad += len(bad)
    print(f'\nTOTAL : {total_bad} liens non conformes')


if __name__ == '__main__':
    main()
