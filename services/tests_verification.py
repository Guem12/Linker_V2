"""
Tests de la vérification de profil :
- scoring de complétude (étape 1 de la grille)
- vérification instantanée sans document (ni CNI/passeport, ni RCCM/NIF)
- rétro-compatibilité : revue admin des demandes héritées
- sécurité d'accès (prestataire / admin uniquement)
- sauvegarde de la pièce d'identité client et file d'attente admin
"""
import base64
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import User, ProviderProfile, Education, ClientProfile
from services.models import Competence, PortfolioItem, Notification, ServiceOffer, ServiceRequest, VerificationRequest


def make_provider(username='prov_verif', **kwargs):
    defaults = dict(
        username=username,
        email=f'{username}@example.com',
        password='pass12345!',
        role=User.Role.PRESTATAIRE,
        email_verified=True,
    )
    defaults.update(kwargs)
    return User.objects.create_user(**defaults)


def make_admin():
    return User.objects.create_user(
        username='admin_verif', email='admin_verif@example.com',
        password='pass12345!', role=User.Role.ADMIN, is_staff=True, is_superuser=True,
    )


def fake_pdf(name='cni.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4 fake content', content_type='application/pdf')


def _refresh_provider_profile(user):
    """Purge le cache de relation OneToOne de l'User puis recharge le profil.

    Le signal post_save (accounts.signals) crée un ProviderProfile VIDE pendant
    create_user() ; Django le met en cache dans user._state.fields_cache, et
    tout accès ultérieur à user.provider_profile renvoie cette instance vide
    même après sauvegarde d'un profil complet. Purger le cache évite ce piège.
    """
    user._state.fields_cache.pop('provider_profile', None)
    return user.provider_profile


def make_80_provider(**kwargs):
    """Prestataire dont le profil atteint exactement 80 % de complétude."""
    user = make_provider(
        first_name='Awa', last_name='Traoré', city='Bamako',
        **kwargs,
    )
    c1 = Competence.objects.create(nom='Réseau', categorie='securite')
    c2 = Competence.objects.create(nom='Sécurité', categorie='securite')
    c3 = Competence.objects.create(nom='Cloud', categorie='developpement_tech')
    # Le signal post_save a déjà créé le ProviderProfile (vide) : le récupérer
    # puis renseigner explicitement ses champs.
    profile, _ = ProviderProfile.objects.get_or_create(user=user)
    profile.title = 'Administratrice réseau'
    profile.competence_principale = c1
    profile.experience_years = 5
    profile.flat_rate_fcfa = 150000
    profile.disponibilite = 'immediate'
    profile.save()
    profile.competences.set([c1, c2, c3])
    PortfolioItem.objects.create(
        provider=user, title='Projet', description='Desc',
        image=SimpleUploadedFile('p.png', b'x', content_type='image/png'),
        completion_date='2024-01-01',
    )
    _refresh_provider_profile(user)
    return user


def make_complete_provider(**kwargs):
    """Prestataire avec un profil complet (score de complétude = 100)."""
    user = make_provider(
        first_name='Awa', last_name='Traoré', phone_number='70000000',
        bio='Ingénieure réseau', city='Bamako',
        avatar=SimpleUploadedFile('a.png', b'x', content_type='image/png'),
        **kwargs,
    )
    c1 = Competence.objects.create(nom='Réseau', categorie='securite')
    c2 = Competence.objects.create(nom='Sécurité', categorie='securite')
    c3 = Competence.objects.create(nom='Cloud', categorie='developpement_tech')
    # Le signal post_save a déjà créé le ProviderProfile (vide) : le récupérer
    # puis renseigner explicitement ses champs.
    profile, _ = ProviderProfile.objects.get_or_create(user=user)
    profile.title = 'Administratrice réseau'
    profile.competence_principale = c1
    profile.experience_years = 5
    profile.flat_rate_fcfa = 150000
    profile.disponibilite = 'immediate'
    profile.cv_file = SimpleUploadedFile('cv.pdf', b'%PDF', content_type='application/pdf')
    profile.save()
    profile.competences.set([c1, c2, c3])
    Education.objects.create(
        provider_profile=profile, diplome='Master Réseau',
        etablissement='ESMT', annee_obtention=2018,
    )
    PortfolioItem.objects.create(
        provider=user, title='Projet', description='Desc',
        image=SimpleUploadedFile('p.png', b'x', content_type='image/png'),
        completion_date='2024-01-01',
    )
    _refresh_provider_profile(user)
    return user


