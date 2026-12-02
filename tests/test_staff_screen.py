"""Staff screen: list, add, edit, switch off, passwords, and who sees it."""

import pytest
from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton

from services.enums import UserRole
from services.session import Session
from services.staff_service import StaffService
from ui.main_window import MainWindow
from ui.staff_screen import PasswordDialog, StaffDialog, StaffScreen, password_problem, pay_text

ME = {"id": "u0", "username": "owner", "full_name": "Shop Owner", "email": "o@x.com", "role": "owner", "is_active": True, "base_daily_wage": "0"}
ASHA = {"id": "u1", "username": "asha", "full_name": "Asha K", "email": "a@x.com", "phone": "98765", "role": "achari", "is_active": True, "base_daily_wage": "800"}
OLD = {"id": "u2", "username": "ravi", "full_name": None, "email": "r@x.com", "role": "worker", "is_active": False, "base_daily_wage": "500"}


@pytest.fixture
def fake(monkeypatch):
    calls = []
    monkeypatch.setattr(StaffService, "me", lambda self: ME)
    monkeypatch.setattr(StaffService, "users", lambda self: [OLD, ASHA, ME])
    monkeypatch.setattr(StaffService, "update", lambda self, uid, data: calls.append(("update", uid, data)))
    monkeypatch.setattr(StaffService, "create", lambda self, data: calls.append(("create", data)))
    monkeypatch.setattr(StaffService, "send_invite", lambda self, uid: calls.append(("invite", uid)))
    return calls


def menu(screen, row):
    more = screen.table.cellWidget(row, screen.COL_ACTIONS).findChildren(QPushButton)[1]
    return {a.text(): a for a in more.menu().actions()}


def buttons(screen, row):
    """Every action on the row: the Edit button, then what is under More."""
    return ["Edit", *menu(screen, row)]


def test_lists_active_people_first_and_marks_you(qapp, fake):
    s = StaffScreen()
    s.refresh_data()
    names = [s.table.item(r, s.COL_USER).text() for r in range(3)]
    assert names == ["asha", "owner", "ravi"]  # active first, then switched off
    assert "(you)" in s.table.item(1, s.COL_NAME).text()
    assert s.table.item(0, s.COL_ROLE).text() == "Achari (carpenter)"
    assert s.table.item(0, s.COL_WAGE).text() == "₹800"
    assert s.table.item(2, s.COL_STATUS).text() == "Switched off"


def test_you_cannot_switch_yourself_off(qapp, fake):
    s = StaffScreen()
    s.refresh_data()
    assert buttons(s, 1) == ["Edit", "Email code", "ID card", "Attendance QR", "Record"]  # row 1 is you
    assert buttons(s, 0) == ["Edit", "Email code", "Extra roles", "Switch off", "ID card", "Attendance QR", "Record"]
    assert buttons(s, 2)[-4] == "Switch on"


def test_switch_off_asks_first_then_sends_only_the_flag(qapp, fake, monkeypatch):
    s = StaffScreen()
    s.refresh_data()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.No))
    menu(s, 0)["Switch off"].trigger()
    assert fake == []  # said no
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    menu(s, 0)["Switch off"].trigger()
    assert fake == [("update", "u1", {"is_active": False})]


def test_add_staff_collects_login_details_and_wage(qapp):
    d = StaffDialog(None)
    d.username.setText("kavya")
    d.full_name.setText("Kavya R")
    d.email.setText("k@x.com")
    d.role.setCurrentIndex(d.role.findData("sales"))
    d.wage.setValue(700)
    assert not hasattr(d, "password")  # the owner never types a password: the person is emailed a code
    data = d.get_data()
    assert data == {
        "username": "kavya", "full_name": "Kavya R", "email": "k@x.com",
        "phone": None, "base_daily_wage": 700.0, "overtime_rate_per_hour": None, "role": "sales",
    }


def test_editing_yourself_never_sends_a_role(qapp):
    d = StaffDialog(None, ME, is_me=True)
    assert not d.role.isEnabled() and not d.username.isEnabled()
    assert "role" not in d.get_data() and "password" not in d.get_data()
    other = StaffDialog(None, ASHA)
    assert other.get_data()["role"] == "achari"


