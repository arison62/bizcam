"""
apps/iam/auth/device.py — Device resolution.

A Device is identified by a client-provided `device_identifier`. When absent,
the session is not bound to any device (e.g., web session on a shared machine).
"""

from __future__ import annotations

from django.utils import timezone

from apps.iam.models import Device, User


def resolve_device(
    user: User,
    device_identifier: str | None,
    platform: str | None = None,
) -> Device | None:
    if not device_identifier:
        return None

    device, _ = Device.objects.get_or_create(
        user=user,
        device_identifier=device_identifier,
        defaults={"platform": platform},
    )
    device.last_seen_at = timezone.now()
    device.save(update_fields=["last_seen_at"])
    return device