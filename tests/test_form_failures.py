"""A refused save keeps the form open with every entry, outlines the field, and says why; a toast confirms a good one."""

import json
import time

import pytest
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QDialog, QLabel

from services import api_client
from services.api_client import APIError
from services.customer_service import CustomerService
from ui.customers_screen import CustomerDialog, CustomersScreen


def pump(until, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return until()


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(CustomersScreen, "refresh_data", lambda self, *a: None)
    return CustomersScreen()


def test_a_buyer_the_server_refuses_stays_in_the_form_with_the_phone_marked(screen, monkeypatch):
    detail = json.dumps({"detail": [{"loc": ["body", "phone"], "msg": "phone already used"}]})

    def create(self, **data):
        api_client._local.reports.append(APIError(422, detail))
        return None

    monkeypatch.setattr(CustomerService, "create", create)
    seen = {}

    def exec_(self):
        self.name_edit.setText("Meena")
        self.phone_edit.setText("98765")
        self.accept()  # Save
        assert pump(lambda: self.phone_edit.property("invalid") is True)
        seen.update(open=self.isVisible() or self.result() == 0, name=self.name_edit.text(), phone=self.phone_edit.text())
        seen["notice"] = " ".join(l.text() for l in self.findChildren(QLabel))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(CustomerDialog, "exec", exec_)
    screen.add_customer()
    assert seen["name"] == "Meena" and seen["phone"] == "98765"  # nothing was lost
    assert "phone already used" in seen["notice"]


def test_an_empty_name_is_marked_not_lost(screen, monkeypatch):
    seen = {}

    def exec_(self):
        self.phone_edit.setText("98765")
        self.accept()
        seen.update(flag=self.name_edit.property("invalid"), phone=self.phone_edit.text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(CustomerDialog, "exec", exec_)
    screen.add_customer()
    assert seen == {"flag": True, "phone": "98765"}


def test_a_good_save_closes_the_form_and_shows_a_toast(screen, monkeypatch):
    monkeypatch.setattr(CustomerService, "create", lambda self, **d: {"id": "1", **d})

    def exec_(self):
        self.name_edit.setText("Meena")
        self.accept()
        assert pump(lambda: self.result() == QDialog.DialogCode.Accepted)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(CustomerDialog, "exec", exec_)
    screen.add_customer()
    assert any(l.text() == "Buyer added" for l in screen.window().findChildren(QLabel))
