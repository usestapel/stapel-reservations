"""DRF views for stapel-reservations — thin over ``services``.

Every view declares its guest stance. Slot and schedule reads and the
customer views admit a guest session (a stapel-auth guest row is
authenticated); booking admits the guest statically and enforces
``BOOKING_REQUIRES_ACCOUNT`` in the body; provider views refuse guests and
scope to ``seller_id == request.user`` with a staff bypass.
"""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions
from stapel_core.django.api.errors import StapelErrorResponse
from stapel_core.django.api.permissions import ANONYMOUS_ALLOWED, ANONYMOUS_DENIED
from stapel_core.django.api.views import StapelAPIView
from stapel_core.flows import flow_step

from .flows import BOOK, MINE, PROVIDER
from .models import ReservationStatus
from .pagination import AgendaAnchorPagination, CustomerAnchorPagination
from .presenters import get_reservation_presenter, get_schedule_presenter, get_slots_presenter
from .serializers import (
    ReservationCreateRequestSerializer,
    ReservationPageSerializer,
    ReservationResponseSerializer,
    ReservationTransitionRequestSerializer,
    ScheduleResponseSerializer,
    ScheduleUpsertRequestSerializer,
    SlotsResponseSerializer,
)
from .services import ReservationsError
from .services import availability as availability_service
from .services import booking as booking_service
from .services import reservations as reservation_service
from .services import schedules as schedule_service

TAGS = ["Reservations"]


class _ReservationsView(StapelAPIView):
    """Renders a service refusal as the fleet error envelope."""

    def handle_exception(self, exc):
        if isinstance(exc, ReservationsError):
            return StapelErrorResponse(exc.status, exc.key, exc.params)
        return super().handle_exception(exc)

    def _user_id(self, request) -> str:
        return str(request.user.pk)

    def _reservation_response(self, reservation, *, status=200):
        presenter = get_reservation_presenter()()
        return self.serialized_response(presenter.present(reservation), status=status)

    def _page(self, request, qs, paginator_class):
        paginator = paginator_class()
        page = paginator.paginate_queryset(qs, request, view=self)
        presenter = get_reservation_presenter()()
        data = ReservationResponseSerializer([presenter.present(r) for r in page], many=True).data
        return paginator.get_paginated_response(data)


def _instant(request, name):
    """An ISO 8601 query parameter as an aware datetime, or a field refusal."""
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    import datetime

    from rest_framework import serializers

    field = serializers.DateTimeField(default_timezone=datetime.timezone.utc)
    return field.run_validation(raw)


RANGE_PARAMETERS = [
    OpenApiParameter("start", OpenApiTypes.DATETIME, OpenApiParameter.QUERY, required=False,
                     description="Range start (ISO 8601); default: today 00:00 in the schedule's zone."),
    OpenApiParameter("end", OpenApiTypes.DATETIME, OpenApiParameter.QUERY, required=False,
                     description="Range end, exclusive (ISO 8601); default: start + 14 days."),
]

STATUS_QUERY_PARAMETER = OpenApiParameter(
    "status", str, OpenApiParameter.QUERY, required=False, many=True,
    enum=[value for value, _ in ReservationStatus.choices],
    description="Filter by status (repeatable).",
)


def _anchor_parameters(paginator):
    return [
        OpenApiParameter("anchor", str, OpenApiParameter.QUERY, required=False,
                         description="Opaque anchor from next_anchor/prev_anchor (exclusive)."),
        OpenApiParameter("limit", int, OpenApiParameter.QUERY, required=False,
                         description=f"Page size, default {paginator.page_size}, "
                                     f"max {paginator.max_page_size}."),
        OpenApiParameter("direction", str, OpenApiParameter.QUERY, required=False,
                         enum=["next", "prev"], description="Walk direction from the anchor."),
    ]


@extend_schema(tags=TAGS)
class SlotsView(_ReservationsView):
    """Free slots of one bookable; computed on read, zero comm calls."""

    permission_classes = [permissions.AllowAny]
    stapel_anonymous_access = ANONYMOUS_ALLOWED
    response_serializer_class = SlotsResponseSerializer

    @extend_schema(operation_id="reservations_slots_list", parameters=RANGE_PARAMETERS,
                   responses={200: SlotsResponseSerializer})
    @flow_step(BOOK, order=1, note="See the free slots of the coming days")
    def get(self, request, bookable_type, bookable_key):
        data = availability_service.slots_for(
            bookable_type, bookable_key, _instant(request, "start"), _instant(request, "end")
        )
        return self.serialized_response(get_slots_presenter()().present(data))


@extend_schema(tags=TAGS)
class ScheduleView(_ReservationsView):
    """A bookable's schedule: anyone reads it, its provider (or staff) replaces it."""

    permission_classes = [permissions.AllowAny]
    stapel_anonymous_access = ANONYMOUS_ALLOWED
    request_serializer_class = ScheduleUpsertRequestSerializer
    response_serializer_class = ScheduleResponseSerializer

    def get_permissions(self):
        # GET is public; PUT is the provider's: the service refuses a guest
        # session (403) and anyone but the seller or staff (404).
        if self.request is not None and self.request.method == "PUT":
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    @extend_schema(operation_id="reservations_schedule_retrieve",
                   responses={200: ScheduleResponseSerializer})
    @flow_step(PROVIDER, order=1, note="Open the bookable's schedule (the default until saved)")
    def get(self, request, bookable_type, bookable_key):
        data = schedule_service.view(bookable_type, bookable_key)
        return self.serialized_response(get_schedule_presenter()().present(data))

    @extend_schema(operation_id="reservations_schedule_update",
                   request=ScheduleUpsertRequestSerializer,
                   responses={200: ScheduleResponseSerializer})
    @flow_step(PROVIDER, order=2, note="Save opening hours, capacity and exceptions")
    def put(self, request, bookable_type, bookable_key):
        data = self.validated_request_data(request)
        result = schedule_service.upsert(request.user, bookable_type, bookable_key, data)
        return self.serialized_response(get_schedule_presenter()().present(result))


