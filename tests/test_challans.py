"""Delivery challans on the desktop: rows from a bill, and what gets sent to the server."""

import pytest
from PyQt6.QtWidgets import QApplication

from ui import challan_dialogs
from ui.challan_dialogs import ChallanDialog, bill_lines

BILL = {"id": "s1", "invoice_number": "VS/26-27/0007", "customer_id": None}
ITEMS = [
    {"item_name": "Teak door", "quantity": 2, "total_price": "18000.00"},
    {"item_name": "Teak plank", "quantity": 4, "timber_qty": "3.500", "timber_unit": "cft", "total_price": "9000.00"},
]


class Svc:
    def __init__(self):
        self.sent = None

    def get_sale_items(self, sale_id):
        return ITEMS

    def issue_challan(self, data):
        self.sent = data
        return {"id": "c1", "number": "DC-1"}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_timber_is_counted_in_its_own_unit():
    assert bill_lines(ITEMS) == [
        ["Teak door", "2", "pcs", "18000.00"],
        ["Teak plank", "3.5", "cft", "9000.00"],
    ]


def test_fill_from_a_bill_then_save(app, monkeypatch):
    said = []
    monkeypatch.setattr(challan_dialogs.QMessageBox, "warning", lambda *a: said.append(a[2]))
    svc = Svc()
    d = ChallanDialog(None, svc, [BILL])
    d.bill_no.setText("0007")
    d.fill_from_bill()
    d.save()
    assert said and svc.sent is None  # no name yet
    d.fields["party_name"].setText("Asha")
    d.table.item(0, 3).setText("18,000")
    d.save()
    assert svc.sent["sale_id"] == "s1" and svc.sent["party_name"] == "Asha"
    assert svc.sent["lines"][0] == {"description": "Teak door", "quantity": "2", "unit": "pcs", "value": "18000.00"}


def test_what_is_still_out_and_recording_a_return(app, monkeypatch):
    from services.session import Session

    out = {"reason": "job_work", "lines": [{"quantity": "2", "returned": "2"}, {"quantity": "3", "returned": "1"}]}
    assert challan_dialogs.still_out(out) == "1 of 2 lines"
    assert challan_dialogs.still_out({**out, "lines": out["lines"][:1]}) == "All back"
    assert challan_dialogs.still_out({**out, "reason": "delivery"}) == ""
    assert challan_dialogs.still_out({**out, "cancelled_at": "2026-12-01"}) == ""

    class Challans(Svc):
        def challans(self, search=""):
            return [{"id": "c1", "number": "DC-1", "issued_on": "2026-12-01", "party_name": "Ravi", "reason": "job_work", "vehicle_no": None, **out, "lines": [{"description": "Door", "unit": "pcs", "quantity": "3", "returned": "1"}]}]

        def return_challan_goods(self, challan_id, line, quantity, note=None):
            self.sent = (challan_id, line, quantity, note)

    monkeypatch.setattr(Session, "_allowed", ["*"])
    svc = Challans()
    d = challan_dialogs.ChallansDialog(None, svc)
    assert d.table.item(0, 5).text() == "1 of 1 lines"
    monkeypatch.setattr(challan_dialogs.QInputDialog, "getItem", lambda *a: (a[3][0], True))
    monkeypatch.setattr(challan_dialogs.QInputDialog, "getDouble", lambda *a: (2.0, True))
    monkeypatch.setattr(challan_dialogs.QInputDialog, "getText", lambda *a: ("polished", True))
    d.table.selectRow(0)
    d.came_back()
    assert svc.sent == ("c1", 0, "2.000", "polished")
