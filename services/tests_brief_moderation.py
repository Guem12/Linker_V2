"""
Modération du cahier des charges : les documents propres ne doivent PAS être
bloqués (faux positifs), et les documents contenant réellement des
coordonnées de contact direct doivent être bloqués.

Contexte : le décodage binaire brut des PDF/DOCX passait à la détection les
structures internes des fichiers (horodatages « D:20260909002323 », offsets
xref « 0000000061 00000 », XML des .docx) → tout document binaire propre
était rejeté avec « le cahier des charges contient une adresse email ».
"""
import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from services.forms import ServiceRequestForm
from services.utils import (
    detect_contact_info,
    extract_text_from_attachment,
    sanitize_message_content,
)


CONTENU_PROPRE = (
    "CAHIER DES CHARGES\n"
    "Refonte du site web de l'entreprise\n\n"
    "1. Contexte\n"
    "L'entreprise souhaite moderniser sa presence en ligne.\n\n"
    "2. Livrables\n"
    "- Site vitrine responsive (5 pages)\n"
    "- Espace client avec authentification\n\n"
    "3. Delais\n"
    "Livraison au plus tard le 30/09/2026. Reunion de cadrage le 15/09/2026.\n\n"
    "4. Budget\n"
    "Enveloppe previsionnelle : 12 500 000 FCFA. Periode 2026 2027.\n\n"
    "5. Exigences\n"
    "Developpement front end et back end, hebergement mutualise."
)

CONTENU_AVEC_EMAIL = CONTENU_PROPRE + "\n\nContact : jean.dupont@gmail.com\n"
CONTENU_AVEC_TEL = CONTENU_PROPRE + "\n\nContact : tel 70 12 34 56\n"


def pdf_propre(contenu=CONTENU_PROPRE):
    """PDF minimal avec une vraie couche texte (généré à la main)."""
    def escape(s):
        return s.replace('\\', r'\\').replace('(', r'\(').replace(')', r'\)')

    lignes = contenu.splitlines()
    stream_parts = ["BT /F1 11 Tf 72 780 Td 14 TL"]
    for i, ligne in enumerate(lignes):
        stream_parts.append(f"({escape(ligne)}) Tj T*")
    stream_parts.append("ET")
    stream = "\n".join(stream_parts).encode("latin-1", errors="replace")

    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF".encode()
    )
    return out.getvalue()


def docx_propre(contenu=CONTENU_PROPRE):
    """DOCX minimal : l'important est que ce soit un zip (binaire à ignorer)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>"
            + "".join(f"<w:p><w:r><w:t>{l}</w:t></w:r></w:p>" for l in contenu.splitlines())
            + "</w:body></w:document>",
        )
    return buf.getvalue()


class ExtractionTexteAttachmentTest(TestCase):
    """extract_text_from_attachment : adapté au format, jamais sur le binaire brut."""

    def test_txt_est_analyse(self):
        texte = extract_text_from_attachment(CONTENU_AVEC_EMAIL.encode("utf-8"), "cahier.txt")
        self.assertIn("jean.dupont@gmail.com", texte)

    def test_pdf_extrait_la_couche_texte(self):
        texte = extract_text_from_attachment(pdf_propre(CONTENU_AVEC_EMAIL), "cahier.pdf")
        self.assertIn("jean.dupont@gmail.com", texte)

    def test_pdf_sans_texte_degrade_proprement(self):
        """PDF illisible / scanné : extraction vide, pas d'exception."""
        self.assertEqual(extract_text_from_attachment(b"%PDF-1.4\ncontenu corrompu", "scan.pdf"), "")

    def test_binaire_ne_est_pas_decode(self):
        """Les binaires sans extraction fiable ne doivent PAS être décodés."""
        for raw, nom in [
            (docx_propre(CONTENU_AVEC_EMAIL), "cahier.docx"),
            (docx_propre(CONTENU_PROPRE), "archive.zip"),
            (b"\x89PNG\r\n\x1a\n" + b"\x00" * 500, "image.png"),
        ]:
            with self.subTest(nom=nom):
                self.assertEqual(extract_text_from_attachment(raw, nom), "")

    def test_contenu_binaire_deguise_en_txt_est_rejete(self):
        """Un .txt contenant surtout des octets de contrôle n'est pas décodé."""
        raw = b"PK\x00\x03\x00\x01\x00\x00" + bytes(range(0, 32)) * 200
        self.assertEqual(extract_text_from_attachment(raw, "piege.txt"), "")

    def test_bytes_vide(self):
        self.assertEqual(extract_text_from_attachment(b"", "cahier.txt"), "")


