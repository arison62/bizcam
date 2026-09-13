"""
apps/iam/auth/device.py — Device resolution and tracking.
"""
from __future__ import annotations

import hashlib
import uuid

from django.utils import timezone
from user_agents import parse as parse_ua

from apps.iam.models import Device, User


def _extract_platform(user_agent_str: str | None) -> str:
    """
    Parse le User-Agent brut pour en extraire une plateforme lisible.
    Respecte la limite de 50 caractères de la colonne SQL `platform VARCHAR(50)`.
    """
    if not user_agent_str:
        return "Unknown"
    
    try:
        ua = parse_ua(user_agent_str)
        device_family = ua.device.family or "Unknown Device"
        os_family = ua.os.family or "Unknown OS"
        
        # Ex: "iPhone / iOS", "PC / Windows 10", "Samsung GT-I9300 / Android"
        platform_str = f"{device_family} / {os_family}"
        
        # Tronquage de sécurité pour la contrainte SQL
        return platform_str[:50]
    except Exception:
        return "Unknown"


def resolve_device(
    user: User,
    device_identifier: str | None,
    platform: str | None,
    user_agent_str: str | None = None,
) -> Device:
    """
    Résout ou crée un Device pour l'utilisateur.
    Utilise le User-Agent pour identifier de manière unique l'appareil 
    et extraire une plateforme lisible.
    """
    
    # 1. Fallback intelligent pour le device_identifier
    if not device_identifier:
        if user_agent_str:
            # Hash stable basé sur le User-Agent pour identifier ce navigateur/appareil
            device_identifier = hashlib.sha256(user_agent_str.encode("utf-8")).hexdigest()[:32]
        else:
            device_identifier = f"unknown-{uuid.uuid4().hex[:8]}"

    # 2. Extraction de la plateforme lisible via user-agents
    final_platform = _extract_platform(user_agent_str)
    if final_platform == "Unknown" and platform:
        final_platform = platform[:50]

    # 3. Création ou récupération (get_or_create)
    device, created = Device.objects.get_or_create(
        user=user,
        device_identifier=device_identifier,
        defaults={
            "platform": final_platform,
        }
    )

    # 4. Mise à jour des métadonnées (last_seen_at, platform)
    update_fields = []
    now = timezone.now()
    
    # Mise à jour systématique de last_seen_at à chaque login
    device.last_seen_at = now
    update_fields.append("last_seen_at")
    
    # Mise à jour de la plateforme si elle a changé (ex: mise à jour de l'OS)
    if device.platform != final_platform:
        device.platform = final_platform
        update_fields.append("platform")
        
    if update_fields:
        device.save(update_fields=update_fields)

    return device