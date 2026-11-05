"""Every response body the committed schema declares is the body the views send.

The operation list is DERIVED from ``docs/schema.json``: an operation with a
declared JSON 2xx body and no recipe here fails loudly. Every body is
validated against its declared schema (OAS ``nullable`` honoured), and each
read is driven in a populated and an empty state.
"""
import copy
import datetime
import json
from pathlib import Path

import jsonschema
import pytest

from .factories import make_reservation
from .timing import at, book, schedule_body, weekday_ahead

REPO = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((REPO / "docs" / "schema.json").read_text())
V1 = "/reservations/api/v1"

pytestmark = pytest.mark.django_db


def _json_schema(node):
    if isinstance(node, list):
        return [_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    rebuilt = {k: _json_schema(v) for k, v in node.items() if k != "nullable"}
    if node.get("nullable"):
        return {"anyOf": [rebuilt, {"type": "null"}]}
    return rebuilt


def _validator(body_schema):
    root = copy.deepcopy(body_schema)
    root["components"] = copy.deepcopy(SCHEMA["components"])
    return jsonschema.Draft202012Validator(_json_schema(root))


def _operations():
    ops = []
    for path, methods in SCHEMA["paths"].items():
        for method, op in methods.items():
            for code, response in op.get("responses", {}).items():
                body = response.get("content", {}).get("application/json", {}).get("schema")
                if body is not None and code.startswith("2"):
                    ops.append((method.upper(), path, int(code), body))
    return sorted(ops, key=lambda o: (o[1], o[0], o[2]))


OPERATIONS = _operations()


def _url(path, **params):
    for name, value in params.items():
        path = path.replace("{%s}" % name, str(value))
    assert "{" not in path, f"unfilled path parameter in {path}"
    return path


BOOKABLE = V1 + "/bookables/{bookable_type}/{bookable_key}"


def r_slots(env):
    day = weekday_ahead()
    rng = {"start": at(day, 0).isoformat(), "end": at(day, 23).isoformat()}
    saturday = day
    while saturday.weekday() != 5:
        saturday += datetime.timedelta(days=1)
    empty_rng = {"start": at(saturday, 0).isoformat(), "end": at(saturday, 23).isoformat()}
    url = _url(BOOKABLE + "/slots/", bookable_type="room", bookable_key="r1")
    return [env.client.get(url, rng)], [env.client.get(url, empty_rng)]


def r_schedule_get(env):
    url = _url(BOOKABLE + "/schedule/", bookable_type="room", bookable_key="r1")
    default = env.client.get(url)
    env.catalog.put("r1")
    env.client_for(env.provider).put(
        url, schedule_body(exceptions=[{"date": "2027-01-01", "windows": [
            {"start_local": "10:00", "end_local": "12:00"}]}]), format="json")
    return [env.client.get(url), default], []


def r_schedule_put(env):
    env.catalog.put("r1")
    url = _url(BOOKABLE + "/schedule/", bookable_type="room", bookable_key="r1")
    return [env.client_for(env.provider).put(url, schedule_body(), format="json")], []


def r_list(env):
    empty = env.client.get(V1 + "/reservations/")
    for _ in range(3):
        make_reservation(env.user)
    return [env.client.get(V1 + "/reservations/?limit=2")], [empty]


def r_create(code):
    def recipe(env):
        import uuid

        env.catalog.put("r1")
        key = uuid.uuid4()
        start = at(weekday_ahead(), 10)
        first = book(env.client, "r1", start, idempotency_key=key)
        if code == 201:
            return [first], []
        return [book(env.client, "r1", start, idempotency_key=key)], []
    return recipe


def r_detail(env):
    r = make_reservation(env.user)
    free = make_reservation(env.user, amount=None)
    return [env.client.get(_url(V1 + "/reservations/{reservation_id}/", reservation_id=r.pk)),
            env.client.get(_url(V1 + "/reservations/{reservation_id}/", reservation_id=free.pk))], []


def r_cancel(env):
    r = make_reservation(env.user)
    return [env.client.post(_url(V1 + "/reservations/{reservation_id}/cancel/", reservation_id=r.pk))], []


def r_agenda(env):
    c = env.client_for(env.provider)
    empty = c.get(V1 + "/provider/agenda/")
    for _ in range(3):
        make_reservation(env.user, seller=env.provider)
    return [c.get(V1 + "/provider/agenda/?limit=2")], [empty]


def r_transition(env):
    r = make_reservation(env.user, seller=env.provider)
    return [env.client_for(env.provider).post(
        _url(V1 + "/provider/reservations/{reservation_id}/transition/", reservation_id=r.pk),
        {"to": "cancelled_by_provider"}, format="json")], []


RECIPES = {
    ("GET", BOOKABLE + "/slots/", 200): r_slots,
    ("GET", BOOKABLE + "/schedule/", 200): r_schedule_get,
    ("PUT", BOOKABLE + "/schedule/", 200): r_schedule_put,
    ("GET", V1 + "/reservations/", 200): r_list,
    ("POST", V1 + "/reservations/", 201): r_create(201),
    ("POST", V1 + "/reservations/", 200): r_create(200),
    ("GET", V1 + "/reservations/{reservation_id}/", 200): r_detail,
    ("POST", V1 + "/reservations/{reservation_id}/cancel/", 200): r_cancel,
    ("GET", V1 + "/provider/agenda/", 200): r_agenda,
    ("POST", V1 + "/provider/reservations/{reservation_id}/transition/", 200): r_transition,
}


class Env:
    def __init__(self, client, client_for, user, provider, catalog):
        self.client, self.client_for = client, client_for
        self.user, self.provider, self.catalog = user, provider, catalog


def test_every_declared_operation_has_a_recipe():
    declared = {(m, p, c) for m, p, c, _ in OPERATIONS}
    assert declared == set(RECIPES), {
        "missing": sorted(declared - set(RECIPES)),
        "stale": sorted(set(RECIPES) - declared),
    }


@pytest.mark.parametrize("method,path,code,body_schema", OPERATIONS,
                         ids=[f"{m} {p} {c}" for m, p, c, _ in OPERATIONS])
def test_wire_matches_the_declared_body(method, path, code, body_schema,
                                         auth_client, client_for, user, provider, bookables):
    populated, empty = RECIPES[(method, path, code)](Env(auth_client, client_for, user, provider, bookables))
    validator = _validator(body_schema)
    for resp in populated + empty:
        assert resp.status_code == code, (method, path, resp.status_code, resp.content)
        errors = sorted(validator.iter_errors(resp.json()), key=str)
        assert not errors, [e.message for e in errors[:5]]
    for resp in populated:
        data = resp.json()
        for key in ("slots", "items", "rules"):
            if key in data:
                assert data[key], f"{method} {path}: populated '{key}' came back empty"
    for resp in empty:
        data = resp.json()
        for key in ("slots", "items"):
            if key in data:
                assert not data[key], f"{method} {path}: the empty state is not empty"


def test_the_gate_is_not_blind(auth_client, user):
    """Inversion: a body validated against a wrong schema must fail."""
    r = make_reservation(user)
    body = auth_client.get(f"{V1}/reservations/{r.pk}/").json()
    assert list(jsonschema.Draft202012Validator({"type": "string"}).iter_errors(body))
    broken = dict(body, amount=12.5)
    schema = SCHEMA["paths"][V1 + "/reservations/{reservation_id}/"]["get"]["responses"]["200"][
        "content"]["application/json"]["schema"]
    assert list(_validator(schema).iter_errors(broken))
