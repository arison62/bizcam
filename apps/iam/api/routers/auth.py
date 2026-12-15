# apps/iam/api/routers/auth.py
"""
Routeur d'authentification, de sessions, d'appareils et de mot de passe (`/api/v1/auth` — Phase P1, §3.1) :
- A1 `POST /auth/login`            : Authentification (`X-Device-Id` UUID requis) + jetons JWT + `X-Organization-Id`
- A2 `POST /auth/refresh`          : Renouvellement d'access token
- A3 `POST /auth/logout`           : Révocation de la session courante (`revoke_session_by_id(..., is_logout=True)`)
- A4 `GET /auth/sessions`          : Liste paginée des sessions actives (`get_sessions_by_user_id`)
- A5 `DELETE /auth/sessions/{id}`  : Révocation d'une session spécifique (`revoke_session_by_id`)
- A6 `DELETE /auth/sessions`       : Révocation de toutes les sessions de l'utilisateur (`revoke_sessions_by_user_id`)
- `GET /auth/devices`              : Liste paginée des appareils de l'utilisateur (`PaginatedResponse[DeviceOut]`)
- `DELETE /auth/devices/{id}`      : Révocation d'un appareil et purge de ses sessions (`revoke_device_by_id`)
- A7 `POST /auth/register`         : Inscription autonome + création du tenant racine (HTTP 201)
- A8 `POST /auth/password/forgot`  : Demande de réinitialisation de mot de passe (HTTP 202)
- A9 `POST /auth/password/reset`   : Confirmation de réinitialisation via jeton à usage unique (HTTP 200)
- A10 `POST /auth/password/change` : Changement du mot de passe de l'utilisateur connecté (HTTP 200 / 422)
"""

from __future__ import annotations

import logging
import uuid

from ninja import Query

from apps.core.api.responses import accepted, created, ok, paginated
from apps.core.api.router import BizcamAPIBaseRouter
from apps.core.api.schemas import PaginatedResponse, StandardResponse
from apps.core.context import get_current_ip_address, get_current_user_agent
from apps.iam.api.schemas.auth import (
    AccessOut,
    DeviceOut,
    LoginIn,
    PasswordChangeIn,
    PasswordForgotIn,
    PasswordResetIn,
    RefreshIn,
    RegisterIn,
    RegisterOut,
    RevokedCountOut,
    SessionOut,
    TokenPairOut,
    UserOut,
)
from apps.iam.api.schemas.common import MessageOnly, PaginationQuery
from apps.iam.auth.guards import jwt_auth
from apps.iam.dto.user import (
    ChangePasswordDTO,
    PasswordResetConfirmDTO,
    PasswordResetRequestDTO,
    RegisterDTO,
)
from apps.iam.services.authentification import auth_service
from apps.iam.services.user import user_service

logger = logging.getLogger(__name__)

router = BizcamAPIBaseRouter(tags=["Auth"])


# ==============================================================================
# 1. Connexion, Jetons, Sessions & Appareils (A1–A6 + Devices)
# ==============================================================================


@router.post("/login", response=StandardResponse[TokenPairOut], auth=None)
def login(request, payload: LoginIn):
    """Authentifie un utilisateur et retourne une paire de jetons (Access/Refresh) (A1)."""
    result = auth_service.login(
        identifier=payload.identifier,
        password=payload.password,
        request=request,
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
        device_identifier=request.headers.get("X-Device-Id"),
        platform=request.headers.get("X-Device-Platform"),
    )
    return ok(
        TokenPairOut(
            access_token=result.access_token,
            refresh_token=result.refresh_token,
            session_id=result.session.id,
            user=UserOut.model_validate(result.user),
        ),
        "Connexion réussie.",
    )


@router.post("/refresh", response=StandardResponse[AccessOut], auth=None)
def refresh(request, payload: RefreshIn):
    """Renouvelle un access token à partir d'un refresh token valide (A2)."""
    return ok(
        AccessOut(access_token=auth_service.refresh(payload.refresh_token)),
        "Access token renouvelé.",
    )


@router.post("/logout", auth=jwt_auth, response=MessageOnly)
def logout(request):
    """Révoque la session courante (A3)."""
    auth_service.revoke_session_by_id(
        request.session_row.id,
        user_id=request.auth.id,
        is_logout=True,
    )
    return ok(None, "Déconnexion réussie.")


@router.get("/sessions", auth=jwt_auth, response=PaginatedResponse[SessionOut])
def list_sessions(request, q: Query[PaginationQuery]):
    """Liste paginée des sessions actives de l'utilisateur courant (A4)."""
    session_row = getattr(request, "session_row", None)
    current_sid = session_row.id if session_row is not None else None
    result = auth_service.get_sessions_by_user_id(request.auth.id, q.page, q.per_page)
    return paginated(
        result,
        SessionOut,
        "Sessions actives récupérées.",
        transform=lambda s: {**s.model_dump(), "is_current": s.id == current_sid},
    )


