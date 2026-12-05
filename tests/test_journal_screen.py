"""Journal screen: the list, writing, approval by right, photos, a safe preview, who sees it."""

import pytest
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from conftest import settle
from services import notifications_service as ns
from services.enums import UserRole
from services.journal_service import JournalService
from services.session import Session
from ui.journal_screen import JournalEditor, JournalScreen
from ui.main_window import MainWindow

PHOTO = {"id": "p1", "url": "/media/j/a.png", "alt": "Planks"}
CONTENT = {"title": "Teak week", "summary": "New teak in.", "body": "Hello", "tags": ["Wood"], "cover_photo_id": None}


def post(**over):
    base = {
        "id": "j1", "slug": None, "live": None, "draft": dict(CONTENT), "draft_state": "editing", "review_note": None,
        "version": 3, "published_on": None, "mine": True, "can_edit": True, "can_publish": False, "photos": [],
    }  # fmt: skip
    return {**base, **over}


ROWS = [
    {"id": "j1", "title": "Teak week", "status": "submitted", "version": 3, "mine": True, "updated_at": "2026-12-05T10:00:00"},
    {"id": "j2", "title": "Doors", "status": "live_with_changes", "version": 7, "mine": False, "updated_at": "2026-12-04T10:00:00"},
]


@pytest.fixture
def fake(monkeypatch):
    calls = []
    state = {"post": post()}

    def record(name):
        def run(self, *args):
            calls.append((name, *args))
            state["post"] = {**state["post"], "version": state["post"]["version"] + 1}
            if name in ("create", "save"):
                state["post"] = {**state["post"], "draft": args[-1] if name == "create" else args[1], "draft_state": "editing"}
            return state["post"]

        return run

    for name in ("create", "save", "submit", "publish", "send_back", "unpublish"):
        monkeypatch.setattr(JournalService, name, record(name))
    monkeypatch.setattr(JournalService, "posts", lambda self: ROWS)
    monkeypatch.setattr(JournalService, "post", lambda self, i: state["post"])
    monkeypatch.setattr(JournalService, "delete", lambda self, i, v: calls.append(("delete", i, v)) or True)

    def upload(self, i, path, alt):
        calls.append(("photo", i, alt))
        photo = {**PHOTO, "alt": alt}
        state["post"] = {**state["post"], "photos": state["post"]["photos"] + [photo]}
        return photo

    monkeypatch.setattr(JournalService, "upload_photo", upload)
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("brown"))
    monkeypatch.setattr(JournalService, "picture", lambda self, url: calls.append(("picture", url)) or image)
    return calls, state


def shown(widget):
    return not widget.isHidden()


def test_the_list_says_where_each_post_stands(qapp, fake):
    s = JournalScreen()
    s.refresh_async()
    settle()
    cells = [[s.table.item(r, c).text() for c in range(2)] for r in range(s.table.rowCount())]
    assert cells == [["Teak week", "Waiting for approval"], ["Doors", "On the website, changes not published"]]


def test_a_new_post_is_made_on_the_first_save(qapp, fake):
    calls, _ = fake
    d = JournalEditor(None, None, may_publish=False)
    d.title.setText("  Teak week ")
    d.summary.setText("New teak in.")
    d.tags.setText("Wood, , Care ")
    d.body.setPlainText("Hello")
    assert calls == []
    assert d.save()
    assert calls == [("create", {**CONTENT, "tags": ["Wood", "Care"]})]
    assert d.post["id"] == "j1" and not d.dirty()


def test_a_title_is_needed(qapp, fake, dialogs):
    calls, _ = fake
    d = JournalEditor(None, None, may_publish=False)
    assert not d.save()
    assert calls == [] and dialogs[-1][0] == "warning"


def test_a_manager_sends_for_approval_and_cannot_publish(qapp, fake):
    d = JournalEditor(None, post(), may_publish=False)
    assert shown(d.submit_btn) and not shown(d.publish_btn) and not shown(d.return_btn) and not shown(d.down_btn)


def test_publishing_edited_text_saves_it_first(qapp, fake):
    calls, _ = fake
    d = JournalEditor(None, post(can_publish=True), may_publish=True)
    d.body.setPlainText("Changed")
    d.publish()
    assert [c[0] for c in calls] == ["save", "publish"]
    assert calls[0][1:] == ("j1", {**CONTENT, "body": "Changed"}, 3)
    assert calls[1][1:] == ("j1", 4)


def test_approving_publishes_exactly_the_version_that_was_read(qapp, fake):
    calls, _ = fake
    d = JournalEditor(None, post(draft_state="submitted", can_publish=True, mine=False), may_publish=True)
    assert d.publish_btn.text().endswith("Approve and publish")
    d.publish()
    assert calls == [("publish", "j1", 3)]


def test_sending_back_needs_a_note(qapp, fake, monkeypatch):
    calls, _ = fake
    d = JournalEditor(None, post(draft_state="submitted", can_publish=True), may_publish=True)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a, **k: ("  ", True))
    d.send_back()
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a, **k: (" Add the price ", True))
    d.send_back()
    assert calls == [("send_back", "j1", 3, "Add the price")]


