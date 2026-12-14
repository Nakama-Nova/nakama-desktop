"""The statutory pay screen: choosing a person, the salary structure form, the month's
breakdown, the rates dialog, and who may see or change any of it."""

from decimal import Decimal

from datetime import date

import pytest
from PyQt6.QtCore import QDate

from services import statutory_service as ss
from services.session import Session
from services.statutory_service import StatutoryService
from ui import statutory_screen as scr
from ui.statutory_screen import RatesDialog, StatutoryScreen, breakdown_rows
from ui.workers import wait_for_jobs

ASHA = {"id": "u1", "username": "asha", "full_name": "Asha K", "is_active": True}
BALU = {"id": "u2", "username": "balu", "full_name": None, "is_active": True}
OFF = {"id": "u3", "username": "gone", "full_name": "Gone", "is_active": False}
STRUCT = {
    "id": "r1", "user_id": "u1", "effective_from": "2026-04-01", "basic": "10000.00", "da": "2000.00", "hra": "4000.00",
    "other_allowance": "2000.00", "pf_applicable": True, "pf_on_full_wage": False, "esi_applicable": True, "pt_state": "Karnataka",
}
PREVIEW = {
    "user_id": "u1", "month": "2026-11", "paid_days": "30", "basis_days": 30,
    "earned": {"basic": "10000", "da": "2000", "hra": "4000", "other_allowance": "2000"}, "gross": "18000",
    "pf": {"wage": "12000", "employee": "1440", "employer_eps": "1000", "employer_epf": "440", "edli": "60", "admin": "60"},
    "esi": {"applies": True, "wage": "18000", "employee": "135", "employer": "585"},
    "professional_tax": "0", "tds": None, "total_deductions": "1575", "net_pay": "16425", "employer_cost": "20145",
}


class FakeSvc:
    def __init__(self, history=None):
        self.history_rows, self.calls = history if history is not None else [STRUCT], []

    def history(self, uid):
        return self.history_rows

    def save_structure(self, uid, data):
        self.calls.append(("save", uid, data))
        return STRUCT

    def preview(self, uid, month, paid_days=None):
        self.calls.append(("preview", uid, month, paid_days))
        return PREVIEW

    def pt_states(self):
        return [{"state": "Andhra Pradesh", "half_yearly": False}, {"state": "Tamil Nadu", "half_yearly": True}]

    def rates(self):
        return [{"key": "pf.employee_pct", "value": "12.0000"}, {"key": "esi.wage_ceiling", "value": "21000.0000"}]


def _details(self, uid):
    return {"missing": ["PAN", "bank account"], "pan": None}


FakeSvc.details = _details
FakeSvc.save_details = lambda self, uid, data: self.calls.append(("details", uid, data))


class FakeStaff:
    def users(self):
        return [BALU, OFF, ASHA]


@pytest.fixture
def screen(qapp, monkeypatch):
    def build(allowed=("statutory:payroll:read", "statutory:structure:write"), history=None):
        monkeypatch.setattr(Session, "_allowed", list(allowed))
        s = StatutoryScreen(FakeSvc(history), FakeStaff())
        s.refresh_data()
        return s

    return build


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


def pick(s, qapp, name="Asha K"):
    row = next(i for i in range(s.people.count()) if s.people.item(i).text() == name)
    s.people.setCurrentRow(row)
    settle(qapp)


def test_people_are_listed_by_name_and_switched_off_ones_left_out(screen):
    s = screen()
    assert [s.people.item(i).text() for i in range(s.people.count())] == ["Asha K", "balu"]
    s.search.setText("as")
    assert [s.people.item(i).text() for i in range(s.people.count())] == ["Asha K"]


def test_choosing_a_person_fills_in_their_structure(screen, qapp):
    s = screen()
    assert not s.work_btn.isEnabled() and "Pick a person" in s.who.text()
    pick(s, qapp)
    assert s.basic.value() == 10000 and s.da.value() == 2000 and s.hra.value() == 4000 and s.other.value() == 2000
    assert s.pf.isChecked() and not s.pf_full.isChecked() and s.esi.isChecked() and s.pt.currentData() == "Karnataka"
    assert s.work_btn.isEnabled() and "from 2026-04-01: ₹18,000.00" in s.history.text()


def test_a_person_with_no_structure_starts_empty_with_a_hint(screen, qapp):
    s = screen(history=[])
    pick(s, qapp)
    assert s.basic.value() == 0 and s.pf.isChecked() and "No salary structure yet" in s.history.text()


def test_saving_sends_the_structure_with_exact_amounts(screen, qapp):
    s = screen()
    pick(s, qapp)
    s.basic.setValue(12500.5)
    s.pf_full.setChecked(True)
    s.pt.setCurrentIndex(0)
    s.from_date.setDate(QDate(2026, 12, 1))
    s._save()
    settle(qapp)
    kind, uid, data = s._svc.calls[0]
    assert (kind, uid) == ("save", "u1")
    assert data["basic"] == "12500.50" and data["pf_on_full_wage"] is True and data["pt_state"] is None
    assert data["effective_from"] == "2026-12-01"


