"""
services/activity_service.py

The owner's activity log (backend /activity), and the two headers that tell the server which
computer a request came from.
"""

import logging
import platform
import threading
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


# Only the real program reports what is opened (main.py switches it on).
_reporting = False


def enable_reporting(on: bool = True) -> None:
    global _reporting
    _reporting = on


def report(event: str, screen: str | None = None, api=None, wait: bool = False) -> None:
    """Tell the server a screen was opened or someone signed out. Never gets in the way: no
    dialog, no waiting (except at sign-out, while there is still a sign-in to send it with)."""
    if not _reporting or not Session.get_token():
        return
    token = Session.get_token()

    def send():
        try:
            client = api
            if client is None:
                from services.api_client import APIClient

                client = APIClient()
            client._post("/activity/seen", token, json={"event": event, "screen": screen}, quiet=True)
        except Exception:  # an old server, no connection: the program carries on
            logger.debug("The activity report was not sent", exc_info=True)

    if wait:
        send()
    else:
        threading.Thread(target=send, daemon=True).start()


def sent_text(details: dict | None, limit: int | None = None) -> str:
    """What was sent with a change, as "name: Teak, pieces: 4"."""
    if not details:
        return ""
    text = ", ".join(f"{k}: {v}" for k, v in details.items() if v not in (None, "", [], {}))
    return text if limit is None or len(text) <= limit else text[: limit - 3] + "..."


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


_activity_token: str | None = None


class ActivityService:
    def __init__(self, api=None):
        if api is None:
            from services.api_client import APIClient  # late: the client asks this module for headers

            api = APIClient()
        self._api = api

    def _t(self) -> str:
        return Session.get_token()

    def _mfa_headers(self) -> dict:
        return {"X-Activity-Token": _activity_token} if _activity_token else {}

    def unlock(self, code: str) -> str:
        global _activity_token
        res = self._api._post("/activity/unlock", self._t(), json={"code": code}, quiet=True) or {}
        _activity_token = res.get("token")
        return _activity_token or ""

    def clear_unlock(self) -> None:
        global _activity_token
        _activity_token = None

    def lines(self, day: str, user_id: str | None = None, q: str | None = None, limit: int = 500,
              offset: int = 0) -> list:
        params = {"day": day, "limit": limit}
        if offset:
            params["offset"] = offset
        params.update({k: v for k, v in (("user_id", user_id), ("q", q)) if v})
        hdrs = self._mfa_headers()
        if hdrs:
            return self._api._get("/activity/", self._t(), params=params, quiet=True, headers=hdrs) or []
        return self._api._get("/activity/", self._t(), params=params, quiet=True) or []

    def delete_lines(self, ids: list[str]) -> int:
        hdrs = self._mfa_headers()
        if hdrs:
            res = self._api._post("/activity/delete-batch", self._t(), json={"ids": ids}, headers=hdrs) or {}
        else:
            res = self._api._post("/activity/delete-batch", self._t(), json={"ids": ids}) or {}
        return int(res.get("deleted") or 0)

    def devices(self) -> list:
        return self._api._get("/activity/devices", self._t(), quiet=True) or []

    def set_device(self, dev: str, name: str, place_id: str | None) -> dict:
        return self._api._put(f"/activity/devices/{dev}", self._t(), json={"name": name, "place_id": place_id})