def test_someone_elses_post_can_only_be_read(qapp, fake):
    d = JournalEditor(None, post(mine=False, can_edit=False), may_publish=False)
    assert d.title.isReadOnly() and d.body.isReadOnly()
    for b in (d.save_btn, d.submit_btn, d.publish_btn, d.delete_btn, d.photo_btn):
        assert not shown(b)


def test_a_live_post_with_no_changes(qapp, fake):
    live = post(live=dict(CONTENT), draft=None, draft_state=None, slug="teak-week", published_on="2026-12-05", can_publish=True)
    d = JournalEditor(None, live, may_publish=True)
    assert d.title.text() == "Teak week" and shown(d.down_btn)
    assert not d.publish_btn.isEnabled()
    d.body.setPlainText("New words")
    assert d.publish_btn.isEnabled()
    manager = JournalEditor(None, {**live, "can_publish": False}, may_publish=False)
    assert not shown(manager.delete_btn)


def test_delete_and_take_down_ask_first(qapp, fake, dialogs):
    calls, _ = fake
    live = post(live=dict(CONTENT), draft=None, draft_state=None, published_on="2026-12-05", can_publish=True)
    d = JournalEditor(None, live, may_publish=True)
    d.take_down()
    d.delete()
    assert [c[0] for c in calls] == ["unpublish", "delete"]
    assert [x[0] for x in dialogs] == ["question", "question"]


def test_adding_a_photo_to_a_new_post_saves_it_then_it_can_be_used(qapp, fake, monkeypatch):
    calls, _ = fake
    d = JournalEditor(None, None, may_publish=False)
    d.title.setText("Teak week")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("C:/x/a.png", ""))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Old [teak] `planks`", True))
    d.add_photo()
    assert [c[0] for c in calls] == ["create", "photo"]
    assert d.photos.count() == 1 and "Old [teak]" in d.photos.item(0).text()
    d.photos.setCurrentRow(0)
    d.insert_photo()
    assert "![Old teak planks](/media/j/a.png)" in d.body.toPlainText()  # nothing the server would refuse
    d.use_as_cover()
    assert d.content()["cover_photo_id"] == "p1" and "cover" in d.photos.item(0).text()


def test_the_preview_shows_what_an_approver_must_see_and_loads_nothing_else(qapp, fake, tmp_path):
    calls, _ = fake
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"x")
    body = (
        "## Why\n\n**bold** [shop](/shop) [out](https://x.in/a)\n\n![p](/media/j/a.png)\n\n"
        f"![local]({secret.as_uri()}) ![share](//evil/share/a.png)\n\n<b>raw</b>"
    )
    p = post(draft={**CONTENT, "body": body, "cover_photo_id": "p1"}, photos=[PHOTO])
    d = JournalEditor(None, p, may_publish=False)
    d.show_preview()
    text = d.preview.toPlainText()
    assert "Teak week" in text and "Why" in text and "<b>raw</b>" in text
    assert "Cover: Planks" in text
    assert "https://x.in/a" in d.links.text() and "/shop" in d.links.text()
    assert [c for c in calls if c[0] == "picture"] == [("picture", "/media/j/a.png")]
    own = d.preview.loadResource(2, QUrl("/media/j/a.png"))
    other = d.preview.loadResource(2, QUrl(secret.as_uri()))
    assert own.width() == 8 and other.width() == 1


def test_closing_with_unsaved_text_asks(qapp, fake, monkeypatch):
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    d = JournalEditor(None, post(), may_publish=False)
    d.show()
    d.body.setPlainText("Changed")
    d.reject()
    assert d.isVisible()
    d.reject()
    assert not d.isVisible()


@pytest.mark.parametrize("role,seen", [(UserRole.OWNER, True), (UserRole.MANAGER, True), (UserRole.SALES, False)])
def test_who_sees_the_journal(qapp, fake, monkeypatch, role, seen):
    monkeypatch.setattr(Session, "_role", role)
    w = MainWindow()
    w._sync_timer.stop()
    w._conn_timer.stop()
    assert ("Journal" in [label for _, label, _ in w._get_allowed_nav_items()]) is seen
    if seen:
        index = next(i for _, label, i in w.NAV_ITEMS if label == "Journal")
        assert isinstance(w.content_stack.widget(index), JournalScreen)
    w.close()


def test_a_journal_notification_opens_the_journal():
    assert ns.SCREEN_LABELS["journal"] == "Journal"


def test_the_preview_draws_the_cover_even_when_the_text_has_no_photo(qapp, fake):
    d = JournalEditor(None, post(draft={**CONTENT, "cover_photo_id": "p1"}, photos=[PHOTO]), may_publish=False)
    d.show_preview()
    drawn = []
    block = d.preview.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            if it.fragment().charFormat().isImageFormat():
                drawn.append(it.fragment().charFormat().toImageFormat().name())
            it += 1
        block = block.next()
    assert drawn == ["/media/j/a.png"]
