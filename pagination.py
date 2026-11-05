"""Anchor paginators of the two reservation lists (both ``ReservationPage``).

Both declare the anchor as an opaque **string**, so one page component
serves both lists:

- the customer's history walks ``-id`` (anchor = the id as a string);
- the provider's agenda walks ``(start, id)`` ascending — a keyset on two
  columns, because many reservations share one start. Its anchor is
  ``"<start epoch microseconds>_<id>"`` (no ``+`` or ``:`` to escape in a
  query string).
"""
from __future__ import annotations

import datetime as dt

from django.db.models import Q
from rest_framework.response import Response
from stapel_core.django.api.pagination import AnchorPagination

UTC = dt.timezone.utc


class CustomerAnchorPagination(AnchorPagination):
    """The customer's reservations, newest first, anchored on the id."""

    page_size = 20
    max_page_size = 100
    anchor_field = "id"
    anchor_type = "string"
    ordering = "-id"

    def paginate_queryset(self, queryset, request, view=None):
        anchor = request.query_params.get(self.anchor_param)
        if anchor is not None and not anchor.isdigit():
            request = _without_anchor(request, self.anchor_param)
        return super().paginate_queryset(queryset, request, view)

    def get_paginated_response(self, data):
        response = super().get_paginated_response(data)
        for key in ("next_anchor", "prev_anchor"):
            if response.data[key] is not None:
                response.data[key] = str(response.data[key])
        return response


def _without_anchor(request, param):
    """A bad anchor reads as no anchor (the head of the list), never a 500."""

    class _Request:
        def __init__(self, inner):
            self._inner = inner
            self.query_params = inner.query_params.copy()
            self.query_params.pop(param, None)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    return _Request(request)


def encode_agenda_anchor(start: dt.datetime, pk: int) -> str:
    delta = start.astimezone(UTC) - dt.datetime(1970, 1, 1, tzinfo=UTC)
    micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return f"{micros}_{pk}"


def decode_agenda_anchor(raw: str | None) -> tuple[dt.datetime, int] | None:
    if not raw or "_" not in raw:
        return None
    micros, _, pk = raw.partition("_")
    if not (micros.lstrip("-").isdigit() and pk.isdigit()):
        return None
    start = dt.datetime(1970, 1, 1, tzinfo=UTC) + dt.timedelta(microseconds=int(micros))
    return start, int(pk)


class AgendaAnchorPagination(AnchorPagination):
    """The provider's agenda, earliest first, keyset on ``(start, id)``."""

    page_size = 50
    max_page_size = 200
    anchor_type = "string"
    ordering = "start"

    def paginate_queryset(self, queryset, request, view=None):
        self.request = request
        self.limit = self._get_limit(request)
        anchor = decode_agenda_anchor(request.query_params.get(self.anchor_param))
        backward = request.query_params.get(self.direction_param) == "prev" and anchor is not None
        if anchor is not None:
            start, pk = anchor
            if backward:
                queryset = queryset.filter(Q(start__lt=start) | Q(start=start, id__lt=pk))
            else:
                queryset = queryset.filter(Q(start__gt=start) | Q(start=start, id__gt=pk))
        queryset = queryset.order_by(*(("-start", "-id") if backward else ("start", "id")))
        items = list(queryset[: self.limit + 1])
        more = len(items) > self.limit
        items = items[: self.limit]
        if backward:
            items.reverse()
            self._has_prev, self._has_next = more, True
        else:
            self._has_next, self._has_prev = more, anchor is not None
        self._items = items
        return items

    def get_paginated_response(self, data):
        items = self._items
        next_anchor = encode_agenda_anchor(items[-1].start, items[-1].pk) if items and self._has_next else None
        prev_anchor = encode_agenda_anchor(items[0].start, items[0].pk) if items and self._has_prev else None
        return Response({
            "items": data,
            "next_anchor": next_anchor,
            "prev_anchor": prev_anchor,
            "has_next": self._has_next,
            "has_prev": self._has_prev,
            "count": len(data),
        })
