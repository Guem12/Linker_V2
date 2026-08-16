"""
Sauvegarde de la base SQLite locale (db_debug.sqlite3).

Produit dans `backups/` :
  - db_<horodatage>.sqlite3 : copie cohérente (API backup de SQLite, sûre
    même si le serveur de dev tourne)
  - db_<horodatage>.sql : dump SQL portable (lisible / réimportable)

Usage :
  python manage.py backup_db                # sauvegarde maintenant
  python manage.py backup_db --keep 30      # conserve 30 sauvegardes

À lancer quotidiennement (tâche planifiée Windows) ET systématiquement
avant toute opération de nettoyage / suppression en base.
"""

import glob
import os
import sqlite3
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Sauvegarde la base SQLite locale dans backups/ (copie + dump SQL)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep",
            type=int,
            default=14,
            help="Nombre de sauvegardes (binaires + dumps) à conserver (défaut : 14)",
        )

    def handle(self, *args, **options):
        keep = max(1, options["keep"])
        db = settings.DATABASES["default"]

        if "sqlite" not in db["ENGINE"]:
            self.stdout.write(
                self.style.WARNING("La base active n'est pas SQLite — rien à sauvegarder.")
            )
            return

        src = os.path.join(settings.BASE_DIR, db["NAME"])
        if not os.path.exists(src):
            self.stdout.write(self.style.ERROR(f"Base introuvable : {src}"))
            return

        backups_dir = os.path.join(settings.BASE_DIR, "backups")
        os.makedirs(backups_dir, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dst_bin = os.path.join(backups_dir, f"db_{stamp}.sqlite3")
        dst_sql = os.path.join(backups_dir, f"db_{stamp}.sql")

        # Copie cohérente via l'API backup de SQLite (fiable même serveur allumé)
        src_conn = sqlite3.connect(src)
        dst_conn = sqlite3.connect(dst_bin)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        # Dump SQL portable
        src_conn = sqlite3.connect(src)
        try:
            with open(dst_sql, "w", encoding="utf-8") as f:
                for line in src_conn.iterdump():
                    f.write(f"{line}\n")
        finally:
            src_conn.close()

        # Rétention : ne conserver que les `keep` plus récentes (par fichier)
        files = sorted(
            glob.glob(os.path.join(backups_dir, "db_*")),
            key=os.path.getmtime,
            reverse=True,
        )
        removed = 0
        for old in files[keep:]:
            try:
                os.remove(old)
                removed += 1
            except OSError:
                pass

        size = os.path.getsize(dst_bin)
        self.stdout.write(
            self.style.SUCCESS(
                f"[backup] {os.path.basename(dst_bin)} ({size // 1024} Ko) + "
                f"{os.path.basename(dst_sql)} créés dans backups/ "
                f"({removed} ancienne(s) purgée(s), {keep} conservées max)"
            )
        )
