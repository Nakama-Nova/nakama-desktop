"""Staff ID cards: the QR on the card scans back to its code, the print dialog and the scan
screen work with a fake server, and the buttons show only for people who may use them."""

import pytest
from PyQt6.QtWidgets import QPushButton

from services import card_service
from services.api_client import APIError, ForbiddenError
from services.card_service import CardService, looks_like_card
from services.session import Session
from services.staff_service import StaffService
from ui import card_render
from ui.card_print_dialog import CardPrintDialog
from ui.card_scan_dialog import CardScanDialog, reason
from ui.staff_screen import StaffScreen
from ui.workers import wait_for_jobs

CODE = "nkm1.AbCdEfGhIjKlMnOpQrStUvWxYz012345"
PERSON = {"name": "Asha Kumar", "role": "Achari (carpenter)", "code": CODE}
PLACES = [
    {"id": "p1", "name": "Workshop", "latitude": 12.9, "longitude": 77.5, "is_active": True},
    {"id": "p2", "name": "Shop", "latitude": 12.95, "longitude": 77.6, "is_active": True},
]


def test_card_code_recognised():
    assert looks_like_card(CODE) and looks_like_card("  " + CODE + "\n")
    assert not looks_like_card("VS:VS-00123") and not looks_like_card("")


def test_the_qr_on_the_card_scans_to_its_code(qapp):
    zxingcpp = pytest.importorskip("zxingcpp")
    np = pytest.importorskip("numpy")
    from PyQt6.QtGui import QImage

    img = card_render.card_image(PERSON, dpi=400).convertToFormat(QImage.Format.Format_Grayscale8)
    arr = np.frombuffer(img.constBits().asstring(img.sizeInBytes()), np.uint8).reshape(img.height(), img.bytesPerLine())[:, : img.width()]
    assert {r.format.name: r.text for r in zxingcpp.read_barcodes(arr)}.get("QRCode") == CODE


@pytest.mark.parametrize("fmt", card_render.CARD_FORMATS, ids=lambda f: f.key)
def test_cards_fit_their_page(fmt):
    pw, ph = fmt.page
    for slot in range(fmt.per_page):
        x, y = fmt.origin(slot)
        assert x >= 0 and y >= 0 and x + fmt.w <= pw + 0.01 and y + fmt.h <= ph + 0.01


def test_card_pdf_is_written(qapp, tmp_path):
    out = tmp_path / "c.pdf"
    card_render.save_pdf(str(out), card_render.CARD_SHEET, [PERSON, PERSON])
    assert out.read_bytes().startswith(b"%PDF")


def test_print_dialog_saves_a_pdf(qapp, tmp_path, monkeypatch):
    from ui import card_print_dialog as mod

    opened = []
    monkeypatch.setattr(mod, "CARD_DIR", tmp_path)
    monkeypatch.setattr(mod.SalesService, "open_pdf", staticmethod(lambda p: opened.append(p)))
    d = CardPrintDialog(None, PERSON)
    d._pdf()
    assert len(opened) == 1 and opened[0].read_bytes().startswith(b"%PDF")


class FakeApi:
    def __init__(self):
        self.calls = []

    def _post(self, path, token, json=None, **kw):
        self.calls.append(("post", path, json, kw))
        return {"card": CODE} if path.endswith("/card") else {"user": {"full_name": "Asha"}}

    def _delete(self, path, token):
        self.calls.append(("delete", path))
        return True


def test_service_talks_to_the_right_routes(monkeypatch):
    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    api = FakeApi()
    svc = CardService(api)
    assert svc.issue("u1") == CODE
    svc.revoke("u1")
    svc.scan(f"  {CODE}\n", PLACES[0])
    assert api.calls[0][:2] == ("post", "/people/users/u1/card")
    assert api.calls[1] == ("delete", "/people/users/u1/card")
    _, path, body, kw = api.calls[2]
    assert path == "/attendance/scan" and kw == {"quiet": True}
    assert body == {"card": CODE, "latitude": 12.9, "longitude": 77.5, "accuracy_m": card_service.ACCURACY_M}


