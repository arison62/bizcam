# apps/iam/tests/test_permission_sync.py
"""
Tests de la synchronisation des permissions en base de données.
"""

from django.test import TestCase

from apps.core.permissions.discovery import discover_all_permissions
from apps.iam.models import Permission as PermissionModel
from apps.iam.services.permission_sync import PermissionSyncService


class PermissionDatabaseSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # On s'assure que le registre est rempli avant de tester la synchro
        discover_all_permissions(force=True)

    def test_sync_creates_missing_permissions(self):
        PermissionModel.objects.filter(code="iam.roles.assign").delete()
        
        report = PermissionSyncService().sync_all()

        self.assertIn("iam.roles.assign", report.created)
        self.assertTrue(PermissionModel.objects.filter(code="iam.roles.assign").exists())

    def test_sync_updates_changed_description(self):
        PermissionSyncService().sync_all()
        PermissionModel.objects.filter(code="iam.roles.assign").update(description="stale")

        report = PermissionSyncService().sync_all()

        self.assertIn("iam.roles.assign", report.updated)
        perm = PermissionModel.objects.get(code="iam.roles.assign")
        self.assertNotEqual(perm.description, "stale")

    def test_sync_reports_orphans_without_deleting(self):
        PermissionModel.objects.create(
            code="legacy.perm.doomed", resource="legacy", action="doomed"
        )
        report = PermissionSyncService().sync_all()

        self.assertIn("legacy.perm.doomed", report.orphans)
        self.assertTrue(PermissionModel.objects.filter(code="legacy.perm.doomed").exists())

    def test_dry_run_writes_nothing(self):
        PermissionModel.objects.filter(code="iam.roles.assign").delete()
        
        report = PermissionSyncService().sync_all(dry_run=True)

        self.assertIn("iam.roles.assign", report.created)
        self.assertFalse(PermissionModel.objects.filter(code="iam.roles.assign").exists())