"""A delete the server refuses says why, once."""

import sys

import pytest
from PyQt6.QtWidgets import QMessageBox

from services import api_client
from services.api_client import APIClient, APIError
from ui import demolition_photos as dp


class Resp:
    def __init__(self, status):
        self.status_code, self.text = status, '{"detail": "It is in use."}'


@pytest.mark.parametrize("status", [400, 404, 409, 422, 500])
def test_a_refused_delete_raises_with_the_reason(monkeypatch, status):
    shown = []
    monkeypatch.setattr(api_client._http, "delete", lambda url, **kw: Resp(status))
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: shown.append(v))
    with pytest.raises(APIError, match="It is in use") as e:
        APIClient("http://x")._delete("/x", "t")
    # shown by the client itself, or (404) left for the app's handler: never both
    assert e.value.reported == bool(shown) and len(shown) == (status != 404)


class Svc:
    def photo_bytes(self, pid):
        return b""

    def delete_photo(self, pid):
        raise NotImplementedError


@pytest.mark.parametrize("reported,boxes", [(True, 0), (False, 1)])
def test_a_refused_picture_delete_shows_one_box(qapp, monkeypatch, reported, boxes):
    err = APIError(500, '{"detail": "It is in use."}')
    err.reported = reported  # True: the client already showed it

    def run_now(fn, on_result=None, on_error=None):
        if "delete_photo" in fn.__code__.co_names:
            on_error(err)
        else:
            on_result(b"")

    shown = []
    monkeypatch.setattr(dp, "run_async", run_now)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a: shown.append(a)))
    monkeypatch.setattr(dp.PhotoDialog, "exec", lambda self: dp.QDialog.DialogCode.Accepted)
    wall = dp.PhotoWall(Svc(), lambda: None)
    wall.show_photos("b1", [], True)
    item = dp.QListWidgetItem()
    item.setData(dp.Qt.ItemDataRole.UserRole, {"id": "p1", "stage": "item"})
    wall._open(item)
    assert len(shown) == boxes
