"""
core/events/models.py
Transactional outbox and processed message ledger.
Mirrors the SQL schema (outbox_messages / processed_messages).

Note: organization_id is stored as UUID (no FK) to keep the outbox
infrastructure decoupled from domain models.
"""
from __future__ import annotations

import uuid

from django.db import models


class OutboxMessage(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        PROCESSING = "PROCESSING", "En cours"
        PROCESSED = "PROCESSED", "Traité"
        FAILED = "FAILED", "Échoué (retry programmé)"
        DEAD = "DEAD", "Mort (retries épuisés)"

    class Criticality(models.TextChoices):
        CRITICAL = "CRITICAL", "Critique (argent, comptabilité, sécurité)"
        STANDARD = "STANDARD", "Standard"
        LOW = "LOW", "Faible"

    class DispatchHint(models.TextChoices):
        IMMEDIATE = "IMMEDIATE", "Relais quasi immédiat (NOTIFY)"
        BATCH = "BATCH", "Relais en lot (poll périodique)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(db_index=True)

    aggregate_type = models.CharField(max_length=100)
    aggregate_id = models.UUIDField(db_index=True)
    sequence_number = models.BigIntegerField()

    event_type = models.CharField(max_length=150, db_index=True)
    payload = models.JSONField()
    criticality = models.CharField(max_length=20, choices=Criticality.choices, default=Criticality.STANDARD)
    dispatch_hint = models.CharField(max_length=10, choices=DispatchHint.choices, default=DispatchHint.IMMEDIATE)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.IntegerField(default=0)
    max_attempts = models.IntegerField(default=8)
    available_at = models.DateTimeField(db_index=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.CharField(max_length=100, null=True, blank=True)
    last_error = models.TextField(null=True, blank=True)

    correlation_id = models.UUIDField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "outbox_messages"
        indexes = [
            models.Index(fields=["status", "available_at"], name="idx_outbox_status_available"),
            models.Index(fields=["aggregate_type", "aggregate_id", "sequence_number"], name="idx_outbox_aggregate"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["aggregate_type", "aggregate_id", "sequence_number"],
                name="uq_outbox_aggregate_sequence",
            )
        ]


class ProcessedMessage(models.Model):
    """Idempotency ledger per (message, handler)."""
    class Status(models.TextChoices):
        SUCCESS = "SUCCESS", "Réussi"
        FAILED = "FAILED", "Échoué"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.ForeignKey(OutboxMessage, on_delete=models.CASCADE, related_name="processed_entries")
    handler_name = models.CharField(max_length=255)  # full import path
    status = models.CharField(max_length=20, choices=Status.choices)
    last_error = models.TextField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "processed_messages"
        constraints = [
            models.UniqueConstraint(fields=["message", "handler_name"], name="uq_processed_message_handler")
        ]