class FakeScan:
    def __init__(self, outcome):
        self.outcome, self.seen = outcome, []

    def scan(self, card, place):
        self.seen.append((card, place["id"]))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def scan_one(dialog, text, qapp):
    dialog.entry.setText(text)
    dialog._enter()
    wait_for_jobs()
    qapp.processEvents()


def test_scan_screen_marks_and_lists(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["attendance:presence:mark"])
    svc = FakeScan({"user": {"full_name": "Asha K"}})
    d = CardScanDialog(None, svc, PLACES)
    assert d.place.count() == 2
    scan_one(d, CODE, qapp)
    assert svc.seen == [(CODE, "p1")]
    assert "Asha K: present at Workshop" in d.log.item(0).text()
    assert d.entry.text() == ""  # ready for the next card


def test_scan_screen_refuses_other_codes_without_asking_the_server(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["attendance:presence:mark"])
    svc = FakeScan({})
    d = CardScanDialog(None, svc, PLACES)
    scan_one(d, "VS:VS-00123", qapp)
    assert svc.seen == [] and "not a staff ID card" in d.log.item(0).text()


def test_scan_screen_offers_only_places_the_person_may_mark_at(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", [])
    monkeypatch.setattr(Session, "_by_plant_unit", {"p2": ["attendance:presence:mark"]})
    d = CardScanDialog(None, FakeScan({}), PLACES)
    assert [d.place.itemText(i) for i in range(d.place.count())] == ["Shop"]
    monkeypatch.setattr(Session, "_by_plant_unit", {})
    d = CardScanDialog(None, FakeScan({}), PLACES)
    assert not d.entry.isEnabled()


@pytest.mark.parametrize(
    "exc,words",
    [
        (APIError(404, '{"detail": "Card not recognised"}'), "not recognised"),
        (ForbiddenError(403, "x"), "Not allowed"),
        (APIError(409, ""), "Already marked"),
        (ConnectionError(), "No connection"),
    ],
)
def test_reasons_are_in_plain_words(exc, words):
    assert words in reason(exc)


def test_scan_failure_is_shown_in_the_list(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["attendance:presence:mark"])
    d = CardScanDialog(None, FakeScan(APIError(404, "")), PLACES)
    scan_one(d, CODE, qapp)
    assert "not recognised" in d.log.item(0).text()


USERS = [{"id": "u1", "username": "asha", "full_name": "Asha", "email": "a@x.com", "role": "achari", "is_active": True, "base_daily_wage": "1"}]


@pytest.mark.parametrize("allowed,shown", [(["people:user:update"], True), (["people:user:read"], False)])
def test_staff_row_has_an_attendance_qr_button_only_for_those_who_may_issue(qapp, monkeypatch, allowed, shown):
    monkeypatch.setattr(Session, "_allowed", allowed)
    monkeypatch.setattr(StaffService, "me", lambda self: {"id": "u0", "username": "me", "role": "owner", "is_active": True})
    monkeypatch.setattr(StaffService, "users", lambda self: USERS)
    s = StaffScreen()
    s.refresh_data()
    more = s.table.cellWidget(0, s.COL_ACTIONS).findChildren(QPushButton)[1]
    assert ("Attendance QR" in [x.text() for x in more.menu().actions()]) is shown


def test_attendance_qr_button_issues_then_opens_the_print_dialog(qapp, monkeypatch, dialogs):
    from PyQt6.QtWidgets import QDialog

    import ui.staff_screen as mod

    monkeypatch.setattr(Session, "_allowed", ["people:user:update"])
    monkeypatch.setattr(StaffService, "me", lambda self: {"id": "u0", "username": "me", "role": "owner", "is_active": True})
    monkeypatch.setattr(StaffService, "users", lambda self: USERS)
    issued, shown = [], []
    monkeypatch.setattr(mod.CardService, "issue", lambda self, uid: issued.append(uid) or CODE)
    monkeypatch.setattr(mod.CardPrintDialog, "exec", lambda self: shown.append(self._person) or QDialog.DialogCode.Accepted)
    s = StaffScreen()
    s.refresh_data()
    s._scan_card(USERS[0])  # the "dialogs" fixture answers Yes to the confirmation
    assert issued == ["u1"]
    assert shown == [{"name": "Asha", "role": "Achari (carpenter)", "code": CODE}]
