"""
Tests du modèle de confidentialité Upwork :
1. Détection des coordonnées dans le cahier des charges (blocage à la publication)
2. Téléchargement protégé du cahier des charges
"""
from decimal import Decimal
from datetime import timedelta
from io import BytesIO
from unittest import skipUnless

try:
    import PyPDF2  # noqa: F401
    HAS_PYPDF2 = True
except ImportError:
    HAS_PYPDF2 = False

from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from accounts.models import User
from services.models import ServiceRequest
from services.utils import detect_contact_info, can_view_mission_brief


def _build_pdf(text):
    """Construit un PDF minimal valide contenant `text` (sans dépendance externe)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode('latin-1')
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
         b"/Resources << /Font << /F1 5 0 R >> >> >>"),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF").encode()
    return out


class MissionPrivacyBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.client_user = User.objects.create_user(
            username='client_priv', password='x', role='CLIENT',
            email='c@t.io', first_name='Cli', last_name='Ent',
        )
        cls.provider = User.objects.create_user(
            username='presta_priv', password='x', role='PRESTATAIRE', email='p@t.io',
        )
        cls.provider2 = User.objects.create_user(
            username='presta_autre', password='x', role='PRESTATAIRE', email='p2@t.io',
        )
        cls.admin = User.objects.create_user(
            username='admin_priv', password='x', role='ADMIN', email='a@t.io',
            is_staff=True,
        )


class ContactDetectionTest(MissionPrivacyBase):
    """Utilitaire detect_contact_info : emails et téléphones."""

    def test_email_detecte(self):
        self.assertEqual(detect_contact_info('Contactez moi sur jean@gmail.com SVP'), ['email'])

    def test_telephone_detecte(self):
        self.assertEqual(detect_contact_info('Appelez le 76 45 32 12'), ['telephone'])

    def test_texte_propre(self):
        self.assertEqual(detect_contact_info('Réalisation site vitrine + intégration paiement.'), [])

    def test_contenu_vide(self):
        self.assertEqual(detect_contact_info(''), [])

    def test_annee_non_traitee_comme_telephone(self):
        self.assertEqual(detect_contact_info('Projet fiable depuis 2019.'), [])

    @skipUnless(HAS_PYPDF2, "PyPDF2 non installé")
    def test_extraction_pdf(self):
        from services.utils import extract_text_from_pdf
        pdf = BytesIO(_build_pdf('Contact: boss@gmail.com'))
        self.assertIn('boss@gmail.com', extract_text_from_pdf(pdf))

    def test_extraction_pdf_sans_pypdf2_est_inoffensive(self):
        from services.utils import extract_text_from_pdf
        pdf = BytesIO(_build_pdf('texte'))
        # Doit renvoyer une chaîne vide (et jamais lever), même sans PyPDF2.
        self.assertIsInstance(extract_text_from_pdf(pdf), str)


@override_settings(MEDIA_ROOT='test_media_brief/')
class BriefUploadModerationTest(MissionPrivacyBase):
    """Publication bloquée si le cahier des charges contient des coordonnées."""

    def setUp(self):
        self.payload = {
            'title': 'Développeur full-stack',
            'description': 'Mission de développement web.',
            'budget_fcfa': '250000',
            'experience_years_required': '2',
            'city': 'Bamako',
            'country': 'Mali',
            'status': 'ouverte',
        }
        self.url = reverse('client_request_create')

    def _post_with_doc(self, content):
        c = Client(); c.force_login(self.client_user)
        payload = dict(self.payload)
        payload['attachment'] = SimpleUploadedFile('cahier.txt', content.encode('utf-8'))
        return c.post(self.url, payload)

    def test_publication_bloquee_si_email_dans_le_doc(self):
        r = self._post_with_doc('Cahier des charges. Contact: boss@gmail.com')
        self.assertEqual(ServiceRequest.objects.filter(client=self.client_user).count(), 0)
        self.assertContains(r, 'email')

    def test_publication_ok_si_doc_propre(self):
        r = self._post_with_doc('Cahier des charges: refonte du portail interne.')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ServiceRequest.objects.filter(client=self.client_user).count(), 1)

    def test_telephone_dans_le_doc_bloque(self):
        r = self._post_with_doc('Appelez le 76 45 32 12 pour toute question.')
        self.assertEqual(ServiceRequest.objects.filter(client=self.client_user).count(), 0)
        self.assertContains(r, 'téléphone')

    @skipUnless(HAS_PYPDF2, "PyPDF2 non installé")
    def test_email_dans_pdf_bloque(self):
        """Le texte caché dans un PDF binaire doit aussi déclencher le blocage."""
        c = Client(); c.force_login(self.client_user)
        payload = dict(self.payload)
        payload['attachment'] = SimpleUploadedFile('cahier.pdf', _build_pdf('Contact: boss@gmail.com'))
        r = c.post(self.url, payload)
        self.assertEqual(ServiceRequest.objects.filter(client=self.client_user).count(), 0)
        self.assertContains(r, 'email')


@override_settings(MEDIA_ROOT='test_media_brief/')
class BriefDownloadTest(MissionPrivacyBase):
    """Téléchargement protégé du cahier des charges."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.public_mission = ServiceRequest.objects.create(
            client=cls.client_user,
            title='Site vitrine',
            description='Vitrine simple.',
            budget_fcfa=Decimal('150000'),
            deadline=timezone.now().date() + timedelta(days=10),
            status=ServiceRequest.Status.OPEN,
            is_active=True,
        )
        cls.public_mission.attachment.save(
            'brief.txt', SimpleUploadedFile('brief.txt', b'Cahier des charges.'), save=True
        )

    def test_anonyme_refuse(self):
        c = Client()
        r = c.get(reverse('mission_attachment_download', args=[self.public_mission.id]))
        self.assertIn(r.status_code, (301, 302))  # redirection vers la connexion

    def test_prestataire_peut_telecharger(self):
        c = Client(); c.force_login(self.provider)
        r = c.get(reverse('mission_attachment_download', args=[self.public_mission.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), b'Cahier des charges.')

    def test_client_propriétaire_a_acces(self):
        c = Client(); c.force_login(self.client_user)
        r = c.get(reverse('mission_attachment_download', args=[self.public_mission.id]))
        self.assertEqual(r.status_code, 200)

    def test_admin_a_acces(self):
        self.assertTrue(can_view_mission_brief(self.admin, self.public_mission))