def test_password_rules():
    assert password_problem("short", "short") is not None
    assert "match" in password_problem("LongEnough1", "Different12")
    assert password_problem("LongEnough1", "LongEnough1") is None


def test_password_dialog_refuses_a_mismatch(qapp, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2])))
    d = PasswordDialog(None, "New password", ask_current=True)
    d.new.setText("LongEnough1")
    d.repeat.setText("nope")
    d._check()
    assert warned and "match" in warned[0] and d.result() == 0


@pytest.mark.parametrize(
    "role,sees",
    [(UserRole.OWNER, True), (UserRole.MANAGER, False), (UserRole.SALES, False), (UserRole.ACHARI, False), (UserRole.WORKER, False)],
)
def test_only_the_owner_sees_staff_in_the_menu(qapp, monkeypatch, role, sees):
    monkeypatch.setattr(Session, "_role", role)
    w = MainWindow()
    w._sync_timer.stop()
    assert ("Staff" in [label for _, label, _ in w._get_allowed_nav_items()]) is sees


def test_emailing_a_code_asks_the_server_and_tells_the_owner(qapp, fake, dialogs):
    s = StaffScreen()
    s.refresh_data()
    menu(s, 0)["Email code"].trigger()
    assert fake == [("invite", "u1")]
    assert dialogs and dialogs[0][1] == "Code sent"


def test_a_person_added_while_email_is_down_is_kept_and_the_owner_is_told(qapp, monkeypatch, dialogs):
    from services.api_client import APIError

    def refuse(self, data):
        raise APIError(503, '{"detail": "Email is not set up yet"}')

    monkeypatch.setattr(StaffService, "me", lambda self: ME)
    monkeypatch.setattr(StaffService, "users", lambda self: [ME])
    monkeypatch.setattr(StaffService, "create", refuse)
    monkeypatch.setattr(StaffDialog, "exec", lambda self: 1)
    monkeypatch.setattr(StaffDialog, "get_data", lambda self: {"username": "kavya", "full_name": "Kavya", "email": "k@x.com"})
    s = StaffScreen()
    s._add()
    assert dialogs and "Added, but the email did not go" in dialogs[0][1]
    assert "Email is not set up yet" in dialogs[0][2]


# ---------------------------------------------------------------- pay types (docs/HR_CONTRACT.md, H2)
def test_an_older_server_keeps_the_daily_wage_form(qapp):
    d = StaffDialog(None, ASHA)
    assert "pay_type" not in d.get_data() and "base_daily_wage" in d.get_data()
    assert d.pay_type.parent() is None or not d.pay_type.isVisibleTo(d)  # not on the form


def test_a_server_with_pay_types_gets_the_type_and_the_rate(qapp):
    d = StaffDialog(None, {**ASHA, "pay_type": "monthly", "pay_amount": "18000", "employment": "part_time"}, pay_types=True)
    assert d.pay_type.currentData() == "monthly" and d.employment.currentData() == "part_time" and d.wage.value() == 18000
    assert d.wage.suffix() == " / month"
    data = d.get_data()
    assert (data["pay_type"], data["pay_amount"], data["employment"]) == ("monthly", 18000, "part_time")
    assert "base_daily_wage" not in data  # the server works the daily figure out
    d.pay_type.setCurrentIndex(d.pay_type.findData("daily"))
    assert d.get_data()["base_daily_wage"] == 18000 and d.wage.suffix() == " / day"


def test_salary_history_lists_rates_and_saves_a_new_one(qapp):
    from ui.staff_screen import WageHistoryDialog

    class Svc:
        added = []

        def wages(self, uid):
            return [{"effective_from": "2026-04-01", "pay_type": "daily", "amount": "600", "note": "start"}]

        def add_wage(self, uid, data):
            self.added.append((uid, data))

    svc = Svc()
    d = WageHistoryDialog(None, ASHA, svc)
    assert d.table.rowCount() == 1 and d.table.item(0, 1).text() == "Daily wage" and d.table.item(0, 2).text() == "₹600.00"
    d.pay_type.setCurrentIndex(d.pay_type.findData("monthly"))
    d.amount.setValue(18000)
    d._add()
    uid, data = svc.added[0]
    assert uid == ASHA["id"] and data["pay_type"] == "monthly" and data["amount"] == 18000 and "effective_from" in data


