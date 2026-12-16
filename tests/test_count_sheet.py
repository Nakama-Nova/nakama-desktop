import pytest
from PyQt6.QtWidgets import QMessageBox

import ui.places_screen as ps


@pytest.fixture
def printed(monkeypatch):
    calls, told = [], []

    class Sales:
        def fetch_and_save_count_sheet(self, place_id):
            calls.append(place_id)
            return "sheet.pdf"

        def open_pdf(self, path):
            calls.append(path)

    monkeypatch.setattr(ps, "SalesService", Sales)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    return calls, told


def test_a_sheet_is_printed_for_the_picked_place_only(qapp, monkeypatch, printed):
    calls, told = printed
    monkeypatch.setattr(ps.Session, "can", lambda *_: True)
    screen = ps.PlacesScreen()
    screen._places = [{"id": "p1", "name": "Shop"}]
    screen._levels = []
    screen._fill_chips()
    screen.count_btn.click()
    assert calls == [] and "Pick a place" in told[0]
    screen.chips.choose("p1")
    screen.count_btn.click()
    assert calls == ["p1", "sheet.pdf"]
