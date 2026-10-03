# apps/core/events/tasks.py
"""
Tâches asynchrones (Huey) pour le traitement des messages Outbox.
"""

from __future__ import annotations

import logging
import random
from datetime import timedelta
from typing import Type

from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from huey import crontab
from huey.contrib.djhuey import db_periodic_task, db_task

from apps.core.events.base import BaseEvent, EventBus, EventPriority
from apps.core.events.models import OutboxMessage, ProcessedMessage

logger = logging.getLogger(__name__)

VISIBILITY_TIMEOUT = timedelta(minutes=5)
DEFAULT_BATCH_SIZE = 50


def backoff_seconds(attempts: int) -> float:
    """Calcul un délai de retry exponentiel avec jitter, plafonné à 1 heure."""
    base = min(2 ** attempts, 3600)
    jitter = random.uniform(0, base * 0.2)
    return base + jitter


def _resolve_event_class(event_type: str) -> Type[BaseEvent]:
    """Résout le chemin d'import d'un événement vers sa classe."""
    try:
        event_cls = import_string(event_type)
    except ImportError as exc:
        raise ValueError(f"Classe d'événement introuvable : '{event_type}'") from exc
    if not (isinstance(event_cls, type) and issubclass(event_cls, BaseEvent)):
        raise ValueError(f"'{event_type}' n'est pas une sous-classe de BaseEvent.")
    return event_cls


def _run_relay_batch(batch_size: int = DEFAULT_BATCH_SIZE) -> None:
    """Logique principale du relais : verrouille et traite un lot de messages PENDING/FAILED."""
    with transaction.atomic():
        message_ids = list(
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(
                status__in=[OutboxMessage.Status.PENDING, OutboxMessage.Status.FAILED],
                available_at__lte=timezone.now(),
            )
            .order_by("aggregate_id", "sequence_number")
            .values_list("id", flat=True)[:batch_size]
        )
        if message_ids:
            OutboxMessage.objects.filter(id__in=message_ids).update(
                status=OutboxMessage.Status.PROCESSING, locked_at=timezone.now()
            )

    for message_id in message_ids:
        _process_single_message(message_id)


@db_task()
def relay_outbox_batch(batch_size: int = DEFAULT_BATCH_SIZE) -> None:
    """Tâche appelée immédiatement après le commit des messages IMMEDIATE."""
    _run_relay_batch(batch_size)


@db_periodic_task(crontab(minute="*/1"))
def poll_outbox_fallback() -> None:
    """Filet de sécurité (fallback) exécuté chaque minute."""
    _run_relay_batch()


@db_periodic_task(crontab(minute="*/2"))
def reap_stuck_messages() -> None:
    """Restaure les messages bloqués en statut PROCESSING au-delà du VISIBILITY_TIMEOUT."""
    stale_before = timezone.now() - VISIBILITY_TIMEOUT
    updated = OutboxMessage.objects.filter(
        status=OutboxMessage.Status.PROCESSING, locked_at__lt=stale_before
    ).update(status=OutboxMessage.Status.PENDING, locked_at=None, locked_by=None)
    if updated:
        logger.warning("Reaper : %s message(s) replacé(s) en statut PENDING.", updated)


def _process_single_message(message_id) -> None:
    """Traite un message en exécutant ses handlers asynchrones avec idempotence."""
    try:
        msg = OutboxMessage.objects.get(id=message_id)
    except OutboxMessage.DoesNotExist:
        logger.error("Message %s introuvable.", message_id)
        return

    try:
        event_cls = _resolve_event_class(msg.event_type)
        event = event_cls.model_validate(msg.payload)
    except Exception as exc:
        logger.exception("Message %s (%s) impossible à analyser — marqué DEAD.", msg.id, msg.event_type)
        msg.status = OutboxMessage.Status.DEAD
        msg.last_error = f"Erreur de désérialisation : {exc}"[:2000]
        msg.save(update_fields=["status", "last_error"])
        return

    durable_handlers = [
        handler for handler, priority in EventBus.handlers_for(msg.event_type) if priority is not EventPriority.SYNC
    ]

    if not durable_handlers:
        logger.warning("Aucun handler persistant trouvé pour %s (%s) — marqué PROCESSED.", msg.event_type, msg.id)
        _finalize(msg, all_succeeded=True)
        return

    all_succeeded = True
    for handler in durable_handlers:
        handler_name = f"{handler.__module__}.{handler.__qualname__}"

        already_ok = ProcessedMessage.objects.filter(
            message=msg, handler_name=handler_name, status=ProcessedMessage.Status.SUCCESS
        ).exists()
        
        if already_ok:
            continue

        try:
            with transaction.atomic():
                handler(event)
                ProcessedMessage.objects.update_or_create(
                    message=msg,
                    handler_name=handler_name,
                    defaults={"status": ProcessedMessage.Status.SUCCESS, "last_error": None},
                )
        except Exception as exc:
            all_succeeded = False
            ProcessedMessage.objects.update_or_create(
                message=msg,
                handler_name=handler_name,
                defaults={"status": ProcessedMessage.Status.FAILED, "last_error": str(exc)[:2000]},
            )
            logger.exception("Échec du handler %s pour le message %s.", handler_name, msg.id)

    _finalize(msg, all_succeeded=all_succeeded)


def _finalize(msg: OutboxMessage, *, all_succeeded: bool) -> None:
    """Marque le message comme traité, échoué, ou mort selon les résultats des handlers."""
    if all_succeeded:
        msg.status = OutboxMessage.Status.PROCESSED
        msg.processed_at = timezone.now()
        msg.save(update_fields=["status", "processed_at"])
        return

    msg.attempts += 1
    if msg.attempts >= msg.max_attempts:
        msg.status = OutboxMessage.Status.DEAD
        msg.save(update_fields=["status", "attempts"])
        if msg.criticality == OutboxMessage.Criticality.CRITICAL:
            logger.error("Message CRITICAL mort : %s (%s)", msg.event_type, msg.id)
        else:
            logger.warning("Message mort : %s (%s)", msg.event_type, msg.id)
    else:
        msg.status = OutboxMessage.Status.FAILED
        msg.available_at = timezone.now() + timedelta(seconds=backoff_seconds(msg.attempts))
        msg.save(update_fields=["status", "attempts", "available_at"])