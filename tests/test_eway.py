"""E-way bill on the desktop: the button on timber bills, the figures, and saving the details."""

import json

import pytest
from PyQt6.QtWidgets import QFileDialog, QPushButton

from services.sales_service import SalesService
from services.session import Session
from ui.eway_dialog import EwayDialog, may_need_eway
from ui.sales_history_screen import SalesHistoryScreen
from ui.workers import wait_for_jobs

TIMBER = {"id": "s1", "invoice_number": "NTD-0009", "total_amount": "59000.00", "created_at": "2026-12-07T10:00:00",
          "payment_status": "paid", "order_status": "completed", "items": [{"timber_unit": "cft"}]}
PLAIN = {**TIMBER, "id": "s2", "items": [{"timber_unit": None}]}

SUMMARY = {
    "needed": True, "limit": "50000", "value": "59000.00", "taxable": "50000.00", "cgst": "4500.00", "sgst": "4500.00",
    "between_states": False, "from_gstin": "29ABCDE1234F1Z5", "from_state": "29", "to_gstin": None, "to_state": "29",
    "to_name": "Ravi", "to_address": "MG Road", "to_pincode": "560001", "invoice_number": "NTD-0009",
    "invoice_date": "2026-12-07T10:00:00", "warnings": ["Check with your accountant."],
    "lines": [{"name": "Teak 10 ft", "hsn": "4407", "quantity": "10.000", "unit": "cft", "taxable": "50000.00", "gst_percent": "18.00"}],
    "vehicle_no": None, "distance_km": None, "eway_bill_no": None,
}


def settle(qapp):
    wait_for_jobs()
    qapp.processEvents()


class Svc:
    def __init__(self):
        self.saved = []

    def eway(self, sale_id):
        return SUMMARY

    def save_eway(self, sale_id, data):
        self.saved.append((sale_id, data))
        return {**SUMMARY, **data}

    def eway_file(self, sale_id):
        return {"version": "x", "billLists": []}


def test_only_a_big_timber_bill_may_need_one():
    assert may_need_eway(TIMBER)
    assert not may_need_eway(PLAIN)
    assert not may_need_eway({**TIMBER, "total_amount": "50000"})


def test_timber_bills_get_the_button(qapp, monkeypatch):
    monkeypatch.setattr(SalesService, "get_sales", lambda self, customer_id=None, date=None: [TIMBER, PLAIN])
    s = SalesHistoryScreen()
    s.refresh_data()

    def words(row):
        return " ".join(b.text() for b in s.table.cellWidget(row, s.COL_ACTIONS).findChildren(QPushButton))

    assert "E-way" in words(0) and "E-way" not in words(1)


def test_the_dialog_shows_what_to_enter_and_saves_the_details(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    svc = Svc()
    d = EwayDialog(None, TIMBER, svc)
    settle(qapp)
    text = d.figures.toPlainText()
    for expected in ("needs an e-way bill", "NTD-0009", "07/12/2026", "4407", "29ABCDE1234F1Z5", "560001", "URP"):
        assert expected in text, expected
    assert "Check with your accountant." in d.warnings.text()
    d.vehicle.setText("ka01ab1234")
    d.distance.setValue(40)
    d.number.setText("123456789012")
    d.save_btn.click()
    settle(qapp)
    assert svc.saved == [("s1", {"vehicle_no": "ka01ab1234", "distance_km": 40, "eway_bill_no": "123456789012", "to_state": "29"})]


def test_empty_boxes_are_sent_as_nothing(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    svc = Svc()
    d = EwayDialog(None, TIMBER, svc)
    settle(qapp)
    d.save_btn.click()
    settle(qapp)
    assert svc.saved[0][1] == {"vehicle_no": None, "distance_km": None, "eway_bill_no": None, "to_state": "29"}


def test_the_service_talks_to_the_eway_routes(monkeypatch):
    calls = []

    class Api:
        def _get(self, path, token, params=None, quiet=False):
            calls.append(("get", path))
            return {}

        def _put(self, path, token, json=None):
            calls.append(("put", path))
            return {}

    svc = SalesService()
    svc._api = Api()
    monkeypatch.setattr(SalesService, "_token", lambda self: "t")
    svc.eway("s1")
    svc.save_eway("s1", {})
    svc.eway_file("s1")
    assert calls == [("get", "/sales/s1/eway"), ("put", "/sales/s1/eway"), ("get", "/sales/s1/eway/file")]


def test_the_upload_file_is_saved_after_the_details(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    target = tmp_path / "eway.json"
    asked = []

    def pick(parent, title, name, kind):
        asked.append(name)
        return str(target), kind

    monkeypatch.setattr(QFileDialog, "getSaveFileName", pick)
    svc = Svc()
    d = EwayDialog(None, TIMBER, svc)
    settle(qapp)
    d.vehicle.setText("KA01AB1234")
    d.file_btn.click()
    settle(qapp)
    assert svc.saved and asked == ["eway-NTD-0009.json"]
    assert json.loads(target.read_text(encoding="utf-8")) == {"version": "x", "billLists": []}
