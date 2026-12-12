"""The Website editor: drafts, publishing, and a reload never wipes what is being typed."""

import pytest

from services.session import Session
from services.website_service import WebsiteService
from ui.website_screen import WebsiteScreen

FIELDS = [
    {"key": "home.headline", "group": "Home page: top", "label": "Headline", "max_length": 90, "lines": 1,
     "original": "Wood that remembers.", "value": None},
    {"key": "home.cta_title", "group": "Home page: bottom", "label": "Heading", "max_length": 80, "lines": 1,
     "original": "Have a design in mind?", "value": None},
]  # fmt: skip


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    saved = []

    def save_text(self, key, value):
        saved.append((key, value))
        return [{**f, "draft": value if f["key"] == key else None} for f in FIELDS]

    def publish_texts(self):
        key, value = saved[-1]
        saved.append("published")
        return [{**f, "value": value if f["key"] == key else None, "draft": None} for f in FIELDS]

    monkeypatch.setattr(WebsiteService, "texts", lambda self: [dict(f) for f in FIELDS])
    monkeypatch.setattr(WebsiteService, "save_text", save_text)
    monkeypatch.setattr(WebsiteService, "publish_texts", publish_texts)
    monkeypatch.setattr(WebsiteScreen, "_confirm", lambda self, words, yes: True)
    monkeypatch.setattr(WebsiteService, "announcement", lambda self: None)
    monkeypatch.setattr(WebsiteService, "banner", lambda self: None)
    monkeypatch.setattr(WebsiteService, "reviews", lambda self: [{"id": "1", "display_name": "Ravi", "body": "Fine work", "status": "pending"}])
    monkeypatch.setattr(WebsiteService, "ribbons", lambda self: [{"item_id": "i", "name": "Stool", "ribbon": "new"}])
    w = WebsiteScreen()
    w.refresh_data()
    return w, saved


def test_a_change_is_a_draft_until_published(screen):
    w, saved = screen
    assert w.words.toPlainText() == "Wood that remembers."
    w.words.setPlainText("New teak beds")
    w.save_words()
    assert saved == [("home.headline", "New teak beds")]
    assert w.words.toPlainText() == "New teak beds" and "not published" in w.which.item(0).text()
    w.publish()
    assert saved[-1] == "published" and "✎" in w.which.item(0).text()


def test_moving_to_another_text_keeps_what_was_typed(screen):
    w, saved = screen
    w.words.setPlainText("Typed, not saved")
    w.which.setCurrentRow(1)
    assert saved == [("home.headline", "Typed, not saved")]
    assert w.words.toPlainText() == "Have a design in mind?"


def test_a_reload_keeps_what_is_being_typed(screen):
    w, _ = screen
    w.words.setPlainText("Half writt")
    w.top.boxes["message"].setText("Pongal off")
    w.refresh_data()
    assert w.words.toPlainText() == "Half writt"
    assert w.top.boxes["message"].text() == "Pongal off"
    assert w.reviews.rowCount() == 1 and w.ribbons.cellWidget(0, 1).currentText() == "New"
