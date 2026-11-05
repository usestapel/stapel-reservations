"""Root URLconf for stapel-reservations — v1 canon mount.

The host mounts the module under ``reservations/api/``; this module contributes
the ``v1/`` segment:

    path("reservations/api/", include("stapel_reservations.urls"))   # -> /reservations/api/v1/...
"""
from django.urls import include, path

from stapel_reservations.urls_v1 import GATE_REGISTRY  # noqa: F401  (re-export)

urlpatterns = [
    path("v1/", include("stapel_reservations.urls_v1")),
]