class ProfileCompletenessTest(TestCase):
    """Le score de complétude reflète l'état réel du profil."""

    def test_profil_vide_score_minimal(self):
        user = make_provider(email_verified=False)
        score, missing = compute_completeness(user)
        self.assertLess(score, 40)
        self.assertGreater(len(missing), 5)

    def test_profil_complet_score_100(self):
        user = make_complete_provider()
        score, missing = compute_completeness(user)
        self.assertEqual(score, 100)
        self.assertEqual(missing, [])

    def test_missing_items_contiennent_les_liens(self):
        user = make_provider()
        # Le signal post_save a déjà créé le ProviderProfile : on le met à jour.
        profile, _ = ProviderProfile.objects.get_or_create(user=user)
        profile.title = 'Titre'
        profile.save(update_fields=['title'])
        score, missing = compute_completeness(user)
        urls = {item['url'] for item in missing}
        self.assertIn('/services/provider/portfolio/', urls)
        self.assertIn('/services/provider/educations/', urls)


def compute_completeness(user):
    from services.utils import compute_provider_profile_completeness
    return compute_provider_profile_completeness(user)


class VerificationRequestFlowTest(TestCase):
    """
    Flux document-free : la vérification est instantanée dès que le profil
    est complet (100 %). Aucun document d'identité (CNI, passeport) ni
    RCCM/NIF n'est exigé.
    """

    def setUp(self):
        self.provider = make_provider()
        self.admin = make_admin()
        self.client_user = User.objects.create_user(
            username='cli_verif', email='cli_verif@example.com',
            password='pass12345!', role=User.Role.CLIENT,
        )

    def test_page_accessible_par_prestataire_sans_document(self):
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_verification_request'))
        self.assertEqual(resp.status_code, 200)
        # La page informe du processus de vérification admin
        self.assertContains(resp, 'administrateur')

    def test_profil_incomplet_ne_peut_pas_verifier(self):
        self.client.force_login(self.provider)
        resp = self.client.post(
            reverse('provider_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('provider_verification_request'))
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.is_verified_profile)
        self.assertFalse(VerificationRequest.objects.filter(user=self.provider).exists())

    def test_profil_a_80_pourcent_demande_en_attente(self):
        """Le prestataire soumet une demande qui passe en attente d'approbation admin."""
        self.provider = make_80_provider(username='prov_80')
        score, _ = compute_completeness(self.provider)
        self.assertEqual(score, 80)
        self.client.force_login(self.provider)
        resp = self.client.post(
            reverse('provider_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('provider_dashboard'))
        self.provider.refresh_from_db()
        # Le badge n'est PAS encore actif : revue admin requise
        self.assertFalse(self.provider.is_verified_profile)
        req = VerificationRequest.objects.get(user=self.provider)
        self.assertEqual(req.status, VerificationRequest.Status.PENDING)
        self.assertFalse(req.document)

    def test_profil_complet_demande_pending_sans_document(self):
        """Un profil complet soumet une demande en attente de revue admin."""
        self.provider = make_complete_provider(username='prov_complet')
        self.client.force_login(self.provider)
        resp = self.client.post(
            reverse('provider_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('provider_dashboard'))
        self.provider.refresh_from_db()
        # Le badge n'est PAS encore actif
        self.assertFalse(self.provider.is_verified_profile)

        req = VerificationRequest.objects.get(user=self.provider)
        self.assertEqual(req.status, VerificationRequest.Status.PENDING)
        # Aucune pièce jointe
        self.assertFalse(req.document)

    def test_certification_non_cochee_refusee(self):
        self.provider = make_complete_provider(username='prov_complet2')
        self.client.force_login(self.provider)
        resp = self.client.post(reverse('provider_verification_request'), {})
        self.assertEqual(resp.status_code, 200)
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.is_verified_profile)

    def test_deja_verifie_redirige(self):
        self.provider.is_verified_profile = True
        self.provider.save(update_fields=['is_verified_profile'])
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_verification_request'))
        self.assertRedirects(resp, reverse('provider_dashboard'))

    def test_demande_legacy_pending_bloque_nouvelle_verification(self):
        # Une demande héritée (ancien processus) en attente bloque l'auto-vérification
        VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.provider)
        resp = self.client.post(
            reverse('provider_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('provider_dashboard'))
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.is_verified_profile)
        self.assertEqual(VerificationRequest.objects.filter(user=self.provider).count(), 1)

    def test_client_redirige(self):
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('provider_verification_request'))
        self.assertEqual(resp.status_code, 302)
        self.assertRedirects(resp, reverse('client_dashboard'))

    def test_admin_peut_approuver_demande_legacy_avec_document(self):
        req = VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.provider.id, req.id]),
            {'action': 'approve', 'admin_comment': 'Conforme'},
        )
        self.assertRedirects(resp, reverse('admin_user_detail', args=[self.provider.id]))
        req.refresh_from_db()
        self.provider.refresh_from_db()
        self.assertEqual(req.status, VerificationRequest.Status.APPROVED)
        self.assertTrue(self.provider.is_verified_profile)
        notif = Notification.objects.get(user=self.provider, type=Notification.NotificationType.PROFILE_VERIFIED)
        self.assertIn('vérifié', notif.title.lower())

    def test_admin_peut_approuver_demande_legacy_sans_document(self):
        req = VerificationRequest.objects.create(user=self.provider, document='')
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.provider.id, req.id]),
            {'action': 'approve'},
        )
        self.assertRedirects(resp, reverse('admin_user_detail', args=[self.provider.id]))
        req.refresh_from_db()
        self.provider.refresh_from_db()
        self.assertEqual(req.status, VerificationRequest.Status.APPROVED)
        self.assertTrue(self.provider.is_verified_profile)

    def test_admin_refus_notifie_sans_badge(self):
        req = VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.provider.id, req.id]),
            {'action': 'reject', 'admin_comment': 'Document illisible'},
        )
        self.assertRedirects(resp, reverse('admin_user_detail', args=[self.provider.id]))
        req.refresh_from_db()
        self.provider.refresh_from_db()
        self.assertEqual(req.status, VerificationRequest.Status.REJECTED)
        self.assertEqual(req.admin_comment, 'Document illisible')
        self.assertFalse(self.provider.is_verified_profile)
        notif = Notification.objects.get(user=self.provider, type=Notification.NotificationType.VERIFICATION_REJECTED)
        self.assertIn('Document illisible', notif.message)

    def test_seule_une_demande_pending_reviewable(self):
        req = VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        req.status = VerificationRequest.Status.APPROVED
        req.save()
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.provider.id, req.id]),
            {'action': 'approve'},
        )
        # Une demande déjà traitée n'est plus reviewable → 404
        self.assertEqual(resp.status_code, 404)

    def test_non_admin_ne_peut_pas_review(self):
        req = VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.provider)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.provider.id, req.id]),
            {'action': 'approve'},
        )
        self.assertEqual(resp.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, VerificationRequest.Status.PENDING)

    def test_dashboard_affiche_scoring_et_bouton_instantane(self):
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Complétude du profil')
        self.assertContains(resp, 'Vérification du compte')


