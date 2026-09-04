"""
DEPRECATED - Ce script n'est plus necessaire.
Les champs passeport et permis ont ete supprimes du modele ClientProfile.
Migration 0061_remove_clientprofile_identity_document_and_more appliquee.
"""

from django.core.management.base import BaseCommand
from accounts.models import ClientProfile


class Command(BaseCommand):
    help = "DEPRECATED: script obsolete, les champs passeport/permis ont ete supprimes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="Applique la migration (sinon dry-run uniquement).",
        )

    def handle(self, *args, **options):
        apply = options["apply"]

        self.stdout.write(self.style.WARNING("Ce script est obsolete. Les champs passeport/permis ont ete supprimes."))
        self.stdout.write(self.style.WARNING("La migration 0061 a ete appliquee avec succes."))