@extend_schema(tags=TAGS)
class ReservationListView(_ReservationsView):
    """Book a slot (POST) and page through my reservations (GET)."""

    permission_classes = [permissions.IsAuthenticated]
    stapel_anonymous_access = ANONYMOUS_ALLOWED
    request_serializer_class = ReservationCreateRequestSerializer
    response_serializer_class = ReservationResponseSerializer
    pagination_class = CustomerAnchorPagination

    @extend_schema(operation_id="reservations_reservations_list",
                   parameters=[STATUS_QUERY_PARAMETER, *_anchor_parameters(CustomerAnchorPagination)],
                   responses={200: ReservationPageSerializer})
    @flow_step(MINE, order=1, note="Page through my reservations, newest first")
    def get(self, request):
        qs = reservation_service.for_customer(
            self._user_id(request), request.query_params.getlist("status")
        )
        return self._page(request, qs, self.pagination_class)

    @extend_schema(operation_id="reservations_reservations_create",
                   request=ReservationCreateRequestSerializer,
                   responses={201: ReservationResponseSerializer, 200: ReservationResponseSerializer})
    @flow_step(BOOK, order=2, note="Submit the slot and contact; idempotent on the client key")
    def post(self, request):
        refusal = booking_service.requires_account_refusal(request.user)
        if refusal is not None:
            raise refusal
        data = self.validated_request_data(request)
        contact = data["contact"]
        reservation, created = booking_service.book(
            request.user,
            idempotency_key=data["idempotency_key"],
            bookable_type=data["bookable_type"],
            bookable_key=data["bookable_key"],
            start=data["start"],
            contact=booking_service.Contact(
                name=contact["name"], phone=contact["phone"], email=contact.get("email", "")
            ),
            comment=data.get("comment", ""),
        )
        return self._reservation_response(reservation, status=201 if created else 200)


@extend_schema(tags=TAGS)
class ReservationDetailView(_ReservationsView):
    """One of my reservations; a foreign id is a 404 like an absent one."""

    permission_classes = [permissions.IsAuthenticated]
    stapel_anonymous_access = ANONYMOUS_ALLOWED
    response_serializer_class = ReservationResponseSerializer

    @extend_schema(operation_id="reservations_reservations_retrieve",
                   responses={200: ReservationResponseSerializer})
    @flow_step(MINE, order=2, note="Open one reservation")
    def get(self, request, reservation_id):
        return self._reservation_response(
            reservation_service.get_owned(self._user_id(request), reservation_id)
        )


@extend_schema(tags=TAGS)
class ReservationCancelView(_ReservationsView):
    """The customer cancels while the cancellation window is open."""

    permission_classes = [permissions.IsAuthenticated]
    stapel_anonymous_access = ANONYMOUS_ALLOWED
    response_serializer_class = ReservationResponseSerializer

    @extend_schema(operation_id="reservations_reservations_cancel", request=None,
                   responses={200: ReservationResponseSerializer})
    @flow_step(MINE, order=3, note="Cancel before the cancellation window closes")
    def post(self, request, reservation_id):
        return self._reservation_response(
            reservation_service.cancel_owned(self._user_id(request), reservation_id)
        )


@extend_schema(tags=TAGS)
class AgendaView(_ReservationsView):
    """Reservations of the caller's bookables, earliest first."""

    permission_classes = [permissions.IsAuthenticated]
    stapel_anonymous_access = ANONYMOUS_DENIED
    pagination_class = AgendaAnchorPagination
    response_serializer_class = ReservationResponseSerializer

    @extend_schema(operation_id="reservations_agenda_list",
                   parameters=[*RANGE_PARAMETERS, STATUS_QUERY_PARAMETER,
                               *_anchor_parameters(AgendaAnchorPagination)],
                   responses={200: ReservationPageSerializer})
    @flow_step(PROVIDER, order=3, note="Work through the agenda")
    def get(self, request):
        schedule_service.require_account(request.user)
        qs = reservation_service.agenda(
            self._user_id(request),
            _instant(request, "start"),
            _instant(request, "end"),
            request.query_params.getlist("status"),
        )
        return self._page(request, qs, self.pagination_class)


@extend_schema(tags=TAGS)
class ProviderTransitionView(_ReservationsView):
    """The provider (or staff) confirms, cancels, or marks a no-show."""

    permission_classes = [permissions.IsAuthenticated]
    stapel_anonymous_access = ANONYMOUS_DENIED
    request_serializer_class = ReservationTransitionRequestSerializer
    response_serializer_class = ReservationResponseSerializer

    @extend_schema(operation_id="reservations_provider_transition",
                   request=ReservationTransitionRequestSerializer,
                   responses={200: ReservationResponseSerializer})
    @flow_step(PROVIDER, order=4, note="Confirm, cancel or mark a no-show")
    def post(self, request, reservation_id):
        data = self.validated_request_data(request)
        reservation = reservation_service.provider_transition(
            request.user, reservation_id, data["to"], data.get("reason", "")
        )
        return self._reservation_response(reservation)
