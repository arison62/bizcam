# apps/core/api/meta.py
"""Fabrique unique des métadonnées de réponse (traçage)."""

from __future__ import annotations

from apps.core.api.schemas import MetaSchema
from apps.core.context import get_current_correlation_id


def build_meta() -> MetaSchema:
    """Construit `MetaSchema` avec l'ID de corrélation courant (None hors requête)."""
    correlation_id = get_current_correlation_id()
    return MetaSchema(request_id=str(correlation_id) if correlation_id else None)
