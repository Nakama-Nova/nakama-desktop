"""The counter: UPI QR for the bill's amount, counter (full screen) mode, and the places switch
that makes a counter refuse bills until a till is open."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from services import app_settings
from services.session import Session
from services.till_service import TillService
from services.upi import upi_link, valid_vpa
from ui.main_window import MainWindow
from ui.places_screen import PlaceDialog
from ui.sales_screen import SalesScreen
from ui.upi_dialog import UpiDialog, qr_image
from ui.workers import wait_for_jobs


@pytest.mark.parametrize("vpa,ok", [("vriksha@okhdfcbank", True), ("shop.name-1@ybl", True), ("", False), ("no-at-sign", False), ("a@b", False), ("x y@bank", False), (None, False)])
def test_upi_ids(vpa, ok):
    assert valid_vpa(vpa) is ok


def test_the_upi_link_carries_the_amount_and_the_shop():
    link = upi_link("vriksha@okhdfcbank", "Vriksha Studios", "1180.5", "Bill 42")
    assert link == "upi://pay?pa=vriksha@okhdfcbank&pn=Vriksha%20Studios&am=1180.50&cu=INR&tn=Bill%2042"
    with pytest.raises(ValueError):
        upi_link("bad", "x", 100)
    with pytest.raises(ValueError):
        upi_link("vriksha@okhdfcbank", "x", 0)


def test_the_qr_scans_back_to_the_link(qapp):
    zxingcpp = pytest.importorskip("zxingcpp")
    np = pytest.importorskip("numpy")
    from PyQt6.QtGui import QImage

    link = upi_link("vriksha@okhdfcbank", "Vriksha Studios", 250)
    img = qr_image(link, 400).convertToFormat(QImage.Format.Format_Grayscale8)
    arr = np.frombuffer(img.constBits().asstring(img.sizeInBytes()), np.uint8).reshape(img.height(), img.bytesPerLine())[:, : img.width()]
    assert {r.format.name: r.text for r in zxingcpp.read_barcodes(arr)}.get("QRCode") == link


def test_the_dialog_refuses_a_bad_id_or_no_amount(qapp):
    with pytest.raises(ValueError):
        UpiDialog(None, "oops", "Shop", 100)
    d = UpiDialog(None, "vriksha@okhdfcbank", "Vriksha Studios", 100)
    assert d.link.startswith("upi://pay?pa=vriksha@okhdfcbank")


def test_a_bad_upi_id_in_the_settings_file_is_ignored(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "settings.json").write_text('{"shop_upi_id": "not an id", "shop_upi_name": "Vriksha"}')
    loaded = app_settings.load()
    assert loaded["shop_upi_id"] == "" and loaded["shop_upi_name"] == "Vriksha"
    app_settings.save({**loaded, "shop_upi_id": "vriksha@okhdfcbank"})
    assert app_settings.load()["shop_upi_id"] == "vriksha@okhdfcbank"


def test_the_upi_button_shows_only_for_upi_with_a_shop_id(qapp, monkeypatch):
    s = SalesScreen()
    monkeypatch.setattr(app_settings, "get", lambda key, _g=app_settings.get: "vriksha@okhdfcbank" if key == "shop_upi_id" else _g(key))
    s.pay_pick.setCurrentIndex(s.pay_pick.findData("upi"))
    assert not s.upi_btn.isHidden()
    s.pay_pick.setCurrentIndex(s.pay_pick.findData("cash"))
    assert s.upi_btn.isHidden()
    monkeypatch.setattr(app_settings, "get", lambda key, _g=app_settings.get: "" if key == "shop_upi_id" else _g(key))
    s.pay_pick.setCurrentIndex(s.pay_pick.findData("upi"))
    assert s.upi_btn.isHidden()  # no UPI id saved: nothing to show


def test_the_upi_button_opens_the_qr_for_the_amount_to_pay(qapp, monkeypatch):
    shown = []
    monkeypatch.setattr(app_settings, "get", lambda key, _g=app_settings.get: {"shop_upi_id": "vriksha@okhdfcbank", "shop_upi_name": "Vriksha"}.get(key) or _g(key))
    monkeypatch.setattr(UpiDialog, "exec", lambda self: shown.append(self.link))
    s = SalesScreen()
    s._total = 1180.5
    s._show_upi()
    assert shown == ["upi://pay?pa=vriksha@okhdfcbank&pn=Vriksha&am=1180.50&cu=INR"]


# ---------------------------------------------------------------- counter mode
def test_counter_mode_hides_the_side_panel_and_goes_full_screen(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create", "pos:till:open"])
    w = MainWindow()
    w._sync_timer.stop()
    assert not w.counter_mode
    w.toggle_counter_mode()
    assert w.counter_mode and w.sidebar.isHidden() and w.isFullScreen()
    assert w.content_stack.currentWidget() is w.sales_view  # lands on New Bill
    QTest.keyClick(w, Qt.Key.Key_Escape)
    assert not w.counter_mode and not w.sidebar.isHidden() and not w.isFullScreen()


def test_the_new_bill_button_asks_the_window_for_counter_mode(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["sales:sale:create"])
    w = MainWindow()
    w._sync_timer.stop()
    w.sales_view.counter_btn.click()
    assert w.counter_mode
    w.toggle_counter_mode()


# ---------------------------------------------------------------- the require-till switch
def test_the_place_form_offers_the_switch_only_with_a_till(qapp):
    d = PlaceDialog(None, {"name": "Shop", "code": "SH", "kind": "shop", "latitude": 1, "longitude": 1, "radius_m": 20, "has_till": True, "require_till": True})
    assert d.need_till.isChecked() and d.need_till.isEnabled()
    assert d.get_data()["require_till"] is True
    d.till.setChecked(False)  # no till: the switch goes off with it
    assert not d.need_till.isEnabled() and d.get_data()["require_till"] is False


def test_new_bill_says_bills_are_refused_when_the_place_requires_a_till(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["pos:till:open", "sales:sale:create"])
    monkeypatch.setattr(TillService, "current", lambda self, pid: None)
    w = SalesScreen()
    w._show_places([{"id": "p1", "name": "Shop", "has_till": True, "require_till": True, "is_active": True, "kind": "shop"}])
    wait_for_jobs()
    qapp.processEvents()
    assert "refused until you open it" in w.till_hint.text() and not w.till_hint.isHidden()
