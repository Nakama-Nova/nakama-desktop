"""The quick tour after an update: which steps, for whom, once; and the window that walks them."""

import pytest

from services import app_settings, tours
from services.session import Session
from ui.main_window import MainWindow
from ui.tour_dialog import TourDialog

MENU = {"Home", "Attendance", "Daily labour", "Activity", "Staff", "Statutory pay", "Places", "New Bill", "Demolition", "Loans", "Accounts", "Tasks", "Reports", "Production", "Timber", "Orders", "Shop settings", "Website editor", "Purchases", "Letters", "Bill History"}


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "settings_path", lambda: tmp_path / "s.json")


def versions(steps):
    return [s["version"] for s in steps]


def test_someone_new_sees_only_the_latest_release():
    assert set(versions(tours.pending("", "2.29.0", MENU))) == {"2.29.0"}


def test_after_skipping_releases_everything_since_is_shown_oldest_first():
    got = versions(tours.pending("2.26.0", "2.29.0", MENU))
    assert got == sorted(got) and set(got) == {"2.27.0", "2.28.0", "2.29.0"}
    assert tours.pending("2.29.0", "2.29.0", MENU) == []


def test_only_screens_the_person_has_and_nothing_from_the_future():
    got = tours.pending("2.25.0", "2.27.0", {"New Bill"})
    assert [s["page"] for s in got] == ["New Bill"]
    assert versions(tours.pending("2.28.0", "0.0.0-dev", MENU))[-1] == tours.newest()


def test_releases_are_listed_newest_first_and_each_can_be_found():
    listed = [v for v, _ in tours.TOURS]
    assert listed == sorted(listed, key=lambda v: tuple(map(int, v.split("."))), reverse=True)
    assert tours.has_tour(tours.newest()) and not tours.has_tour("9.9.9")


def test_every_step_names_a_real_menu_entry():
    names = {label for _, label, _ in MainWindow.NAV_ITEMS}
    assert {p for _, steps in tours.TOURS for p, _t, _x in steps if p} <= names


def test_the_window_walks_the_steps_and_reports_once(qapp):
    shown, done = [], []
    steps = tours.pending("2.28.0", "2.29.0", MENU)
    d = TourDialog(None, steps, shown.append, lambda: done.append(1))
    assert shown == ["Daily labour"] and not d.back.isEnabled() and d.next.text() == "Next"
    d.next.click()
    assert d.next.text() == "Done" and d.back.isEnabled()
    d.next.click()
    assert done == [1] and shown[-1] is None


def test_it_is_offered_once_per_person_and_can_be_replayed(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    monkeypatch.setattr(Session, "get_user_id", classmethod(lambda cls: "asha"))
    w = MainWindow()
    w._sync_timer.stop()
    first = w.show_tour()
    opens = tours.latest("0.0.0-dev", {label for _, label, _ in w.NAV_ITEMS})[0]["page"]
    assert first is not None and w.content_stack.currentIndex() == next(i for _, label, i in w.NAV_ITEMS if label == opens)
    first.reject()  # skipped counts as seen
    assert tours.seen_by("asha") == tours.newest() and w.show_tour() is None
    again = w.show_tour(replay=True)
    assert again is not None
    again.reject()


def test_settings_saved_from_many_requests_at_once_lose_nothing():
    import threading

    from services import activity_service as acts

    app_settings.set_value("shop_upi_name", "Vriksha")
    ids, errors = [], []

    def work(n):
        try:
            for _ in range(15):
                ids.append(acts.device_id())
                app_settings.set_value("recent_items", [str(n)])
                assert app_settings.get("shop_upi_name") == "Vriksha"
        except Exception as e:  # pragma: no cover - the failure being tested for
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(ids)) == 1
