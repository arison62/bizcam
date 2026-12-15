# apps/iam/services/hierarchy.py
"""
Parcours structurel de la hiérarchie des organisations.
"""

from __future__ import annotations

import uuid
from typing import Literal

from django.db import connection

# Limite de profondeur pour bloquer les cycles infinis éventuels en base de données.
_MAX_DEPTH = 20

_JOIN_CONDITION: dict[str, str] = {
    "up": "o.id = c.parent_id",      # Remonte : trouve le parent
    "down": "o.parent_id = c.id",    # Descend : trouve les enfants
}


def _walk(organization_id: uuid.UUID, *, direction: Literal["up", "down"]) -> list[uuid.UUID]:
    """
    Exécute la CTE récursive de parcours structurel.
    Ne filtre sur aucun état : retourne le sous-graphe complet (actifs, suspendus, archivés).
    Normalise chaque identifiant en `uuid.UUID` (compatibilité PostgreSQL et SQLite).
    """
    join_condition = _JOIN_CONDITION[direction]
    query = f"""
        WITH RECURSIVE chain AS (
            SELECT o.id, o.parent_id, 0 AS steps
            FROM organizations o
            WHERE o.id = %s

            UNION ALL

            SELECT o.id, o.parent_id, c.steps + 1
            FROM organizations o
            JOIN chain c ON {join_condition}
            WHERE c.steps < %s
        )
        SELECT id FROM chain
    """
    with connection.cursor() as cursor:
        cursor.execute(query, [organization_id, _MAX_DEPTH])
        return [
            row[0] if isinstance(row[0], uuid.UUID) else uuid.UUID(str(row[0]))
            for row in cursor.fetchall()
        ]


def lineage_of(organization_id: uuid.UUID) -> list[uuid.UUID]:
    """Remonte le graphe et retourne `[racine, ..., parent, organization_id]`."""
    return list(reversed(_walk(organization_id, direction="up")))


def ancestors_of(organization_id: uuid.UUID) -> list[uuid.UUID]:
    """Remonte le graphe et retourne les ancêtres stricts `[racine, ..., parent]`."""
    return list(reversed(_walk(organization_id, direction="up")[1:]))


def descendants_of(organization_id: uuid.UUID) -> list[uuid.UUID]:
    """Descend le graphe et retourne le sous-arbre complet en partant de `organization_id` (incluse)."""
    return _walk(organization_id, direction="down")