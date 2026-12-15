# apps/iam/services/authentification.py
"""
Service d'orchestration de l'authentification, des sessions (`django.contrib.sessions` + `DjangoSessionMeta`)
et des appareils (`Device`).
- Exige un en-tête `X-Device-Id` (UUID valide) au login (`BusinessValidationError` 422 sinon).
- Rejette les appareils révoqués (`AuthenticationError` 401).
- Valide le renouvellement en 1 seul `store.load()` (`verify_session_for_refresh`).
- Expose `list_devices` (paginé) et `revoke_device_by_id`.
"""

from __future__ import annotations

import uuid
from typing import Optional

from django.contrib.auth import authenticate
from django.db import transaction
from django.http import Http404
from ninja.errors import AuthenticationError, AuthorizationError

from apps.core.audit.services import audit_service
from apps.core.context import set_current_organization_id
from apps.core.dtos import PaginatedResult
from apps.core.exceptions import NotFoundError, ValidationError as BusinessValidationError
from apps.core.pagination import paginate_queryset
from apps.iam.auth import device as device_service
from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_refresh, generate_token_pair
from apps.iam.dto.auth import AuthUserDTO, DeviceDTO, LoginResultDTO, SessionDTO, UserDTO
from apps.iam.models import User
from apps.iam.models.session import Device
from apps.iam.services.organization import OrganizationService