def test_a_person_whose_pay_the_server_hid_is_not_given_pay_fields_to_overwrite(qapp):
    d = StaffDialog(None, {**ASHA, "pay_type": None, "pay_amount": None}, pay_types=True)  # null: this user may not read pay
    data = d.get_data()
    assert "pay_type" not in data and "pay_amount" not in data


# ------------------------------------------------------------------ home place and attendance card
PLACES = [{"id": "p1", "name": "Workshop"}, {"id": "p2", "name": "Showroom"}]


def with_home_places(monkeypatch):
    """A server that knows home places: its users carry plant_unit_id."""
    from services.places_service import PlacesService

    monkeypatch.setattr(StaffService, "users", lambda self: [{**u, "plant_unit_id": "p1" if u["username"] == "asha" else None} for u in (OLD, ASHA, ME)])
    monkeypatch.setattr(PlacesService, "places", lambda self: PLACES)


def test_the_form_offers_the_home_place_and_sends_it(qapp, fake, monkeypatch):
    from ui.staff_screen import StaffDialog

    with_home_places(monkeypatch)
    s = StaffScreen()
    s.refresh_data()
    asha = next(u for u in s._rows if u["username"] == "asha")
    d = StaffDialog(s, asha, places=s._home_choices())
    assert d.place.currentData() == "p1" and d.get_data()["plant_unit_id"] == "p1"
    d.place.setCurrentIndex(d.place.findData(None))
    assert d.get_data()["plant_unit_id"] is None  # cleared on purpose


def test_an_older_server_without_home_places_gets_no_picker(qapp, fake):
    from ui.staff_screen import StaffDialog

    s = StaffScreen()
    s.refresh_data()
    assert s._home_choices() is None
    d = StaffDialog(s, ASHA, places=None)
    assert d.place is None and "plant_unit_id" not in d.get_data()  # left out, so the server keeps what it has


def test_issuing_a_card_asks_first_then_shows_the_qr_once(qapp, fake, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    import ui.staff_screen as ss

    with_home_places(monkeypatch)
    shown = []
    monkeypatch.setattr(StaffService, "issue_card", lambda self, uid: "nkm1.abc")
    monkeypatch.setattr(ss.CardCodeDialog, "exec", lambda self: shown.append(self.code))
    answers = iter([QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes])
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: next(answers)))
    s = StaffScreen()
    s.refresh_data()
    asha = next(u for u in s._rows if u["username"] == "asha")
    s._card_code(asha)
    assert shown == []  # said no
    s._card_code(asha)
    assert shown == ["nkm1.abc"]


def test_the_card_qr_is_a_real_image(qapp):
    from ui.staff_screen import qr_image

    image = qr_image("nkm1.abc")
    assert image.width() == image.height() > 100


# ------------------------------------------------------------------ cards and chips (server PR 151)
CREDS = [
    {"id": "c1", "kind": "qr", "label": None, "created_at": "2026-12-01T10:00:00Z", "revoked_at": None},
    {"id": "c2", "kind": "rfid", "label": "Blue card", "created_at": "2026-11-20T10:00:00Z", "revoked_at": "2026-11-25T10:00:00Z"},
]


def _wait(cond, seconds=5.0):
    import time

    from PyQt6.QtCore import QCoreApplication

    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return cond()


def test_the_dialog_lists_cards_and_chips_with_cancelled_ones_marked(qapp, monkeypatch):
    from ui.staff_screen import CredentialsDialog

    monkeypatch.setattr(StaffService, "credentials", lambda self, uid: CREDS)
    d = CredentialsDialog(None, ASHA, StaffService(), lambda u: None)
    assert _wait(lambda: d.table.rowCount() == 2)
    assert [d.table.item(r, 3).text() for r in range(2)] == ["Working", "Cancelled"]
    assert d.table.item(1, 0).text() == "RFID chip" and "1 working" in d.note.text()


