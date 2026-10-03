# apps/core/audit/services.py
"""
Service d'audit et de sécurité.
Fournit les méthodes pour tracer les opérations métier et les événements techniques.
Les enregistrements d'audit sont immuables : ce service n'expose aucune méthode de mise à jour.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from apps.core.audit.models import AuditLog, SecurityEvent

logger = logging.getLogger(__name__)


class AuditService:
    def log_action(
        self,
        action: str,
        *,
        organization_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
        entity: Optional[str] = None,
        entity_id: Optional[uuid.UUID] = None,
        payload_before: Optional[dict[str, Any]] = None,
        payload_after: Optional[dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        """Enregistre une trace d'opération métier ou administrative."""
        return AuditLog.objects.create(
            action=action,
            organization_id=organization_id,
            user_id=user_id,
            entity=entity,
            entity_id=entity_id,
            payload_before=payload_before,
            payload_after=payload_after,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    def log_security_event(
        self,
        event_type: str,
        *,
        organization_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> SecurityEvent:
        """Enregistre un événement de sécurité (connexion, MFA, blocage, etc.)."""
        return SecurityEvent.objects.create(
            event_type=event_type,
            organization_id=organization_id,
            user_id=user_id,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata=metadata or {},
        )


audit_service = AuditService()