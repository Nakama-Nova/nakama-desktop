"""
services/journal_service.py

The website's Journal: posts written by the owner and managers. A manager's post goes live
only when the owner approves it. The server decides who may do what; every change quotes the
version that was read, so nobody overwrites or approves text they have not seen.
"""

from PyQt6.QtGui import QImage

from services.api_client import APIClient
from services.session import Session

BASE = "/site/journal"


class JournalService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def posts(self) -> list:
        return self._api._get(BASE, self._t()) or []

    def post(self, post_id: str) -> dict:
        return self._api._get(f"{BASE}/{post_id}", self._t())

    def create(self, content: dict) -> dict:
        return self._api._post(BASE, self._t(), json=content)

    def save(self, post_id: str, content: dict, version: int) -> dict:
        return self._api._put(f"{BASE}/{post_id}", self._t(), json={**content, "version": version})

    def delete(self, post_id: str, version: int) -> bool:
        return bool(self._api._delete_json(f"{BASE}/{post_id}", self._t(), params={"version": version}))

    def upload_photo(self, post_id: str, path: str, alt: str) -> dict:
        return self._api._upload(f"{BASE}/{post_id}/photos", self._t(), path, alt)

    def _step(self, post_id: str, step: str, body: dict) -> dict:
        return self._api._post(f"{BASE}/{post_id}/{step}", self._t(), json=body)

    def submit(self, post_id: str, version: int) -> dict:
        return self._step(post_id, "submit", {"version": version})

    def publish(self, post_id: str, version: int) -> dict:
        return self._step(post_id, "publish", {"version": version})

    def send_back(self, post_id: str, version: int, note: str) -> dict:
        return self._step(post_id, "return", {"version": version, "note": note})

    def unpublish(self, post_id: str, version: int) -> dict:
        return self._step(post_id, "unpublish", {"version": version})

    def picture(self, url: str) -> QImage | None:
        """One of the post's photos, for the preview."""
        data = self._api._get_bytes(url, self._t())
        image = QImage()
        return image if data and image.loadFromData(data) else None
