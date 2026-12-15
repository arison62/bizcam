# apps/iam/models/organization.py
"""Modèle d'organisation (tenant racine ou sous-organisation hiérarchique)."""

from __future__ import annotations

import logging

import pgtrigger
from django.db import models
from django.db.models import Q

from apps.core.models import BizcamBaseModel
from apps.iam.models.user import User

logger = logging.getLogger(__name__)

_IMMUTABLE_FIELDS = ("parent_id", "root_id")


class Organization(BizcamBaseModel):
    """
    Entité organisationnelle (tenant racine ou sous-organisation hiérarchique).

    Invariants :
    - `status` (ACTIVE / SUSPENDED / ARCHIVED) est la SEULE source de vérité locale.
      C'est le seul champ d'état modifié par l'applicatif, et uniquement sur
      l'organisation cible (jamais en cascade).
    - `is_active` est une valeur CALCULÉE par le trigger PostgreSQL
      `trg_organizations_recompute_is_active` :
          is_active == (status == 'ACTIVE')
                       ET tous les ancêtres ont status == 'ACTIVE'
    - `is_active` ne doit JAMAIS être écrit par l'applicatif (.save(), .update()).
      Le trigger ignore toute écriture directe et le recalcule depuis `status`.
    - Désactiver un parent (status=SUSPENDED sur ce parent) rend tous ses descendants
      effectivement inactifs SANS modifier leur `status` local. Réactiver le parent
      restaure l'état effectif antérieur des descendants.
    - `parent_id` et `root_id` sont immuables après création.
    """

    class Kind(models.TextChoices):
        ROOT = "ROOT", "Racine"
        SUBSIDIARY = "SUBSIDIARY", "Filiale"
        AGENCY = "AGENCY", "Agence"
        STORE = "STORE", "Boutique"
        DEPARTMENT = "DEPARTMENT", "Département"
        SERVICE = "SERVICE", "Service"
        OFFICE = "OFFICE", "Bureau"
        SITE = "SITE", "Site"
        WAREHOUSE = "WAREHOUSE", "Entrepôt"
        OTHER = "OTHER", "Autre"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspendue"
        ARCHIVED = "ARCHIVED", "Archivée"

    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="children",
        db_column="parent_id",
    )
    root = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        related_name="tenant_organizations",
        db_column="root_id",
    )
    kind = models.CharField(max_length=50, choices=Kind.choices)
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=100, null=True, blank=True)
    country = models.CharField(max_length=100, null=True, blank=True)
    currency = models.CharField(max_length=3, default="XAF")
    timezone = models.CharField(max_length=50, default="Africa/Douala")
    settings = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.ACTIVE,
        help_text="État local (source de vérité). "
                  "Seul champ d'état écrit par l'applicatif.",
    )
    is_active = models.BooleanField(
        default=True,
        editable=False,
        help_text="Valeur calculée (status=ACTIVE ET tous ancêtres ACTIVE). "
                  "Maintenue par trigger. Ne pas écrire.",
    )
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        db_column="created_by",
    )

    class Meta:
        db_table = "organizations"
        app_label = "iam"
        constraints = [
            models.UniqueConstraint(
                fields=["root", "code"],
                condition=Q(code__isnull=False),
                name="uq_organizations_root_code",
            ),
        ]
        indexes = [
            models.Index(fields=["parent"], name="idx_organizations_parent"),
            models.Index(fields=["root"], name="idx_organizations_root"),
            models.Index(fields=["root", "status"], name="idx_organizations_root_status"),
        ]
        triggers = [
            pgtrigger.Trigger(
                name="recompute_is_active",
                when=pgtrigger.After,
                # UpdateOf("status") : le trigger ne se déclenche JAMAIS sur is_active.
                operation=pgtrigger.Insert | pgtrigger.UpdateOf("status"),
                declare=[("affected_id", "uuid")],
                func="""
                    IF TG_OP = 'INSERT' THEN
                        affected_id := NEW.id;
                    ELSIF TG_OP = 'UPDATE' AND OLD.status IS DISTINCT FROM NEW.status THEN
                        affected_id := NEW.id;
                    ELSE
                        RETURN NEW;
                    END IF;

                    WITH RECURSIVE
                    subtree AS (
                        SELECT id FROM organizations WHERE id = affected_id
                        UNION ALL
                        SELECT o.id FROM organizations o JOIN subtree s ON o.parent_id = s.id
                    ),
                    effective AS (
                        SELECT o.id,
                               NOT EXISTS (
                                   WITH RECURSIVE ancestors AS (
                                       SELECT id, parent_id, status
                                       FROM organizations WHERE id = o.id
                                       UNION ALL
                                       SELECT a.id, a.parent_id, a.status
                                       FROM organizations a
                                       JOIN ancestors anc ON a.id = anc.parent_id
                                   )
                                   SELECT 1 FROM ancestors WHERE status <> 'ACTIVE'
                               ) AS all_active
                        FROM organizations o WHERE o.id IN (SELECT id FROM subtree)
                    )
                    UPDATE organizations
                    SET is_active = effective.all_active
                    FROM effective
                    WHERE organizations.id = effective.id
                      AND organizations.is_active IS DISTINCT FROM effective.all_active;
                    RETURN NEW;
                """,
            ),
        ]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._loaded = {f: getattr(self, f) for f in _IMMUTABLE_FIELDS}

    def save(self, *args, **kwargs):
        """Garantit l'immuabilité de la hiérarchie après création."""
        if not self._state.adding:
            for field_name in _IMMUTABLE_FIELDS:
                if getattr(self, field_name) != self._loaded[field_name]:
                    label = field_name.removesuffix("_id")
                    raise ValueError(
                        f"Organization.{label} est immuable après création. "
                        "Le déplacement d'une organisation n'est pas autorisé."
                    )
        super().save(*args, **kwargs)
        self._loaded = {f: getattr(self, f) for f in _IMMUTABLE_FIELDS}

    def __str__(self) -> str:
        return self.name

    @property
    def is_root(self) -> bool:
        return self.parent_id is None