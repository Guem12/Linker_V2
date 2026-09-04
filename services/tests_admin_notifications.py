"""
Tests fonctionnels — Page Notifications Admin (Espace Admin)
══════════════════════════════════════════════════════════════
Couvre : listing admin, marquer lu (individuel / global),
contrôle d'accès, et scénarios intégrés.
"""
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from accounts.models import User
from services.models import Notification


# ── Helpers ──────────────────────────────────────────────────────

def _create_admin_user(username, *, is_superuser=False):
    return User.objects.create_user(
        username=username,
        email=f'{username}@test.com',
        password='Testpass123!',
        first_name=username.title(),
        last_name='Admin',
        role='ADMIN',
        is_staff=True,
        is_superuser=is_superuser,
    )


def _create_notification(user, **kwargs):
    defaults = {
        'user': user,
        'type': Notification.NotificationType.NEW_PROPOSAL,
        'title': 'Test notification admin',
        'message': 'Ceci est un test admin.',
        'is_read': False,
    }
    defaults.update(kwargs)
    return Notification.objects.create(**defaults)


# ── AdminNotificationListView ────────────────────────────────────

class AdminNotificationListViewTest(TestCase):
    """La page /admin-panel/notifications/ affiche les notifs de l'admin."""

    def setUp(self):
        self.client = Client()
        self.admin = _create_admin_user('adminnotif')
        self.client.force_login(self.admin)
        self.url = reverse('admin_notifications')

    def test_redirection_si_deconnexion(self):
        """Un visiteur anonyme est redirigé vers login."""
        c = Client()
        resp = c.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_redirection_si_non_admin(self):
        """Un client normal ne peut pas accéder à la page admin."""
        client_user = User.objects.create_user(
            username='notadmin',
            email='notadmin@test.com',
            password='Testpass123!',
            first_name='Not',
            last_name='Admin',
            role='CLIENT',
        )
        c = Client()
        c.force_login(client_user)
        resp = c.get(self.url)
        # AdminRequiredMixin redirige vers admin_login ou dashboard
        self.assertEqual(resp.status_code, 302)

    def test_page_chargee_avec_200(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)

    def test_affiche_les_notifications_de_ladmin(self):
        _create_notification(self.admin, title='Alerte admin A')
        _create_notification(self.admin, title='Alerte admin B')
        _create_notification(self.admin, title='Déjà lue', is_read=True)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Alerte admin A')
        self.assertContains(resp, 'Alerte admin B')
        self.assertContains(resp, 'Déjà lue')

    def test_naffiche_pas_les_notifications_dun_autre(self):
        other_admin = _create_admin_user('autre_admin')
        _create_notification(other_admin, title='Notif autre admin')
        _create_notification(self.admin, title='Ma notif admin')
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Ma notif admin')
        self.assertNotContains(resp, 'Notif autre admin')

    def test_etat_vide_sans_notification(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Tout est calme')

    def test_compteur_non_lues_dans_contexte(self):
        _create_notification(self.admin, is_read=False)
        _create_notification(self.admin, is_read=False)
        _create_notification(self.admin, is_read=True)
        resp = self.client.get(self.url)
        self.assertEqual(resp.context['unread_count'], 2)

    def test_notifications_triees_par_date_decroissante(self):
        now = timezone.now()
        n1 = _create_notification(self.admin, title='Ancienne')
        n1.created_at = now - timedelta(hours=3)
        n1.save(update_fields=['created_at'])
        n2 = _create_notification(self.admin, title='Récente')
        n2.created_at = now
        n2.save(update_fields=['created_at'])
        resp = self.client.get(self.url)
        notifs = list(resp.context['notifications'])
        titles = [n.title for n in notifs]
        self.assertEqual(titles[0], 'Récente')
        self.assertEqual(titles[1], 'Ancienne')

    def test_classe_unread_sur_item_non_lu(self):
        _create_notification(self.admin, is_read=False)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'unread')

    def test_bouton_tout_lu_visible_si_non_lues(self):
        _create_notification(self.admin, is_read=False)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'mark-all-btn')

    def test_bouton_tout_lu_invisible_si_toutes_lues(self):
        _create_notification(self.admin, is_read=True)
        resp = self.client.get(self.url)
        # Le bouton HTML n'est pas rendu (seul le bloc JS référence l'id en string)
        self.assertNotContains(resp, 'id="mark-all-btn"')

    def test_superadmin_peut_acceder(self):
        superadmin = _create_admin_user('superadmin', is_superuser=True)
        c = Client()
        c.force_login(superadmin)
        resp = c.get(self.url)
        self.assertEqual(resp.status_code, 200)


# ── AdminMarkNotificationReadView ────────────────────────────────

