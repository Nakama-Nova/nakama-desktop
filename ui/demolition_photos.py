"""
ui/demolition_photos.py

Pictures of a demolition site (for example from a GPS map camera app): a wall of thumbnails,
adding several at once, and one picture large with its caption, time, place and map link.
"""

import os

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from services import demolition_service as ds
from ui.field_dialog import FieldDialog
from ui.forms import toast
from ui.icons import IconButton
from ui.theme import Colors, Theme
from ui.till_screen import reason
from ui.workers import run_async

THUMB = 170
FILES = "Pictures (*.jpg *.jpeg *.png *.webp)"
BATCH = [("stage", "These pictures show", "choice", ds.STAGES), ("caption", "What they show", "text")]


PLACE_FROM = {"file": "saved in the file", "stamp": "read off the printed stamp: please check it", "typed": "typed in"}


def place_text(photo: dict) -> str:
    if photo.get("latitude") is None:
        return "No place could be read. Press Set the place and type what is printed on the picture."
    how = PLACE_FROM.get(photo.get("place_from"), "")
    return f"At {float(photo['latitude']):.6f}, {float(photo['longitude']):.6f}" + (f"  ({how})" if how else "")


def caption_of(photo: dict) -> str:
    """What is written under a picture: its caption or stage, and the day it was taken."""
    first = photo.get("caption") or ds.word(ds.STAGES, photo["stage"])
    day = str(photo.get("taken_at") or photo.get("created_at") or "")[:10]
    return f"{first}\n{day}" + ("  · placed" if photo.get("latitude") is not None else "")