def test_pf_on_the_full_wage_is_dropped_when_pf_is_off(screen, qapp):
    s = screen()
    pick(s, qapp)
    s.pf_full.setChecked(True)
    s.pf.setChecked(False)
    assert s._structure_data()["pf_on_full_wage"] is False


def test_working_out_a_month_sends_the_month_and_optional_days(screen, qapp):
    s = screen()
    pick(s, qapp)
    s.month.setDate(QDate(2026, 11, 1))
    s._work_out()
    settle(qapp)
    s.manual.setChecked(True)
    s.days.setValue(26.5)
    s._work_out()
    settle(qapp)
    assert [c for c in s._svc.calls if c[0] == "preview"] == [("preview", "u1", "2026-11", None), ("preview", "u1", "2026-11", 26.5)]


def test_the_breakdown_table_shows_gross_deductions_net_and_the_employer_side(screen, qapp):
    s = screen()
    pick(s, qapp)
    s._work_out()
    settle(qapp)
    shown = {s.result.item(r, 0).text(): s.result.item(r, 1).text() for r in range(s.result.rowCount())}
    assert shown["Gross pay"] == "₹18,000.00" and shown["Net pay"] == "₹16,425.00"
    assert shown["PF, employee (on ₹12,000.00)"] == "- ₹1,440.00" and shown["ESI, employee"] == "- ₹135.00"
    assert shown["Income tax (TDS)"] == "not worked out yet" and shown["Cost to the business"] == "₹20,145.00"
    assert shown["PF pension (EPS)"] == "₹1,000.00" and shown["ESI, employer"] == "₹585.00"


def test_a_month_where_esi_does_not_apply_says_so():
    rows = dict((a, b) for a, b, _ in breakdown_rows({**PREVIEW, "esi": {"applies": False, "wage": "0", "employee": "0", "employer": "0"}}))
    assert rows["ESI, employee (not applicable)"] == "- ₹0.00"


def test_rates_are_shown_in_words(qapp):
    d = RatesDialog(None, FakeSvc().rates())
    assert d.table.item(0, 0).text() == "PF, employee share (% of PF wage)" and d.table.item(0, 1).text() == "12"
    assert d.table.item(1, 1).text() == "21000"


def test_someone_who_can_only_read_cannot_save(screen, qapp):
    s = screen(allowed=("statutory:payroll:read",))
    pick(s, qapp)
    assert s.save_btn.isHidden() and s.work_btn.isEnabled()


def test_a_refusal_is_shown_in_plain_words(screen, qapp, dialogs):
    from services.api_client import APIError

    s = screen()
    pick(s, qapp)

    def refuse(*a, **k):
        raise APIError(404, '{"detail": "This person has no salary structure yet. Set one first."}')

    s._svc.preview = refuse
    s._work_out()
    settle(qapp)
    assert any("no salary structure yet" in text for _k, _t, text in dialogs)


def test_the_service_talks_to_the_right_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path, params))
            return []

        def _put(self, path, token, json=None):
            calls.append(("put", path, json))
            return {}

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    svc = StatutoryService(Api())
    svc.history("u1")
    svc.save_structure("u1", {"basic": "1"})
    svc.preview("u1", "2026-11")
    svc.preview("u1", "2026-11", Decimal("26.5"))
    svc.rates()
    assert calls[0] == ("get", "/statutory/structure/u1", None)
    assert calls[1] == ("put", "/statutory/structure/u1", {"basic": "1"})
    assert calls[2] == ("get", "/statutory/preview", {"user_id": "u1", "month": "2026-11"})
    assert calls[3][2] == {"user_id": "u1", "month": "2026-11", "paid_days": "26.5"}
    assert calls[4][1] == "/statutory/rates"


def test_the_month_helpers():
    assert ss.month_text(2026, 3) == "2026-03" and ss.days_in(2026, 2) == 28 and ss.days_in(2028, 2) == 29
    assert scr.NOTICE.startswith("Check the rates with your accountant")


def test_the_professional_tax_states_come_from_the_server(screen):
    s = screen()
    states = [s.pt.itemText(i) for i in range(s.pt.count())]
    assert states == ["None (no professional tax)", "Andhra Pradesh", "Tamil Nadu"]


