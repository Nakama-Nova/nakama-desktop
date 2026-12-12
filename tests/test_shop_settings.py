"""Shop settings: the form sends only what changed, shows only what may be saved."""

from conftest import settle
from services import app_settings
from services.api_client import APIError
from services.shop_settings import ShopSettingsService, remember
from ui.shop_settings_screen import OLD_SERVER, SAVED, ShopSettingsScreen


def _groups(**over):
    groups = {
        "policy": {"values": {"report_within_hours": 48, "refund_within_days": 7, "privacy_reply_days": 30}, "saved": {}, "can_edit": True},
        "payments": {"values": {"upi_id": "old@okbank", "upi_name": "Shop", "pay_phone": None, "min_online_payment": 100}, "saved": {}, "can_edit": True},
        "website": {"values": {"delivery_pincodes": ["575001"], "announcement_default": None, "trust_points": None}, "saved": {}, "can_edit": True},
        "alerts": {"values": {"eway_state_limits": {"27": 100000}, "order_emails_enabled": True}, "saved": {}, "can_edit": False},
    }
    groups.update(over)
    return groups


class Svc:
    def __init__(self, groups=None, error=None):
        self.groups, self.error, self.sent = groups or _groups(), error, []

    def load(self):
        if self.error:
            raise self.error
        return self.groups

    def notices(self):
        return {"announcement": None, "banner": None, "ribbons": [{"item_id": "i1", "name": "Stool", "ribbon": "new"}]}

    def save(self, group, changes):
        self.sent.append((group, changes))
        return self.groups[group]


def _screen(qapp, svc):
    screen = ShopSettingsScreen(svc)
    screen.refresh_data()
    return screen


def _tabs(screen):
    return [screen.tabs.tabText(i) for i in range(screen.tabs.count())]


def test_only_groups_the_person_may_save_get_a_tab(qapp):
    tabs = _tabs(_screen(qapp, Svc()))
    assert "Policy promises" in tabs and "Payments" in tabs and "Alerts and limits" not in tabs
    assert "Ribbons" in tabs


def test_save_sends_only_what_was_changed_and_blank_goes_back(qapp):
    svc = Svc()
    screen = _screen(qapp, svc)
    screen.save_group("policy")
    assert svc.sent == [] and screen.note.text() == "Nothing was changed."
    screen.forms["policy"].boxes["report_within_hours"][1].setText("72")
    screen.forms["policy"].boxes["refund_within_days"][1].setText("")
    screen.save_group("policy")
    settle()
    assert svc.sent == [("policy", {"report_within_hours": 72, "refund_within_days": None})]
    assert screen.note.text() == SAVED


def test_wrong_typing_is_explained_and_not_sent(qapp):
    svc = Svc()
    screen = _screen(qapp, svc)
    screen.forms["policy"].boxes["report_within_hours"][1].setText("two days")
    screen.save_group("policy")
    screen.forms["payments"].boxes["upi_id"][1].setText("nonsense")
    screen.save_group("payments")
    assert svc.sent == [] and "UPI" in screen.note.text()


def test_pincodes_and_trust_points(qapp):
    svc = Svc()
    screen = _screen(qapp, svc)
    form = screen.forms["website"]
    form.boxes["delivery_pincodes"][1].setPlainText("574201, 574202\n575001")
    form.boxes["trust_points"][1][0][0].setText("Only one")
    screen.save_group("website")
    assert svc.sent == [] and "all four" in screen.note.text()
    form.boxes["trust_points"][1][0][0].setText("")
    screen.save_group("website")
    settle()
    assert svc.sent == [("website", {"delivery_pincodes": ["574201", "574202", "575001"]})]


def test_typing_is_not_thrown_away_by_a_refresh(qapp):
    screen = _screen(qapp, Svc())
    box = screen.forms["policy"].boxes["report_within_hours"][1]
    box.setText("96")
    screen.refresh_async()
    settle()
    assert screen.forms["policy"].boxes["report_within_hours"][1].text() == "96"


def test_an_older_server_is_explained(qapp):
    screen = _screen(qapp, Svc(error=APIError(404, "Not Found")))
    assert screen.note.text() == OLD_SERVER and screen.tabs.count() == 0


def test_the_shops_upi_id_is_copied_to_this_computer(qapp):
    app_settings.set_value("shop_upi_id", "mine@okbank")
    remember({"payments": {"values": {"upi_id": None}}})
    assert app_settings.get("shop_upi_id") == "mine@okbank"
    remember({"payments": {"values": {"upi_id": "shop@okbank", "upi_name": "Shop"}}, "quotation": {"values": {"valid_days": 30}}})
    assert app_settings.get("shop_upi_id") == "shop@okbank"
    assert app_settings.get("quotation_valid_days") == 30


def test_the_service_keeps_what_it_loads(qapp):
    class Api:
        def _get(self, path, token, quiet=False):
            return {"payments": {"values": {"upi_id": "aa@okbank", "upi_name": "A"}}}

    ShopSettingsService(Api()).load()
    assert app_settings.get("shop_upi_id") == "aa@okbank"
