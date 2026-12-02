"""
services/activity_service.py

The owner's activity log (backend /activity), and the two headers that tell the server which
computer a request came from.
"""

import logging
import platform
import uuid
from datetime import datetime

from services import app_settings
from services.session import Session

logger = logging.getLogger(__name__)

READ = "activity:log:read"
DEVICES = "activity:device:write"


def device_id() -> str:
    """This computer's own id, made once and kept in the settings file."""
    with app_settings.LOCK:  # the first requests of a new install run side by side
        found = app_settings.get("device_id")
        if not found:
            found = uuid.uuid4().hex
            try:
                app_settings.set_value("device_id", found)
            except OSError:
                logger.warning("The computer's id could not be saved; it will differ next time")
        return found


def device_name() -> str:
    # a header may only carry plain characters
    return platform.node().encode("ascii", "ignore").decode()[:80] or "Computer"


def device_headers() -> dict:
    return {"X-Device-Id": device_id(), "X-Device-Name": device_name()}


def local_time(stamp: str) -> str:
    """The server's time stamp as this computer's day and time, to the second."""
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone().strftime("%d %b %H:%M:%S")
    except ValueError:
        return str(stamp)


def result_text(status: int) -> str:
    if status < 400:
        return "Done"
    return {401: "Sign-in refused", 403: "Not allowed", 429: "Too many tries"}.get(
        status, "Failed" if status >= 500 else "Refused"
    )


class ActivityService:
    def __init__(self, api=None):
        if api is None:
            from services.api_client import APIClient  # late: the client asks this module for headers

            api = APIClient()
        self._api = api

    def _t(self) -> str:
        return Session.get_token()

    def lines(self, day: str, user_id: str | None = None, q: str | None = None, limit: int = 500) -> list:
        params = {"day": day, "limit": limit}
        params.update({k: v for k, v in (("user_id", user_id), ("q", q)) if v})
        return self._api._get("/activity/", self._t(), params=params, quiet=True) or []

    def devices(self) -> list:
        return self._api._get("/activity/devices", self._t(), quiet=True) or []

    def set_device(self, dev: str, name: str, place_id: str | None) -> dict:
        return self._api._put(f"/activity/devices/{dev}", self._t(), json={"name": name, "place_id": place_id})
