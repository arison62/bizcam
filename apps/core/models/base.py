# apps/core/models/__init__.py
"""
Modèles de base abstraits pour l'ensemble du projet BizCam.
"""

import uuid

from django.db import models


class BizcamBaseModel(models.Model):
    """Modèle standard : UUID PK, created_at indexé, et updated_at."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BizcamIdModel(models.Model):
    """Modèle sans horodatage : UUID PK uniquement (utile pour les référentiels)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class BizcamCreatedModel(models.Model):
    """Modèle d'historisation : UUID PK et created_at uniquement (objets immuables)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True