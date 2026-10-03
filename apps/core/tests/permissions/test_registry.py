# apps/core/tests/permissions/test_registry.py
from django.test import SimpleTestCase

from apps.core.permissions.base import Permission, PermissionRegistry
from apps.core.permissions.discovery import discover_all_permissions


class PermissionRegistryMemoryTests(SimpleTestCase):
    def setUp(self):
        PermissionRegistry._reset_for_tests()

    def tearDown(self):
        discover_all_permissions(force=True)

    def test_discovery_finds_all_declared_permissions(self):
        """Vérifie que la découverte automatique charge bien les permissions internes de core."""
        discover_all_permissions(force=True)
        
        self.assertTrue(PermissionRegistry.exists("core.audit.read"))
        self.assertTrue(PermissionRegistry.exists("core.outbox.retry"))
        self.assertTrue(PermissionRegistry.exists("core.files.delete"))

    def test_permission_code_must_match_resource_and_action(self):
        # Remplacement de "doesn't match" par "ne correspond pas"
        with self.assertRaisesMessage(ValueError, "ne correspond pas"):
            Permission("core.audit.delete", "audit", "read", "Typo volontaire")

    def test_duplicate_permission_raises(self):
        PermissionRegistry.register(Permission("core.custom.ping", "custom", "ping", "test"))
        # Remplacement de "Duplicate" par "Permission dupliquée détectée"
        with self.assertRaisesMessage(ValueError, "Permission dupliquée détectée"):
            PermissionRegistry.register(Permission("core.custom.ping", "custom", "ping", "test"))