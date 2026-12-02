"""
services/notice_service.py

The staff notice (backend /notice): what the system records, accepted once per version.
"""

from services.api_client import APIClient
from services.session import Session


class NoticeService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def pending(self) -> dict | None:
        """The notice still to be accepted, or None (accepted, an older server, or no connection:
        it is asked again at the next sign-in)."""
        try:
            notice = self._api._get("/notice/", Session.get_token(), quiet=True)
        except Exception:
            return None
        return notice if notice and not notice.get("accepted_at") else None

    def accept(self, version: str) -> None:
        self._api._post("/notice/accept", Session.get_token(), json={"version": version})