class PhotoDialog(QDialog):
    """One picture, large. Its result is Accepted only when it was asked to be removed.
    new_place holds what was typed when the place is to be set or corrected."""

    new_place: str | None = None

    def __init__(self, parent, photo: dict, data: bytes, may_remove: bool):
        super().__init__(parent)
        self.photo = photo
        self.setWindowTitle(photo.get("caption") or "Picture")
        self.resize(820, 680)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = QPixmap()
        if pix.loadFromData(data):
            self.picture.setPixmap(pix.scaled(780, 540, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.picture.setText("This picture cannot be shown here.")
        root.addWidget(self.picture, 1)
        lines = [ds.word(ds.STAGES, photo["stage"]) + (f": {photo['caption']}" if photo.get("caption") else "")]
        if photo.get("taken_at"):
            lines.append(f"Taken {str(photo['taken_at']).replace('T', ' ')[:16]}")
        placed = photo.get("latitude") is not None
        lines.append(place_text(photo))
        self.info = QLabel("\n".join(lines))
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.info)
        row = QHBoxLayout()
        self.remove_btn, self.map_btn, close = IconButton("Remove picture"), IconButton("Open on map"), IconButton("Close")
        self.place_btn = IconButton("Set the place" if not placed else "Correct the place")
        self.place_btn.setStyleSheet(Theme.btn_secondary())
        self.place_btn.setVisible(may_remove)
        self.place_btn.clicked.connect(self._ask_place)
        for b in (self.remove_btn, self.map_btn, close):
            b.setStyleSheet(Theme.btn_secondary())
        self.remove_btn.setVisible(may_remove)
        self.map_btn.setVisible(placed)
        self.remove_btn.clicked.connect(self._remove)
        self.map_btn.clicked.connect(lambda _=False: open_map(photo["latitude"], photo["longitude"]))
        close.clicked.connect(self.reject)
        row.addWidget(self.remove_btn)
        row.addWidget(self.map_btn)
        row.addWidget(self.place_btn)
        row.addStretch()
        row.addWidget(close)
        root.addLayout(row)

    def _ask_place(self, _checked=False):
        text, ok = QInputDialog.getText(self, "Place of the picture", "Type the Lat and Long printed on it,\nfor example: Lat 13.440123 Long 79.550456")
        if ok and text.strip():
            self.new_place = text.strip()
            self.reject()

    def _remove(self, _checked=False):
        ask = QMessageBox.question(self, "Remove picture", "Remove this picture for good?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ask == QMessageBox.StandardButton.Yes:
            self.accept()


def open_map(latitude, longitude) -> None:
    QDesktopServices.openUrl(QUrl(f"https://www.openstreetmap.org/?mlat={float(latitude):.6f}&mlon={float(longitude):.6f}#map=19/{float(latitude):.6f}/{float(longitude):.6f}"))


class PhotoWall(QWidget):
    def __init__(self, svc, changed, parent=None):
        """changed() is called after pictures were added or removed."""
        super().__init__(parent)
        self._svc, self._changed = svc, changed
        self._building: str | None = None
        self._may_write = False
        self._photos: list[dict] = []
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        self.add_btn = IconButton("Add pictures")
        self.add_btn.setStyleSheet(Theme.btn_primary())
        self.add_btn.clicked.connect(self._pick)
        row.addWidget(self.note, 1)
        row.addWidget(self.add_btn)
        root.addLayout(row)
        self.wall = QListWidget()
        self.wall.setViewMode(QListView.ViewMode.IconMode)
        self.wall.setIconSize(QSize(THUMB, THUMB))
        self.wall.setGridSize(QSize(THUMB + 30, THUMB + 56))
        self.wall.setResizeMode(QListView.ResizeMode.Adjust)
        self.wall.setMovement(QListView.Movement.Static)
        self.wall.setWordWrap(True)
        self.wall.itemDoubleClicked.connect(self._open)
        root.addWidget(self.wall, 1)

    def show_photos(self, building_id: str, photos: list, may_write: bool):
        self._building, self._photos, self._may_write = building_id, photos, may_write
        self.add_btn.setVisible(may_write)
        self.note.setText(
            "Double-click a picture to see it large." if photos else
            "No pictures yet. Add the ones from your GPS map camera app: the place printed on them is read "
            "automatically. A sharp, full-size picture reads best."
        )
        self.wall.clear()
        for p in photos:
            item = QListWidgetItem(caption_of(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.wall.addItem(item)
        if photos:
            self._load_thumbnails(building_id, [p["id"] for p in photos])

    def _load_thumbnails(self, building_id: str, ids: list):
        def fetch():
            out = {}
            for pid in ids[:60]:  # ponytail: the first 60 get pictures; page the wall if buildings grow past that
                try:
                    out[pid] = self._svc.photo_bytes(pid)
                except Exception:  # one missing picture must not hide the rest
                    out[pid] = None
            return out

        run_async(fetch, lambda got: self._set_thumbnails(building_id, got), lambda _e: None)

    def _set_thumbnails(self, building_id: str, got: dict):
        if building_id != self._building:
            return  # another building was picked meanwhile
        for i in range(self.wall.count()):
            item = self.wall.item(i)
            data = got.get(item.data(Qt.ItemDataRole.UserRole)["id"])
            pix = QPixmap()
            if data and pix.loadFromData(data):
                item.setIcon(QIcon(pix.scaled(THUMB, THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))

    def _pick(self, _checked=False):
        paths, _f = QFileDialog.getOpenFileNames(self, "Add pictures", "", FILES)
        if not paths or not self._building:
            return
        dialog = FieldDialog(self, f"{len(paths)} picture(s)", BATCH, {"stage": "during"})
        if dialog.exec():
            self.add_files(paths, dialog.data())

    def add_files(self, paths: list, about: dict):
        building = self._building

        def work():
            refused = []
            for path in paths:
                try:
                    self._svc.upload_photo(building, path, about["stage"], about.get("caption"))
                except Exception as exc:  # say which failed; the others still go
                    refused.append(f"{os.path.basename(path)}: {reason(exc)}")
            return refused

        self.add_btn.setEnabled(False)
        self.note.setText("Sending the pictures...")

        def done(refused: list):
            self.add_btn.setEnabled(True)
            if refused:
                QMessageBox.warning(self, "Pictures", "Not added:\n" + "\n".join(refused[:10]))
            else:
                toast(self, "Pictures added")
            self._changed()

        run_async(work, done, lambda exc: (self.add_btn.setEnabled(True), QMessageBox.warning(self, "Pictures", reason(exc))))

    def _open(self, item: QListWidgetItem):
        photo = item.data(Qt.ItemDataRole.UserRole)

        def failed(exc):
            if not getattr(exc, "reported", False):  # else the client has already shown it
                QMessageBox.warning(self, "Pictures", reason(exc))

        def show(data: bytes):
            dialog = PhotoDialog(self, photo, data, self._may_write)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                run_async(lambda: self._svc.delete_photo(photo["id"]), lambda _r: self._changed(), failed)
            elif dialog.new_place:
                typed = dialog.new_place
                run_async(lambda: self._svc.set_photo_place(photo["id"], typed), lambda _r: (toast(self, "Place saved"), self._changed()), failed)

        run_async(lambda: self._svc.photo_bytes(photo["id"]), show, lambda exc: QMessageBox.warning(self, "Pictures", reason(exc)))