def test_linking_a_chip_sends_the_number_and_a_clash_stays_in_the_form(qapp, monkeypatch):
    import json

    from services import api_client
    from services.api_client import APIError
    from ui.staff_screen import CredentialsDialog, RfidDialog

    monkeypatch.setattr(StaffService, "credentials", lambda self, uid: [])
    sent = []

    def link(self, uid_, uid, label):
        sent.append((uid_, uid, label))
        if uid == "04:A3:1F:9B":
            return {"id": "c9", "kind": "rfid"}
        api_client._local.reports.append(APIError(409, json.dumps({"detail": "That chip is already linked to someone else"})))
        raise APIError(409, json.dumps({"detail": "That chip is already linked to someone else"}))

    monkeypatch.setattr(StaffService, "link_rfid", link)
    d = CredentialsDialog(None, ASHA, StaffService(), lambda u: None)
    seen = {}

    def exec_(self):
        self.uid.setText("04:A3:1F:00")
        self.accept()
        assert _wait(lambda: "already linked" in " ".join(l.text() for l in self.findChildren(QLabel)))
        seen["kept"] = self.uid.text()  # the form is still open with what was typed
        self.uid.setText("04:A3:1F:9B")
        self.accept()
        assert _wait(lambda: self.result() == QDialog.DialogCode.Accepted)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(RfidDialog, "exec", exec_)
    d._link()
    assert seen["kept"] == "04:A3:1F:00" and [s[1] for s in sent] == ["04:A3:1F:00", "04:A3:1F:9B"]


def test_cancelling_asks_first_and_only_a_working_one_can_be_cancelled(qapp, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    from ui.staff_screen import CredentialsDialog

    monkeypatch.setattr(StaffService, "credentials", lambda self, uid: CREDS)
    revoked = []
    monkeypatch.setattr(StaffService, "revoke_credential", lambda self, uid, cid: revoked.append(cid) or True)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    d = CredentialsDialog(None, ASHA, StaffService(), lambda u: None)
    assert _wait(lambda: d.table.rowCount() == 2)
    d.table.selectRow(1)
    d._cancel()
    assert revoked == []  # already cancelled
    d.table.selectRow(0)
    d._cancel()
    assert revoked == ["c1"]


def test_an_older_server_without_the_list_says_so(qapp, monkeypatch):
    from services.api_client import APIError
    from ui.staff_screen import CredentialsDialog

    def old(self, uid):
        raise APIError(404, '{"detail": "Not Found"}')

    monkeypatch.setattr(StaffService, "credentials", old)
    d = CredentialsDialog(None, ASHA, StaffService(), lambda u: None)
    assert _wait(lambda: "cannot list" in d.note.text()) and not d.rfid_btn.isEnabled()


def test_an_owner_draws_no_pay(qapp):
    d = StaffDialog(None, {**ME, "pay_type": "monthly", "pay_amount": "18000", "paid_without_attendance": True}, is_me=True, pay_types=True)
    assert d.wage.isHidden() and d.pay_type.isHidden() and not d.owner_note.isHidden()
    data = d.get_data()
    assert data["pay_amount"] == 0 and data["base_daily_wage"] == 0 and data["paid_without_attendance"] is False
    other = StaffDialog(None, ASHA)
    assert not other.wage.isHidden() and other.owner_note.isHidden()
    other.role.setCurrentIndex(other.role.findData("owner"))
    assert other.wage.isHidden()


def test_the_pay_column_says_how_someone_is_paid():
    assert pay_text({"role": "owner", "base_daily_wage": "581"}) == "—"
    assert pay_text({"role": "worker", "pay_type": "monthly", "pay_amount": "18000"}) == "₹18,000 / month"
    assert pay_text({"role": "worker", "pay_type": "daily", "base_daily_wage": "700"}) == "₹700"
