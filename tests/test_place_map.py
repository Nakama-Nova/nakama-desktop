"""Drawing a place's outline on the map: the map maths, clicking corners, the problems the
dialog reports before the server would, and saving from the Places screen."""

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog

from services import geo_polygon
from services.places_service import PlacesService
from ui import map_widget
from ui.map_widget import MapView, from_world, to_world, zoom_to_fit
from ui.place_boundary_dialog import PlaceBoundaryDialog
from ui.places_screen import PlacesScreen

LAT, LON = 12.9000, 77.5000
DLAT, DLON = 60 / 111_000, 100 / (111_000 * 0.9748)
RECT = [[LON, LAT], [LON + DLON, LAT], [LON + DLON, LAT + DLAT], [LON, LAT + DLAT], [LON, LAT]]
PLACE = {"id": "p1", "name": "Yard", "code": "YD", "latitude": LAT, "longitude": LON, "radius_m": 50, "kind": "plant", "has_till": False, "is_active": True}
NEIGHBOUR = {**PLACE, "id": "p2", "name": "Shop", "boundary": {"type": "Polygon", "coordinates": [[[LON + DLON / 2 + i, LAT + j] for i, j in ((0, 0), (DLON, 0), (DLON, DLAT), (0, DLAT), (0, 0))]]}}


def test_mercator_round_trip_and_known_point():
    for z in (3, 10, 19):
        lat, lon = from_world(*to_world(LAT, LON, z), z)
        assert (lat, lon) == pytest.approx((LAT, LON), abs=1e-7)
    x, y = to_world(0, 0, 1)  # the middle of the world at zoom 1 is 256, 256
    assert (x, y) == pytest.approx((256, 256))


def test_zoom_to_fit_chooses_a_zoom_where_everything_shows():
    z = zoom_to_fit([(LAT, LON), (LAT + DLAT, LON + DLON)], 800, 600)
    xs, ys = zip(*(to_world(a, b, z) for a, b in ((LAT, LON), (LAT + DLAT, LON + DLON))))
    assert max(xs) - min(xs) <= 720 and max(ys) - min(ys) <= 520
    assert z <= map_widget.MAX_ZOOM
    assert zoom_to_fit([(0, 0), (60, 170)], 800, 600) < z


def click(view, lat, lon, button=Qt.MouseButton.LeftButton):
    p = view.to_screen(lat, lon)
    QTest.mouseClick(view, button, Qt.KeyboardModifier.NoModifier, QPoint(round(p.x()), round(p.y())))


@pytest.fixture
def view(qapp):
    v = MapView(tiles=False)
    v.resize(800, 600)
    v.lat, v.lon, v.zoom = LAT + DLAT / 2, LON + DLON / 2, 18
    return v


def test_clicking_corners_then_the_first_one_closes_the_loop(view):
    for lon, lat in RECT[:-1]:
        click(view, lat, lon)
    assert len(view.points) == 4 and not view.closed and view.ring_lonlat() is None
    click(view, LAT, LON)  # the first corner
    assert view.closed and len(view.points) == 4
    ring = view.ring_lonlat()
    assert ring[0] == ring[-1] and len(ring) == 5
    geo_polygon.validate(ring)


def test_undo_and_right_click_delete(view):
    for lon, lat in RECT[:-1]:
        click(view, lat, lon)
    view.undo()
    assert len(view.points) == 3
    view.close_loop()
    click(view, LAT + DLAT, LON + DLON, Qt.MouseButton.RightButton)  # delete a corner of a closed loop
    assert len(view.points) == 2 and not view.closed


def test_dragging_a_corner_moves_it_and_dragging_empty_ground_pans(view):
    for lon, lat in RECT[:-1]:
        click(view, lat, lon)
    view.close_loop()
    start = view.to_screen(LAT, LON)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(start.x()), round(start.y())))
    view.mouseMoveEvent(_move(view, start.x() + 30, start.y() - 20))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(start.x() + 30), round(start.y() - 20)))
    assert view.points[0] != (LAT, LON) and len(view.points) == 4
    before = (view.lat, view.lon)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(50, 50))
    view.mouseMoveEvent(_move(view, 120, 90))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(120, 90))
    assert (view.lat, view.lon) != before and len(view.points) == 4  # panned, no corner added


