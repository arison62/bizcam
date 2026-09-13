"""
apps/iam/auth/session_lifecycle.py — Session creation, validation, revocation.

`resolve_active_session()` is the single entry point used by BOTH auth
channels (JWT via `JWTAuth`, cookie via `IAMSessionRevocationMiddleware`).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.iam.auth import session_cache
from apps.iam.auth.tokens import hash_refresh
from apps.iam.models import Device, Session, User


def create_session(
    *,
    user: User,
    refresh_token: str,
    ip_address: str | None,
    user_agent: str | None,
    device: Device | None,
    session_id: uuid.UUID | None = None,
) -> Session:
    # Utilisation de la configuration globale (timedelta)
    refresh_lifetime: timedelta = settings.NINJA_JWT['REFRESH_TOKEN_LIFETIME']
    
    fields = dict(
        user=user,
        device=device,
        token_hash=hash_refresh(refresh_token),
        ip_address=ip_address,
        user_agent=user_agent,
        expires_at=timezone.now() + refresh_lifetime,
    )
    if session_id is not None:
        fields["id"] = session_id
        
    return Session.objects.create(**fields)


def find_active_session_by_refresh(refresh_token: str) -> Session | None:
    return (
        Session.objects
        .select_related("user", "device")
        .filter(
            token_hash=hash_refresh(refresh_token),
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
            user__is_active=True,
        )
        .first()
    )


def get_session(session_id) -> Session | None:
    return Session.objects.select_related("user").filter(id=session_id).first()


def is_session_active(session: Session | None) -> bool:
    return bool(session and session.is_active)


def touch_activity(session: Session, *, threshold_seconds: int | None = None) -> None:
    # Lecture du seuil depuis les settings, avec fallback de sécurité
    if threshold_seconds is None:
        threshold_seconds = getattr(settings, 'SESSION_ACTIVITY_TOUCH_THRESHOLD', 300)

    now = timezone.now()
    if (now - session.last_activity_at).total_seconds() >= threshold_seconds:
        session.last_activity_at = now
        session.save(update_fields=["last_activity_at"])


def resolve_active_session(session_id, *, touch: bool = True):
    """Return None or an object exposing `.id` and `.user`."""
    if not session_id:
        return None

    cached = session_cache.get(session_id)
    if cached is not session_cache.MISS:
        if cached is None or not cached.user.is_active:
            return None
        return cached

    session = get_session(session_id)
    if not is_session_active(session) or not session.user.is_active:
        session_cache.set_invalid(session_id)
        return None

    if touch:
        touch_activity(session)
        
    session_cache.set_valid(session)
    return session


def revoke_session(session: Session) -> None:
    if session.revoked_at is None:
        session.revoked_at = timezone.now()
        session.save(update_fields=["revoked_at"])
        session_cache.invalidate(session.id)


def revoke_all_user_sessions(user: User) -> int:
    session_ids = list(
        Session.objects
        .filter(user=user, revoked_at__isnull=True)
        .values_list("id", flat=True)
    )
    if not session_ids:
        return 0
        
    updated = (
        Session.objects
        .filter(id__in=session_ids)
        .update(revoked_at=timezone.now())
    )
    session_cache.invalidate_many(session_ids)
    return updated


def list_active_sessions(user: User):
    return (
        Session.objects
        .select_related("device")
        .filter(user=user, revoked_at__isnull=True, expires_at__gt=timezone.now())
        .order_by("-last_activity_at")
    )