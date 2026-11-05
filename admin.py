"""Admin for stapel-reservations.

Money and snapshots are read-only; status moves only through the service
(transition actions), never a raw field edit, so every move is checked by
the FSM and announced on the bus.
"""
from django.contrib import admin, messages

from .models import Reservation, ReservationStatus, Schedule, ScheduleException


def _transition_action(to_status: str):
    def action(modeladmin, request, queryset):
        from . import fsm
        from .services import ReservationsError
        from .services.reservations import transition

        moved = refused = 0
        for reservation in queryset:
            try:
                transition(reservation.pk, to_status, actor=fsm.STAFF, reason="admin")
                moved += 1
            except ReservationsError:
                refused += 1
        if moved:
            modeladmin.message_user(request, f"{moved} reservation(s) moved to {to_status}.")
        if refused:
            modeladmin.message_user(
                request, f"{refused} reservation(s) cannot move to {to_status}.", messages.WARNING
            )

    action.__name__ = f"mark_{to_status}"
    action.short_description = f"Mark selected reservations {to_status}"
    return action


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "start", "status", "payment_status", "amount", "currency")
    list_filter = ("status", "payment_status", "bookable_type")
    search_fields = ("number", "customer_id", "seller_id", "bookable_key")
    readonly_fields = (
        "number", "customer_id", "seller_id", "schedule", "bookable_type", "bookable_key",
        "title", "image", "start", "end", "timezone", "status", "payment_status", "amount",
        "currency", "amount_base", "base_currency", "contact_name", "contact_phone",
        "contact_email", "comment", "cancel_reason", "provider_ref", "reminder_sent_at",
        "created_at", "updated_at",
    )
    actions = [
        _transition_action(ReservationStatus.CONFIRMED),
        _transition_action(ReservationStatus.CANCELLED_BY_PROVIDER),
        _transition_action(ReservationStatus.NO_SHOW),
    ]

    def has_add_permission(self, request):
        return False


class ScheduleExceptionInline(admin.TabularInline):
    model = ScheduleException
    extra = 0
    fields = ("date", "windows")


@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ("bookable_type", "bookable_key", "owner_id", "explicit", "timezone",
                    "duration_minutes", "capacity")
    list_filter = ("bookable_type", "explicit")
    search_fields = ("bookable_key", "owner_id")
    readonly_fields = ("created_at", "updated_at")
    inlines = [ScheduleExceptionInline]
