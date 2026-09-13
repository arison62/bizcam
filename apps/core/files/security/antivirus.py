"""
apps/core/files/security/antivirus.py — Synchronous ClamAV scanning.

The public adapter API intentionally remains unchanged:
    ClamdVirusScanner.__init__(socket, path, host, port, timeout)
    ClamdVirusScanner.scan(file_obj)
    get_scanner()
    scan(file_obj)

The implementation uses ``clamdpy`` instead of the abandoned ``clamd``
package. ``clamdpy`` speaks the ClamAV clamd protocol and supports both
UNIX and TCP sockets.
"""

import logging
from typing import BinaryIO

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from apps.core.files.exceptions import AntivirusUnavailableError, VirusDetectedError

logger = logging.getLogger(__name__)


class NullVirusScanner:
    """No-op scanner, allowed only in development (DEBUG=True)."""

    def scan(self, file_obj: BinaryIO) -> None:
        logger.warning(
            "NullVirusScanner active: no actual virus scan performed. "
            "Must never be used in production."
        )


class ClamdVirusScanner:
    """ClamAV scanner through the maintained ``clamdpy`` client."""

    def __init__(
        self,
        socket: str = "unix",
        path: str = "/var/run/clamav/clamd.ctl",
        host: str = "127.0.0.1",
        port: int = 3310,
        timeout: float = 30,
    ):
        try:
            import clamdpy
            from clamdpy.exceptions import (
                BufferTooLongError,
                ClamdException,
                ConnectionError as ClamdConnectionError,
            )
        except ImportError as exc:
            raise ImproperlyConfigured(
                "clamdpy is required for ClamdVirusScanner. "
                "Install it with: pip install clamdpy"
            ) from exc

        self.clamdpy = clamdpy
        self._ClamdException = ClamdException
        self._ClamdConnectionError = ClamdConnectionError
        self._BufferTooLongError = BufferTooLongError

        if socket == "unix":
            self.client = clamdpy.ClamdUnixSocket(
                path=path,
                timeout=timeout,
            )
        elif socket == "network":
            self.client = clamdpy.ClamdNetworkSocket(
                host=host,
                port=port,
                timeout=timeout,
            )
        else:
            raise ImproperlyConfigured(f"Unknown ClamAV socket type: {socket}")

    def scan(self, file_obj: BinaryIO) -> None:
        file_obj.seek(0)
        try:
            result = self.client.instream(file_obj)
        except (self._ClamdConnectionError, self._BufferTooLongError) as exc:
            raise AntivirusUnavailableError(
                "Antivirus service unreachable or unable to scan the file — "
                "upload refused for security."
            ) from exc
        except self._ClamdException as exc:
            raise AntivirusUnavailableError(
                "Antivirus scan failed — upload refused for security."
            ) from exc
        except (OSError, TimeoutError) as exc:
            raise AntivirusUnavailableError(
                "Antivirus service unreachable — upload refused for security."
            ) from exc
        finally:
            file_obj.seek(0)

        # clamdpy returns a ScanResult NamedTuple for INSTREAM.
        status = getattr(result, "status", None)
        reason = getattr(result, "reason", None)

        if status == "FOUND":
            logger.warning("Infected file rejected (signature=%s).", reason)
            raise VirusDetectedError(
                "File rejected: potentially dangerous content."
            )

        if status != "OK":
            logger.error(
                "Unexpected antivirus result from ClamAV: status=%r reason=%r",
                status,
                reason,
            )
            raise AntivirusUnavailableError(
                "Antivirus returned an invalid scan result — "
                "upload refused for security."
            )


def get_scanner():
    """Resolve and instantiate the scanner configured in BIZCAM_FILE_ANTIVIRUS."""
    config = getattr(settings, "BIZCAM_FILE_ANTIVIRUS", None)

    if not config:
        if settings.DEBUG:
            logger.warning(
                "BIZCAM_FILE_ANTIVIRUS not configured: using NullVirusScanner "
                "(DEBUG=True). Configure a real scanner before production."
            )
            return NullVirusScanner()
        raise ImproperlyConfigured(
            "BIZCAM_FILE_ANTIVIRUS must be configured in production (DEBUG=False)."
        )

    backend_path = config["BACKEND"]
    if backend_path.endswith("NullVirusScanner") and not settings.DEBUG:
        raise ImproperlyConfigured("NullVirusScanner cannot be used in production.")

    scanner_cls = import_string(backend_path)
    return scanner_cls(**config.get("OPTIONS", {}))


def scan(file_obj: BinaryIO) -> None:
    """Entry point: scan the file and raise if infected or unavailable."""
    get_scanner().scan(file_obj)
