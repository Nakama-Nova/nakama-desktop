"""With no connection, stock and buyers can still be looked up from the last saved copy."""

import pytest
import requests

from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from ui.customers_screen import CustomersScreen
from ui.inventory_window import InventoryWindow
from ui.sales_screen import SalesScreen

BUYER = {"id": "c1", "name": "Ramesh Kumar", "phone": "9876543210", "address": "MG Road"}
CHAIR = {"id": "i1", "name": "Teak Chair", "sku": "FUR-0001", "selling_price": "4500", "current_stock": 3}


class Online:
    def get_customers(self, token):
        return [BUYER]

    def get_items(self, token):
        return [CHAIR]


def save_both():
    CustomerService(Online()).get_all()
    InventoryService(Online()).get_items()


def test_buyers_screen_shows_the_saved_list_and_says_so(qapp):
    save_both()
    screen = CustomersScreen()
    screen.refresh_data()  # the test server is unreachable
    assert screen.table.item(0, 0).text() == "Ramesh Kumar"
    assert "No connection" in screen.saved_note.text()


def test_stock_screen_shows_the_saved_list_and_says_so(qapp):
    save_both()
    screen = InventoryWindow()
    screen.refresh_data()
    assert [i["name"] for i in screen._all_items] == ["Teak Chair"]
    assert "No connection" in screen.saved_note.text()


def test_with_nothing_saved_it_is_still_a_connection_error(qapp):
    with pytest.raises(requests.RequestException):
        CustomerService().get_all_or_saved()


def test_new_bill_finds_a_saved_buyer_by_phone(qapp):
    save_both()
    screen = SalesScreen()
    screen.phone_input.setText(BUYER["phone"])
    screen._lookup_failed(BUYER["phone"], requests.ConnectionError())
    assert screen.customer_input.text() == "Ramesh Kumar"


def test_signing_out_forgets_the_saved_buyers(qapp):
    save_both()
    CustomerService.clear_cache()
    assert CustomerService().saved_by_phone(BUYER["phone"]) is None
