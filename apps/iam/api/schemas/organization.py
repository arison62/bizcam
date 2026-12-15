# apps/iam/api/schemas/organization.py
"""
Schémas Django Ninja dédiés aux organisations (§5.4 de la spécification) :
- `OrganizationSettings` : paramètres typés de l'organisation.
- `OrganizationOut` : représentation complète d'une organisation (`status` local + `is_active` effectif).
- `CreateRootOrganizationIn` : création d'un nouveau tenant racine (O1).
- `CreateChildOrganizationIn` : création d'une sous-organisation enfant (O2).
- `UpdateOrganizationIn` : mise à jour partielle d'une organisation (O4).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from ninja import Field, Schema
from pydantic import BaseModel, ConfigDict

from apps.iam.models.organization import Organization


class OrganizationSettings(BaseModel):
    """Paramètres métier typés d'une organisation (§5.4)."""

    model_config = ConfigDict(extra="allow")

    invoice_prefix: str = "INV"
    sale_prefix: str = "SAL"
    quote_prefix: str = "QUO"
    allow_negative_stock: bool = False
    require_expense_approval: bool = True
    expense_approval_threshold: int = 50_000
    tax_included_by_default: bool = True


class OrganizationOut(Schema):
    """Représentation de sortie d'une organisation (M3–M5, O1–O7, RegisterOut)."""

    id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    root_id: uuid.UUID
    kind: Organization.Kind
    name: str
    code: Optional[str] = None
    country: Optional[str] = None
    currency: str
    timezone: str
    settings: OrganizationSettings
    status: Organization.Status
    is_active: bool
    is_effectively_active: bool = Field(validation_alias="is_active")
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime


class CreateRootOrganizationIn(Schema):
    """Payload de création d'une organisation racine / nouveau tenant (O1 — `POST /organizations`)."""

    name: str = Field(min_length=2, max_length=255)
    kind: Organization.Kind = Organization.Kind.ROOT
    code: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    currency: str = Field(default="XAF", min_length=3, max_length=3)
    timezone: str = Field(default="Africa/Douala", max_length=50)
    settings: Optional[OrganizationSettings] = None


class CreateChildOrganizationIn(Schema):
    """Payload de création d'une sous-organisation enfant (O2 — `POST /organizations/{id}/children`)."""

    name: str = Field(min_length=2, max_length=255)
    kind: Organization.Kind
    code: Optional[str] = Field(default=None, max_length=100)


class UpdateOrganizationIn(Schema):
    """Payload de mise à jour partielle d'une organisation (O4 — `PATCH /organizations/{id}`)."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    code: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    timezone: Optional[str] = Field(default=None, max_length=50)
    settings: Optional[OrganizationSettings] = None


__all__ = [
    "CreateChildOrganizationIn",
    "CreateRootOrganizationIn",
    "OrganizationOut",
    "OrganizationSettings",
    "UpdateOrganizationIn",
]