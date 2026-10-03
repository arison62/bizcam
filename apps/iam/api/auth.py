# apps/iam/api/auth.py
"""
Routeur API (Django Ninja) pour l'authentification et la gestion des sessions.
"""

from __future__ import annotations

import logging
import uuid
from apps.core.api.router import BizcamAPIBaseRouter
from apps.core.api.schemas import MetaSchema, PaginatedResponse, PaginationSchema, StandardResponse
from apps.core.context import get_current_correlation_id
from apps.iam.auth.backend import JWTAuth
from apps.iam.auth.schemas import (
    AccessOut,
    LoginIn,
    RefreshIn,
    RevokedCountOut,
    SessionOut,
    TokenPairOut,
    UserOut,
)
from apps.iam.services.authentification import AuthService

logger = logging.getLogger(__name__)

router = BizcamAPIBaseRouter(tags=["Auth"])
auth = JWTAuth()


def _meta() -> MetaSchema:
    return MetaSchema(request_id=str(get_current_correlation_id()))


@router.post("/login", response=StandardResponse[TokenPairOut], auth=None)
def login(request, payload: LoginIn):
    """Authentifie un utilisateur et retourne une paire de jetons (Access/Refresh)."""
    result = AuthService().login(
        identifier=payload.identifier,
        password=payload.password,
        request=request,
        ip_address=request.META.get("REMOTE_ADDR"),
        user_agent=request.META.get("HTTP_USER_AGENT"),
        device_identifier=request.headers.get("X-Device-Id"),
        platform=request.headers.get("X-Device-Platform"),
    )

    return StandardResponse(
        message="Connexion réussie.",
        data=TokenPairOut(
            access_token=result.access_token,
            refresh_token=result.refresh_token,
            session_id=result.session.id,
            user=UserOut(
                id=result.user.id,
                email=result.user.email,
                full_name=result.user.full_name,
                is_superuser=result.user.is_superuser,
            ),
        ),
        metadata=_meta(),
    )


@router.post("/refresh", response=StandardResponse[AccessOut], auth=None)
def refresh(request, payload: RefreshIn):
    """Renouvelle un access token à partir d'un refresh token valide."""
    access_token = AuthService().refresh(payload.refresh_token)
    return StandardResponse(
        message="Access token renouvelé.",
        data=AccessOut(access_token=access_token),
        metadata=_meta(),
    )


@router.post("/logout", auth=auth, response=StandardResponse[None])
def logout(request):
    """Révoque la session courante."""
    AuthService().logout(request.session_row.id)
    return StandardResponse(message="Déconnexion réussie.", data=None, metadata=_meta())


@router.get("/sessions", auth=auth, response=PaginatedResponse[SessionOut])
def list_sessions(request, page: int = 1, per_page: int = 20):
    """Liste les sessions actives de l'utilisateur courant."""
    paginated_result = AuthService().list_active_sessions(request.auth, page, per_page)
    
    api_items = [
        SessionOut.model_validate(dto) 
        for dto in paginated_result.items
    ]

    return PaginatedResponse(
        message="Sessions actives récupérées.",
        data=api_items,
        pagination=PaginationSchema(
            current_page=paginated_result.page,
            page_size=paginated_result.per_page,
            total_items=paginated_result.total,
            total_pages=paginated_result.pages,
            has_next_page=paginated_result.page < paginated_result.pages,
        ),
        metadata=_meta(),
    )


@router.delete("/sessions/{session_id}", auth=auth, response=StandardResponse[None])
def revoke_session(request, session_id: uuid.UUID):
    """Révoque une session spécifique de l'utilisateur."""
    AuthService().revoke_session(request.auth, session_id)
    return StandardResponse(message="Session révoquée.", data=None, metadata=_meta())


@router.delete("/sessions", auth=auth, response=StandardResponse[RevokedCountOut])
def revoke_all_sessions(request):
    """Révoque toutes les sessions de l'utilisateur, y compris la courante."""
    count = AuthService().logout_all(request.auth)
    return StandardResponse(
        message=f"{count} session(s) révoquée(s).",
        data=RevokedCountOut(revoked=count),
        metadata=_meta(),
    )