def _move(view, x, y):
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtCore import QEvent

    return QMouseEvent(QEvent.Type.MouseMove, QPointF(x, y), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_dialog_only_offers_save_for_a_good_closed_loop(qapp):
    d = PlaceBoundaryDialog(None, PLACE, [], tiles=False)
    assert not d.save_btn.isEnabled() and "at least 3" in d.problem()
    d.map.points = [(LAT, LON), (LAT + DLAT, LON), (LAT, LON + DLON)]
    d.map._drag = None
    d._refresh()
    assert "Close the loop" in d.problem() and not d.save_btn.isEnabled()
    d.map.close_loop()
    assert d.problem() is None and d.save_btn.isEnabled()
    assert d.boundary()["type"] == "Polygon" and d.boundary()["coordinates"][0][0] == d.boundary()["coordinates"][0][-1]
    assert "square metres" in d.status.text()


def test_dialog_names_the_problem_for_a_loop_that_crosses_itself(qapp):
    d = PlaceBoundaryDialog(None, PLACE, [], tiles=False)
    d.map.points = [(LAT, LON), (LAT + DLAT, LON + DLON), (LAT, LON + DLON), (LAT + DLAT, LON)]
    d.map.close_loop()
    assert "crosses" in d.problem() and not d.save_btn.isEnabled() and d.map.valid is False


def test_dialog_refuses_a_loop_that_overlaps_another_place(qapp):
    d = PlaceBoundaryDialog(None, PLACE, [NEIGHBOUR], tiles=False)
    assert len(d.map.others) == 1
    d.map.points = [(la, lo) for lo, la in RECT[:-1]]
    d.map.close_loop()
    assert "overlaps Shop" in d.problem() and not d.save_btn.isEnabled()
    d.map.points = [(la, lo + 3 * DLON) for lo, la in RECT[:-1]]
    d._refresh()
    assert d.problem() is None


def test_an_existing_outline_loads_and_can_be_removed(qapp, dialogs):
    place = {**PLACE, "boundary": {"type": "Polygon", "coordinates": [RECT]}}
    d = PlaceBoundaryDialog(None, place, [], tiles=False)
    assert d.map.closed and len(d.map.points) == 4
    assert not d.remove_btn.isHidden()
    d._remove()  # the "dialogs" fixture answers Yes
    assert d.removed and d.boundary() is None


def test_test_a_point_reports_inside_and_asks_the_server(qapp):
    class Svc:
        def locate(self, lat, lon):
            return {"plant_unit_id": "p1", "name": "Yard"}

    d = PlaceBoundaryDialog(None, PLACE, [], svc=Svc(), tiles=False)
    d.map.points = [(la, lo) for lo, la in RECT[:-1]]
    d.map.close_loop()
    d._test_point(LAT + DLAT / 2, LON + DLON / 2)
    from ui.workers import wait_for_jobs

    wait_for_jobs()
    qapp.processEvents()
    assert "Inside this outline" in d.status.text() and "Yard" in d.status.text()
    d._test_point(LAT - DLAT, LON)
    assert "Outside this outline" in d.status.text()


def test_places_screen_saves_the_outline_with_the_rest_of_the_place(qapp, monkeypatch):
    saved = []
    monkeypatch.setattr(PlacesService, "places", lambda self: [PLACE])
    monkeypatch.setattr(PlacesService, "levels", lambda self: [])
    monkeypatch.setattr(PlacesService, "transfers", lambda self, limit=50: [])
    monkeypatch.setattr(PlacesService, "save_place", lambda self, data, pid=None: saved.append((pid, data)))
    monkeypatch.setattr("ui.places_screen.Session.can", staticmethod(lambda *a, **k: True))

    def accept(self):
        self.map.points = [(la, lo) for lo, la in RECT[:-1]]
        self.map.close_loop()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PlaceBoundaryDialog, "exec", accept)
    w = PlacesScreen()
    w.refresh_data()
    w._draw_outline(PLACE)
    (pid, data), = saved
    assert pid == "p1" and data["name"] == "Yard" and data["radius_m"] == 50
    assert data["boundary"]["coordinates"][0][0] == data["boundary"]["coordinates"][0][-1]


def test_zoom_moves_one_step_per_wheel_notch_and_keeps_the_point_under_the_pointer(qapp):
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent

    from ui.map_widget import MAX_ZOOM, MapView

    m = MapView(tiles=False)
    m.resize(600, 400)

    def wheel(dy, dx=0):
        at = QPointF(100, 100)
        m.wheelEvent(QWheelEvent(at, at, QPoint(), QPoint(dx, dy), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))

    start, under = m.zoom, m.to_geo(QPointF(100, 100))
    for _ in range(3):
        wheel(30)  # a touchpad: small movements add up
    assert m.zoom == start
    wheel(30)
    assert m.zoom == start + 1 and m.to_geo(QPointF(100, 100)) == pytest.approx(under, abs=1e-6)
    wheel(0, 120)  # sideways does nothing
    assert m.zoom == start + 1
    wheel(-120)
    assert m.zoom == start
    m.zoom_by(99)
    assert m.zoom == MAX_ZOOM


def test_past_the_closest_tile_the_last_one_is_enlarged(qapp):
    from PyQt6.QtGui import QPixmap

    from ui.map_widget import MapView

    m = MapView(tiles=False)
    tile = QPixmap(256, 256)
    m._cache[("satellite", 18, 10, 20)] = tile
    pix, part = m._picture("satellite", 19, 21, 41)  # the lower right quarter of the tile above
    assert pix is not None and (part.x(), part.y(), part.width()) == (128, 128, 128)
    assert m._picture("satellite", 19, 400, 400) == (None, None)