PNG_1PX = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)


def make_client(**kwargs):
    username = kwargs.get('username', 'cli_ident')
    defaults = dict(
        username=username,
        email=f'{username}@example.com',
        password='pass12345!',
        role=User.Role.CLIENT, email_verified=True, phone_number='70000000',
        first_name='Awa', last_name='Traoré',
        avatar=SimpleUploadedFile('a.png', b'x', content_type='image/png'),
    )
    defaults.update(kwargs)
    return User.objects.create_user(**defaults)


class ClientIdentityDocumentTest(TestCase):
    """La pièce d'identité client est sauvegardée via le formulaire de profil.

    Aligné sur ClientProfileForm : les documents sont désormais séparés en
    `identity_document_cni` (image) et `identity_document_autre` (image/PDF).
    """

    def setUp(self):
        self.client_user = make_client()

    def _post_profile(self, **extra):
        data = {
            'email': self.client_user.email,
            'first_name': 'Awa',
            'last_name': 'Traoré',
            'phone_number': '70000000',
            'city': 'Bamako',
            'country': 'Mali',
            # Conditions de vérification client (formulaire : tous champs
            # optionnels) : avatar + budget sont nécessaires pour être éligible.
            'budget_avg': '50000',
        }
        data.update(extra)
        return self.client.post(reverse('profile_edit'), data)

    def test_upload_piece_identite_sauvee_et_eligibilite_admin(self):
        self.client.force_login(self.client_user)
        resp = self._post_profile(
            identity_document_cni=SimpleUploadedFile('cni.png', PNG_1PX, content_type='image/png'),
        )
        self.assertRedirects(resp, reverse('profile_edit'))
        self.client_user.refresh_from_db()
        profile = ClientProfile.objects.get(user=self.client_user)
        self.assertTrue(profile.identity_document_cni)

        from services.utils import compute_verification_eligibility
        eligibility = compute_verification_eligibility(self.client_user)
        self.assertTrue(eligibility['eligible'])

    def test_upload_fichier_invalide_refuse(self):
        self.client.force_login(self.client_user)
        resp = self._post_profile(
            identity_document_cni=SimpleUploadedFile('cni.txt', b'pas une image', content_type='text/plain'),
        )
        # Le formulaire est ré-affiché avec l'erreur (pas de redirection).
        self.assertEqual(resp.status_code, 200)
        self.client_user.refresh_from_db()
        profile = ClientProfile.objects.get(user=self.client_user)
        self.assertFalse(profile.identity_document_cni)

    def test_sans_upload_la_piece_reste_inchangee(self):
        self.client.force_login(self.client_user)
        resp = self._post_profile()
        self.assertRedirects(resp, reverse('profile_edit'))
        self.client_user.refresh_from_db()
        profile = ClientProfile.objects.get(user=self.client_user)
        self.assertFalse(profile.identity_document_cni)


