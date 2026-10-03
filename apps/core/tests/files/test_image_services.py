# apps/core/tests/files/test_image_services.py
import io

from django.test import SimpleTestCase
from PIL import Image

from apps.core.files.exceptions import FileValidationError
from apps.core.files.images.services import (
    make_rendition,
    read_dimensions,
    validate_image,
)


class ImageServiceTests(SimpleTestCase):
    def _create_dummy_image(self, width=100, height=100, img_format="PNG", mode="RGB"):
        """Fonction utilitaire pour générer une image en mémoire sans toucher au disque."""
        img = Image.new(mode, (width, height), color="blue")
        output = io.BytesIO()
        img.save(output, format=img_format)
        output.seek(0)
        return output

    # --- Tests : read_dimensions ---

    def test_read_dimensions_success(self):
        """Doit extraire la bonne taille et remettre le curseur du fichier à 0."""
        img_file = self._create_dummy_image(800, 600)
        
        # On lit un peu le fichier pour s'assurer que read_dimensions gère le seek(0)
        img_file.read(10) 
        
        dimensions = read_dimensions(img_file)
        self.assertEqual(dimensions, (800, 600))
        self.assertEqual(img_file.tell(), 0)  # Le curseur a bien été remis au début

    def test_read_dimensions_fails_on_invalid_file(self):
        """Doit rejeter un fichier qui n'est pas une image."""
        fake_file = io.BytesIO(b"Ceci n'est pas une image")
        with self.assertRaisesMessage(FileValidationError, "pas une image valide"):
            read_dimensions(fake_file)

    # --- Tests : validate_image ---

    def test_validate_image_success(self):
        """Les types MIME autorisés passent silencieusement."""
        validate_image("image/jpeg")
        validate_image("image/webp")

    def test_validate_image_fails_on_unsupported_type(self):
        """Les types MIME non autorisés lèvent une exception."""
        with self.assertRaisesMessage(FileValidationError, "Format d'image non pris en charge"):
            validate_image("image/bmp")

    # --- Tests : make_rendition ---

    def test_make_rendition_width_mode(self):
        """Mode 'width' : redimensionne en conservant le ratio d'aspect."""
        img_file = self._create_dummy_image(1000, 500, img_format="JPEG")  # Ratio 2:1
        
        content, ext = make_rendition(img_file, mime_type="image/jpeg", mode="width", width=500)
        
        self.assertEqual(ext, "jpg")
        result_img = Image.open(content)
        self.assertEqual(result_img.size, (500, 250))

    def test_make_rendition_fit_mode(self):
        """Mode 'fit' : inscrit l'image dans la boîte sans la déformer ni la couper."""
        img_file = self._create_dummy_image(1000, 500, img_format="PNG")
        
        content, ext = make_rendition(img_file, mime_type="image/png", mode="fit", width=400, height=400)
        
        self.assertEqual(ext, "png")
        result_img = Image.open(content)
        # Ratio conservé, le côté le plus long touche le bord (400)
        self.assertEqual(result_img.size, (400, 200))

    def test_make_rendition_fill_mode(self):
        """Mode 'fill' : recadre (crop) puis redimensionne pour remplir exactement la boîte."""
        img_file = self._create_dummy_image(1000, 500, img_format="PNG")
        
        content, ext = make_rendition(img_file, mime_type="image/png", mode="fill", width=200, height=200)
        
        result_img = Image.open(content)
        self.assertEqual(result_img.size, (200, 200))

    def test_make_rendition_converts_rgba_to_rgb_for_jpeg(self):
        """Un PNG transparent converti en JPEG doit perdre sa couche alpha (RGB)."""
        img_file = self._create_dummy_image(100, 100, img_format="PNG", mode="RGBA")
        
        content, ext = make_rendition(img_file, mime_type="image/jpeg", mode="width", width=50)
        
        self.assertEqual(ext, "jpg")
        result_img = Image.open(content)
        self.assertEqual(result_img.mode, "RGB")

    def test_make_rendition_validation_errors(self):
        """Vérifie tous les gardes-fous de la fonction de rendition."""
        img_file = self._create_dummy_image()

        # 1. Mode fit ou fill sans hauteur
        with self.assertRaisesMessage(FileValidationError, "nécessite une hauteur"):
            make_rendition(img_file, "image/png", mode="fit", width=200)

        # 2. Dimensions négatives ou nulles
        with self.assertRaisesMessage(FileValidationError, "doivent être positives"):
            make_rendition(img_file, "image/png", mode="width", width=0)

        # 3. Dimensions trop grandes (Protection mémoire)
        with self.assertRaisesMessage(FileValidationError, "Dimensions trop grandes"):
            make_rendition(img_file, "image/png", mode="width", width=5000)

        # 4. Mode inconnu
        with self.assertRaisesMessage(FileValidationError, "Mode de rendition inconnu"):
            make_rendition(img_file, "image/png", mode="magic", width=100)