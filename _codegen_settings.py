"""Single-module Django settings shared by the test suite and contract emission.

One copy, so the harness that emits ``docs/schema.json`` and the tests that
prove it can never drift in INSTALLED_APPS or comm config. The production
``REST_FRAMEWORK`` (exception handler, schema class) is used by both: the
error envelope the tests assert is the one a host serves.
"""
from __future__ import annotations

#: The resolver Function the test catalog provides (tests/catalog.py).
TEST_RESOLVER = "reservations_test.bookables"


def settings_kwargs(
    *,
    root_urlconf: str = "stapel_reservations.tests.urls",
    contract: bool = False,
    with_cdn: bool = False,
) -> dict:
    rest_framework = {
        "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
        "DEFAULT_SCHEMA_CLASS": "stapel_core.django.openapi.schemas.PermissionAwareAutoSchema",
        "EXCEPTION_HANDLER": "stapel_core.django.api.errors.stapel_exception_handler",
    }
    if contract:
        rest_framework.update({
            "DEFAULT_AUTHENTICATION_CLASSES": [
                "stapel_core.django.jwt.authentication.JWTCookieAuthentication",
            ],
            "DEFAULT_PERMISSION_CLASSES": [
                "stapel_core.django.api.permissions.IsServiceRequest",
                "stapel_core.django.api.permissions.IsSuperUser",
            ],
            "DEFAULT_RENDERER_CLASSES": [
                "rest_framework.renderers.JSONRenderer",
                "rest_framework.renderers.BrowsableAPIRenderer",
            ],
        })
    kwargs = dict(
        SECRET_KEY="test-secret-key-not-for-production",
        INSTALLED_APPS=[
            "django.contrib.contenttypes",
            "django.contrib.auth",
            "django.contrib.sessions",
            "django.contrib.admin",
            "django.contrib.messages",
            "stapel_core.django.apps.CommonDjangoConfig",
            "stapel_core.django.users",
            "rest_framework",
            "drf_spectacular",
            "stapel_reservations",
        ],
        AUTH_USER_MODEL="users.User",
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        ROOT_URLCONF=root_urlconf,
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
        STAPEL_BUS_BACKEND="stapel_core.bus.backends.memory.MemoryBus",
        STAPEL_COMM={
            "OUTBOX_ENABLED": False,
            "ACTION_TRANSPORT": "inprocess",
            "VALIDATE_SCHEMAS": True,
        },
        STAPEL_RESERVATIONS={
            "BOOKABLE_TYPES": {"room": {"resolve": TEST_RESOLVER}},
        },
        TEMPLATES=[{
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": True,
            "OPTIONS": {"context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]},
        }],
        MIDDLEWARE=[
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
            "django.contrib.messages.middleware.MessageMiddleware",
        ],
        MIGRATION_MODULES={"users": None},
        REST_FRAMEWORK=rest_framework,
    )
    if with_cdn:
        # The suite proves its media claims against the real CDN (stapel_cdn.testing);
        # the contract emission stays {reservations + core}.
        import tempfile

        kwargs["INSTALLED_APPS"] = [*kwargs["INSTALLED_APPS"], "stapel_cdn"]
        # Passthrough storage: the proofs need the claim path, not libvips on the runner
        kwargs["STAPEL_CDN"] = {
            "ASSET_TYPES": ("listing",), "REQUIRE_DECODER": False, "ENABLED_SUBMODULES": (),
        }
        kwargs["MEDIA_ROOT"] = tempfile.mkdtemp(prefix="stapel_reservations_media_")
        kwargs["MIGRATION_MODULES"] = {**kwargs["MIGRATION_MODULES"], "cdn": None}
    return kwargs


#: Forced on drf-spectacular's singleton so a single-module instance derives
#: the same operation ids as a multi-module aggregate.
CODEGEN_SCHEMA_PATH_PREFIX = "/"


def enum_name_overrides() -> dict:
    """Stable enum component names (stapel-schema-lint SCH004).

    ``ReservationStatus`` is carried by ``ReservationResponse.status`` and the
    status filters; the provider's narrower target set by
    ``ReservationTransitionRequest.to``. Naming every set keeps the react
    pair's generated types from being renamed by an unrelated edit. Called
    after ``django.setup()``.
    """
    from stapel_reservations.fsm import PROVIDER_TARGETS
    from stapel_reservations.models import PaymentStatus, ReservationStatus

    return {
        "ReservationStatusEnum": ReservationStatus,
        "PaymentStatusEnum": PaymentStatus,
        "ReservationTransitionTargetEnum": [(s, s) for s in PROVIDER_TARGETS],
    }
