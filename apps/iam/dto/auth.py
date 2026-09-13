"""
apps/iam/dto/auth.py — Domain DTOs for authentication services.
Uses Pydantic BaseModel for validation and serialization.
These objects never leak Django models outside the service layer.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from apps.iam.models import Session, User


class UserDTO(BaseModel):
    """Projection of a User for the service layer."""
    id: UUID
    email: str | None
    first_name: str | None
    last_name: str | None
    full_name: str
    is_superuser: bool

    @classmethod
    def from_model(cls, user: User) -> UserDTO:
        return cls(
            id=user.id,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            # Adapté selon votre modèle User (propriété ou méthode)
            full_name=user.full_name or f"{user.first_name or ''} {user.last_name or ''}".strip(),
            is_superuser=user.is_superuser,
        )


class SessionDTO(BaseModel):
    """Projection of a Session for the service layer."""
    id: UUID
    ip_address: str | None
    user_agent: str | None
    device_identifier: str | None
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime

    @classmethod
    def from_model(cls, session: Session) -> SessionDTO:
        return cls(
            id=session.id,
            ip_address=session.ip_address,
            user_agent=session.user_agent,
            device_identifier=session.device.device_identifier if session.device else None,
            created_at=session.created_at,
            last_activity_at=session.last_activity_at,
            expires_at=session.expires_at,
        )

    @classmethod
    def from_models(cls, sessions: list[Session]) -> list[SessionDTO]:
        """Required by `paginate_queryset` in apps/core/pagination.py."""
        return [cls.from_model(s) for s in sessions]


class LoginResultDTO(BaseModel):
    """Result of a successful login orchestration."""
    user: UserDTO
    session: SessionDTO
    access_token: str
    refresh_token: str