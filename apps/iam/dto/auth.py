"""
DTOs Pydantic dédiés à l'authentification, aux sessions (`DjangoSessionMeta`)
et aux appareils (`Device`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional, overload

from apps.core.dtos import BaseDTO
from apps.iam.models.session import Device, DjangoSessionMeta
from apps.iam.models.user import User


class AuthUserDTO(BaseDTO):
    """Représentation légère de l'utilisateur authentifié retournée lors du login."""

    id: uuid.UUID
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    full_name: str
    is_superuser: bool

    @overload
    @classmethod
    def from_model(cls, instance: User) -> AuthUserDTO: ...

    @overload
    @classmethod
    def from_model(cls, instance: None) -> None: ...

    @classmethod
    def from_model(cls, instance: Any) -> Optional["AuthUserDTO"]:
        if instance is None:
            return None
        full_name = getattr(instance, "full_name", None)
        if not full_name:
            full_name = f"{instance.first_name or ''} {instance.last_name or ''}".strip() or (
                instance.email or str(instance.id)
            )
        return cls(
            id=instance.id,
            email=instance.email,
            first_name=instance.first_name,
            last_name=instance.last_name,
            full_name=full_name,
            is_superuser=bool(getattr(instance, "is_superuser", False)),
        )


# Alias de rétrocompatibilité
UserDTO = AuthUserDTO


class SessionDTO(BaseDTO):
    """DTO canonique représentant une session active (`DjangoSessionMeta`)."""

    id: uuid.UUID
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    device_identifier: Optional[str] = None
    platform: Optional[str] = None
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime

    @overload
    @classmethod
    def from_model(cls, instance: DjangoSessionMeta) -> SessionDTO: ...

    @overload
    @classmethod
    def from_model(cls, instance: None) -> None: ...

    @classmethod
    def from_model(cls, instance: Any) -> Optional["SessionDTO"]:
        if instance is None:
            return None
        device = getattr(instance, "device", None)
        raw_id = getattr(instance, "id", None) or getattr(instance, "session_key", None)
        return cls(
            id=uuid.UUID(str(raw_id)),
            ip_address=str(instance.ip_address) if instance.ip_address else None,
            user_agent=instance.user_agent,
            device_identifier=(
                getattr(instance, "device_identifier", None)
                or (device.device_identifier if device else None)
            ),
            platform=getattr(instance, "platform", None) or (device.platform if device else None),
            created_at=instance.created_at,
            last_activity_at=instance.last_activity_at,
            expires_at=instance.expires_at,
        )


class DeviceDTO(BaseDTO):
    """DTO canonique représentant un périphérique enregistré (`Device`)."""

    id: uuid.UUID
    user_id: uuid.UUID
    device_identifier: str
    platform: Optional[str] = None
    last_seen_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime
    active_sessions: int = 0

    @classmethod
    def from_model(cls, instance: Optional[Device]) -> Optional["DeviceDTO"]:
        if instance is None:
            return None
        return cls(
            id=instance.id,
            user_id=instance.user_id,
            device_identifier=instance.device_identifier,
            platform=instance.platform,
            last_seen_at=instance.last_seen_at,
            revoked_at=instance.revoked_at,
            created_at=instance.created_at,
            active_sessions=int(getattr(instance, "active_sessions", 0)),
        )


class LoginResultDTO(BaseDTO):
    """Sortie typée de `AuthService.login`."""

    user: AuthUserDTO
    session: SessionDTO
    access_token: str
    refresh_token: str
