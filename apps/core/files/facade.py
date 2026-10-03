# apps/core/files/facade.py
"""
Façade publique du domaine des fichiers pour les autres applications BizCam.
Point d'entrée unique garantissant un couplage faible : aucun autre domaine
ne doit importer directement `FileService`, les modèles `File` ou le stockage.
"""

import logging

from apps.core.files.services import file_service

logger = logging.getLogger(__name__)


class FilesFacade:
    """
    Interface publique exposant statiquement les méthodes du service des fichiers.
    Usage : from apps.core.files.facade import files
    """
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