"""The newer pop-ups on a laptop screen: nothing clipped, squashed or left unstyled."""

from ui.estimates_screen import EstimateDialog
from ui.journal_dialog import JournalDialog
from ui.loans_screen import LoanDialog
from ui.orders_screen import NewOrderDialog

LAPTOP = 728 - 48  # 1366x768 less the taskbar and dialog_fit's margin


def test_the_date_boxes_look_like_the_other_inputs(qapp):
    assert "QDateEdit" in LoanDialog(None, None).day.styleSheet()
    assert "QDateEdit" in JournalDialog(None, []).day.styleSheet()


def test_the_loan_cost_has_room_for_three_lines(qapp):
    d = LoanDialog(None, None)
    assert d.cost.minimumHeight() >= 3 * d.cost.fontMetrics().height()


def test_an_estimate_fits_a_laptop_screen(qapp):
    d = EstimateDialog(None)
    assert d.minimumSizeHint().expandedTo(d.minimumSize()).height() <= LAPTOP


def test_a_new_order_always_shows_a_whole_line(qapp):
    d = NewOrderDialog(None, [])
    assert d.lines.minimumHeight() >= d.lines.horizontalHeader().sizeHint().height() + d.lines.rowHeight(0)
