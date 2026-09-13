"""
apps/core/events/base.py
In-process event bus with outbox persistence for async/deferred handlers.
- SYNC handlers execute immediately within the current transaction.
- ASYNC/DEFERRED handlers are persisted to OutboxMessage and processed later.

Imports: apps.core.events.outbox.write_event
"""
from __future__ import annotations

from enum import Enum
from typing import Callable, Dict, List, Optional, Tuple, Type
from uuid import UUID

from pydantic import BaseModel

from apps.core.context import get_current_correlation_id



class EventPriority(Enum):
    SYNC = "sync"
    ASYNC = "async"
    DEFERRED = "deferred"


class BaseEvent(BaseModel):
    """Immutable event contract. `event_name()` returns the full import path."""
    model_config = {"frozen": True}

    @classmethod
    def event_name(cls) -> str:
        return f"{cls.__module__}.{cls.__name__}"


EventHandler = Callable[[BaseEvent], None]


class EventBus:
    _handlers: Dict[str, List[Tuple[EventHandler, EventPriority]]] = {}

    @classmethod
    def subscribe(cls, event_type: Type[BaseEvent], priority: EventPriority = EventPriority.SYNC):
        def decorator(handler: EventHandler) -> EventHandler:
            cls._handlers.setdefault(event_type.event_name(), []).append((handler, priority))
            return handler
        return decorator

    @classmethod
    def handlers_for(cls, event_type_name: str) -> List[Tuple[EventHandler, EventPriority]]:
        return list(cls._handlers.get(event_type_name, []))

    @classmethod
    def emit(
        cls,
        event: BaseEvent,
        *,
        aggregate_type: str,
        aggregate_id: UUID,
        organization_id: UUID,
        correlation_id: Optional[UUID] = None,
        criticality: str = "STANDARD",
    ) -> None:
        """Emit an event: SYNC handlers run now; others are persisted to outbox."""
        subscribers = cls._handlers.get(event.event_name(), [])

        for handler, priority in subscribers:
            if priority is EventPriority.SYNC:
                handler(event)

        durable_priorities = {priority for _, priority in subscribers if priority is not EventPriority.SYNC}
        if not durable_priorities:
            return

        dispatch_hint = "IMMEDIATE" if EventPriority.ASYNC in durable_priorities else "BATCH"
        from apps.core.events.outbox import write_event
        write_event(
            organization_id=organization_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event.event_name(),
            payload=event.model_dump(mode="json"),
            correlation_id=correlation_id or get_current_correlation_id(),
            criticality=criticality,
            dispatch_hint=dispatch_hint,
        )