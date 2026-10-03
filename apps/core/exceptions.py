# apps/core/exceptions.py
"""
Exceptions métier de l'application BizCam.
Agnostiques du transport (API, vues, CLI, tâches asynchrones).
Le mapping vers les statuts HTTP est géré exclusivement à la frontière de l'API.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


class BusinessError(Exception):
    """
    Erreur générique indiquant la violation d'une règle métier.
    Par défaut, correspond à une requête syntaxiquement valide mais sémantiquement refusée (422).
    """

    default_message = "Une règle métier a été violée."
    default_code = "business_error"
    http_status = 422

    def __init__(self, message: Optional[str] = None, *, details: Optional[dict[str, Any]] = None):
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)


class NotFoundError(BusinessError):
    """
    Ressource introuvable ou hors du périmètre autorisé de l'utilisateur.
    (Ne différencie pas "n'existe pas" de "hors périmètre" pour des raisons de sécurité).
    """

    default_message = "Ressource introuvable."
    default_code = "not_found"
    http_status = 404


class PermissionDeniedError(BusinessError):
    """L'utilisateur ne possède pas la permission requise ou le périmètre d'objet adéquat."""

    default_message = "Action non autorisée."
    default_code = "forbidden"
    http_status = 403


class ConflictError(BusinessError):
    """Conflit d'état concurrent : double validation, échec de verrou optimiste, violation d'idempotence."""

    default_message = "Conflit d'état détecté."
    default_code = "conflict"
    http_status = 409


class ValidationError(BusinessError):
    """
    Données sémantiquement invalides selon les règles métier.
    (À importer sous l'alias `BusinessValidationError` pour éviter les collisions avec Pydantic/Ninja).
    """

    default_message = "Données invalides."
    default_code = "validation_error"
    http_status = 400


class QuotaExceededError(BusinessError):
    """
    Limite du plan d'abonnement SaaS atteinte (produits, membres, etc.).
    Le statut 402 permet au frontend de proposer une mise à niveau (upgrade).
    """

    default_message = "Quota de votre offre dépassé."
    default_code = "quota_exceeded"
    http_status = 402