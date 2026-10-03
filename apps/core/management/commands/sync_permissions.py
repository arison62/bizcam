"""
apps/core/management/commands/sync_permissions.py — Reconcile the
permission registry with the DB.

Usage:
    python manage.py sync_permissions             # apply
    python manage.py sync_permissions --dry-run   # report only
    python manage.py sync_permissions --fail-on-orphans

Recommended in CI/CD before every deploy:
    python manage.py sync_permissions --dry-run --fail-on-orphans
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.core.permissions.discovery import discover_all_permissions
from apps.iam.services.permission_sync import PermissionService


class Command(BaseCommand):
    help = "Synchronize declared permissions with the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Compute the report without writing to the DB.",
        )
        parser.add_argument(
            "--fail-on-orphans",
            action="store_true",
            help="Exit with an error if orphan permissions are found.",
        )

    def handle(self, *args, **options):
        # Idempotent even though CoreConfig.ready() already called this
        # during django.setup() — see discover_all_permissions()'s guard.
        discover_all_permissions()

        report = PermissionService().sync_all(dry_run=options["dry_run"])

        self.stdout.write(self.style.SUCCESS(f"Sync complete: {report.summary()}"))
        if report.created:
            self.stdout.write(f"  created: {', '.join(report.created)}")
        if report.updated:
            self.stdout.write(f"  updated: {', '.join(report.updated)}")
        if report.orphans:
            self.stdout.write(self.style.WARNING(f"  orphans: {', '.join(report.orphans)}"))
            if options["fail_on_orphans"]:
                raise CommandError("Orphan permissions detected.")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("DRY RUN — nothing was written."))