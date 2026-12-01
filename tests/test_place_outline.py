"""A place's outline: typed one corner a line, sent as the GeoJSON polygon the server stores."""

import pytest

from services.outline import outline_text, parse_outline, to_polygon
from ui.places_screen import PlaceDialog

SQUARE = "13.6288, 77.4900\n13.6288, 77.4904\n13.6292, 77.4904\n13.6292, 77.4900"


def test_corners_become_a_closed_longitude_latitude_ring():
    ring = parse_outline(SQUARE)
    assert ring[0] == [77.49, 13.6288] and ring[-1] == ring[0] and len(ring) == 5
    assert to_polygon(ring) == {"type": "Polygon", "coordinates": [ring]}


def test_empty_text_is_no_outline_and_a_closed_loop_is_not_closed_twice():
    assert parse_outline("  \n ") == []
    assert len(parse_outline(SQUARE + "\n13.6288, 77.4900")) == 5


@pytest.mark.parametrize(
    "text,line",
    [("13.6, 77.4\nnope\n13.7, 77.5", "Line 2"), ("95, 77.4", "Line 1"), ("13.6 77.4 9", "Line 1")],
)
def test_an_unreadable_line_is_named(text, line):
    with pytest.raises(ValueError, match=line):
        parse_outline(text)


def test_two_corners_are_not_an_outline():
    with pytest.raises(ValueError, match="at least 3"):
        parse_outline("13.6, 77.4\n13.7, 77.5")


def test_a_stored_outline_reads_back_as_the_same_lines():
    assert parse_outline(outline_text(to_polygon(parse_outline(SQUARE)))) == parse_outline(SQUARE)


def test_the_form_sends_the_outline_only_when_it_means_to(qapp):
    new = PlaceDialog(None)
    new.name.setText("Yard")
    new.code.setText("Y1")
    assert "boundary" not in new.get_data()  # never had one: the server keeps what it has
    new.outline.setPlainText(SQUARE)
    assert new.get_data()["boundary"]["type"] == "Polygon"

    had = PlaceDialog(None, {"name": "Yard", "code": "Y1", "boundary": to_polygon(parse_outline(SQUARE))})
    assert had.outline.toPlainText().count("\n") == 3
    had.outline.setPlainText("")
    assert had.get_data()["boundary"] is None  # cleared on purpose


def test_a_bad_outline_is_a_problem_the_form_points_at(qapp):
    d = PlaceDialog(None)
    d.outline.setPlainText("13.6, 77.4\nx")
    ((widget, message),) = d.problems()
    assert widget is d.outline and "Line 2" in message