class AuthService:
    def __init__(self, org_service: OrganizationService | None = None) -> None:
        self._org_service = org_service or OrganizationService()

    def login(
        self,
        *,
        identifier: str,
        password: str,
        request=None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        device_identifier: str | None = None,
        platform: str | None = None,
    ) -> LoginResultDTO:
        # 1. Validation stricte de l'en-tête X-Device-Id (UUID obligatoire -> HTTP 422 sinon)
        if not device_identifier or not device_identifier.strip():
            raise BusinessValidationError(
                "L'en-tête X-Device-Id est obligatoire.",
                details={"X-Device-Id": ["Cet en-tête est requis (UUID)."]},
            )
        try:
            normalized_device_id = str(uuid.UUID(device_identifier.strip()))
        except ValueError as exc:
            raise BusinessValidationError(
                "L'en-tête X-Device-Id doit être un UUID valide.",
                details={"X-Device-Id": ["Format UUID invalide."]},
            ) from exc

        # 2. Authentification des identifiants
        user = authenticate(request=request, username=identifier, password=password)
        if not isinstance(user, User):
            raise AuthenticationError(message="Identifiants invalides.")
        if not user.is_active:
            raise AuthenticationError(message="Compte désactivé.")

        with transaction.atomic():
            device = device_service.resolve_device(
                user_id=user.id,
                device_identifier=normalized_device_id,
                platform=platform,
                user_agent_str=user_agent,
            )
            if device.is_revoked:
                raise AuthenticationError(message="Cet appareil a été révoqué.")

            session_id = uuid.uuid4()
            access, refresh = generate_token_pair(user, session_id)

            meta = session_lifecycle.create_session(
                user=user,
                refresh_token=refresh,
                device=device,
                ip_address=ip_address,
                user_agent=user_agent,
                session_id=session_id,
            )

            user.last_login = meta.last_activity_at
            user.save(update_fields=["last_login"])

            audit_service.log_security_event(
                event_type="LOGIN_SUCCESS",
                user_id=user.id,
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={"device_id": str(device.id), "session_id": str(meta.id)},
            )

        default_org_id = self._org_service.resolve_default_organization_id(user=user)
        set_current_organization_id(default_org_id)
        if request is not None:
            request.organization_id = default_org_id

        return LoginResultDTO(
            user=AuthUserDTO.from_model(user),
            session=SessionDTO.from_model(meta),
            access_token=access,
            refresh_token=refresh,
        )

    def refresh(self, refresh_token: str) -> str:
        """
        Renouvelle l'access token en 1 seul `store.load()` via `verify_session_for_refresh`.
        """
        try:
            payload = decode_refresh(refresh_token)
            raw_sid = payload.get("sid") or payload.get("session_id")
            if not raw_sid:
                raise ValueError("Missing sid claim")
        except Exception as exc:
            raise AuthenticationError(message="Refresh token invalide ou expiré.") from exc

        resolved = session_lifecycle.verify_session_for_refresh(
            refresh_token=refresh_token,
            raw_sid=raw_sid,
        )
        if resolved is None:
            raise AuthenticationError(
                message="Session révoquée, expirée, ou utilisateur inactif."
            )

        access_token, _ = generate_token_pair(resolved.user, resolved.id)
        return access_token

    # ==========================================================================
    # Gestion des Sessions (par `user_id` et `session_id`)
    # ==========================================================================

    def get_sessions_by_user_id(
        self,
        user_id: uuid.UUID,
        page: int = 1,
        per_page: int = 20,
        *,
        active_only: bool = True,
    ) -> PaginatedResult[SessionDTO]:
        """Liste paginée des sessions d'un utilisateur identifié par son `user_id`."""
        qs = session_lifecycle.get_sessions_by_user_id(user_id, active_only=active_only)
        return paginate_queryset(qs, SessionDTO, page, per_page)

    def revoke_session_by_id(
        self,
        session_id: uuid.UUID,
        *,
        user_id: Optional[uuid.UUID] = None,
        is_logout: bool = False,
    ) -> None:
        """
        Révoque une session par son `session_id`.
        - Si `user_id` est fourni, vérifie que la session appartient à cet utilisateur (sinon 403)
          et lève 404 si elle n'existe pas.
        - Si `is_logout=True`, journalise `LOGOUT_SUCCESS` au lieu de `SESSION_REVOKED`.
        """
        try:
            target_user_id = session_lifecycle.revoke_session_by_id(
                session_id,
                user_id=user_id,
            )
        except PermissionError as exc:
            raise AuthorizationError(
                message="Vous ne pouvez pas révoquer la session d'un autre utilisateur."
            ) from exc

        if target_user_id is None:
            if is_logout:
                return
            raise Http404("Session introuvable.")

        if is_logout:
            audit_service.log_security_event(
                event_type="LOGOUT_SUCCESS",
                user_id=target_user_id,
            )
        else:
            audit_service.log_security_event(
                event_type="SESSION_REVOKED",
                user_id=user_id or target_user_id,
                metadata={"revoked_session_id": str(session_id)},
            )

    def revoke_sessions_by_user_id(
        self,
        user_id: uuid.UUID,
        *,
        exclude_session_id: Optional[uuid.UUID] = None,
    ) -> int:
        """Révoque toutes les sessions actives d'un utilisateur identifié par son `user_id`."""
        count = session_lifecycle.revoke_sessions_by_user_id(
            user_id,
            exclude_session_id=exclude_session_id,
        )
        if count > 0:
            audit_service.log_security_event(
                event_type="LOGOUT_ALL_SESSIONS",
                user_id=user_id,
                metadata={"sessions_revoked": count},
            )
        return count

    # ==========================================================================
    # Gestion des Appareils (paginée & orientée `user_id` / `device_id`)
    # ==========================================================================

    def list_devices_by_user_id(
        self,
        user_id: uuid.UUID,
        page: int = 1,
        per_page: int = 20,
        *,
        include_revoked: bool = False,
    ) -> PaginatedResult[DeviceDTO]:
        """Liste paginée des appareils annotés de leurs sessions réellement actives."""
        qs = session_lifecycle.get_devices_by_user_id(
            user_id,
            include_revoked=include_revoked,
        )
        return paginate_queryset(qs, DeviceDTO, page, per_page)

    def revoke_device_by_id(
        self,
        device_id: uuid.UUID,
        *,
        user_id: uuid.UUID,
    ) -> int:
        """
        Révoque un appareil appartenant à `user_id` et purge toutes ses sessions actives.
        Lève `AuthorizationError` (403) si l'appareil appartient à un autre utilisateur,
        ou `NotFoundError` (404) s'il n'existe pas.
        """
        row = Device.objects.filter(id=device_id).values("user_id").first()
        if row is None:
            raise NotFoundError("Appareil introuvable.")
        if row["user_id"] != user_id:
            raise AuthorizationError(
                message="Vous ne pouvez pas révoquer l'appareil d'un autre utilisateur."
            )

        revoked_sessions = session_lifecycle.revoke_sessions_by_device_id(
            device_id,
            user_id=user_id,
        )
        audit_service.log_security_event(
            event_type="DEVICE_REVOKED",
            user_id=user_id,
            metadata={
                "device_id": str(device_id),
                "sessions_revoked": revoked_sessions,
            },
        )
        return revoked_sessions


auth_service = AuthService()