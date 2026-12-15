"""Demolition contracts: the statement in words, the forms, the lists and who may change them."""

import pytest
from PyQt6.QtWidgets import QInputDialog

from services import demolition_service as ds
from services.session import Session
from ui.demolition_screen import COST, FOUND, PAYMENT, DemolitionScreen, building_fields, tidy
from ui.field_dialog import FieldDialog
from ui.workers import wait_for_jobs

B = {"id": "b1", "code": "DM-0001", "name": "Old tahsil office", "client_kind": "government", "client_name": "Revenue dept", "address": "Puttur",
     "order_no": "TN-7", "status": "working", "place_id": "p1", "direction": "we_pay", "tax_note": "GST as advised"}
S = {
    "building": B,
    "money": {"direction": "we_pay", "agreed": "400000", "paid": "250000", "payments": 2, "balance": "150000", "deposit_held": "40000"},
    "spent": {"by_kind": {"load": "38000"}, "labour_days": "142.00", "labour": "86500", "total": "124500"},
    "got": [{"kind": "beam", "wood": "burma_teak", "unit": "cft", "quantity": "118.000"}, {"kind": "simhadwaram", "wood": None, "unit": "pc", "quantity": "2.000"}],
    "sold": "310000", "sold_tax": "0", "yard_estimate": "425000", "cash_result": "-64500", "result_with_yard": "360500",
    "dues": [{"id": "d1", "due_date": "2027-01-15", "amount": "150000", "note": None}],
    "payments": [{"id": "y1", "paid_on": "2026-12-01", "amount": "250000", "purpose": "price", "method": "bank", "reference": "NEFT 1", "voided_at": None, "void_reason": None},
                 {"id": "y2", "paid_on": "2026-12-01", "amount": "5", "purpose": "price", "method": "cash", "reference": None, "voided_at": "x", "void_reason": "typo"}],
    "costs": [{"id": "c1", "spent_on": "2026-12-01", "kind": "load", "amount": "38000", "payee": "Ravi", "vehicle_no": "AP03 1", "trips": 19, "note": None, "voided_at": None, "void_reason": None}],
    "recovered": [{"id": "r1", "kind": "beam", "wood": "burma_teak", "description": "long beams", "quantity": "118.000", "unit": "cft", "estimated_value": "425000", "state": "in_yard", "sold_amount": None, "sale_reference": None}],
}


class Svc:
    def __init__(self):
        self.calls = []

    def buildings(self):
        return [B]

    def partners(self, bid):
        return {}

    def statement(self, bid):
        return S

    def undo(self, what, row_id, why):
        self.calls.append(("undo", what, row_id, why))

    def add(self, bid, what, data):
        self.calls.append(("add", bid, what, data))

    def save_statement_pdf(self, building):
        self.calls.append(("pdf", building["id"]))
        return "C:/tmp/DM-0001-statement.pdf"

    def save_buildings_pdf(self):
        self.calls.append(("pdf-all",))
        return "C:/tmp/demolition-buildings.pdf"

    def save_unsold_pdf(self):
        self.calls.append(("pdf-unsold",))
        return "C:/tmp/demolition-unsold.pdf"


class Places:
    def places(self):
        return [{"id": "p1", "name": "Puttur godown"}]


def settle(qapp):
    for _ in range(4):
        wait_for_jobs()
        qapp.processEvents()


@pytest.fixture
def screen(qapp, monkeypatch):
    def build(allowed=("*",)):
        monkeypatch.setattr(Session, "_allowed", list(allowed))
        s = DemolitionScreen(Svc(), Places())
        s.refresh_data()
        settle(qapp)
        return s

    return build


def test_the_statement_reads_as_money_costs_got_sold_and_result():
    text = ds.summary(S)
    assert "paid ₹2,50,000.00 in 2 payment(s)" in text and "Deposit to get back" in text
    assert "coolies ₹86,500.00 (142 days)" in text and "Burma teak beam 118 cft" in text and "simhadwaram 2 pc" in text
    assert "counting what is unsold (an estimate)" in text


def test_a_building_is_shown_with_its_lists_and_undone_entries_have_no_button(screen):
    s = screen()
    assert "DM-0001" in s.list.item(0).text() and "Tax: GST as advised" in s.summary.text()
    assert s.payments.cellWidget(0, 5) is not None and s.payments.cellWidget(1, 5) is None
    assert "Undone: typo" == s.payments.item(1, 4).text() and "19 trip(s)" in s.costs.item(0, 4).text()
    assert s.found.item(0, 0).text() == "Burma teak Beam"


def test_undo_needs_a_reason(screen, qapp, monkeypatch, dialogs):
    s = screen()
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a: ("wrong one", True)))
    s.costs.cellWidget(0, 5).click()
    settle(qapp)
    assert ("undo", "costs", "c1", "wrong one") in s._svc.calls


def test_someone_who_may_only_look_gets_no_buttons(screen):
    s = screen(allowed=(ds.READ,))
    assert s.add_btn.isHidden() and s.pay_btn.isHidden() and s.cost_btn.isHidden() and s.costs.cellWidget(0, 5) is None