def test_a_new_structure_starts_with_the_state_of_the_place_they_work_at(screen, qapp, monkeypatch):
    from services.places_service import PlacesService

    monkeypatch.setattr(PlacesService, "places", lambda self: [{"id": "p1", "name": "Vizag", "state": "Tamil Nadu"}])
    monkeypatch.setattr(FakeStaff, "users", lambda self: [{**ASHA, "plant_unit_id": "p1"}])
    s = screen(history=[])
    pick(s, qapp)
    assert s.pt.currentData() == "Tamil Nadu"
    # a saved structure keeps its own state, wherever the person works now
    s2 = screen(history=[{**STRUCT, "pt_state": "Andhra Pradesh"}])
    pick(s2, qapp)
    assert s2.pt.currentData() == "Andhra Pradesh"


def test_a_half_yearly_tax_is_marked_as_an_estimate():
    shown = dict((a, b) for a, b, _ in breakdown_rows({**PREVIEW, "professional_tax": "1250", "pt_estimated": True}))
    assert shown["Professional tax (half-yearly: estimated from this month's pay)"] == "- ₹1,250.00"
    assert "Professional tax" in dict((a, b) for a, b, _ in breakdown_rows(PREVIEW))


def test_the_place_form_asks_for_the_state(qapp):
    from ui.places_screen import PlaceDialog

    d = PlaceDialog(None, {"name": "Vizag", "code": "VZ", "kind": "shop", "latitude": 17.7, "longitude": 83.2, "radius_m": 30, "state": "Andhra Pradesh"})
    assert d.state.currentText() == "Andhra Pradesh" and d.get_data()["state"] == "Andhra Pradesh"
    d.state.setCurrentText("")
    assert d.get_data()["state"] == ""  # blank clears it on the server


def monthly(monkeypatch, amount="18000"):
    monkeypatch.setattr(FakeStaff, "users", lambda self: [{**ASHA, "pay_type": "monthly", "pay_amount": amount}, {"id": "o", "username": "boss", "role": "owner", "is_active": True}])


def test_a_new_structure_is_filled_from_the_monthly_salary_and_owners_are_left_out(screen, qapp, monkeypatch):
    monthly(monkeypatch)
    s = screen(history=[])
    assert [s.people.item(i).text() for i in range(s.people.count())] == ["Asha K"]
    pick(s, qapp)
    assert s.basic.value() == 9000 and s.other.value() == 9000 and s.da.value() == 0
    assert "staff form" in s.history.text() and s.use_pay_btn.isHidden()


def test_a_structure_that_differs_from_the_staff_form_says_so(screen, qapp, monkeypatch):
    monthly(monkeypatch, "25000")
    s = screen()
    pick(s, qapp)
    assert s.basic.value() == 10000 and "totals" in s.history.text() and not s.use_pay_btn.isHidden()
    s.use_pay_btn.click()
    assert s.basic.value() == 12500 and s.other.value() == 12500


def test_what_is_still_needed_from_a_full_time_person_is_said(screen, qapp, monkeypatch):
    s = screen()
    pick(s, qapp)
    assert "PAN, bank account" in s.details_note.text() and not s.details_btn.isHidden()
    monkeypatch.setattr(scr.FieldDialog, "exec", lambda self: 1)
    monkeypatch.setattr(scr.FieldDialog, "data", lambda self: {"pan": "ABCDE1234F"})
    s.details_btn.click()
    for _ in range(3):
        settle(qapp)
    assert ("details", "u1", {"pan": "ABCDE1234F"}) in s._svc.calls


def test_a_part_timer_starts_with_pf_and_esi_off_and_a_caution(screen, qapp, monkeypatch):
    monkeypatch.setattr(FakeStaff, "users", lambda self: [{**ASHA, "employment": "part_time"}])
    s = screen(history=[])
    pick(s, qapp)
    assert not s.pf.isChecked() and not s.esi.isChecked() and "accountant" in s.history.text()
    assert s.details_note.isHidden()


def test_the_month_files_window_says_what_is_in_them_and_saves(qapp, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QFileDialog, QMessageBox

    from ui.statutory_screen import FilesDialog

    saved = []

    class Svc:
        def today(self):
            return date(2026, 12, 13)

        def month_files(self, month):
            return {"month": month, "esi_people": 2, "esi_wages": "30000", "esi_employee": "225", "esi_employer": "975", "pf_people": 1, "pf_employee": "1800", "pf_employer": "1800", "missing_esi_number": ["Sita"], "missing_uan": [], "no_days_marked": []}

        def save_file(self, kind, month, path):
            saved.append((kind, month, path))
            return path

    d = FilesDialog(None, Svc())
    assert d.month_value() == "2026-11"  # last month is the one being filed
    assert "no ESI number: Sita" in d.summary.text() and "PF: 1 people" in d.summary.text()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / a[2]), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    d.save("esi")
    d.save("pf")
    assert [(k, m) for k, m, _ in saved] == [("esi", "2026-11"), ("pf", "2026-11")]
    assert saved[0][2].endswith("ESI-2026-11.csv") and saved[1][2].endswith("PF-ECR-2026-11.txt")
