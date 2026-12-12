"""Django Admin configuration for Bosco Lviv Parking."""
from django.contrib import admin
from django.utils import timezone

from .models import (
    GateEvent,
    NotificationPreference,
    ParkingSession,
    Payment,
    QRToken,
    Tariff,
    Vehicle,
)

admin.site.site_header = "Bosco Lviv Parking — Адміністрування"
admin.site.site_title = "Bosco Lviv Parking"
admin.site.index_title = "Керування паркінгом та базою даних"


@admin.register(Tariff)
class TariffAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "hourly_rate",
        "free_minutes",
        "daily_max",
        "exit_window_minutes",
        "qr_ttl_seconds",
        "is_active",
        "updated_at",
    )
    list_filter = ("is_active",)


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("formatted_plate", "plate_number", "label", "user", "is_default", "created_at")
    list_filter = ("is_default",)
    search_fields = ("plate_number", "label", "user__username", "user__email")


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "master_enabled",
        "on_session_start",
        "on_grace_ending",
        "on_exit_window_closing",
        "updated_at",
    )


@admin.action(description="Закрити обрані сесії вручну (MANUAL_CLOSED)")
def close_sessions_manually(modeladmin, request, queryset):
    now = timezone.now()
    for session in queryset.exclude(
        status__in=[
            ParkingSession.Status.CLOSED,
            ParkingSession.Status.MANUAL_CLOSED,
            ParkingSession.Status.CANCELLED,
        ]
    ):
        session.status = ParkingSession.Status.MANUAL_CLOSED
        session.exit_time = now
        session.notes = "Закрито вручну через Django Admin"
        session.save(update_fields=["status", "exit_time", "notes", "updated_at"])


@admin.register(ParkingSession)
class ParkingSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "formatted_plate",
        "status",
        "user",
        "entry_gate",
        "entry_time",
        "exit_time",
        "amount_paid",
        "is_grace_exit",
    )
    list_filter = ("status", "is_grace_exit", "entry_gate", "exit_gate")
    search_fields = ("plate_number", "user__username", "user__email")
    date_hierarchy = "entry_time"
    actions = [close_sessions_manually]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "receipt_number",
        "session",
        "amount",
        "channel",
        "provider_label",
        "status",
        "created_at",
    )
    list_filter = ("channel", "status")
    search_fields = ("receipt_number", "session__plate_number")


@admin.register(QRToken)
class QRTokenAdmin(admin.ModelAdmin):
    list_display = (
        "token",
        "session",
        "gate_id",
        "amount_snapshot",
        "expires_at",
        "used_at",
        "is_invalidated",
    )
    list_filter = ("is_invalidated", "gate_id")
    search_fields = ("token", "session__plate_number")


@admin.register(GateEvent)
class GateEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "gate_id", "direction", "event_type", "plate_number", "message")
    list_filter = ("direction", "event_type", "gate_id")
    search_fields = ("plate_number", "message")