def test_forms_require_what_matters_and_tidy_the_answers(qapp):
    d = FieldDialog(None, "Payment", PAYMENT)
    assert "Amount" in d.problem()
    d.widgets["amount"].setValue(1000)
    assert d.problem() == "" and d.data()["amount"] == "1000.00" and d.data()["reference"] is None
    c = FieldDialog(None, "Cost", COST)
    c.widgets["amount"].setValue(5)
    c.widgets["trips"].setText("two")
    assert "whole number" in tidy("costs", c.data())[1]
    c.widgets["trips"].setText("3")
    assert tidy("costs", c.data())[0]["trips"] == 3
    f = FieldDialog(None, "Found", FOUND, S["recovered"][0])
    assert f.data()["quantity"] == "118.000" and f.data()["wood"] == "burma_teak"
    f.widgets["state"].setCurrentIndex(f.widgets["state"].findData("sold"))
    assert "bill or receipt" in tidy("recovered", f.data())[1]
    b = FieldDialog(None, "Building", building_fields([{"id": "p1", "name": "Puttur"}]))
    assert "Building" in b.problem() and b.data()["deadline"] is None


def test_the_service_uses_the_demolition_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(path)

        def _post(self, path, token, json=None):
            calls.append(path)

        def _put(self, path, token, json=None):
            calls.append(path)

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    s = ds.DemolitionService(Api())
    s.buildings(), s.statement("b"), s.save_building({}), s.save_building({}, "b"), s.add("b", "costs", {}), s.undo("costs", "c", "why"), s.edit_recovered("r", {})
    assert calls == ["/demolition/buildings", "/demolition/buildings/b/statement", "/demolition/buildings", "/demolition/buildings/b",
                     "/demolition/buildings/b/costs", "/demolition/costs/c/void", "/demolition/recovered/r"]


def test_a_weighbridge_sale_needs_its_weight_and_shows_the_slip(qapp):
    f = FieldDialog(None, "Found", FOUND, S["recovered"][0])
    f.widgets["state"].setCurrentIndex(f.widgets["state"].findData("sold"))
    f.widgets["sold_on"].on.setChecked(True)
    f.widgets["sold_amount"].setValue(500)
    f.widgets["sale_reference"].setText("R-2")
    f.widgets["sale_basis"].setCurrentIndex(f.widgets["sale_basis"].findData("weight"))
    assert "weighbridge" in tidy("recovered", f.data())[1]
    f.widgets["weight_kg"].setValue(1012.5)
    f.widgets["weigh_slip"].setText("WB-88")
    data, problem = tidy("recovered", f.data())
    assert problem == "" and data["weight_kg"] == "1012.500"
    assert ds.sold_text({**data, "sold_amount": "500"}) == "₹500.00 (R-2), 1012.5 kg slip WB-88"


def test_print_statement_makes_the_pdf_and_opens_it(screen, qapp):
    s = screen()
    opened = []
    s._open = opened.append
    s.print_btn.click()
    settle(qapp)
    assert ("pdf", "b1") in s._svc.calls and opened == ["C:/tmp/DM-0001-statement.pdf"]
    assert not s.print_btn.isHidden()


def test_the_lists_print_all_buildings_and_unsold_items(screen, qapp):
    s = screen()
    opened = []
    s._open = opened.append
    s.print_all_btn.click()
    s.print_unsold_btn.click()
    settle(qapp)
    assert [c for c in s._svc.calls if c[0].startswith("pdf-")] == [("pdf-all",), ("pdf-unsold",)]
    assert sorted(opened) == ["C:/tmp/demolition-buildings.pdf", "C:/tmp/demolition-unsold.pdf"]
    # whoever may only read demolition prints the buildings but not the unsold items
    s = screen(allowed=[ds.READ])
    assert not s.print_all_btn.isHidden() and s.print_unsold_btn.isHidden()


def test_the_list_pdfs_come_from_their_routes(monkeypatch, tmp_path):
    asked = []

    class Api:
        def get_pdf(self, path, token, what="document"):
            asked.append(path)
            return b"%PDF-1.4 x"

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    svc = ds.DemolitionService(Api())
    assert svc.save_buildings_pdf().name == "demolition-buildings.pdf"
    assert svc.save_unsold_pdf().name == "demolition-unsold.pdf"
    assert asked == ["/demolition/buildings.pdf", "/demolition/for-sale.pdf"]


def test_the_statement_pdf_comes_from_the_statement_pdf_route(monkeypatch, tmp_path):
    asked = []

    class Api:
        def get_pdf(self, path, token, what="document"):
            asked.append((path, what))
            return b"%PDF-1.4 x"

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    path = ds.DemolitionService(Api()).save_statement_pdf({"id": "b9", "code": "DM-0009"})
    assert asked == [("/demolition/buildings/b9/statement.pdf", "statement")]
    assert path.name == "DM-0009-statement.pdf" and path.read_bytes() == b"%PDF-1.4 x"
