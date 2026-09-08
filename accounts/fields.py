"""
Champ fichier « illimité » : aucune limite sur la longueur du chemin du
fichier (nom de fichier inclus).

Django limite par défaut à 100 caractères (erreur « Assurez-vous que ce nom
de fichier comporte au plus 100 caractères »). `FileField(max_length=None)`
ne fonctionne pas : la colonne générée serait `varchar(None)` (colonne invalide,
voir `FileField.deconstruct()` qui réinjecte 100). On hérite donc de FileField
et on neutralise la limite :

- DB : colonne `text` au lieu de `varchar(100)` (varchar illimité côté
  PostgreSQL, et SQLite ignore de toute façon la longueur des VARCHAR).
- Formulaires : `formfield()` passe `max_length=None` au FileField du
  formulaire, qui ne valide alors rien.
- Stockage : `storage.save(max_length=None)` ne tronque pas les noms.
"""

from django import forms
from django.db.models import FileField, ImageField


class UnboundedFileField(FileField):
    """FileField sans limite de longueur sur le chemin du fichier."""

    def __init__(self, verbose_name=None, name=None, upload_to='', storage=None, **kwargs):
        # Force max_length=None, quel que soit ce qui est passé.
        kwargs.pop('max_length', None)
        super().__init__(verbose_name=verbose_name, name=name, upload_to=upload_to,
                         storage=storage, max_length=None, **kwargs)

    def db_type(self, connection):
        # `varchar(None)` serait invalide ; on utilise `text` (illimité sur
        # PostgreSQL comme sur SQLite).
        return 'text'

    def formfield(self, **kwargs):
        # Le FileField de formulaire ne valide pas quand max_length est None.
        return super().formfield(**{'max_length': None, **kwargs})


class UnboundedImageField(UnboundedFileField, ImageField):
    """Variante image de UnboundedFileField (mêmes propriétés)."""

    pass
