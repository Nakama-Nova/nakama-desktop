"""
services/shop_settings.py

The shop's settings kept on the server (backend /settings) and the website's own notices
(/site). The counter's UPI ID and the usual quotation days and probation are copied to this
computer, so the screens that need them work at once, and without internet.
"""

from services import app_settings
from services.api_client import APIClient
from services.session import Session


class ShopSettingsService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def load(self) -> dict:
        """{group: {"values", "saved", "can_edit"}}, only the groups this person may see."""
        groups = self._api._get("/settings", self._t(), quiet=True) or {}
        remember(groups)
        return groups

    def save(self, group: str, changes: dict) -> dict:
        """Send only what changed; None puts a value back to the built-in one."""
        view = self._api._put(f"/settings/{group}", self._t(), json=changes)
        remember({group: view})
        return view

    # ------------------------------------------------------------ website notices
    def notices(self) -> dict:
        return {
            "announcement": self._api._get("/site/announcement", self._t()),
            "banner": self._api._get("/site/banner", self._t()),
            "ribbons": self._api._get("/site/ribbons", self._t()) or [],
        }

    def save_announcement(self, data: dict) -> dict:
        return self._api._put("/site/announcement", self._t(), json=data)

    def save_banner(self, data: dict) -> dict:
        return self._api._put("/site/banner", self._t(), json=data)

    def upload_banner_picture(self, path: str) -> dict:
        return self._api._upload("/site/banner/image", self._t(), path)

    def set_ribbon(self, item_id: str, ribbon: str | None) -> dict:
        return self._api._put(f"/site/ribbons/{item_id}", self._t(), json={"ribbon": ribbon})


def remember(groups: dict) -> None:
    """Copy what other screens use to this computer's settings file."""
    keep = {}
    pay = (groups.get("payments") or {}).get("values") or {}
    if pay.get("upi_id"):  # none on the server: what this computer had stays
        keep = {"shop_upi_id": pay["upi_id"], "shop_upi_name": pay.get("upi_name") or ""}
    days = ((groups.get("quotation") or {}).get("values") or {}).get("valid_days")
    if days:
        keep["quotation_valid_days"] = days
    months = ((groups.get("hr_letters") or {}).get("values") or {}).get("probation_months")
    if months is not None:
        keep["probation_months"] = months
    if keep:
        try:
            app_settings.save(keep)
        except OSError:
            pass  # the screens fall back to what they had
