"""Pictures of a demolition site: the wall, adding several, one large, and removing."""

import pytest
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QFileDialog

from services import demolition_service as ds
from services.session import Session
from ui import demolition_photos as dp
from ui.demolition_screen import building_fields
from ui.field_dialog import FieldDialog
from ui.workers import wait_for_jobs

PLACED = {"id": "p1", "stage": "before", "caption": "Front side", "taken_at": "2026-11-30T10:15:00", "latitude": "13.440000", "longitude": "79.550000"}
PLAIN = {"id": "p2", "stage": "item", "caption": None, "taken_at": None, "latitude": None, "longitude": None, "created_at": "2026-12-01T09:00:00"}


def png() -> bytes:
    pix = QPixmap(40, 30)
    pix.fill(QColor("red"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buf, "PNG")
    return bytes(data)


class Svc:
    def __init__(self):
        self.sent, self.gone = [], []

    def photo_bytes(self, pid):
        return png()

    def upload_photo(self, building, path, stage, caption):
        if path.endswith("bad.jpg"):
            raise RuntimeError("This picture is already on this building")
        self.sent.append((building, path, stage, caption))

    def delete_photo(self, pid):
        self.gone.append(pid)


def settle(qapp):
    for _ in range(3):
        wait_for_jobs()
        qapp.processEvents()


@pytest.fixture
def wall(qapp):
    changed = []
    w = dp.PhotoWall(Svc(), lambda: changed.append(1))
    w.changed_calls = changed
    return w


def test_the_wall_shows_caption_day_and_whether_it_is_placed(wall, qapp):
    wall.show_photos("b1", [PLACED, PLAIN], True)
    settle(qapp)
    assert wall.wall.item(0).text() == "Front side\n2026-11-30  · placed"
    assert wall.wall.item(1).text() == "Something that came out\n2026-12-01"
    assert not wall.wall.item(0).icon().isNull()
    wall.show_photos("b1", [], False)
    assert "printed on them" in wall.note.text() and wall.add_btn.isHidden()


def test_several_are_sent_and_the_refused_ones_are_named(wall, qapp, monkeypatch, dialogs):
    wall.show_photos("b1", [], True)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a: (["/x/a.jpg", "/x/bad.jpg"], "")))
    monkeypatch.setattr(dp.FieldDialog, "exec", lambda self: 1)
    monkeypatch.setattr(dp.FieldDialog, "data", lambda self: {"stage": "before", "caption": "Front"})
    wall._pick()
    settle(qapp)
    assert wall._svc.sent == [("b1", "/x/a.jpg", "before", "Front")] and wall.changed_calls == [1]
    assert any("bad.jpg" in text for _k, _t, text in dialogs)


def test_one_picture_large_with_its_place(qapp):
    d = dp.PhotoDialog(None, PLACED, png(), True)
    assert "13.440000, 79.550000" in d.info.text() and "2026-11-30 10:15" in d.info.text() and not d.map_btn.isHidden()
    assert dp.PhotoDialog(None, PLAIN, b"junk", False).picture.text().startswith("This picture cannot")
    assert "please check" in dp.place_text({**PLACED, "place_from": "stamp"}) and "Set the place" in dp.place_text(PLAIN)


def test_a_building_has_a_longer_account(qapp):
    d = FieldDialog(None, "Building", building_fields([{"id": "p", "name": "P"}]), {"about": "Two floors\nteak roof"})
    assert d.data()["about"] == "Two floors\nteak roof"


def test_the_service_uses_the_picture_routes(monkeypatch):
    calls = []

    class Api:
        def _upload(self, path, token, file_path, fields=None):
            calls.append((path, fields))

        def _get_file(self, path, token):
            calls.append((path, None))

        def _delete(self, path, token):
            calls.append((path, None))

    monkeypatch.setattr(Session, "get_token", classmethod(lambda cls: "t"))
    s = ds.DemolitionService(Api())
    s.upload_photo("b", "x.jpg", "after", None), s.photo_bytes("p"), s.delete_photo("p")
    assert calls == [("/demolition/buildings/b/photos", {"stage": "after"}), ("/demolition/photos/p/image", None), ("/demolition/photos/p", None)]


def test_the_place_can_be_typed_from_the_stamp(wall, qapp, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog

    typed = []
    wall._svc.set_photo_place = lambda pid, text: typed.append((pid, text))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a: ("Lat 13.440123 Long 79.550456", True)))
    monkeypatch.setattr(dp.PhotoDialog, "exec", lambda self: (self._ask_place(), 0)[1])
    wall.show_photos("b1", [PLAIN], True)
    settle(qapp)
    wall._open(wall.wall.item(0))
    for _ in range(3):
        settle(qapp)
    assert typed == [("p2", "Lat 13.440123 Long 79.550456")] and wall.changed_calls == [1]