class DetectionFauxPositifsTest(TestCase):
    """Les contenus légitimes typiques d'un cahier des charges ne sont pas flaggés."""

    def test_document_complet_propre(self):
        self.assertEqual(detect_contact_info(CONTENU_PROPRE), [])

    def test_periode_d_exercice(self):
        self.assertEqual(detect_contact_info("La mission couvrira 2026 2027."), [])

    def test_date_avec_annee_finale(self):
        for texte in ("Reunion le 12 09 2026", "Echeance 30.09.2026", "Du 01-09-2026 au 30-09-2026"):
            with self.subTest(texte=texte):
                self.assertEqual(detect_contact_info(texte), [])

    def test_montant_fcfa(self):
        self.assertEqual(detect_contact_info("Budget : 12 500 000 FCFA hors taxes"), [])

    def test_date_epelee_en_francais(self):
        self.assertEqual(detect_contact_info("Livraison le 12 point 09 point 2026"), [])

    def test_version_de_document(self):
        self.assertEqual(detect_contact_info("Version 1 point 2 du document"), [])

    def test_numeros_de_section_multi_paragraphes(self):
        """Des nombres séparés par des paragraphes ne fusionnent plus en numéro."""
        self.assertEqual(
            detect_contact_info("Periode 2026 2027.\n\n5. Exigences techniques"),
            [],
        )


class DetectionVraisContactsTest(TestCase):
    """Les vraies coordonnées restent détectées (pas de régression fonctionnelle)."""

    def test_email_standard(self):
        self.assertIn("email", detect_contact_info("Ecrivez a contact@entreprise.ml"))

    def test_email_oblique_arobase(self):
        self.assertIn("email", detect_contact_info("user arobase gmail point com"))

    def test_telephone_8_chiffres(self):
        self.assertIn("telephone", detect_contact_info("Appelez le 70 12 34 56"))

    def test_telephone_international(self):
        self.assertIn("telephone", detect_contact_info("+223 70 00 00 00"))

    def test_whatsapp(self):
        self.assertIn("social", detect_contact_info("mon whatsapp : 70000000"))

    def test_sanitize_ne_masque_pas_les_dates(self):
        texte = "Livraison le 30/09/2026, budget 12 500 000 FCFA."
        self.assertEqual(sanitize_message_content(texte), texte)


class CahierDesChargesModerationIntegrationTest(TestCase):
    """Test d'intégration via ServiceRequestForm.clean_attachment."""

    @staticmethod
    def _form_data():
        return {
            "title": "Developpement site vitrine",
            # Description conforme aux seuils de complétude (>= 50 caractères) :
            # ces tests visent la modération du FICHIER JOINT, pas celle du texte.
            "description": "Refonte complete du site web de l'entreprise avec un "
                           "espace client securise et une page tarifs.",
            "budget_fcfa": 2500000,
            "deadline": "2026-12-31",
            "experience_years_required": 2,
            "category_text": "Développement Web",
            "subcategory_text": "Front End",
            "region_text": "Bamako",
            "quartier_text": "Badalabougou",
            "city": "Bamako",
            "country": "Mali",
            "status": "ouverte",
        }

    def _submit(self, raw, filename):
        upload = SimpleUploadedFile(filename, raw, content_type="application/octet-stream")
        form = ServiceRequestForm(data=self._form_data(), files={"attachment": upload})
        return form

    def test_pdf_propre_est_accepte(self):
        form = self._submit(pdf_propre(), "cahier-charges.pdf")
        self.assertTrue(form.is_valid(), form.errors)

    def test_docx_propre_est_accepte(self):
        form = self._submit(docx_propre(), "cahier-charges.docx")
        self.assertTrue(form.is_valid(), form.errors)

    def test_txt_propre_est_accepte(self):
        form = self._submit(CONTENU_PROPRE.encode("utf-8"), "cahier-charges.txt")
        self.assertTrue(form.is_valid(), form.errors)

    def test_txt_avec_email_est_bloque(self):
        form = self._submit(CONTENU_AVEC_EMAIL.encode("utf-8"), "cahier-charges.txt")
        self.assertFalse(form.is_valid())
        self.assertIn("attachment", form.errors)
        self.assertIn("contient une adresse email", " ".join(form.errors["attachment"]))

    def test_txt_avec_telephone_est_bloque(self):
        form = self._submit(CONTENU_AVEC_TEL.encode("utf-8"), "cahier-charges.txt")
        self.assertFalse(form.is_valid())
        self.assertIn("numéro de téléphone", " ".join(form.errors["attachment"]))

    def test_pdf_avec_email_est_bloque(self):
        form = self._submit(pdf_propre(CONTENU_AVEC_EMAIL), "cahier.pdf")
        self.assertFalse(form.is_valid())
        self.assertIn("contient une adresse email", " ".join(form.errors["attachment"]))


# ─────────────────────────────────────────────────────────────────────────────
# Modération automatique du TEXTE saisi (titre + description) : complétude et
# contenus interdits (contournement, paiement hors plateforme, propos
# inappropriés, liens externes).
# ─────────────────────────────────────────────────────────────────────────────
BRIEF_PROPRE = (
    "Refonte complète du site vitrine de l'entreprise avec un espace client "
    "sécurisé, une page tarifs et une intégration du blog. Livraison souhaitée "
    "en 6 semaines, prototype validé avant intégration."
)


