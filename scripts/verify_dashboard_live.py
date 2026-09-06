# -*- coding: utf-8 -*-
import re
import requests
from django.contrib.auth import get_user_model

BASE = 'http://127.0.0.1:8095'
User = get_user_model()


def login(email):
    s = requests.Session()
    r = s.get(BASE + '/services/admin-panel/login/')
    tok = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text).group(1)
    s.post(BASE + '/services/admin-panel/login/',
           data={'csrfmiddlewaretoken': tok, 'username': email, 'password': 'AuditPass!2026'},
           headers={'Referer': BASE + '/services/admin-panel/login/'})
    return s


# Vérif 1 : dashboard super-admin
s = login('admin_demo@linker.test')
r = s.get(BASE + '/services/admin-panel/dashboard/')
vals = re.findall(r'chart-legend-value">(\d+)</span>', r.text)
print('dashboard super-admin:', r.status_code, '| légende Ouvertes/En cours/Terminées =', vals)
m2 = re.search(r'class="value big-value">([\d\s]+)</div>', r.text)
print('volume d’affaires affiché :', m2.group(1).strip() if m2 else 'n/a')

# Vérif 2 : admin non-superuser -> carte « Litiges Actifs »
staff = User.objects.create_user(
    username='staff_audit', email='staff_audit@linker.test',
    password='AuditPass!2026', role='ADMIN', is_staff=True,
    is_superuser=False, is_active=True,
)
s2 = login('staff_audit@linker.test')
r2 = s2.get(BASE + '/services/admin-panel/dashboard/')
has_card = 'Litiges Actifs' in r2.text
m3 = re.search(r'Litiges Actifs(.{0,300}?)value big-value">([\d\s]+)</div>', r2.text, re.S)
print('admin non-superuser:', r2.status_code, '| carte Litiges Actifs présente:', has_card,
      '| valeur:', m3.group(2).strip() if m3 else 'n/a')
staff.delete()
print('admin jetable supprimé')