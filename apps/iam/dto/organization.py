# apps/iam/dto/organization.py
"""
DTOs Pydantic dédiés aux Organisations (Tenants racines et sous-organisations hiérarchiques).
Aucun attribut de type `dict` : les paramètres `settings` utilisent `OrganizationSettingsDTO`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import ConfigDict, Field

from apps.core.dtos import BaseDTO
from apps.iam.models.organization import Organization


class OrganizationSettingsDTO(BaseDTO):
    """Paramètres typés stockés dans `Organization.settings` (JSONB)."""

    model_config = ConfigDict(extra="allow")

    invoice_prefix: str = "INV"
    sale_prefix: str = "SAL"
    quote_prefix: str = "QUO"
    allow_negative_stock: bool = False
    require_expense_approval: bool = True
    expense_approval_threshold: int = 50_000
    tax_included_by_default: bool = True


class OrganizationDTO(BaseDTO):
    """DTO canonique représentant une `Organization`."""

    id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    root_id: uuid.UUID
    kind: Organization.Kind
    name: str
    code: Optional[str] = None
    country: Optional[str] = None
    currency: str
    timezone: str
    settings: OrganizationSettingsDTO = Field(default_factory=OrganizationSettingsDTO)
    status: Organization.Status
    is_active: bool
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, instance: Optional[Organization]) -> Optional["OrganizationDTO"]:
        if instance is None:
            return None
        raw_settings = instance.settings if isinstance(instance.settings, dict) else {}
        return cls(
            id=instance.id,
            parent_id=instance.parent_id, # type: ignore
            root_id=instance.root_id, # type: ignore
            kind=instance.kind, # type: ignore
            name=instance.name,
            code=instance.code,
            country=instance.country,
            currency=instance.currency,
            timezone=instance.timezone,
            settings=OrganizationSettingsDTO.model_validate(raw_settings),
            status=instance.status, # type: ignore
            is_active=instance.is_active,
            created_by_id=instance.created_by_id, # type: ignore
            created_at=instance.created_at,
            updated_at=instance.updated_at,
        )


class CreateSubOrganizationDTO(BaseDTO):
    """
    Entrée pour créer une sous-organisation (Agence, Boutique, Entrepôt...).
    Si `parent_id` est omis, utilise l'organisation courante du contexte (`context.py`) comme parent.
    """

    parent_id: Optional[uuid.UUID] = None
    name: str = Field(min_length=2, max_length=255)
    kind: Organization.Kind
    code: Optional[str] = Field(default=None, max_length=100)

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class UpdateOrganizationDTO(BaseDTO):
    """Entrée pour mettre à jour les informations et paramètres d'une organisation."""

    organization_id: Optional[uuid.UUID] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    code: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    timezone: Optional[str] = Field(default=None, max_length=50)
    settings: Optional[OrganizationSettingsDTO] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