class BriefTextModerationTest(TestCase):
    """Tests unitaires des utilitaires de modération du texte."""

    def test_brief_complet_est_accepte(self):
        from services.utils import check_brief_completeness, find_forbidden_brief_content
        self.assertEqual(check_brief_completeness(
            title="Développement d'une application mobile",
            description=BRIEF_PROPRE,
        ), [])
        self.assertEqual(find_forbidden_brief_content(BRIEF_PROPRE), [])

    def test_titre_trop_court_est_signale(self):
        from services.utils import check_brief_completeness
        problems = check_brief_completeness(title="Site", description=BRIEF_PROPRE)
        self.assertTrue(any("titre" in p for p in problems))

    def test_description_d_une_ligne_est_signalee(self):
        from services.utils import check_brief_completeness
        problems = check_brief_completeness(title="Refonte site web", description="Je veux un site.")
        self.assertTrue(any("description" in p for p in problems))

    def test_whatsapp_est_bloque(self):
        from services.utils import find_forbidden_brief_content
        cats = find_forbidden_brief_content(
            BRIEF_PROPRE + " Contactez mon whatsapp pour plus de détails."
        )
        self.assertIn('contournement', cats)

    def test_paiement_especes_est_bloque(self):
        from services.utils import find_forbidden_brief_content
        cats = find_forbidden_brief_content(
            BRIEF_PROPRE + " Le solde sera payé en espèces à la livraison."
        )
        self.assertIn('paiement', cats)

    def test_mobile_money_est_bloque(self):
        from services.utils import find_forbidden_brief_content
        cats = find_forbidden_brief_content(
            BRIEF_PROPRE + " Vous recevrez le paiement via Orange Money."
        )
        self.assertIn('paiement', cats)

    def test_insulte_est_bloquee(self):
        from services.utils import find_forbidden_brief_content
        cats = find_forbidden_brief_content(
            BRIEF_PROPRE + " Le précédent prestataire était un vrai connard."
        )
        self.assertIn('inapproprie', cats)

    def test_lien_externe_est_bloque(self):
        from services.utils import find_forbidden_brief_content
        cats = find_forbidden_brief_content(
            BRIEF_PROPRE + " Maquette visible ici : https://maquette-demo.example.com/v2"
        )
        self.assertIn('spam', cats)

    def test_mots_proches_sont_des_faux_positifs(self):
        """« signal », « cash-flow », « message » ne doivent pas bloquer."""
        from services.utils import find_forbidden_brief_content
        texte = (
            "Signalons que le cash-flow prévisionnel devra figurer dans le "
            "tableau de bord. Un message de confirmation sera envoyé après "
            "chaque étape de paiement validée sur la plateforme."
        )
        self.assertEqual(find_forbidden_brief_content(texte), [])

    def test_majuscules_et_accents_ne_contournent_pas(self):
        from services.utils import find_forbidden_brief_content
        self.assertIn('contournement', find_forbidden_brief_content("WHATSAPP seulement"))
        self.assertIn('contournement', find_forbidden_brief_content("Écrivez-moi sur telegram"))


class BriefTextFormIntegrationTest(TestCase):
    """Intégration : ServiceRequestForm bloque la soumission du texte non conforme."""

    @staticmethod
    def _form_data(title="Développement application de gestion", description=BRIEF_PROPRE):
        return {
            "title": title,
            "description": description,
            "budget_fcfa": 500000,
            "deadline": "2026-12-31",
            "experience_years_required": 2,
            "category_text": "Développement Web",
            "subcategory_text": "Front End",
            "region_text": "Bamako",
            "quartier_text": "Badalabougou",
            "city": "Bamako",
            "country": "Mali",
            "status": "ouverte",
        }

    def test_brief_texte_conforme_passe(self):
        form = ServiceRequestForm(data=self._form_data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_titre_trop_court_bloque_la_publication(self):
        form = ServiceRequestForm(data=self._form_data(title="App"))
        self.assertFalse(form.is_valid())
        self.assertIn("title", form.errors)
        self.assertIn("trop court", " ".join(form.errors["title"]))

    def test_description_trop_courte_bloque_la_publication(self):
        form = ServiceRequestForm(data=self._form_data(description="Une application mobile."))
        self.assertFalse(form.is_valid())
        self.assertIn("description", form.errors)
        self.assertIn("trop courte", " ".join(form.errors["description"]))

    def test_contournement_dans_la_description_bloque(self):
        form = ServiceRequestForm(data=self._form_data(
            description=BRIEF_PROPRE + " Appelez-moi directement pour discuter."
        ))
        self.assertFalse(form.is_valid())
        self.assertIn("description", form.errors)
        self.assertIn("hors plateforme", " ".join(form.errors["description"]))

    def test_lien_externe_dans_le_titre_bloque(self):
        form = ServiceRequestForm(data=self._form_data(
            title="Voir www.exemple.com avant"
        ))
        self.assertFalse(form.is_valid())
        self.assertIn("title", form.errors)
        self.assertIn("lien externe", " ".join(form.errors["title"]))
