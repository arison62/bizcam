# apps/iam/auth/device.py
"""
Résolution et gestion des périphériques (`apps.iam.models.Device`)
basée sur `user_id` et `device_id` (sans couplage à l'instance `User`).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone

from apps.iam.auth import session_lifecycle
from apps.iam.models.session import Device


def _extract_platform(user_agent_str: str | None) -> str:
    """Déduit une plateforme lisible depuis la chaîne User-Agent."""
    if not user_agent_str:
        return "Unknown"
    ua = user_agent_str.lower()
    if "android" in ua:
        return "Android"
    if "iphone" in ua or "ipad" in ua or "ios" in ua:
        return "iOS"
    if "windows" in ua:
        return "Windows"
    if "macintosh" in ua or "mac os x" in ua:
        return "macOS"
    if "linux" in ua:
        return "Linux"
    return "Unknown"


def resolve_device(
    user_id: uuid.UUID,
    device_identifier: str | None,
    platform: str | None,
    user_agent_str: str | None = None,
) -> Device:
    """
    Résout ou crée le `Device` rattaché à `user_id`.
    N'exécute un `UPDATE` SQL que lorsque l'appareil existait déjà (`not created`).
    """
    if not device_identifier:
        if user_agent_str:
            device_identifier = hashlib.sha256(user_agent_str.encode("utf-8")).hexdigest()[:32]
        else:
            device_identifier = f"default-{str(user_id)[:8]}"

    final_platform = _extract_platform(user_agent_str)
    if final_platform == "Unknown" and platform:
        final_platform = platform[:50]

    now = timezone.now()
    device, created = Device.objects.get_or_create(
        user_id=user_id,
        device_identifier=device_identifier,
        defaults={
            "platform": final_platform,
            "last_seen_at": now,
        },
    )

    if not created:
        update_fields = ["last_seen_at"]
        device.last_seen_at = now
        if device.platform != final_platform:
            device.platform = final_platform
            update_fields.append("platform")
        device.save(update_fields=update_fields)

    return device


def get_devices_by_user_id(
    user_id: uuid.UUID,
    *,
    include_revoked: bool = False,
) -> QuerySet[Device]:
    """Retourne les appareils annotés d'un utilisateur, triés par dernière activité."""
    return session_lifecycle.get_devices_by_user_id(
        user_id,
        include_revoked=include_revoked,
    )


def revoke_device_by_id(
    device_id: uuid.UUID,
    *,
    user_id: Optional[uuid.UUID] = None,
) -> int:
    """
    Révoque un appareil par son `device_id` (et optionnellement son `user_id`)
    ainsi que toutes ses sessions actives dans `django_session` et `DjangoSessionMeta`.
    """
    return session_lifecycle.revoke_sessions_by_device_id(
        device_id,
        user_id=user_id,
    )