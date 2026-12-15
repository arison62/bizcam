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


class InviteMemberDTO(BaseDTO):
    """Entrée pour inviter un utilisateur existant dans l'organisation courante ou cible."""

    user_id: uuid.UUID
    organization_id: Optional[uuid.UUID] = None
    role_ids: List[uuid.UUID] = Field(min_length=1)
    propagate: bool = True
    expires_at: Optional[datetime] = None

    ip_address: Optional[str] = None
    user_agent: Optional[str] = None