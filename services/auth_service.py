"""
services/auth_service.py

Handles authentication. Delegates HTTP to APIClient, manages Session state.
"""

import logging

from services.api_client import APIClient, reset_session_expired
from services.session import Session

logger = logging.getLogger(__name__)


class AuthService:
    """Login / logout operations."""

    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def login(self, username: str, password: str, otp: str | None = None) -> dict | None:
        """Authenticate and store the token + role in Session. Returns the response dict or None."""
        result = self._api.login(username, password, *([otp] if otp else []))
        if result:
            Session.set_token(result["access_token"])
            Session.set_refresh(result.get("refresh_token"))
            Session.set_role(result.get("role"))
            reset_session_expired()
            Session.refresh_permissions(self._api)
        return result

    def logout(self) -> None:
        """End this computer's sign-in on the server (best effort), then forget it here."""
        refresh = Session.get_refresh()
        if refresh:
            try:
                self._api.logout(refresh)
            except Exception:
                logger.warning("Could not tell the server about the sign-out")
        Session.clear_token()

    @staticmethod
    def is_authenticated() -> bool:
        return Session.is_authenticated()
