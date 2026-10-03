# apps/core/tests/files/test_services.py
import uuid
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.core.files.exceptions import (
    FileTooLargeError,
    UnsupportedMimeTypeError,
    VirusDetectedError,
)
from apps.core.files.models import File, FileAttachment
from apps.core.files.services import file_service

# Configuration de test isolée pour le comportement des profils
TEST_FILE_PROFILES = {
    "test-docs": {
        "STORAGE": "default",
        "MAX_SIZE": 1024 * 1024,  # 1 MB
        "ALLOWED_MIME_TYPES": {"text/plain", "application/pdf"},
        "IS_PUBLIC": False,
        "URL_MODE": "proxy",
    },
}

@override_settings(BIZCAM_FILE_PROFILES=TEST_FILE_PROFILES)
class FileServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org_id = uuid.uuid4()
        cls.actor_id = uuid.uuid4()

        # On utilise le modèle File de notre propre domaine comme cible
        # polymorphique factice pour ne dépendre d'aucun autre module (ex: events, iam).
        cls.dummy_target = File.objects.create(
            organization_id=cls.org_id,
            created_by_id=cls.actor_id,
            name="target_entity.txt",
            mime_type="text/plain",
            storage_key=f"{uuid.uuid4()}.txt",
            profile="test-docs",
            size=100
        )

    def _generate_text_file(self, content=b"Contenu de test", name="test.txt") -> SimpleUploadedFile:
        return SimpleUploadedFile(name, content, content_type="text/plain")

    # ATTENTION : Ajustez le chemin de patch selon l'emplacement exact de votre fonction de scan
    @patch("apps.core.files.services.scan")
    def test_upload_success_pipeline_generates_uuid_and_calls_scanner(self, mock_scan):
        file_obj = self._generate_text_file()
        
        asset = file_service.upload(
            file_obj=file_obj,
            name="document.txt",
            profile="test-docs",
            organization_id=self.org_id,
            actor_id=self.actor_id,
        )

        self.assertEqual(asset.organization_id, self.org_id)
        self.assertEqual(asset.name, "document.txt")
        self.assertEqual(asset.mime_type, "text/plain")
        
        # Validation de l'anonymisation : le nom de stockage doit être différent du nom original
        self.assertNotEqual(asset.storage_key, "document.txt")
        self.assertTrue(asset.storage_key.endswith(".txt"))
        
        mock_scan.assert_called_once()

    @patch("apps.core.files.services.scan")
    def test_upload_fails_fast_on_size_limit(self, mock_scan):
        large_content = b"0" * (TEST_FILE_PROFILES["test-docs"]["MAX_SIZE"] + 10)
        file_obj = self._generate_text_file(content=large_content)

        with self.assertRaises(FileTooLargeError):
            file_service.upload(
                file_obj=file_obj,
                name="large.txt",
                profile="test-docs",
                organization_id=self.org_id,
            )
        
        # L'antivirus ne doit pas être sollicité si la taille est invalide
        mock_scan.assert_not_called()

    @patch("apps.core.files.services.scan")
    def test_upload_fails_fast_on_unauthorized_mime_type(self, mock_scan):
        malicious_file = SimpleUploadedFile("fake.txt", b"PK\x03\x04...", content_type="application/zip")

        with self.assertRaises(UnsupportedMimeTypeError):
            file_service.upload(
                file_obj=malicious_file,
                name="fake.txt",
                profile="test-docs",
                organization_id=self.org_id,
            )
            
        mock_scan.assert_not_called()

    @patch("apps.core.files.services.scan")
    def test_upload_is_aborted_if_virus_detected(self, mock_scan):
        mock_scan.side_effect = VirusDetectedError("Signature EICAR détectée")
        file_obj = self._generate_text_file()

        with self.assertRaises(VirusDetectedError):
            file_service.upload(
                file_obj=file_obj,
                name="eicar.txt",
                profile="test-docs",
                organization_id=self.org_id,
            )
        
        # Le fichier ne doit pas être persisté en base de données après un échec
        # (On exclut le dummy_target généré dans le setUpTestData de notre comptage)
        self.assertEqual(File.objects.exclude(id=self.dummy_target.id).count(), 0)

    @patch("apps.core.files.services.scan")
    def test_polymorphic_attachment_lifecycle(self, mock_scan):
        asset = file_service.upload(
            file_obj=self._generate_text_file(),
            name="attach.txt",
            profile="test-docs",
            organization_id=self.org_id,
        )

        # 1. Attacher le fichier
        attachment = file_service.attach(
            file=asset,
            target=self.dummy_target,
            organization_id=self.org_id,
            role="evidence"
        )

        self.assertEqual(attachment.file_id, asset.id)
        self.assertEqual(attachment.object_id, self.dummy_target.pk)

        # 2. Récupérer le fichier via le service
        files_for_target = file_service.for_object(
            target=self.dummy_target, 
            organization_id=self.org_id, 
            role="evidence"
        )
        self.assertEqual(len(files_for_target), 1)
        self.assertEqual(files_for_target[0].id, asset.id)

        # 3. Détacher le fichier
        file_service.detach(attachment.id, self.org_id)
        self.assertEqual(FileAttachment.objects.count(), 0)
        self.assertTrue(File.objects.filter(id=asset.id).exists())

    @patch("apps.core.files.services.scan")
    def test_file_deletion_soft_vs_hard(self, mock_scan):
        asset = file_service.upload(
            file_obj=self._generate_text_file(),
            name="delete.txt",
            profile="test-docs",
            organization_id=self.org_id,
        )

        # Soft delete
        file_service.delete(asset)
        asset.refresh_from_db()
        self.assertEqual(asset.status, File.Status.DELETED)
        self.assertIsNotNone(asset.deleted_at)
        self.assertTrue(File.objects.filter(id=asset.id).exists())

        # Hard delete
        file_service.delete(asset, hard=True)
        self.assertFalse(File.objects.filter(id=asset.id).exists())