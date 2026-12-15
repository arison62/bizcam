# apps/iam/dto/membership.py
"""
DTOs Pydantic dédiés à l'appartenance d'un utilisateur à un tenant (`Membership`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import Field

from apps.core.dtos import BaseDTO
from apps.iam.models.membership import Membership


class MembershipDTO(BaseDTO):
    """DTO canonique représentant une `Membership`."""

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    status: Membership.Status
    invited_at: datetime
    activated_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


from apps.iam.dto.user import UserDTO  # noqa: E402


class MemberDTO(MembershipDTO):
    """Membre d'organisation enrichi avec le détail de l'utilisateur (MB1 — T4)."""

    user: UserDTO


class InviteMemberDTO(BaseDTO):
    """
    Entrée pour inviter un utilisateur existant par `identifier` (email ou téléphone)
    dans l'organisation courante ou cible (MB3 — T5, T13).
    """

    identifier: str = Field(min_length=3, max_length=255)
    organization_id: Optional[uuid.UUID] = None
    role_ids: List[uuid.UUID] = Field(min_length=1)
    propagate: bool = False
    expires_at: Optional[datetime] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None