@router.delete("/sessions/{session_id}", auth=jwt_auth, response=MessageOnly)
def revoke_session(request, session_id: uuid.UUID):
    """Révoque une session spécifique de l'utilisateur (A5)."""
    auth_service.revoke_session_by_id(session_id, user_id=request.auth.id)
    return ok(None, "Session révoquée.")


@router.delete("/sessions", auth=jwt_auth, response=StandardResponse[RevokedCountOut])
def revoke_all_sessions(request):
    """Révoque toutes les sessions de l'utilisateur, y compris la courante (A6)."""
    count = auth_service.revoke_sessions_by_user_id(request.auth.id)
    return ok(RevokedCountOut(revoked=count), f"{count} session(s) révoquée(s).")


@router.get("/devices", auth=jwt_auth, response=PaginatedResponse[DeviceOut])
def list_devices(
    request,
    q: Query[PaginationQuery],
    include_revoked: bool = False,
):
    """Liste paginée des appareils enregistrés de l'utilisateur courant."""
    result = auth_service.list_devices_by_user_id(
        request.auth.id,
        q.page,
        q.per_page,
        include_revoked=include_revoked,
    )
    return paginated(result, DeviceOut, "Appareils récupérés.")


@router.delete("/devices/{device_id}", auth=jwt_auth, response=StandardResponse[RevokedCountOut])
def revoke_device(request, device_id: uuid.UUID):
    """Révoque un appareil de l'utilisateur et coupe toutes ses sessions actives."""
    count = auth_service.revoke_device_by_id(device_id, user_id=request.auth.id)
    return ok(
        RevokedCountOut(revoked=count),
        f"Appareil révoqué ({count} session(s) purgée(s)).",
    )


# ==============================================================================
# 2. Inscription autonome & Cycle de vie du mot de passe (A7–A10)
# ==============================================================================


@router.post("/register", response={201: StandardResponse[RegisterOut]}, auth=None)
def register(request, payload: RegisterIn):
    """
    Crée un compte utilisateur, génère son organisation racine par défaut et lui
    attribue le rôle système `OWNER` (`propagate=True`) (A7 — HTTP 201).
    """
    dto = RegisterDTO(
        email=payload.email,
        phone=payload.phone,
        password=payload.password,
        first_name=payload.first_name,
        last_name=payload.last_name,
        organization_name=payload.organization_name,
        organization_code=payload.organization_code,
        country=payload.country,
        currency=payload.currency,
        timezone=payload.timezone,
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
    )
    result = user_service.register(dto)
    return created(
        RegisterOut.model_validate(result),
        "Inscription réussie.",
    )


@router.post("/password/forgot", response={202: MessageOnly}, auth=None)
def forgot_password(request, payload: PasswordForgotIn):
    """
    Initie une demande de réinitialisation de mot de passe (A8 — HTTP 202).
    Réponse strictement identique que l'identifiant existe ou non (anti-énumération).
    """
    dto = PasswordResetRequestDTO(
        identifier=payload.identifier,
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
    )
    user_service.request_password_reset(dto)
    return accepted(
        None,
        "Si un compte actif correspond à cet identifiant, un lien de réinitialisation a été envoyé.",
    )


@router.post("/password/reset", response=MessageOnly, auth=None)
def reset_password(request, payload: PasswordResetIn):
    """
    Réinitialise le mot de passe à partir d'un jeton à usage unique et révoque
    toutes les sessions actives de l'utilisateur (A9 — HTTP 200).
    """
    dto = PasswordResetConfirmDTO(
        raw_token=payload.token,
        new_password=payload.new_password,
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
    )
    user_service.confirm_password_reset(dto)
    return ok(None, "Mot de passe réinitialisé avec succès.")


@router.post("/password/change", auth=jwt_auth, response=MessageOnly)
def change_password(request, payload: PasswordChangeIn):
    """
    Change le mot de passe de l'utilisateur connecté (A10 — T11).
    Conserve la session courante lorsque `revoke_other_sessions=True`.
    Renvoie HTTP 422 (`details.current_password`) si le mot de passe actuel est faux.
    """
    session_row = getattr(request, "session_row", None)
    dto = ChangePasswordDTO(
        current_password=payload.current_password,
        new_password=payload.new_password,
        revoke_other_sessions=payload.revoke_other_sessions,
        current_session_id=session_row.id if session_row is not None else None,
        ip_address=get_current_ip_address(),
        user_agent=get_current_user_agent(),
    )
    user_service.change_password(user=request.auth, data=dto)
    return ok(None, "Mot de passe modifié avec succès.")