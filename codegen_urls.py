"""Canonical-prefix URLconf for contract emission: the documented host mount."""
from django.urls import include, path

urlpatterns = [
    path("reservations/api/", include("stapel_reservations.urls")),
]
