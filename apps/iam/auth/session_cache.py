"""
apps/iam/auth/session_cache.py — Cache-aside layer in front of `sessions`.

Consistency model:
- Positive entries live at most `min(POSITIVE_TTL, time-to-expiry)`.
- A `:revoked` marker survives the race where a concurrent DB read would
  otherwise re-cache a session that was just revoked.
- `invalidate()` / `invalidate_many()` write that marker synchronously.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.iam.models import User


_CACHE_CONF = settings.SESSION_CACHE
POSITIVE_TTL = _CACHE_CONF["POSITIVE_TTL"]
NEGATIVE_TTL = _CACHE_CONF["NEGATIVE_TTL"]
_REVOKED_MARKER_TTL = POSITIVE_TTL
_CACHE_VERSION = _CACHE_CONF["VERSION"]

_NEGATIVE = "invalid"
MISS = object()


def _key(session_id) -> str:
    return f"iam:session:{_CACHE_VERSION}:{session_id}"


def _revoked_key(session_id) -> str:
    return f"iam:session:{_CACHE_VERSION}:{session_id}:revoked"


@dataclass(frozen=True, slots=True)
class CachedUser:
    """Read-only projection. NOT a Django model instance."""
    id: uuid.UUID
    email: str | None
    phone: str | None
    first_name: str | None
    last_name: str | None
    is_active: bool
    is_superuser: bool


@dataclass(frozen=True, slots=True)
class CachedSession:
    id: uuid.UUID
    user: CachedUser


def get(session_id):
    """MISS (no entry), None (cached negative), or CachedSession (cached positive)."""
    raw = cache.get(_key(session_id))
    if raw is None:
        return MISS
    if raw == _NEGATIVE:
        return None

    payload = json.loads(raw)
    u = payload["user"]
    return CachedSession(
        id=uuid.UUID(payload["id"]),
        user=CachedUser(
            id=uuid.UUID(u["id"]),
            email=u.get("email"),
            phone=u.get("phone"),
            first_name=u.get("first_name"),
            last_name=u.get("last_name"),
            is_active=u["is_active"],
            is_superuser=u["is_superuser"],
        ),
    )


def set_valid(session, *, ttl: int = POSITIVE_TTL) -> None:
    if cache.get(_revoked_key(session.id)) is not None:
        return  # session was revoked while we were reading the DB

    remaining = (session.expires_at - timezone.now()).total_seconds()
    effective_ttl = min(ttl, int(remaining))
    if effective_ttl <= 0:
        return

    user = session.user
    payload = json.dumps({
        "id": str(session.id),
        "user": {
            "id": str(user.id),
            "email": user.email,
            "phone": user.phone,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_active": user.is_active,
            "is_superuser": user.is_superuser,
        },
    })
    cache.set(_key(session.id), payload, effective_ttl)


def set_invalid(session_id, *, ttl: int = NEGATIVE_TTL) -> None:
    cache.set(_key(session_id), _NEGATIVE, ttl)


def invalidate(session_id) -> None:
    cache.delete(_key(session_id))
    cache.set(_revoked_key(session_id), "1", _REVOKED_MARKER_TTL)


def invalidate_many(session_ids) -> None:
    ids = list(session_ids)
    cache.delete_many([_key(sid) for sid in ids])
    for sid in ids:
        cache.set(_revoked_key(sid), "1", _REVOKED_MARKER_TTL)