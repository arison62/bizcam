"""
Parcours de la hiérarchie des organisations.

Utilise des requêtes récursives (CTE) pour résoudre les lignées parentales 
et la descendance des organisations.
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
    join_condition = _JOIN_CONDITION[direction]
    query = f"""
        WITH RECURSIVE chain AS (
            SELECT id, parent_id, 0 AS steps
            FROM organizations
            WHERE id = %s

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
        return [row[0] for row in cursor.fetchall()]


def lineage_of(organization_id: uuid.UUID) -> list[uuid.UUID]:
    """
    Retourne la liste des ancêtres `[racine, ..., organization_id]` de haut en bas,
    en incluant l'organisation cible elle-même.
    """
    ids = _walk(organization_id, direction="up")
    return list(reversed(ids))


def descendants_of(organization_id: uuid.UUID) -> list[uuid.UUID]:
    """
    Retourne l'ensemble du sous-arbre en partant de `organization_id` (inclus).
    Utile pour appliquer des filtres transversaux sur une agence et ses sous-entités.
    """
    return _walk(organization_id, direction="down")