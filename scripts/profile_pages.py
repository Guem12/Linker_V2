# -*- coding: utf-8 -*-
"""Profileur de requêtes SQL par page (client / prestataire / admin).

Se connecte en HTTP puis interroge chaque page AVEC instrumentation Django
(connection.queries) via le test client interne — mesure le nombre de
requêtes SQL et le temps de génération, page par page, avant/après optim.
"""
import os
import sys
import io
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')

import django

django.setup()

from django.test import Client
from django.test.utils import override_settings
from django.db import connection, reset_queries

from django.contrib.auth import get_user_model

User = get_user_model()

PAGES = {
    'client': [
        ('dashboard', '/services/client/dashboard/'),
        ('wallet', '/services/client/wallet/'),
        ('requests', '/services/client/requests/'),
        ('ongoing', '/services/client/missions/ongoing/'),
        ('proposals', '/services/client/proposals/'),
        ('analytics', '/services/client/analytics/'),
        ('archives', '/services/client/archives/'),
        ('notifications', '/services/client/notifications/'),
        ('conversations', '/services/client/conversations/'),
        ('history', '/services/client/history/'),
        ('reviews', '/services/client/reviews/'),
        ('disputes', '/services/disputes/'),
        ('transactions', '/services/transactions/'),
    ],
    'provider': [
        ('dashboard', '/services/provider/dashboard/'),
        ('requests', '/services/provider/requests/'),
        ('proposals', '/services/provider/proposals/'),
        ('ongoing', '/services/provider/ongoing-missions/'),
        ('archives', '/services/provider/archives/'),
        ('deliveries', '/services/provider/deliveries/'),
        ('transactions', '/services/provider/transactions/'),
        ('services', '/services/provider/services/'),
        ('portfolio', '/services/provider/portfolio/'),
        ('reviews', '/services/provider/reviews/'),
        ('conversations', '/services/provider/conversations/'),
        ('disputes', '/services/disputes/'),
    ],
    'admin': [
        ('dashboard', '/services/admin-panel/dashboard/'),
        ('users', '/services/admin-panel/clients/'),
        ('providers', '/services/admin-panel/providers/'),
        ('requests', '/services/admin-panel/requests/'),
        ('disputes', '/services/admin-panel/disputes/'),
        ('deliveries', '/services/admin-panel/deliveries/'),
        ('reports', '/services/admin-panel/reports/'),
        ('withdrawals', '/services/admin-panel/withdrawals/'),
        ('accounting', '/services/admin-panel/accounting/'),
        ('notifications', '/services/admin-panel/notifications/'),
        ('user_detail', '/services/admin-panel/users/2/'),
        ('provider_detail', '/services/admin-panel/users/4/'),
        ('analytics', '/services/admin-panel/analytics/'),
        ('logs', '/services/admin-panel/logs/'),
        ('verifications', '/services/admin-panel/verifications/'),
        ('reviews', '/services/admin-panel/reviews/'),
        ('fraud', '/services/admin-panel/fraud/'),
    ],
}

CREDENTIALS = {
    'client': 'clienttest1@example.com',
    'provider': 'mamadoutraore@gmail.com',
    'admin': 'admin_demo@linker.test',
}
PASSWORD = 'AuditPass!2026'


def make_logged_client(email):
    c = Client()
    c.login(username=email, password=PASSWORD)
    return c


def profile_page(client, url):
    reset_queries()
    t0 = time.perf_counter()
    response = client.get(url)
    dt = (time.perf_counter() - t0) * 1000
    n = len(connection.queries)
    sql_time = sum(float(q.get('time', 0) or 0) for q in connection.queries) * 1000
    return response.status_code, n, dt, sql_time


def main():
    with override_settings(DEBUG=True, ALLOWED_HOSTS=['*'], CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.dummy.DummyCache',
        },
    }):
        # DummyCache : le dashboard admin est caché 2 min en production. Sans
        # ça, la 2e visite servirait le cache et masquerait le vrai coût SQL
        # de la vue (ce que l'on cherche à profiler).
        grand_total = 0
        # Filtre optionnel par rôle : python scripts/profile_pages.py admin
        roles = [r for r in sys.argv[1:] if r in PAGES] or list(PAGES)
        for role in roles:
            pages = PAGES[role]
            c = make_logged_client(CREDENTIALS[role])
            print(f'== {role} ({CREDENTIALS[role]}) ==')
            print(f'{"page":<15} {"code":>4} {"req SQL":>8} {"sql ms":>8} {"total ms":>9}')
            for label, url in pages:
                code, n, dt, sql_ms = profile_page(c, url)
                flag = '  <-- MANY QUERIES' if n > 40 else ''
                print(f'{label:<15} {code:>4} {n:>8} {sql_ms:>8.1f} {dt:>9.1f}{flag}')
                grand_total += n
            print()
        print(f'TOTAL requêtes toutes pages : {grand_total}')


if __name__ == '__main__':
    main()
