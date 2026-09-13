"""
apps/core/files/facade.py — Public API for all BizCam domains.

This is the only entry point other apps should use:

    from apps.core.files import files

    files.upload(...)
    files.attach(...)
    files.for_object(...)
    files.url(...)
    files.delete(...)

No other domain should import FileService, File models, or Django Storage
directly. This facade ensures a stable, decoupled interface.
"""

from apps.core.files.services import file_service


class FilesFacade:
    upload = staticmethod(file_service.upload)
    get = staticmethod(file_service.get)
    url = staticmethod(file_service.url)
    delete = staticmethod(file_service.delete)
    attach = staticmethod(file_service.attach)
    detach = staticmethod(file_service.detach)
    for_object = staticmethod(file_service.for_object)
    rendition_url = staticmethod(file_service.rendition_url)
    open_response = staticmethod(file_service.open_response)


files = FilesFacade()