"""
apps/core/files/security/mime.py — MIME detection from file content.

``python-magic``/libmagic is preferred. The filename extension is only used
as a degraded fallback when libmagic is unavailable.
"""

import logging
import mimetypes
from typing import BinaryIO

logger = logging.getLogger(__name__)

try:
    import magic  # type: ignore
except ImportError:
    magic = None


def detect_mime_type(file_obj: BinaryIO, filename: str) -> str:
    """Detect MIME type from content rather than trusting client metadata."""
    file_obj.seek(0)

    if magic is not None:
        head = file_obj.read(4096)
        file_obj.seek(0)
        return magic.from_buffer(head, mime=True)

    logger.warning(
        "python-magic/libmagic not available: falling back to filename "
        "extension for %r.",
        filename,
    )
    guessed, _ = mimetypes.guess_type(filename)
    file_obj.seek(0)
    return guessed or "application/octet-stream"
