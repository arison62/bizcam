# apps/core/events/__init__.py
"""
Interface publique du module des événements (Event Bus & Outbox).
"""

from apps.core.events.base import BaseEvent, EventBus, EventPriority
from apps.core.events.outbox import write_event 

__all__ = ["BaseEvent", "EventBus", "EventPriority", "write_event"]