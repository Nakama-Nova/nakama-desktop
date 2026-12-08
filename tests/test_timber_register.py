"""The forest register dialog on the yard screen."""

from services.session import Session
from ui.timber_register import RegisterDialog
from ui.workers import wait_for_jobs

YARDS = [{"id": "y1", "name": "Main yard"}, {"id": "y2", "name": "Second yard"}]


class FakeSvc:
    def __init__(self):
        self.calls = []

    def licence(self, place_id):
        return {"y1": "SM/12", "y2": None}[place_id]

    def save_licence(self, place_id, number):
        self.calls.append(("save", place_id, number))

    def save_register_pdf(self, place_id, start, end):
        self.calls.append(("pdf", place_id, start, end))
        return "C:/tmp/register.pdf"


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


def open_dialog(qapp, monkeypatch, allowed, **kw):
    monkeypatch.setattr(Session, "_allowed", allowed)
    d = RegisterDialog(None, FakeSvc(), YARDS, **kw)
    settle(qapp)
    return d


def test_each_yard_shows_its_own_licence_and_prints_the_period(qapp, monkeypatch):
    d = open_dialog(qapp, monkeypatch, ["timber:master:write"])
    assert d.licence.text() == "SM/12"
    d.yard.setCurrentIndex(1)
    settle(qapp)
    assert d.licence.text() == ""
    opened = []
    d._open = opened.append
    d.licence.setText(" SM/13 ")
    d.save_btn.click()
    d.print_btn.click()
    settle(qapp)
    assert ("save", "y2", "SM/13") in d._svc.calls and opened == ["C:/tmp/register.pdf"]
    pdf = next(c for c in d._svc.calls if c[0] == "pdf")
    assert pdf[1] == "y2" and pdf[2].endswith("-01") and pdf[2] <= pdf[3]


def test_without_the_right_the_number_is_only_read(qapp, monkeypatch):
    d = open_dialog(qapp, monkeypatch, ["timber:lot:read"], place_id="y1")
    assert d.licence.isReadOnly() and d.save_btn.isHidden() and d.licence.text() == "SM/12"
