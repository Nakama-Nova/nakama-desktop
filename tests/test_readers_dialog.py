"""Card readers dialog, and the "paid in full without attendance" tick on the staff form."""

import time

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QDialog, QMessageBox

from services.readers_service import ReadersService
from ui.readers_dialog import ReaderDialog, ReadersDialog

PLACES = [{"id": "p1", "name": "Main plant", "is_active": True}, {"id": "p2", "name": "Shop", "is_active": True}]
READERS = [
    {"id": "r1", "name": "Gate", "plant_unit_id": "p1", "is_active": True, "last_seen_at": "2026-12-02T08:30:00"},
    {"id": "r2", "name": "Old gate", "plant_unit_id": "p2", "is_active": False, "last_seen_at": None},
]
EVENTS = [{"id": "e1", "reader_id": "r1", "kind": "rfid", "result": "marked", "at": "2026-12-02T08:30:00"}]


def _wait(cond, seconds=15.0):  # the shared thread pool may still be busy with earlier tests
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return cond()


def _dialog(monkeypatch):
    monkeypatch.setattr(ReadersService, "readers", lambda self: READERS)
    monkeypatch.setattr(ReadersService, "events", lambda self, limit=50: EVENTS)
    d = ReadersDialog(None, ReadersService(), PLACES)
    assert _wait(lambda: d.table.rowCount() == 2)
    return d


def test_lists_readers_with_their_place_and_the_recent_scans(qapp, monkeypatch):
    d = _dialog(monkeypatch)
    assert [d.table.item(r, 1).text() for r in range(2)] == ["Main plant", "Shop"]
    assert [d.table.item(r, 2).text() for r in range(2)] == ["Working", "Switched off"]
    assert "1 reader working" in d.note.text()
    assert d.log.item(0, 1).text() == "Gate" and d.log.item(0, 3).text() == "Marked present"


def test_adding_a_reader_sends_name_and_place_and_shows_the_token_once(qapp, monkeypatch):
    sent, shown = [], []
    d = _dialog(monkeypatch)
    monkeypatch.setattr(ReadersService, "add", lambda self, name, place: sent.append((name, place)) or {"name": name, "token": "nkr1.abc"})
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))

    def exec_(self):
        self.name.setText("Back gate")
        self.place.setCurrentIndex(1)
        self.accept()
        assert _wait(lambda: self.result() == QDialog.DialogCode.Accepted)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ReaderDialog, "exec", exec_)
    d._add()
    assert sent == [("Back gate", "p2")] and "nkr1.abc" in shown[0]


def test_switching_a_working_reader_off_asks_first(qapp, monkeypatch):
    calls = []
    d = _dialog(monkeypatch)
    monkeypatch.setattr(ReadersService, "switch", lambda self, rid, on: calls.append((rid, on)))
    d.table.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    d._switch()
    assert calls == []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    d._switch()
    assert calls == [("r1", False)]
    d.table.selectRow(1)  # a switched-off reader comes back without a question
    monkeypatch.setattr(QMessageBox, "question", lambda *a: (_ for _ in ()).throw(AssertionError("asked")))
    d._switch()
    assert calls[-1] == ("r2", True)


def test_the_staff_form_sends_the_full_pay_tick_only_when_the_server_knows_it(qapp):
    from ui.staff_screen import StaffDialog

    owner = {"id": "u0", "username": "o", "email": "o@x.com", "role": "manager",  # someone nobody marks; owners draw no pay
              "pay_type": "monthly", "pay_amount": "18000", "paid_without_attendance": False}
    d = StaffDialog(None, owner, pay_types=True)
    assert d.full_pay is not None and d.get_data()["paid_without_attendance"] is False
    d.full_pay.setChecked(True)
    assert d.get_data()["paid_without_attendance"] is True
    old = dict(owner)
    del old["paid_without_attendance"]
    assert "paid_without_attendance" not in StaffDialog(None, old, pay_types=True).get_data()
