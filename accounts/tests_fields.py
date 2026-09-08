"""
Tests des champs fichiers « illimités » (accounts.fields) :

- UnboundedFileField / UnboundedImageField n'imposent aucune limite sur la
  longueur du nom de fichier (contre 100 caractères par défaut dans Django) :
  ni au niveau du formulaire (l'erreur « Assurez-vous que ce nom de fichier
  comporte au plus 100 caractères » ne doit plus apparaître), ni au niveau du
  stockage (pas de troncature du nom), ni en base (colonne `text`).

- Le comportement standard des FileField est préservé (upload, nettoyage,
  déconstruction des migrations).
"""
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.fields import UnboundedFileField, UnboundedImageField
from accounts.models import ProviderProfile


def long_name(ext='pdf', length=180):
    """Nom de fichier de `length` caractères (extension comprise)."""
    stem = 'a' * max(0, length - len(ext) - 1)
    return f"{stem}.{ext}"


class UnboundedFileFieldTests(TestCase):
    """Le champ n'impose aucune limite de longueur de nom de fichier."""

    def test_field_has_no_max_length(self):
        f = UnboundedFileField(upload_to='t/')
        self.assertIsNone(f.max_length)

    def test_db_type_is_text(self):
        from django.db import connection
        f = UnboundedFileField(upload_to='t/')
        self.assertEqual(f.db_type(connection), 'text')

    def test_formfield_does_not_validate_filename_length(self):
        """Le FileField de formulaire n'applique aucune limite (max_length=None)."""
        f = UnboundedFileField(upload_to='t/')
        form_field = f.formfield()
        self.assertIsNone(form_field.max_length)

        # Un nom > 100 caractères passe la validation (clean renvoie la valeur).
        value = SimpleUploadedFile(long_name(), b'content')
        self.assertEqual(form_field.clean(value), value)

    def test_storage_does_not_truncate_long_name(self):
        """storage.save() ne tronque pas un nom de fichier de 180 caractères."""
        f = UnboundedFileField(upload_to='t/')
        name = f.generate_filename(None, long_name(length=180))
        basename = name.replace('\\', '/').rsplit('/', 1)[-1]
        self.assertEqual(len(basename), 180)
        self.assertGreater(len(name), 100)

    def test_deconstruct_strips_max_length(self):
        """La limite est bien absente de la définition sérialisée (migrations)."""
        name, path, args, kwargs = UnboundedFileField(upload_to='t/').deconstruct()
        self.assertNotIn('max_length', kwargs)

    def test_image_variant(self):
        from django.db import connection
        f = UnboundedImageField(upload_to='t/')
        self.assertIsNone(f.max_length)
        self.assertEqual(f.db_type(connection), 'text')
        self.assertTrue(f.formfield().max_length is None)


class ModelUploadTests(TestCase):
    """Un upload réel via un modèle n'est plus bloqué par la limite Django."""

    def test_provider_profile_accepts_long_filename(self):
        from accounts.models import User
        user = User.objects.create_user(
            username='unbounded_test', email='unbounded_test@example.com',
            password='pass12345!',
        )
        # Nom unique par run pour éviter une collision de stockage (qui
        # ajouterait un suffixe aléatoire au nom sans le tronquer).
        name = f"{uuid.uuid4().hex[:8]}_{long_name(length=180)}"
        profile = ProviderProfile.objects.create(
            user=user,
            cv_file=SimpleUploadedFile(name, b'%PDF-1.4 fake', content_type='application/pdf'),
        )
        profile.refresh_from_db()
        # Le nom complet (> 100 caractères) est conservé, sans troncature.
        self.assertTrue(profile.cv_file.name.endswith(name))
        self.assertGreater(len(profile.cv_file.name), 100)

    def test_provider_profile_long_filename_via_form_field(self):
        """Le formulaire de modèle n'émet pas l'erreur « 100 caractères »."""
        profile_form_field = ProviderProfile._meta.get_field('cv_file').formfield()
        name = long_name(length=150)
        uploaded = SimpleUploadedFile(name, b'%PDF', content_type='application/pdf')
        cleaned = profile_form_field.clean(uploaded)
        self.assertEqual(cleaned.name, name)
