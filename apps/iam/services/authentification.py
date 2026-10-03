"""
Service d'orchestration de l'authentification (Connexion, Renouvellement, Déconnexion).
"""
from __future__ import annotations

import uuid

from django.contrib.auth import authenticate
from django.db import transaction
from django.http import Http404
from ninja.errors import AuthenticationError, AuthorizationError

from apps.core.audit.services import audit_service
from apps.core.dtos import PaginatedResult
from apps.core.pagination import paginate_queryset
from apps.iam.auth import device as device_service
from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_refresh, generate_token_pair
from apps.iam.dto.auth import LoginResultDTO, SessionDTO, UserDTO
from apps.iam.models import User


class AuthService:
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
        user = authenticate(request=request, username=identifier, password=password)
        if user is None:
            raise AuthenticationError(message="Identifiants invalides.")
        if not user.is_active:
            raise AuthenticationError(message="Compte désactivé.")

        with transaction.atomic():
            device = device_service.resolve_device(
                user=user, 
                device_identifier=device_identifier,
                platform=platform,
                user_agent_str=user_agent,
            )

            session_id = uuid.uuid4()
            access, refresh = generate_token_pair(user, session_id)

            session = session_lifecycle.create_session(
                user=user,
                refresh_token=refresh,
                ip_address=ip_address,
                user_agent=user_agent,
                device=device,
                session_id=session_id,
            )

            user.last_login = session.created_at
            user.save(update_fields=["last_login"])

            # Trace de sécurité : Connexion réussie
            audit_service.log_security_event(
                event_type="LOGIN_SUCCESS",
                user_id=user.id,
                ip_address=ip_address,
                user_agent=user_agent,
            )

        return LoginResultDTO(
            user=UserDTO.from_model(user),
            session=SessionDTO.from_model(session),
            access_token=access,
            refresh_token=refresh,
        )

    def refresh(self, refresh_token: str) -> str:
        try:
            decode_refresh(refresh_token)
        except Exception:
            raise AuthenticationError(message="Refresh token invalide ou expiré.")

        session = session_lifecycle.find_active_session_by_refresh(refresh_token)
        if session is None:
            raise AuthenticationError(message="Session révoquée, expirée, ou utilisateur inactif.")

        access_token, _ = generate_token_pair(session.user, session.id)
        return access_token

    def logout(self, session_id: uuid.UUID) -> None:
        session = session_lifecycle.get_session(session_id)
        if session is not None:
            session_lifecycle.revoke_session(session)
            
            # Trace de sécurité : Déconnexion volontaire
            audit_service.log_security_event(
                event_type="LOGOUT_SUCCESS",
                user_id=session.user_id,
            )

    def logout_all(self, user: User) -> int:
        count = session_lifecycle.revoke_all_user_sessions(user)
        if count > 0:
            audit_service.log_security_event(
                event_type="LOGOUT_ALL_SESSIONS",
                user_id=user.id,
                metadata={"sessions_revoked": count}
            )
        return count

    def list_active_sessions(self, user: User, page: int, per_page: int) -> PaginatedResult[SessionDTO]:
        qs = session_lifecycle.list_active_sessions(user)
        return paginate_queryset(qs, SessionDTO, page, per_page)

    def revoke_session(self, user: User, session_id: uuid.UUID) -> None:
        session = session_lifecycle.get_session(session_id)
        
        if session is None:
            raise Http404("Session introuvable.")
        if session.user_id != user.id:
            raise AuthorizationError(message="Vous ne pouvez pas révoquer la session d'un autre utilisateur.")
            
        session_lifecycle.revoke_session(session)
        audit_service.log_security_event(
            event_type="SESSION_REVOKED",
            user_id=user.id,
            metadata={"revoked_session_id": str(session_id)}
        )