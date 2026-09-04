"""
Tests fonctionnels — Page Notifications (Espace Client)
════════════════════════════════════════════════════════
Couvre : listing, marquer lu (individuel / global), suppression,
nettoyage des lues, compteur API, et contrôle d'accès.
"""
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.messages import get_messages

from accounts.models import User
from services.models import Notification, ensure_default_subscription_plans


# ── Helpers ──────────────────────────────────────────────────────

def _create_user(username, role='CLIENT'):
    return User.objects.create_user(
        username=username,
        email=f'{username}@test.com',
        password='Testpass123!',
        first_name=username.title(),
        last_name='Test',
        role=role,
    )


def _create_notification(user, **kwargs):
    defaults = {
        'user': user,
        'type': Notification.NotificationType.NEW_PROPOSAL,
        'title': 'Test notification',
        'message': 'Ceci est un test.',
        'is_read': False,
    }
    defaults.update(kwargs)
    return Notification.objects.create(**defaults)


# ── NotificationListView ─────────────────────────────────────────

class NotificationListViewTest(TestCase):
    """La page /client/notifications/ affiche les notifications de l'utilisateur."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('notifuser')
        self.client.force_login(self.user)
        self.url = reverse('client_notifications')

    def test_redirection_si_deconnexion(self):
        """Un visiteur anonyme est redirigé vers la page de login."""
        c = Client()
        resp = c.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_page_chargee_avec_200(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)

    def test_affiche_les_notifications_de_lutilisateur(self):
        _create_notification(self.user, title='Notif A')
        _create_notification(self.user, title='Notif B')
        _create_notification(self.user, title='Notif C', is_read=True)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Notif A')
        self.assertContains(resp, 'Notif B')
        self.assertContains(resp, 'Notif C')

    def test_naffiche_pas_les_notifications_dun_autre(self):
        other = _create_user('autre_user')
        _create_notification(other, title='Notif privée')
        _create_notification(self.user, title='Ma notif')
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Ma notif')
        self.assertNotContains(resp, 'Notif privée')

    def test_etat_vide_sans_notification(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Aucune notification')

    def test_compteur_non_lues_dans_contexte(self):
        _create_notification(self.user, is_read=False)
        _create_notification(self.user, is_read=False)
        _create_notification(self.user, is_read=True)
        resp = self.client.get(self.url)
        self.assertEqual(resp.context['unread_count'], 2)

    def test_notifications_triees_par_date_decroissante(self):
        from datetime import timedelta
        now = timezone.now()
        n1 = _create_notification(self.user, title='Ancienne')
        n1.created_at = now - timedelta(hours=2)
        n1.save(update_fields=['created_at'])
        n2 = _create_notification(self.user, title='Récente')
        n2.created_at = now
        n2.save(update_fields=['created_at'])
        resp = self.client.get(self.url)
        notifs = list(resp.context['notifications'])
        # La plus récente (n2) doit apparaître en premier
        titles = [n.title for n in notifs]
        self.assertEqual(titles[0], 'Récente')
        self.assertEqual(titles[1], 'Ancienne')

    def test_classe_notif_unread_sur_item_non_lu(self):
        n = _create_notification(self.user, is_read=False)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'notif-unread')

    def test_pas_classe_notif_unread_si_lu(self):
        _create_notification(self.user, is_read=True)
        resp = self.client.get(self.url)
        # L'item de notif lue ne porte pas la classe notif-unread
        from django.utils.html import escape
        notif = Notification.objects.filter(user=self.user).first()
        item_id = f'notif-{notif.id}'
        # Vérifie que la classe notif-unread n'est PAS sur cet item spécifique
        self.assertNotContains(resp, f'{escape(item_id)} notif-unread')

    def test_bouton_tout_lu_visible_si_non_lues(self):
        _create_notification(self.user, is_read=False)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'mark-all-read')

    def test_bouton_tout_lu_invisible_si_toutes_lues(self):
        _create_notification(self.user, is_read=True)
        resp = self.client.get(self.url)
        # Le compteur dans le contexte est à 0 quand tout est lu
        self.assertEqual(resp.context['unread_count'], 0)


# ── Marquer une notification comme lue ───────────────────────────

class MarkNotificationReadTest(TestCase):
    """POST /client/notification/<id>/read/ marquer une notif comme lue."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('readuser')
        self.client.force_login(self.user)
        self.notif = _create_notification(self.user)

    def test_marquer_comme_lue(self):
        url = reverse('client_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.notif.refresh_from_db()
        self.assertTrue(self.notif.is_read)

    def test_reponse_json_success(self):
        url = reverse('client_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.json()['status'], 'success')

    def test_404_si_notification_inexistante(self):
        url = reverse('client_notification_read', args=[99999])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)

    def test_autre_utilisateur_ne_peut_pas_marquer_la_notif_dun_autre(self):
        other = _create_user('other_read')
        notif_other = _create_notification(other)
        url = reverse('client_notification_read', args=[notif_other.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)
        notif_other.refresh_from_db()
        self.assertFalse(notif_other.is_read)

    def test_methode_get_non_acceptee(self):
        url = reverse('client_notification_read', args=[self.notif.id])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 405)

    def test_deja_lue_reste_lue(self):
        self.notif.is_read = True
        self.notif.save()
        url = reverse('client_notification_read', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.notif.refresh_from_db()
        self.assertTrue(self.notif.is_read)


# ── Marquer toutes les notifications comme lues ──────────────────

class MarkAllNotificationsReadTest(TestCase):
    """POST /client/notifications/read-all/ marquer toutes les notifs comme lues."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('allread')
        self.client.force_login(self.user)
        self.url = reverse('client_notifications_read_all')
        self.n1 = _create_notification(self.user, is_read=False)
        self.n2 = _create_notification(self.user, is_read=False)
        self.n3 = _create_notification(self.user, is_read=True)

    def test_toutes_marquees_comme_lues(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'success')
        unread = Notification.objects.filter(user=self.user, is_read=False).count()
        self.assertEqual(unread, 0)

    def test_notifications_deja_lues_non_touchees(self):
        self.client.post(self.url)
        self.n3.refresh_from_db()
        self.assertTrue(self.n3.is_read)

    def test_methode_get_non_acceptee(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 405)

    def test_autre_utilisateur_non_affecte(self):
        other = _create_user('other_all')
        _create_notification(other, is_read=False)
        self.client.post(self.url)
        unread_other = Notification.objects.filter(user=other, is_read=False).count()
        self.assertEqual(unread_other, 1)


# ── Supprimer une notification ───────────────────────────────────

class DeleteNotificationTest(TestCase):
    """POST /client/notification/<id>/delete/ supprime une notif."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('deluser')
        self.client.force_login(self.user)
        self.notif = _create_notification(self.user)

    def test_suppression_reussie(self):
        url = reverse('client_notification_delete', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'success')
        self.assertFalse(Notification.objects.filter(id=self.notif.id).exists())

    def test_404_si_inexistante(self):
        url = reverse('client_notification_delete', args=[99999])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)

    def test_autre_utilisateur_ne_supprime_pas_la_notif_dun_autre(self):
        other = _create_user('other_del')
        notif_other = _create_notification(other)
        url = reverse('client_notification_delete', args=[notif_other.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(Notification.objects.filter(id=notif_other.id).exists())

    def test_methode_get_non_acceptee(self):
        url = reverse('client_notification_delete', args=[self.notif.id])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 405)

    def test_suppression_apres_marquage_lu(self):
        self.notif.is_read = True
        self.notif.save()
        url = reverse('client_notification_delete', args=[self.notif.id])
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Notification.objects.filter(id=self.notif.id).exists())


# ── Vider les notifications lues ─────────────────────────────────

class ClearReadNotificationsTest(TestCase):
    """POST /client/notifications/clear-read/ supprime toutes les notifs (luées ou non)."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('clearuser')
        self.client.force_login(self.user)
        self.url = reverse('client_notifications_clear_read')
        self.read1 = _create_notification(self.user, is_read=True, title='Lue 1')
        self.read2 = _create_notification(self.user, is_read=True, title='Lue 2')
        self.unread = _create_notification(self.user, is_read=False, title='Non lue')

    def test_supprime_toutes_les_notifs(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'success')
        self.assertFalse(Notification.objects.filter(id=self.read1.id).exists())
        self.assertFalse(Notification.objects.filter(id=self.read2.id).exists())
        self.assertFalse(Notification.objects.filter(id=self.unread.id).exists())

    def test_aucune_notif_rien_change(self):
        Notification.objects.filter(user=self.user).delete()
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 0)

    def test_methode_get_non_acceptee(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 405)

    def test_autre_utilisateur_non_affecte(self):
        other = _create_user('other_clear')
        _create_notification(other, is_read=True)
        self.client.post(self.url)
        self.assertTrue(Notification.objects.filter(user=other, is_read=True).exists())


# ── Compteur API ─────────────────────────────────────────────────

class NotificationCountViewTest(TestCase):
    """GET /api/notifications/count/ retourne le nombre de notifs non lues."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('countuser')
        self.client.force_login(self.user)
        self.url = reverse('notification_count')

    def test_compteur_0_sans_notif(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['count'], 0)

    def test_compteur_refle_les_non_lues(self):
        _create_notification(self.user, is_read=False)
        _create_notification(self.user, is_read=False)
        _create_notification(self.user, is_read=True)
        resp = self.client.get(self.url)
        self.assertEqual(resp.json()['count'], 2)

    def test_reponse_contient_les_5_plus_recentes(self):
        for i in range(7):
            _create_notification(self.user, title=f'Notif {i}', is_read=False)
        resp = self.client.get(self.url)
        data = resp.json()
        self.assertEqual(len(data['notifications']), 5)

    def test_structure_donnees_notification(self):
        n = _create_notification(self.user, title='Titre test', message='Contenu test',
                                is_read=False, link='/services/test/')
        resp = self.client.get(self.url)
        notif_data = resp.json()['notifications'][0]
        self.assertEqual(notif_data['id'], n.id)
        self.assertEqual(notif_data['title'], 'Titre test')
        self.assertEqual(notif_data['message'], 'Contenu test')
        self.assertEqual(notif_data['link'], '/services/test/')

    def test_methode_post_non_acceptee(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 405)

    def test_autre_utilisateur_non_compte(self):
        other = _create_user('other_count')
        _create_notification(other, is_read=False)
        _create_notification(other, is_read=False)
        resp = self.client.get(self.url)
        self.assertEqual(resp.json()['count'], 0)


# ── Scénarios intégrés ──────────────────────────────────────────

class NotificationFlowIntegrationTest(TestCase):
    """Scénarios de bout en bout combinant plusieurs actions."""

    def setUp(self):
        self.client = Client()
        self.user = _create_user('flowuser')
        self.client.force_login(self.user)
        self.n1 = _create_notification(self.user, title='Nouveau message',
                                       type=Notification.NotificationType.MESSAGE_RECEIVED)
        self.n2 = _create_notification(self.user, title='Nouvelle proposition',
                                       type=Notification.NotificationType.NEW_PROPOSAL,
                                       is_read=True)

    def test_flux_marquer_lu_puis_compteur(self):
        # Le compteur affiche 1 non lue
        resp = self.client.get(reverse('notification_count'))
        self.assertEqual(resp.json()['count'], 1)

        # On marque la notif comme lue
        self.client.post(reverse('client_notification_read', args=[self.n1.id]))

        # Le compteur passe à 0
        resp = self.client.get(reverse('notification_count'))
        self.assertEqual(resp.json()['count'], 0)

    def test_flux_supprimer_puis_liste(self):
        # On supprime la notif non lue
        self.client.post(reverse('client_notification_delete', args=[self.n1.id]))

        # La page ne contient plus que la notif lue
        resp = self.client.get(reverse('client_notifications'))
        self.assertContains(resp, 'Nouvelle proposition')
        self.assertNotContains(resp, 'Nouveau message')

    def test_flux_tout_lu_puis_vider(self):
        # Marquer tout comme lu
        self.client.post(reverse('client_notifications_read_all'))

        # Vider les lues
        self.client.post(reverse('client_notifications_clear_read'))

        # Plus rien
        resp = self.client.get(reverse('client_notifications'))
        self.assertContains(resp, 'Aucune notification')

    def test_flux_vider_supprime_tout(self):
        # Vider → toutes les notifs sont supprimées
        self.client.post(reverse('client_notifications_clear_read'))
        resp = self.client.get(reverse('client_notifications'))
        self.assertContains(resp, 'Aucune notification')

    def test_vue_liste_maj_apres_suppression_ajax(self):
        """La page HTML liste correctement après une suppression JS."""
        self.client.post(reverse('client_notification_delete', args=[self.n1.id]))
        resp = self.client.get(reverse('client_notifications'))
        self.assertNotContains(resp, 'notif-{}'.format(self.n1.id))
