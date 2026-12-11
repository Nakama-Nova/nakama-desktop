"""
services/inventory_service.py

Inventory domain service — fetches items from the backend.
Used by InventoryWindow and SalesScreen.
"""

from pathlib import Path

import requests

from services import saved_lists
from services.api_client import APIClient, APIError
from services.session import Session

# Last item list the backend returned. Lets the New Bill and Stock screens list
# items without a connection (counter keeps selling offline).
ITEMS_CACHE = Path("data") / "items_cache.json"


class InventoryService:
    """Inventory item operations."""

    saved_at = None  # set when the last get_items_or_saved() answered from the saved copy

    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def get_items(self, allow_cached: bool = False) -> list | None:
        """
        Return all inventory items, or None on failure.

        With allow_cached, a connection failure falls back to the last list
        saved here (possibly stale); without it the error propagates as before.
        """
        try:
            items = self._api.get_items(Session.get_token())
        except requests.RequestException:
            if not allow_cached:
                raise
            return saved_lists.read(ITEMS_CACHE)
        if items is not None:
            saved_lists.save(ITEMS_CACHE, items)
        return items

    def get_items_or_saved(self) -> list | None:
        """get_items(), or the saved copy with saved_at set so the screen can say how old it is."""
        items, self.saved_at = saved_lists.fetch_or_saved(ITEMS_CACHE, self.get_items)
        return items

    def held(self) -> dict | None:
        """{item_id: units} set aside for confirmed orders, or None when it could not be read
        (offline, or an older server without the call). Screens carry on without it."""
        try:
            return self._api.get_held_stock(Session.get_token())
        except (requests.RequestException, APIError):
            return None

    @staticmethod
    def clear_cache() -> None:
        """Forget the saved stock list (at sign-out: it is shop data, not the next user's)."""
        saved_lists.forget(ITEMS_CACHE)

    def create(self, **data) -> dict | None:
        """Create a new item."""
        return self._api._post("/items", Session.get_token(), json=data)

    def update(self, item_id: str, **data) -> dict | None:
        """Update an existing item."""
        return self._api._put(f"/items/{item_id}", Session.get_token(), json=data)

    def delete(self, item_id: str) -> bool:
        """Delete an item."""
        return self._api._delete(f"/items/{item_id}", Session.get_token())
