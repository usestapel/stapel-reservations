from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Send due reminders, complete past reservations, purge old idempotency rows."

    def handle(self, *args, **options):
        from stapel_reservations.services.reservations import (
            complete_past,
            purge_attempts,
            send_reminders,
        )

        reminded = send_reminders()
        completed = complete_past()
        purged = purge_attempts()
        self.stdout.write(f"reminders {reminded}, completed {completed}, purged {purged}")
