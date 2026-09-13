"""
apps/iam/services/auth_service.py — Authentication orchestration.
"""
from __future__ import annotations

import uuid

from django.contrib.auth import authenticate
from django.db import transaction
from django.http import Http404
from ninja.errors import AuthenticationError, AuthorizationError

from apps.core.dtos import PaginatedResult
from apps.core.pagination import paginate_queryset
from apps.iam.auth import device as device_service
from apps.iam.auth import session_lifecycle
from apps.iam.auth.tokens import decode_refresh, generate_token_pair
from apps.iam.dto.auth import LoginResultDTO, SessionDTO, UserDTO
from apps.iam.models import User


class AuthService:

    # -------------------------------------------------------------------------
    # Login
    # -------------------------------------------------------------------------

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
            raise AuthenticationError(message = "Invalid credentials.")
        if not user.is_active:
            raise AuthenticationError(message = "Account disabled.")

        with transaction.atomic():
            device = device_service.resolve_device(
                user = user , 
                device_identifier = device_identifier,
                platform = platform,
                user_agent_str = user_agent,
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

        # Conversion vers les DTOs avant de retourner
        return LoginResultDTO(
            user=UserDTO.from_model(user),
            session=SessionDTO.from_model(session),
            access_token=access,
            refresh_token=refresh,
        )

    # -------------------------------------------------------------------------
    # Refresh
    # -------------------------------------------------------------------------

    def refresh(self, refresh_token: str) -> str:
        try:
            decode_refresh(refresh_token)
        except Exception:
            raise AuthenticationError(message="Invalid or expired refresh token.")

        session = session_lifecycle.find_active_session_by_refresh(refresh_token)
        if session is None:
            raise AuthenticationError(message="Session revoked, expired, or user inactive.")

        access_token, _ = generate_token_pair(session.user, session.id)
        return access_token

    # -------------------------------------------------------------------------
    # Logout & Introspection
    # -------------------------------------------------------------------------

    def logout(self, session_id: uuid.UUID) -> None:
        session = session_lifecycle.get_session(session_id)
        if session is not None:
            session_lifecycle.revoke_session(session)

    def logout_all(self, user: User) -> int:
        return session_lifecycle.revoke_all_user_sessions(user)

    def list_active_sessions(self, user: User, page: int, per_page: int) -> PaginatedResult[SessionDTO]:
        """Returns a paginated result of SessionDTOs."""
        qs = session_lifecycle.list_active_sessions(user)
        # La pagination se fait ici, avec le mapping vers SessionDTO
        return paginate_queryset(qs, SessionDTO, page, per_page)

    def revoke_session(self, user: User, session_id: uuid.UUID) -> None:
        session = session_lifecycle.get_session(session_id)
        
        if session is None:
            raise Http404("Session not found.")
        if session.user_id != user.id:
            raise AuthorizationError(message="You cannot revoke another user's session.")
            
        session_lifecycle.revoke_session(session)