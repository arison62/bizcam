"""
Résolution et suivi des appareils (devices) de connexion[cite: 3].
"""
from __future__ import annotations

import hashlib
import uuid

from django.utils import timezone
from user_agents import parse as parse_ua

from apps.iam.models import Device, User


def _extract_platform(user_agent_str: str | None) -> str:
    """
    Extrait une plateforme lisible depuis le User-Agent (ex: "PC / Windows 10")[cite: 3].
    Tronqué à 50 caractères pour respecter la contrainte de la base de données[cite: 3].
    """
    if not user_agent_str:
        return "Unknown"
    
    try:
        ua = parse_ua(user_agent_str)
        device_family = ua.device.family or "Unknown Device"
        os_family = ua.os.family or "Unknown OS"
        
        platform_str = f"{device_family} / {os_family}"
        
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
    Récupère ou crée un appareil unique pour l'utilisateur[cite: 3].
    Utilise un hachage du User-Agent comme empreinte si aucun identifiant n'est fourni[cite: 3].
    """
    
    # 1. Fallback sur le User-Agent ou un identifiant aléatoire
    if not device_identifier:
        if user_agent_str:
            device_identifier = hashlib.sha256(user_agent_str.encode("utf-8")).hexdigest()[:32]
        else:
            device_identifier = f"unknown-{uuid.uuid4().hex[:8]}"

    # 2. Extraction de la plateforme
    final_platform = _extract_platform(user_agent_str)
    if final_platform == "Unknown" and platform:
        final_platform = platform[:50]

    # 3. Création ou récupération
    device, created = Device.objects.get_or_create(
        user=user,
        device_identifier=device_identifier,
        defaults={
            "platform": final_platform,
        }
    )

    # 4. Mise à jour de la dernière activité et de l'OS s'il a changé
    update_fields = []
    now = timezone.now()
    
    device.last_seen_at = now
    update_fields.append("last_seen_at")
    
    if device.platform != final_platform:
        device.platform = final_platform
        update_fields.append("platform")
        
    if update_fields:
        device.save(update_fields=update_fields)

    return device