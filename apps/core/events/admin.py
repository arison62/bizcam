"""
apps/core/events/admin.py
Read-only admin for outbox tables. Manual editing would break ordering.
"""
from django.contrib import admin

from apps.core.events.models import OutboxMessage, ProcessedMessage


class ReadOnlyModelAdmin(admin.ModelAdmin):
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(OutboxMessage)
class OutboxMessageAdmin(ReadOnlyModelAdmin):
    list_display = (
        "event_type", "aggregate_type", "aggregate_id",
        "status", "criticality", "attempts", "available_at", "created_at"
    )
    list_filter = ("status", "criticality", "dispatch_hint", "event_type")
    search_fields = ("aggregate_id", "correlation_id", "event_type")


@admin.register(ProcessedMessage)
class ProcessedMessageAdmin(ReadOnlyModelAdmin):
    list_display = ("handler_name", "message", "status", "updated_at")
    list_filter = ("status",)