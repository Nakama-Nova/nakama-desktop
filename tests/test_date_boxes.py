"""A date that may be left out: found by its words, shown only once it is wanted."""

from PyQt6.QtCore import QDate

from ui.field_dialog import FieldDialog
from ui.theme import Theme

FIELDS = [("agreement_date", "Agreed on", "date?"), ("deadline", "To be cleared by", "date?")]


def test_an_unset_date_shows_only_the_tick_with_words(qapp):
    d = FieldDialog(None, "Building", FIELDS, {"deadline": "2027-01-15"})
    unset, was_set = d.widgets["agreement_date"], d.widgets["deadline"]
    assert unset.on.text() == "Set a date" and unset.date.isHidden() and not was_set.date.isHidden()
    assert d.data() == {"agreement_date": None, "deadline": "2027-01-15"}
    unset.on.setChecked(True)
    assert not unset.date.isHidden() and unset.date.isEnabled()
    unset.date.setDate(QDate(2026, 11, 20))
    assert d.data()["agreement_date"] == "2026-11-20"
    unset.on.setChecked(False)
    assert d.data()["agreement_date"] is None


def test_tick_boxes_are_drawn_with_an_edge_in_every_theme():
    css = Theme.global_stylesheet()
    assert "QCheckBox::indicator" in css and "QCheckBox::indicator:checked" in css
