# apps/core/models/__init__.py
"""
Point d'entrée des modèles de l'application Core.
Django lit ce fichier pour générer les migrations de l'app `core`.
"""

# 1. Les modèles de base (abstraits, pas de tables créées, mais utiles à exposer)
from apps.core.models.base import BizcamBaseModel, BizcamIdModel, BizcamCreatedModel

# 2. Sous-domaine : Fichiers
from apps.core.files.models import File, FileAttachment

# 3. Sous-domaine : Événements & Outbox
from apps.core.events.models import OutboxMessage, ProcessedMessage

# 4. Sous-domaine : Audit & Sécurité
# (À décommenter quand vous aurez créé apps.core.audit.models)
# from apps.core.audit.models import AuditLog, SecurityEvent

__all__ = [
    # Base
    "BizcamBaseModel",
    "BizcamIdModel",
    "BizcamCreatedModel",
    
    # Files
    "File",
    "FileAttachment",
    
    # Events
    "OutboxMessage",
    "ProcessedMessage",
    
    # Audit
    # "AuditLog",
    # "SecurityEvent",
]