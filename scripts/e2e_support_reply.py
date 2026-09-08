"""
Test E2E « conditions réelles » : réponse de l'admin à un ticket de support
contre le serveur de dev (http://127.0.0.1:8095) avec vraies sessions, CSRF
et cookies.

Usage : .venv/Scripts/python.exe scripts/e2e_support_reply.py <admin> <user> <ticket_pk>
"""
import io
import re
import sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import requests

BASE = 'http://127.0.0.1:8095'
REPLY_TEXT = 'Réponse E2E : votre problème a été identifié, remboursement lancé.'


def get_csrf(session, url):
    r = session.get(url)
    r.raise_for_status()
    m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
    if not m:
        m = re.search(r'name="csrf-token" content="([^"]+)"', r.text)
    return m.group(1) if m else None


def main(admin_username, user_username, ticket_pk):
    # Le modèle User utilise USERNAME_FIELD='email' : le login se fait par email.
    admin_email = f'{admin_username}@example.com'
    user_email = f'{user_username}@example.com'
    results = []

    # 1) Connexion admin via la page dédiée
    s_admin = requests.Session()
    token = get_csrf(s_admin, f'{BASE}/services/admin-panel/login/')
    r = s_admin.post(
        f'{BASE}/services/admin-panel/login/',
        data={'username': admin_email, 'password': 'E2ePass123!',
              'csrfmiddlewaretoken': token},
        headers={'Referer': f'{BASE}/services/admin-panel/login/'},
    )
    results.append(('login admin', r.status_code in (200, 302) and 'admin-panel' in r.url))

    # 2) Affichage du ticket côté admin
    r = s_admin.get(f'{BASE}/services/admin-panel/support-ticket/{ticket_pk}/')
    results.append(('page ticket admin', r.status_code == 200))
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text).group(1)

    # 3) POST de la réponse admin (le vrai test du bug signalé)
    r = s_admin.post(
        f'{BASE}/services/admin-panel/support-ticket/{ticket_pk}/',
        data={'message': REPLY_TEXT, 'csrfmiddlewaretoken': token},
        headers={'Referer': f'{BASE}/services/admin-panel/support-ticket/{ticket_pk}/'},
    )
    results.append(('POST réponse admin', r.status_code == 200 and REPLY_TEXT in r.text))

    # 4) Connexion utilisateur et lecture du ticket
    s_user = requests.Session()
    r_login_page = s_user.get(f'{BASE}/services/login/')
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r_login_page.text)
    token = token.group(1) if token else None
    r = s_user.post(
        f'{BASE}/services/login/',
        data={'username': user_email, 'password': 'E2ePass123!',
              'csrfmiddlewaretoken': token},
        headers={'Referer': f'{BASE}/accounts/login/'},
    )
    r = s_user.get(f'{BASE}/services/support/ticket/{ticket_pk}/')
    results.append(('utilisateur voit la réponse', r.status_code == 200 and REPLY_TEXT in r.text))

    # 5) Badge de notification utilisateur (l'API redirige vers /login/?next=…
    #    si la session n'est pas reconnue hors navigateur)
    r = s_user.get(f'{BASE}/services/api/notifications/count/')
    notif_ok = False
    if r.status_code == 200 and 'application/json' in r.headers.get('Content-Type', ''):
        notif_ok = r.json().get('count', 0) > 0
    else:
        # Fallback : la page de liste des notifications (HTML)
        r2 = s_user.get(f'{BASE}/services/client/notifications/')
        notif_ok = r2.status_code == 200 and 'Réponse du support Linker' in r2.text
    results.append(('notification reçue', notif_ok))

    print()
    ok = True
    for label, passed in results:
        print(f"  {'✅' if passed else '❌'} {label}")
        ok = ok and passed
    print()
    print('E2E SUPPORT :', 'TOUT PASSE ✅' if ok else 'ÉCHEC ❌')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3])
