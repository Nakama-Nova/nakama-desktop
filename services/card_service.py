"""
services/card_service.py

Staff ID cards. The server makes a code for a person (shown once) that is printed as the QR
on their card; a manager scanning that QR marks the person present at a place. Issuing again
replaces the old code. See docs/IAM_DESIGN.md in the backend, "ID card QR attendance".
"""

from services.api_client import APIClient
from services.session import Session

PREFIX = "nkm1."  # every card code starts with this, so a scanner can tell it from a product QR
ACCURACY_M = 1.0  # this PC stands at the place: its own position is the place's centre


def looks_like_card(text: str) -> bool:
    return (text or "").strip().startswith(PREFIX)


class CardService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def issue(self, user_id: str) -> str:
        """A new code for this person; the old card stops working. Returns what the QR carries."""
        return self._api._post(f"/people/users/{user_id}/card", self._t())["card"]

    def revoke(self, user_id: str) -> None:
        self._api._delete(f"/people/users/{user_id}/card", self._t())

    def scan(self, card: str, place: dict) -> dict:
        """Mark the person on this card present at `place` (a row from PlacesService.places()).
        Raises APIError: 404 = card not recognised, 403 = not allowed here, 409 = already marked."""
        body = {
            "card": card.strip(),
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "accuracy_m": ACCURACY_M,
        }
        return self._api._post("/attendance/scan", self._t(), json=body, quiet=True)
