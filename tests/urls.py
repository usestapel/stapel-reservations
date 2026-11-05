from django.urls import include, path

urlpatterns = [
    path("reservations/api/", include("stapel_reservations.urls")),
]
