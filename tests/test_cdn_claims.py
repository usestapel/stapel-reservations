"""A reservation's snapshot image is claimed, so the CDN sweep never reaps it.

A reservation snapshots the resolver's image; when the source is a CDN ref
(``<kind>/<64 hex>``) the reservation claims it by construction. Every test
drives the module's own path (HTTP booking, status moves, the GDPR erasure, the
user merge) against the real CDN sweep a TTL plus an hour ahead
(``stapel_cdn.testing.sweep_survival``). Before 0.2.0 nothing registered the
ref: the picture of a booked reservation dangled once the bookable let go.
"""
import pytest
from django.db import transaction

from stapel_reservations.models import Reservation

from .factories import make_reservation
from .test_merge import merged
from .timing import at, book, weekday_ahead

pytestmark = pytest.mark.django_db

KIND = "listing"


def _holders(ref):
    from stapel_cdn.models import Image

    return Image.objects.get(file_hash=ref.split("/")[1]).refs


def _fake_ref(char="a"):
    return f"{KIND}/{char * 64}"


def test_the_claim_key_is_frozen():
    """The CDN rows hold claims under this key."""
    from stapel_core.django.cdn.claims import claim_key, claim_refs

    ref = _fake_ref()
    reservation = Reservation(pk=7, image=ref)
    assert claim_key(reservation) == ("reservations", "reservation", "7")
    assert claim_refs(reservation) == {ref}
    # a plain URL snapshot is not a CDN ref: nothing to claim
    assert claim_refs(Reservation(pk=1, image="https://cdn.example/a.jpg")) == frozenset()
    # status never releases: a cancelled reservation still shows its picture
    assert claim_refs(Reservation(pk=2, image=ref, status="cancelled_by_customer")) == {ref}


def test_reservation_image_survives_sweep(auth_client, user, bookables):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        bookables.put("r1", image=ref)
        resp = book(auth_client, "r1", at(weekday_ahead(), 10))
        assert resp.status_code == 201, resp.content
        reservation = Reservation.objects.get()
        assert reservation.image == ref
        media.assert_survives(ref)
        assert _holders(ref) == [f"reservations/reservation/{reservation.pk}"]


def test_status_moves_and_payment_keep_the_claim(client_for, user, provider, bookables):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        reservation = make_reservation(user, seller=provider, image=ref)
        media.assert_survives(ref)
        r = client_for(provider).post(
            f"/reservations/api/v1/provider/reservations/{reservation.pk}/transition/",
            {"to": "cancelled_by_provider", "reason": "sick"}, format="json")
        assert r.status_code == 200, r.content
        media.assert_survives(ref)


def test_gdpr_erasure_keeps_the_claim(user):
    """Erasure pseudonymizes the row; the reservation (and its picture) stays."""
    from stapel_cdn.testing import sweep_survival

    from stapel_reservations.gdpr import erase_subject

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        reservation = make_reservation(user, image=ref)
        assert erase_subject("account", str(user.pk))["reservations"] == 1
        media.assert_survives(ref)
        assert _holders(ref) == [f"reservations/reservation/{reservation.pk}"]


def test_the_user_merge_keeps_the_claim(user, other_user):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        ref = media.upload_image(user, kind=KIND)
        reservation = make_reservation(user, image=ref)
        merged(user.pk, other_user.pk)
        assert Reservation.objects.get(pk=reservation.pk).customer_id == str(other_user.pk)
        media.assert_survives(ref)
        assert _holders(ref) == [f"reservations/reservation/{reservation.pk}"]


def test_deleting_a_reservation_releases_its_image(user):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        gone, kept = media.upload_image(user, kind=KIND), media.upload_image(user, kind=KIND)
        make_reservation(user, image=gone, key="a")
        make_reservation(user, image=kept, key="b")
        media.assert_survives(gone)
        Reservation.objects.filter(bookable_key="a").delete()
        media.assert_reaped(gone)
        media.assert_survives(kept)


def test_a_replaced_image_is_released(user):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        old = media.upload_image(user, kind=KIND)
        reservation = make_reservation(user, image=old)
        media.assert_survives(old)
        new = media.upload_image(user, kind=KIND)
        reservation.image = new
        reservation.save(update_fields=["image", "updated_at"])
        media.assert_reaped(old)
        media.assert_survives(new)


def test_a_bare_update_of_the_image_is_refused(user):
    from stapel_core.django.cdn.claims import UntrackedCdnRefWrite

    make_reservation(user)
    with pytest.raises(UntrackedCdnRefWrite), transaction.atomic():
        Reservation.objects.update(image=_fake_ref("b"))
    assert Reservation.objects.get().image == ""


def test_the_migration_changes_no_column():
    """0002 only re-types the image column as a ref field; the DB type is the same."""
    from importlib import import_module

    ops = import_module("stapel_reservations.migrations.0002_cdn_ref_fields").Migration.operations
    assert [(type(o).__name__, o.model_name, o.name) for o in ops] == [("AlterField", "reservation", "image")]