class AdminVerificationQueueTest(TestCase):
    """File d'attente admin des demandes de vérification."""

    def setUp(self):
        self.provider = make_provider()
        self.admin = make_admin()

    def test_admin_voit_les_demandes_en_attente(self):
        VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_verifications'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.provider.email)
        self.assertContains(resp, 'EN ATTENTE')
        self.assertContains(resp, 'Approuver')

    def test_admin_dashboard_compte_les_demandes_en_attente(self):
        VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '1 demande de vérification en attente')

    def test_non_admin_redirige(self):
        VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('admin_verifications'))
        self.assertEqual(resp.status_code, 302)

    def test_pas_de_colonne_entreprise_pour_particulier(self):
        VerificationRequest.objects.create(user=self.provider, document=fake_pdf())
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_verifications'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '—')


class ServiceOfferVerifiedBadgeTest(TestCase):
    """Le badge « Identité vérifiée » n'apparaît que pour les prestataires vérifiés."""

    def setUp(self):
        self.provider = make_provider(first_name='Awa', last_name='Traoré', city='Bamako')
        self.client_user = User.objects.create_user(
            username='cli_offre', email='cli_offre@example.com',
            password='pass12345!', role=User.Role.CLIENT,
        )

    def _make_offer(self):
        return ServiceOffer.objects.create(
            provider=self.provider, title='Création site web',
            description='Un site moderne et responsive', price_fcfa=50000,
            delivery_days=7, is_active=True,
        )

    def test_prestataire_non_verifie_pas_de_badge(self):
        offer = self._make_offer()
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('client_service_offer_detail', args=[offer.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Identité vérifiée')

    def test_prestataire_verifie_affiche_le_badge(self):
        self.provider.is_verified_profile = True
        self.provider.save(update_fields=['is_verified_profile'])
        offer = self._make_offer()
        self.client.force_login(self.client_user)
        resp = self.client.get(reverse('client_service_offer_detail', args=[offer.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Identité vérifiée')


class ClientVerificationRequestTest(TestCase):
    """Flux de demande de vérification client (revue admin)."""

    def setUp(self):
        self.admin = make_admin()
        self.eligible_client = make_client(username='cli_elig')
        profile, _ = ClientProfile.objects.get_or_create(user=self.eligible_client)
        profile.identity_document_cni = SimpleUploadedFile('cni.png', PNG_1PX, content_type='image/png')
        profile.budget_avg = 50000
        profile.save()
        self.incomplete_client = make_client(username='cli_incomplet')

    def test_page_verification_accessible_par_client(self):
        self.client.force_login(self.eligible_client)
        resp = self.client.get(reverse('client_verification_request'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Conditions de vérification')
        self.assertContains(resp, 'Envoyer ma demande de vérification')

    def test_dashboard_client_affiche_carte_verification(self):
        self.client.force_login(self.eligible_client)
        resp = self.client.get(reverse('client_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Vérification du compte')
        self.assertContains(resp, 'Vérifier mon profil')

    def test_client_eligible_envoie_demande_pending_sans_badge(self):
        self.client.force_login(self.eligible_client)
        resp = self.client.post(
            reverse('client_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('client_dashboard'))
        req = VerificationRequest.objects.get(user=self.eligible_client)
        self.assertEqual(req.status, VerificationRequest.Status.PENDING)
        self.eligible_client.refresh_from_db()
        self.assertFalse(self.eligible_client.is_verified_profile)

    def test_client_non_eligible_ne_peut_pas_envoyer(self):
        self.client.force_login(self.incomplete_client)
        resp = self.client.post(
            reverse('client_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('client_verification_request'))
        self.assertFalse(VerificationRequest.objects.filter(user=self.incomplete_client).exists())
        self.incomplete_client.refresh_from_db()
        self.assertFalse(self.incomplete_client.is_verified_profile)

    def test_client_deja_verifie_redirige(self):
        self.eligible_client.is_verified_profile = True
        self.eligible_client.save(update_fields=['is_verified_profile'])
        self.client.force_login(self.eligible_client)
        resp = self.client.get(reverse('client_verification_request'))
        self.assertRedirects(resp, reverse('client_dashboard'))

    def test_pending_existante_bloque_nouvelle_demande(self):
        VerificationRequest.objects.create(user=self.eligible_client, document='')
        self.client.force_login(self.eligible_client)
        resp = self.client.post(
            reverse('client_verification_request'),
            {'confirm': 'on'},
        )
        self.assertRedirects(resp, reverse('client_dashboard'))
        self.assertEqual(VerificationRequest.objects.filter(user=self.eligible_client).count(), 1)

    def test_prestataire_redirige(self):
        provider = make_provider()
        self.client.force_login(provider)
        resp = self.client.get(reverse('client_verification_request'))
        self.assertRedirects(resp, reverse('provider_dashboard'))

    def test_admin_approuve_demande_client_et_lien_role_adapte(self):
        req = VerificationRequest.objects.create(
            user=self.eligible_client, document='',
            status=VerificationRequest.Status.PENDING,
        )
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('admin_verification_review', args=[self.eligible_client.id, req.id]),
            {'action': 'approve'},
        )
        self.assertRedirects(resp, reverse('admin_user_detail', args=[self.eligible_client.id]))
        req.refresh_from_db()
        self.eligible_client.refresh_from_db()
        self.assertEqual(req.status, VerificationRequest.Status.APPROVED)
        self.assertTrue(self.eligible_client.is_verified_profile)
        notif = Notification.objects.get(
            user=self.eligible_client, type=Notification.NotificationType.PROFILE_VERIFIED
        )
        self.assertEqual(notif.link, '/services/profile/edit/')


class ProviderDocumentsTest(TestCase):
    """Le prestataire peut déposer son CV et sa pièce d'identité dans son profil."""

    def setUp(self):
        self.provider = make_provider(username='prov_docs')

    def _post_profile(self, **extra):
        data = {
            'email': self.provider.email,
            'first_name': 'Awa',
            'last_name': 'Traoré',
            'city': 'Bamako',
            'country': 'Mali',
        }
        data.update(extra)
        return self.client.post(reverse('profile_edit'), data)

    def test_page_profil_affiche_sections_documents(self):
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('profile_edit'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Pièce d'identité")
        self.assertContains(resp, 'CV')

    def test_upload_cv_sauvegarde_et_augmente_la_completude(self):
        from services.utils import compute_provider_profile_completeness
        self.client.force_login(self.provider)
        # La pièce d'identité est obligatoire pour les prestataires
        id_doc = SimpleUploadedFile('cni.png', PNG_1PX, content_type='image/png')
        resp = self._post_profile(identity_document=id_doc)
        self.assertRedirects(resp, reverse('profile_edit'))
        self.provider.refresh_from_db()
        score_sans_cv = compute_provider_profile_completeness(self.provider)[0]

        resp = self._post_profile(
            cv_file=SimpleUploadedFile('cv.pdf', b'%PDF-1.4', content_type='application/pdf'),
            identity_document=SimpleUploadedFile('cni2.png', PNG_1PX, content_type='image/png'),
        )
        self.assertRedirects(resp, reverse('profile_edit'))
        self.provider.refresh_from_db()
        self.assertTrue(self.provider.provider_profile.cv_file)
        score_avec_cv = compute_provider_profile_completeness(self.provider)[0]
        self.assertEqual(score_avec_cv, score_sans_cv + 5)

    def test_upload_piece_identite_sauvee(self):
        self.client.force_login(self.provider)
        resp = self._post_profile(
            identity_document=SimpleUploadedFile('cni.png', PNG_1PX, content_type='image/png'),
        )
        self.assertRedirects(resp, reverse('profile_edit'))
        self.provider.refresh_from_db()
        self.assertTrue(self.provider.provider_profile.identity_document)

    def test_upload_piece_identite_invalide_refusee(self):
        self.client.force_login(self.provider)
        resp = self._post_profile(
            identity_document=SimpleUploadedFile('cni.txt', b'pas une image', content_type='text/plain'),
        )
        self.assertEqual(resp.status_code, 200)
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.provider_profile.identity_document)


class ClientVerifiedBadgePublicTest(TestCase):
    """Le badge client vérifié est visible sur les missions côté prestataire."""

    def setUp(self):
        self.provider = make_provider()

    def _make_mission(self, client):
        return ServiceRequest.objects.create(
            client=client, title='Mission test', description='desc',
            status=ServiceRequest.Status.OPEN, is_active=True, budget_fcfa=50000,
        )

    def test_badge_visible_si_client_verifie(self):
        client = make_client(username='cli_v1')
        client.is_verified_profile = True
        client.save(update_fields=['is_verified_profile'])
        self._make_mission(client)
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_requests'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Client vérifié')

    def test_pas_de_badge_si_client_non_verifie(self):
        client = make_client(username='cli_v2')
        self._make_mission(client)
        self.client.force_login(self.provider)
        resp = self.client.get(reverse('provider_requests'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Client vérifié')


class AdminUserVerificationFunctionalTest(TestCase):
    """Tests fonctionnels pour l'action de vérification de profil dans l'administration."""

    def setUp(self):
        self.admin = make_admin()
        self.client_user = make_client(username='cli_test_verif')
        # On s'assure que le profil du client est éligible pour pouvoir l'approuver
        # (le profil existe déjà via le signal post_save : get_or_create, pas create).
        profile, _ = ClientProfile.objects.get_or_create(user=self.client_user)
        profile.budget_avg = 300000
        profile.identity_document_cni = SimpleUploadedFile('cni.png', PNG_1PX, content_type='image/png')
        profile.save()

    def test_admin_retrait_verification_par_formulaire(self):
        # On simule un utilisateur déjà vérifié
        self.client_user.is_verified_profile = True
        self.client_user.save(update_fields=['is_verified_profile'])

        self.client.force_login(self.admin)
        url = reverse('admin_user_verify', kwargs={'user_id': self.client_user.id})
        
        # Soumission de la demande de retrait de la vérification (POST normal)
        response = self.client.post(url)
        self.assertRedirects(response, reverse('admin_user_detail', args=[self.client_user.id]))
        
        self.client_user.refresh_from_db()
        self.assertFalse(self.client_user.is_verified_profile)

    def test_admin_retrait_verification_par_ajax(self):
        # On simule un utilisateur déjà vérifié
        self.client_user.is_verified_profile = True
        self.client_user.save(update_fields=['is_verified_profile'])

        self.client.force_login(self.admin)
        url = reverse('admin_user_verify', kwargs={'user_id': self.client_user.id})
        
        # Soumission AJAX
        response = self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertFalse(data['is_verified'])
        
        self.client_user.refresh_from_db()
        self.assertFalse(self.client_user.is_verified_profile)

    def test_admin_verification_client_eligible(self):
        # On s'assure que l'utilisateur n'est pas vérifié au départ
        self.client_user.is_verified_profile = False
        self.client_user.save(update_fields=['is_verified_profile'])

        self.client.force_login(self.admin)
        url = reverse('admin_user_verify', kwargs={'user_id': self.client_user.id})
        
        # Soumission de la demande de vérification (POST normal)
        response = self.client.post(url)
        self.assertRedirects(response, reverse('admin_user_detail', args=[self.client_user.id]))
        
        self.client_user.refresh_from_db()
        self.assertTrue(self.client_user.is_verified_profile)

    def test_admin_verification_client_eligible_par_ajax(self):
        # On s'assure que l'utilisateur n'est pas vérifié au départ
        self.client_user.is_verified_profile = False
        self.client_user.save(update_fields=['is_verified_profile'])

        self.client.force_login(self.admin)
        url = reverse('admin_user_verify', kwargs={'user_id': self.client_user.id})
        
        # Soumission AJAX
        response = self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertTrue(data['is_verified'])
        
        self.client_user.refresh_from_db()
        self.assertTrue(self.client_user.is_verified_profile)