class AdminMarkNotificationReadTest(TestCase):
    """POST /admin-panel/notification/<id>/read/ marquer une notif admin comme lue."""

    def setUp(self):
        self.client = Client()
        self.admin = _create_admin_user('adminread')
        self.client.force_login(self.admin)
        self.notif = _create_notification(self.admin)

    def test_marquer_comme_lue(self):
        url = reverse('admin_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.notif.refresh_from_db()
        self.assertTrue(self.notif.is_read)

    def test_reponse_json_success(self):
        url = reverse('admin_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.json()['status'], 'success')

    def test_404_si_notification_inexistante(self):
        url = reverse('admin_notification_read', args=[99999])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)

    def test_autre_admin_ne_peut_pas_marquer_la_notif_dun_autre(self):
        other_admin = _create_admin_user('other_admin_read')
        notif_other = _create_notification(other_admin)
        url = reverse('admin_notification_read', args=[notif_other.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)
        notif_other.refresh_from_db()
        self.assertFalse(notif_other.is_read)

    def test_methode_get_non_acceptee(self):
        url = reverse('admin_notification_read', args=[self.notif.id])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 405)

    def test_deja_lue_reste_lue(self):
        self.notif.is_read = True
        self.notif.save()
        url = reverse('admin_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.notif.refresh_from_db()
        self.assertTrue(self.notif.is_read)


# ── AdminMarkAllNotificationsReadView ────────────────────────────

class AdminMarkAllNotificationsReadTest(TestCase):
    """POST /admin-panel/notifications/read-all/ marquer toutes les notifs admin comme lues."""

    def setUp(self):
        self.client = Client()
        self.admin = _create_admin_user('adminallread')
        self.client.force_login(self.admin)
        self.url = reverse('admin_notifications_read_all')
        self.n1 = _create_notification(self.admin, is_read=False)
        self.n2 = _create_notification(self.admin, is_read=False)
        self.n3 = _create_notification(self.admin, is_read=True)

    def test_toutes_marquees_comme_lues(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'success')
        unread = Notification.objects.filter(user=self.admin, is_read=False).count()
        self.assertEqual(unread, 0)

    def test_notifications_deja_lues_non_touchees(self):
        self.client.post(self.url)
        self.n3.refresh_from_db()
        self.assertTrue(self.n3.is_read)

    def test_methode_get_non_acceptee(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 405)

    def test_autre_admin_non_affecte(self):
        other_admin = _create_admin_user('other_admin_all')
        _create_notification(other_admin, is_read=False)
        self.client.post(self.url)
        unread_other = Notification.objects.filter(user=other_admin, is_read=False).count()
        self.assertEqual(unread_other, 1)


# ── Scénarios intégrés ──────────────────────────────────────────

class AdminNotificationFlowIntegrationTest(TestCase):
    """Scénarios bout en bout combinant plusieurs actions admin."""

    def setUp(self):
        self.client = Client()
        self.admin = _create_admin_user('adminflow')
        self.client.force_login(self.admin)
        self.n1 = _create_notification(self.admin, title='Nouveau message',
                                       type=Notification.NotificationType.MESSAGE_RECEIVED)
        self.n2 = _create_notification(self.admin, title='Vérification approuvée',
                                       type=Notification.NotificationType.PROFILE_VERIFIED,
                                       is_read=True)

    def test_flux_marquer_lu_individuel_puis_compteur(self):
        # Compteur = 1 non lue
        resp = self.client.get(reverse('admin_notifications'))
        self.assertEqual(resp.context['unread_count'], 1)
        # Marquer comme lue
        self.client.post(reverse('admin_notification_read', args=[self.n1.id]))
        # Compteur = 0
        resp = self.client.get(reverse('admin_notifications'))
        self.assertEqual(resp.context['unread_count'], 0)

    def test_flux_tout_lu_puis_plus_de_bouton(self):
        # Marquer tout comme lu
        self.client.post(reverse('admin_notifications_read_all'))
        # Plus de bouton HTML "Tout marquer comme lu"
        resp = self.client.get(reverse('admin_notifications'))
        self.assertNotContains(resp, 'id="mark-all-btn"')
        self.assertEqual(resp.context['unread_count'], 0)

    def test_flux_non_lue_affiche_point_et_bouton(self):
        resp = self.client.get(reverse('admin_notifications'))
        self.assertContains(resp, 'unread-dot')
        self.assertContains(resp, 'mark-read-btn')

    def test_flux_lue_masque_point_et_bouton(self):
        self.client.post(reverse('admin_notification_read', args=[self.n1.id]))
        resp = self.client.get(reverse('admin_notifications'))
        # n1 est lue, donc pas de dot pour n1
        self.assertNotContains(resp, f'dot-{self.n1.id}')

    def test_isolation_entre_admins(self):
        other = _create_admin_user('other_isolation')
        _create_notification(other, title='Notif autre admin')
        _create_notification(self.admin, title='Ma notif admin')
        # L'admin ne voit que ses notifs
        resp = self.client.get(reverse('admin_notifications'))
        self.assertContains(resp, 'Ma notif admin')
        self.assertNotContains(resp, 'Notif autre admin')
        # Marquer tout lu ne touche pas l'autre admin
        self.client.post(reverse('admin_notifications_read_all'))
        unread_other = Notification.objects.filter(user=other, is_read=False).count()
        self.assertEqual(unread_other, 1)


# ── Tests Template (HTML) ───────────────────────────────────────

class AdminNotificationTemplateTest(TestCase):
    """Vérifie que le template rend correctement les éléments de l'interface."""

    def setUp(self):
        self.client = Client()
        self.admin = _create_admin_user('admintpl')
        self.client.force_login(self.admin)
        self.url = reverse('admin_notifications')

    def test_hero_section_presente(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Notifications Système')

    def test_etat_vide_affiche_message(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Tout est calme')

    def test_badge_compteur_non_lues(self):
        _create_notification(self.admin, is_read=False)
        _create_notification(self.admin, is_read=False)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'unread-badge')
        self.assertContains(resp, '2 non lues')

    def test_pagination_presente_si_plus_de_20_notifs(self):
        for i in range(25):
            _create_notification(self.admin, title=f'Notif {i}')
        resp = self.client.get(self.url)
        self.assertContains(resp, 'pagination')
        self.assertContains(resp, 'page-link')

    def test_icones_selon_type_notification(self):
        _create_notification(self.admin, type=Notification.NotificationType.MESSAGE_RECEIVED)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'fa-envelope')
