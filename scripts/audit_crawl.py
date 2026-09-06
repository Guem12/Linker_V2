# -*- coding: utf-8 -*-
"""Functional audit crawl : client & provider pages.

Logs in with a session and GETs every client / provider route to detect
500 errors, redirect loops and missing page CSS assets.
"""
import re
import sys
import json
import os
from urllib.parse import urljoin

import requests

BASE = 'http://127.0.0.1:8095'
LOGIN = BASE + '/services/login/'
STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static')

# (label, role, username, email)
ACCOUNTS = [
    ('client', 'CLIENT', 'clienttest1', 'clienttest1@example.com'),
    ('provider', 'PRESTATAIRE', 'mamadoutraore@gmail.com', 'mamadoutraore@gmail.com'),
]

PAGES = {
    'client': [
        '/services/client/dashboard/', '/services/client/wallet/', '/services/client/wallet/deposit/',
        '/services/client/requests/', '/services/client/missions/ongoing/', '/services/client/request/new/',
        '/services/client/providers/search/', '/services/client/provider/1557/profile/',
        '/services/client/services/', '/services/client/services/', '/services/client/proposals/',
        '/services/favorites/', '/services/client/analytics/', '/services/client/archives/',
        '/services/transactions/', '/services/subscription/upgrade/', '/services/client/notifications/',
        '/services/client/conversations/', '/services/client/history/', '/services/client/reviews/',
        '/services/disputes/', '/services/support/', '/services/profile/edit/',
        # detail pages
        '/services/client/request/1/deliveries/', '/services/client/service/270/',
        '/services/client/conversation/46/', '/services/client/verification/',
        '/services/client/request/1/proposals/', '/services/client/request/1/cancel/',
    ],
    'provider': [
        '/services/provider/dashboard/', '/services/provider/requests/', '/services/provider/proposals/',
        '/services/provider/ongoing-missions/', '/services/provider/archives/', '/services/provider/deliveries/',
        '/services/provider/transactions/', '/services/provider/services/', '/services/provider/portfolio/',
        '/services/provider/educations/', '/services/provider/reviews/', '/services/provider/conversations/',
        '/services/provider/services/new/', '/services/provider/portfolio/new/', '/services/provider/educations/new/',
        '/services/support/', '/services/profile/edit/', '/services/provider/verification/',
        '/services/disputes/', '/services/transactions/', '/services/subscription/upgrade/',
        '/services/provider/conversation/46/',
        '/services/provider/request/1/delivery/new/',
        '/services/request/1/dispute/new/', '/services/client/notifications/',
    ],
}


def login(s, email, pw):
    r = s.get(LOGIN)
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
    token = m.group(1) if m else ''
    r = s.post(LOGIN, data={
        'csrfmiddlewaretoken': token,
        'username': email,
        'password': pw,
        'remember_me': 'on',
    }, headers={'Referer': LOGIN}, allow_redirects=True)
    return r


def main():
    out = {}
    for label, role, username, email in ACCOUNTS:
        s = requests.Session()
        s.headers['User-Agent'] = 'audit-crawl'
        lr = login(s, email, 'AuditPass!2026')
        if '/services/login' in lr.url:
            print(f'[{label}] LOGIN FAILED', lr.url)
            continue
        results = []
        for url in PAGES[label]:
            try:
                r = s.get(BASE + url, allow_redirects=True, timeout=20)
            except Exception as e:
                results.append({'url': url, 'status': 'ERR', 'err': str(e)[:120]})
                continue
            # check referenced local css exist
            missing_css = []
            if r.status_code == 200 and 'text/html' in r.headers.get('Content-Type', ''):
                for href in re.findall(r'href="(/static/css/[^"]+\.css[^"]*)"', r.text):
                    path = href.split('?')[0].replace('/static/', '')
                    if not os.path.exists(os.path.join(STATIC_DIR, path)):
                        missing_css.append(path)
            results.append({
                'url': url,
                'status': r.status_code,
                'final': r.url.replace(BASE, ''),
                'missing_css': missing_css[:5],
                'len': len(r.content),
            })
        out[label] = results
        print(f'== {label} ({username}) ==')
        for res in results:
            flag = ''
            if res['status'] not in (200,):
                flag = '  <-- PROBLEM'
            elif res.get('missing_css'):
                flag = '  <-- MISSING CSS: ' + ','.join(res['missing_css'])
            print(f"  {res['status']}  {res['url']}{flag}")
    json.dump(out, open('logs/audit_crawl.json', 'w'), indent=1)


if __name__ == '__main__':
    main()
