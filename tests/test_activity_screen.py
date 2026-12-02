"""The activity log screen: what a line shows, the filters, this computer's id and place."""

import pytest
from PyQt6.QtWidgets import QInputDialog

from services import activity_service as acts
from services import app_settings
from services.session import Session
from ui.activity_screen import ActivityScreen
from ui.workers import wait_for_jobs

LINE = {
    "id": "1", "at": "2026-12-02T10:30:05+00:00", "user_id": "u1", "who": "asha", "action": "Create sale", "method": "POST",
    "path": "/sales/", "target": None, "status": 200, "ip": "1.2.3.4", "device_name": "Counter PC", "place_id": "p1",
    "latitude": None, "longitude": None, "details": {"discount": "50", "items": 2, "note": None},
}
BAD = {**LINE, "id": "2", "user_id": None, "who": "stranger", "action": "Login", "status": 401, "place_id": None, "latitude": "13.44", "longitude": "79.55"}


class Svc:
    def __init__(self):
        self.asked, self.set = [], []

    def lines(self, day, user_id=None, q=None, limit=500):
        self.asked.append((day, user_id, q))
        return [LINE, BAD]

    def set_device(self, dev, name, place_id):
        self.set.append((dev, name, place_id))


class Staff:
    def users(self):
        return [{"id": "u1", "username": "asha", "full_name": "Asha K"}]


class Places:
    def places(self):
        return [{"id": "p1", "name": "Puttur shop"}]


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    s = ActivityScreen(Svc(), Staff(), Places())
    s.refresh_data()
    return s


def row(s, r):
    return [s.table.item(r, c).text() for c in range(s.table.columnCount())]


def test_a_line_says_who_did_what_from_where(screen):
    assert row(screen, 0)[1:] == ["Asha K", "Create sale", "Done", "Counter PC", "Puttur shop", "1.2.3.4", "discount: 50, items: 2"]
    assert row(screen, 1)[1:4] == ["stranger", "Login", "Sign-in refused"] and row(screen, 1)[5] == "(13.4400, 79.5500)"


def test_the_filters_go_to_the_server(screen, qapp):
    screen.search.setText("delete")
    screen.person.setCurrentIndex(1)
    wait_for_jobs()
    qapp.processEvents()
    assert screen._svc.asked[-1][1:] == ("u1", "delete")


def test_this_computer_is_given_a_place(screen, qapp, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a: ("Puttur shop", True)))
    screen._set_place()
    wait_for_jobs()
    assert screen._svc.set[0][2] == "p1" and screen._svc.set[0][0] == acts.device_id()


def test_the_computer_keeps_one_id_and_sends_plain_headers(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "settings_path", lambda: tmp_path / "s.json")
    first = acts.device_headers()
    assert first == acts.device_headers() and len(first["X-Device-Id"]) == 32
    monkeypatch.setattr(acts.platform, "node", lambda: "\u0c15\u0c4c\u0c02\u0c1f\u0c30\u0c4d")
    assert acts.device_name() == "Computer"


@pytest.mark.parametrize("status,word", [(200, "Done"), (403, "Not allowed"), (422, "Refused"), (500, "Failed")])
def test_results_in_words(status, word):
    assert acts.result_text(status) == word


def test_the_service_asks_the_right_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append((path, params))

        def _put(self, path, token, json=None):
            calls.append((path, json))

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = acts.ActivityService(Api())
    svc.lines("2026-12-02", None, "sale")
    svc.set_device("abc", "PC", None)
    assert calls == [("/activity/", {"day": "2026-12-02", "limit": 500, "q": "sale"}), ("/activity/devices/abc", {"name": "PC", "place_id": None})]


def test_double_click_shows_everything_kept(screen, dialogs):
    screen.table.cellDoubleClicked.emit(0, 0)
    assert any("Sent: discount: 50, items: 2" in text for _k, _t, text in dialogs)


def test_what_was_sent_is_cut_to_fit():
    assert acts.sent_text(None) == "" and acts.sent_text({"a": "x" * 100}, 20).endswith("...")


def test_screens_are_reported_only_by_the_real_program(monkeypatch):
    calls = []

    class Api:
        def _post(self, path, token, json=None, quiet=False):
            calls.append((path, json, quiet))
            raise RuntimeError("old server")

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    acts.report("screen", "New Bill", api=Api(), wait=True)
    assert calls == []
    monkeypatch.setattr(acts, "_reporting", True)
    acts.report("screen", "New Bill", api=Api(), wait=True)  # the failure stays quiet
    assert calls == [("/activity/seen", {"event": "screen", "screen": "New Bill"}, True)]
