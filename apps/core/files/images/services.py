"""
apps/core/files/images/services.py — Image processing and rendition generation.

SVG is explicitly excluded from SUPPORTED_IMAGES (risk of XSS/XXE).

Rendition modes:
- width-{W}: resize keeping ratio, width fixed.
- fit-{W}x{H}: resize keeping ratio, fits inside the box.
- fill-{W}x{H}: crop and resize to exact dimensions.
"""

import io
from typing import BinaryIO

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.core.files.exceptions import FileValidationError

SUPPORTED_IMAGES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})
MAX_RENDITION_DIMENSION = 4000


def read_dimensions(file_obj: BinaryIO) -> tuple[int, int]:
    """Extract width/height from an image file. Raises FileValidationError
    if the content is not a valid image."""
    file_obj.seek(0)
    try:
        with Image.open(file_obj) as image:
            return image.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise FileValidationError("Le fichier envoyé n'est pas une image valide.") from exc
    finally:
        file_obj.seek(0)


def validate_image(mime_type: str) -> None:
    if mime_type not in SUPPORTED_IMAGES:
        raise FileValidationError(
            f"Format d'image non pris en charge : {mime_type} "
            f"(autorisés : {', '.join(sorted(SUPPORTED_IMAGES))})."
        )


def make_rendition(
    file_obj: BinaryIO,
    mime_type: str,
    mode: str,
    width: int,
    height: int | None = None,
) -> tuple[ContentFile, str]:
    """
    Generate a rendition (thumbnail/derivative).

    Returns (ContentFile, extension). The extension should be used as the file
    suffix when saving the rendition.
    """
    # Validate parameters
    if mode in ("fit", "fill") and height is None:
        raise FileValidationError(f"Le mode « {mode} » nécessite une hauteur (ex: {mode}-200x200).")
    if width <= 0 or (height is not None and height <= 0):
        raise FileValidationError("Les dimensions de la rendition doivent être positives.")
    if width > MAX_RENDITION_DIMENSION or (height and height > MAX_RENDITION_DIMENSION):
        raise FileValidationError(f"Dimensions de rendition trop grandes (max {MAX_RENDITION_DIMENSION}px).")

    file_obj.seek(0)
    with Image.open(file_obj) as source:
        # Apply EXIF orientation
        source = ImageOps.exif_transpose(source)

        if mode == "width":
            ratio = width / source.width
            target = (width, max(1, round(source.height * ratio)))
            result = source.resize(target, Image.Resampling.LANCZOS)

        elif mode == "fit":
            result = source.copy()
            result.thumbnail((width, height), Image.Resampling.LANCZOS)

        elif mode == "fill":
            target_ratio = width / height
            source_ratio = source.width / source.height

            if source_ratio > target_ratio:
                crop_h = source.height
                crop_w = round(crop_h * target_ratio)
            else:
                crop_w = source.width
                crop_h = round(crop_w / target_ratio)

            left = (source.width - crop_w) // 2
            top = (source.height - crop_h) // 2
            cropped = source.crop((left, top, left + crop_w, top + crop_h))
            result = cropped.resize((width, height), Image.Resampling.LANCZOS)

        else:
            raise FileValidationError(f"Mode de rendition inconnu : {mode}")

        # Choose output format: JPEG for JPEG input, PNG for everything else
        save_format = "JPEG" if mime_type == "image/jpeg" else "PNG"
        extension = "jpg" if save_format == "JPEG" else "png"

        if save_format == "JPEG" and result.mode not in ("RGB", "L"):
            result = result.convert("RGB")

        output = io.BytesIO()
        result.save(
            output,
            format=save_format,
            quality=85 if save_format == "JPEG" else None,
        )
        return ContentFile(output.getvalue()), extension