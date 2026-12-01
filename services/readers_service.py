"""
services/readers_service.py

Card readers (a scanner at a place) and the log of what they scanned. Owner only. A reader
signs its scans with a token that the server shows once, when the reader is made.
See docs/ACCESS_READERS.md in the backend.
"""

from services.api_client import APIClient
from services.session import Session


class ReadersService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def readers(self) -> list:
        return self._api._get("/access/readers", self._t(), quiet=True) or []

    def add(self, name: str, plant_unit_id: str) -> dict:
        """Returns the reader with its `token` (the only time it is shown)."""
        return self._api._post("/access/readers", self._t(), json={"name": name, "plant_unit_id": plant_unit_id}, quiet=True)

    def switch(self, reader_id: str, on: bool) -> dict:
        return self._api._post(f"/access/readers/{reader_id}/switch", self._t(), params={"on": "true" if on else "false"})

    def events(self, limit: int = 50) -> list:
        return self._api._get("/access/events", self._t(), params={"limit": limit}, quiet=True) or []
