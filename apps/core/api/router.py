# apps/core/api/router.py
"""
Routeur de base personnalisé pour Django Ninja.
Injecte automatiquement les schémas d'erreurs (4XX, 5XX) dans la documentation OpenAPI
pour chaque point de terminaison déclarant une réponse de succès.
"""

from __future__ import annotations

import logging
from typing import Any

from ninja import Router
from ninja.constants import NOT_SET
from ninja.responses import codes_4xx, codes_5xx

from apps.core.api.schemas import ErrorResponse

logger = logging.getLogger(__name__)


class BizcamAPIBaseRouter(Router):
    """
    Routeur appliquant automatiquement la documentation des erreurs.
    - Si la réponse est une classe simple, elle devient `{200: schema, 4XX: Error, 5XX: Error}`.
    - Si c'est un dictionnaire, les 4XX/5XX sont complétés s'ils sont manquants.
    """

    def add_api_operation(
        self,
        path: str,
        methods: list[str],
        view_func,
        *,
        response: Any = NOT_SET,
        **kwargs: Any,
    ) -> None:
        if response is NOT_SET or response is None:
            pass  # Aucun schéma déclaré : on respecte ce choix

        elif isinstance(response, dict):
            response.setdefault(codes_4xx, ErrorResponse)
            response.setdefault(codes_5xx, ErrorResponse)

        elif isinstance(response, type):
            response = {
                200: response,
                codes_4xx: ErrorResponse,
                codes_5xx: ErrorResponse,
            }

        super().add_api_operation(path, methods, view_func, response=response, **kwargs)