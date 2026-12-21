"""
services/website_service.py

What the shop can change on its website: the words on the pages, the line at the very top,
the banner on the home page, customer reviews and the labels on product photos.
"""

from services.api_client import APIClient
from services.session import Session


class WebsiteService:
    def __init__(self, api: APIClient | None = None):
        self._api = api or APIClient()

    def _t(self) -> str:
        return Session.get_token()

    def texts(self) -> list:
        return self._api._get("/site/texts", self._t()) or []

    def save_text(self, key: str, value: str | None) -> list:
        return self._api._put(f"/site/texts/{key}", self._t(), json={"value": value})

    def text_picture(self, key: str, path: str) -> list:
        return self._api._upload(f"/site/texts/{key}/picture", self._t(), path)

    def publish_texts(self) -> list:
        return self._api._post("/site/texts/publish", self._t(), json={})

    def discard_texts(self) -> list:
        return self._api._post("/site/texts/discard", self._t(), json={})

    def preview_link(self) -> str:
        return self._api._post("/site/texts/preview-link", self._t(), json={})["url"]

    def announcement(self) -> dict | None:
        return self._api._get("/site/announcement", self._t())

    def save_announcement(self, body: dict) -> dict:
        return self._api._put("/site/announcement", self._t(), json=body)

    def banner(self) -> dict | None:
        return self._api._get("/site/banner", self._t())

    def save_banner(self, body: dict) -> dict:
        return self._api._put("/site/banner", self._t(), json=body)

    def banner_picture(self, path: str) -> dict:
        return self._api._upload("/site/banner/image", self._t(), path)

    def reviews(self) -> list:
        return self._api._get("/comments", self._t(), params={"status": "all"}) or []

    def decide_review(self, review_id: str, status: str) -> dict:
        return self._api._patch(f"/comments/{review_id}", self._t(), json={"status": status})

    def ribbons(self) -> list:
        return self._api._get("/site/ribbons", self._t()) or []

    def set_ribbon(self, item_id: str, ribbon: str | None) -> dict:
        return self._api._put(f"/site/ribbons/{item_id}", self._t(), json={"ribbon": ribbon})

    def customizer(self) -> dict:
        return self._api._get("/site/customizer", self._t()) or {}

    def save_customizer(self, body: dict) -> dict:
        return self._api._put("/site/customizer", self._t(), json=body)

    def pages(self) -> list:
        return self._api._get("/site/pages", self._t()) or []

    def save_pages(self, pages: list) -> list:
        return self._api._put("/site/pages", self._t(), json={"pages": pages}) or []

    def promos(self) -> list:
        return self._api._get("/site/promos", self._t()) or []

    def save_promos(self, promos: list) -> list:
        return self._api._put("/site/promos", self._t(), json={"promos": promos}) or []

    def form_fields(self) -> list:
        return self._api._get("/site/form-fields", self._t()) or []

    def save_form_fields(self, fields: list) -> list:
        return self._api._put("/site/form-fields", self._t(), json={"fields": fields}) or []

    def plugins(self) -> dict:
        return self._api._get("/site/plugins", self._t()) or {}

    def save_plugins(self, body: dict) -> dict:
        return self._api._put("/site/plugins", self._t(), json=body) or {}
