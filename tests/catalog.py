"""A fake bookable owner answering the bookables contract for type ``room``."""
from __future__ import annotations

from stapel_reservations._codegen_settings import TEST_RESOLVER


class FakeBookables:
    """In-process resolver with a call log; tests edit ``items`` freely."""

    def __init__(self, seller_id="seller-1"):
        self.seller_id = seller_id
        self.items: dict[str, dict] = {}
        self.calls: list[list[str]] = []
        self.fail = False

    def put(self, key, price="25.00", currency="USD", available=True, title=None, seller_id=None, image=None):
        self.items[str(key)] = {
            "title": title or f"Room {key}",
            "price": price,
            "currency": currency if price is not None else None,
            "available": available,
            "max_quantity": None,
            "seller_id": self.seller_id if seller_id is None else seller_id,
            "image": image or f"https://cdn.example/{key}.jpg",
            "url": f"/rooms/{key}",
        }
        return self.items[str(key)]

    def __call__(self, payload):
        keys = list(payload["keys"])
        self.calls.append(keys)
        if self.fail:
            raise RuntimeError("bookable owner is down")
        return {k: dict(self.items[k]) for k in keys if k in self.items}

    def install(self):
        from stapel_core.comm.registry import function_registry

        function_registry.register(TEST_RESOLVER, self)

    def uninstall(self):
        from stapel_core.comm.registry import function_registry

        with function_registry._lock:
            function_registry._providers.pop(TEST_RESOLVER, None)
            function_registry._schemas.pop(TEST_RESOLVER, None)
