"""The "How to use" guide: words for every screen, only what the person has, never marks What's new."""

import pytest

from services import app_settings, guide, tours
from services.session import Session
from ui.main_window import MainWindow

ALL = [label for _, label, _ in MainWindow.NAV_ITEMS]
SECTIONS = MainWindow.NAV_SECTIONS


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "settings_path", lambda: tmp_path / "s.json")


@pytest.fixture
def window(qapp, monkeypatch):
    monkeypatch.setattr(Session, "_allowed", ["*"])
    monkeypatch.setattr(Session, "get_user_id", classmethod(lambda cls: "asha"))
    w = MainWindow()
    w._sync_timer.stop()
    yield w
    if w._tour is not None:
        w._tour.reject()


def test_every_screen_has_words_and_an_example_and_nothing_is_left_over():
    assert set(guide.GUIDE) == set(ALL)
    assert all(use.strip() and example.strip() for use, example in guide.GUIDE.values())


def test_everything_walks_the_menu_in_order_and_a_group_only_its_own():
    steps = guide.steps(ALL, SECTIONS)
    assert [s["page"] for s in steps] == ALL and steps[0]["group"] == "Start here"
    assert "Example: " in steps[0]["text"]
    selling = guide.steps(ALL, SECTIONS, "Selling")
    assert [s["page"] for s in selling] == SECTIONS["Selling"]
    assert {s["group"] for s in selling} == {"Selling"}


def test_a_small_role_gets_only_its_screens_and_groups():
    menu = ["Home", "New Bill", "Attendance"]
    assert guide.groups(menu, SECTIONS) == ["Selling", "People and pay"]
    assert [s["page"] for s in guide.steps(menu, SECTIONS)] == menu


def test_the_button_offers_everything_and_each_group(window):
    names = [a.text() for a in window._guide_menu().actions() if a.text()]
    assert names == ["Everything", *SECTIONS]


def test_the_guide_opens_the_screen_and_does_not_mark_whats_new_seen(window):
    window._guide_menu().actions()[-1].trigger()  # the last group, Access
    d = window._tour
    assert d.windowTitle() == "How to use" and "Access" in d.count.text()
    assert window.content_stack.currentIndex() == next(i for _, label, i in window.NAV_ITEMS if label == "Roles")
    d.reject()
    assert tours.seen_by("asha") == ""


def test_only_one_tour_window_at_a_time(window):
    news = window.show_tour(replay=True)
    how = window.show_guide("Money")
    assert how is not news and not news.isVisible() and how.isVisible()
    again = window.show_tour(replay=True)
    assert again.windowTitle() == "What's new" and not how.isVisible()
