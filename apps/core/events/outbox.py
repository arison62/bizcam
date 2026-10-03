# apps/core/events/outbox.py
"""
Écriture dans l'Outbox.
L'écriture doit s'effectuer obligatoirement au sein d'un bloc transaction.atomic() existant.
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.core.events.models import OutboxMessage
from apps.core.events.tasks import relay_outbox_batch

logger = logging.getLogger(__name__)


def write_event(
    *,
    organization_id: UUID,
    aggregate_type: str,
    aggregate_id: UUID,
    event_type: str,
    payload: dict,
    correlation_id: UUID,
    criticality: str = OutboxMessage.Criticality.STANDARD,
    dispatch_hint: str = OutboxMessage.DispatchHint.IMMEDIATE,
) -> OutboxMessage:
    """Écrit le message d'événement dans la table Outbox et planifie son relais si nécessaire."""
    
    assert transaction.get_connection().in_atomic_block, (
        "write_event() doit être appelé dans un bloc transaction.atomic() existant."
    )
    
    last_seq = (
        OutboxMessage.objects.filter(
            aggregate_type=aggregate_type, aggregate_id=aggregate_id
        ).aggregate(Max("sequence_number"))["sequence_number__max"]
        or 0
    )
    
    msg = OutboxMessage.objects.create(
        organization_id=organization_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        sequence_number=last_seq + 1,
        event_type=event_type,
        payload=payload,
        criticality=criticality,
        dispatch_hint=dispatch_hint,
        available_at=timezone.now(),
        correlation_id=correlation_id,
    )

    if dispatch_hint == OutboxMessage.DispatchHint.IMMEDIATE:
        transaction.on_commit(lambda: _dispatch_relay(msg))

    return msg


def _dispatch_relay(msg: OutboxMessage) -> None:
    """Déclenche la tâche Huey immédiatement après le commit DB."""
    try:
        relay_outbox_batch()
    except Exception:
        logger.warning(
            "Échec du déclenchement immédiat du relais pour %s (%s). Le poll périodique prendra le relais.",
            msg.id,
            msg.event_type,
            exc_info=True,
        )