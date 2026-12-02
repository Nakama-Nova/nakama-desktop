"""
ui/place_boundary_dialog.py

Draw a place's outline on the map: click corners, close the loop, check it, save. The server
refuses an open loop, a loop that crosses itself, or one that overlaps another place's
outline; this dialog shows the same problems as you draw, so Save is only ever offered for a
good closed loop. "Test a point" asks the server which place a spot on the map counts as.
"""

from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from services import geo_polygon
from ui.icons import IconButton
from ui.map_widget import MapView
from ui.theme import Colors, Theme
from ui.workers import run_async

DEFAULT_VIEW = (12.97, 77.59)  # used only when nothing has coordinates yet


def ring_of(place: dict) -> list | None:
    b = place.get("boundary")
    return b["coordinates"][0] if b else None


class PlaceBoundaryDialog(QDialog):
    def __init__(self, parent, place: dict, others: list[dict], svc=None, tiles: bool = True):
        """place: the one being drawn. others: the other places (their outlines are shown grey)."""
        super().__init__(parent)
        self._place, self._svc = place, svc
        self.removed = False
        self.setWindowTitle(f"Outline of {place['name']}")
        self.resize(900, 640)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(8)

        bar = QHBoxLayout()
        self.draw_btn, self.test_btn = QPushButton("✏ Draw"), QPushButton("🎯 Test a point")
        for b in (self.draw_btn, self.test_btn):
            b.setCheckable(True)
            b.setStyleSheet(Theme.btn_secondary())
            bar.addWidget(b)
        self.draw_btn.setChecked(True)
        self.draw_btn.clicked.connect(lambda: self._mode("draw"))
        self.test_btn.clicked.connect(lambda: self._mode("test"))
        self.layer = QComboBox()
        self.layer.addItem("Satellite", "satellite")
        self.layer.addItem("Street map", "street")
        self.layer.setStyleSheet(Theme.input_style())
        bar.addWidget(self.layer)
        self.zoom_in, self.zoom_out, self.fit_btn = QPushButton("＋"), QPushButton("－"), QPushButton("Fit")
        for b, tip in ((self.zoom_in, "Zoom in (+)"), (self.zoom_out, "Zoom out (-)"), (self.fit_btn, "Show the whole outline")):
            b.setStyleSheet(Theme.btn_secondary())
            b.setToolTip(tip)
            b.setAutoDefault(False)
            bar.addWidget(b)
        bar.addStretch()
        self.undo_btn = IconButton("Undo corner")
        self.close_btn = IconButton("Close the loop")
        self.clear_btn = IconButton("Start over")
        for b in (self.undo_btn, self.close_btn, self.clear_btn):
            b.setStyleSheet(Theme.btn_secondary())
            bar.addWidget(b)
        root.addLayout(bar)

        self.map = MapView(tiles=tiles)
        self.map.others = [(o["name"], [(la, lo) for lo, la in ring_of(o)[:-1]]) for o in others if ring_of(o)]
        root.addWidget(self.map, 1)
        self.help = QLabel(
            "Click to add corners along the boundary. Click the yellow first corner (or double-click) to close the loop. "
            "Drag a corner to move it; right-click a corner to delete it. Scroll or use ＋ and － to zoom, drag the map to move it."
        )
        self.help.setWordWrap(True)
        root.addWidget(self.help)
        self.status = QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        row = QHBoxLayout()
        self.remove_btn = IconButton("Remove outline (use the circle)")
        self.remove_btn.setStyleSheet(Theme.btn_secondary())
        self.remove_btn.setVisible(bool(ring_of(place)))
        row.addWidget(self.remove_btn)
        row.addStretch()
        cancel = IconButton("Cancel")
        cancel.setStyleSheet(Theme.btn_secondary())
        self.save_btn = IconButton("Save outline")
        self.save_btn.setStyleSheet(Theme.btn_primary())
        for b in (cancel, self.save_btn):
            row.addWidget(b)
        root.addLayout(row)

        self.map.changed.connect(self._refresh)
        self.map.point_clicked.connect(self._test_point)
        self.layer.currentIndexChanged.connect(lambda _i: self.map.set_layer(self.layer.currentData()))
        self.zoom_in.clicked.connect(lambda _=False: self.map.zoom_by(1))
        self.zoom_out.clicked.connect(lambda _=False: self.map.zoom_by(-1))
        self.fit_btn.clicked.connect(lambda _=False: self.map.fit())
        self.undo_btn.clicked.connect(self.map.undo)
        self.close_btn.clicked.connect(lambda: self.map.close_loop())
        self.clear_btn.clicked.connect(self.map.clear)
        self.remove_btn.clicked.connect(self._remove)
        cancel.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self.accept)

        existing = ring_of(place)
        if existing:
            self.map.set_ring(existing)
            self.map.fit()
        else:
            lat, lon = place.get("latitude"), place.get("longitude")
            if lat or lon:  # a circle was set: start there
                self.map.lat, self.map.lon = float(lat), float(lon)
            elif self.map.others:
                self.map.fit()
            else:
                self.map.lat, self.map.lon = DEFAULT_VIEW
        self._refresh()

    # ------------------------------------------------------------ state
    def problem(self) -> str | None:
        """Why the loop cannot be saved yet, or None when it is a good closed loop."""
        ring = self.map.ring_lonlat()
        if ring is None:
            n = len(self.map.points)
            return "Close the loop to finish." if n >= 3 else f"Add at least {3 - n} more corner(s)."
        try:
            geo_polygon.validate(ring)
        except ValueError as e:
            return str(e).capitalize() + "."
        for name, corners in self.map.others:
            other = [[lo, la] for la, lo in corners]
            if geo_polygon.overlap(ring, other + [other[0]]):
                return f"It overlaps {name}. Outlines cannot share ground."
        return None

    def _refresh(self) -> None:
        problem = self.problem()
        ring = self.map.ring_lonlat()
        self.map.valid = problem is None or ring is None  # red only for a closed loop that is wrong
        n = len(self.map.points)
        info = f"{n} corner(s)"
        if ring is not None and problem is None:
            info += f", about {geo_polygon.area_m2(ring):,.0f} square metres. Ready to save."
        self.status.setText(info + ("  " + problem if problem else ""))
        wrong = problem is not None and ring is not None
        self.status.setStyleSheet("color: #d64545;" if wrong else f"color: {Colors.TEXT_SECONDARY};")
        self.save_btn.setEnabled(problem is None)
        self.close_btn.setEnabled(not self.map.closed and n >= 3)
        self.undo_btn.setEnabled(n > 0)
        self.map.update()

    def _mode(self, mode: str) -> None:
        self.map.mode = mode
        self.draw_btn.setChecked(mode == "draw")
        self.test_btn.setChecked(mode == "test")

    def _test_point(self, lat: float, lon: float) -> None:
        ring = self.map.ring_lonlat()
        inside = ring is not None and geo_polygon.contains(ring, lat, lon)
        mine = "Inside this outline." if inside else ("Outside this outline." if ring else "This outline is not closed yet.")
        self.status.setText(mine + "  Asking the server which place it counts as...")
        if self._svc is None:
            return

        def done(r):
            name = (r or {}).get("name")
            self.status.setText(mine + ("  The server counts it as: " + name if name else "  The server counts it as off site (saved places only)."))

        run_async(lambda: self._svc.locate(lat, lon), done, lambda _e: self.status.setText(mine + "  The server could not be asked."))

    def _remove(self) -> None:
        ask = QMessageBox.question(self, "Remove outline", "Go back to the circle for this place?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ask == QMessageBox.StandardButton.Yes:
            self.removed = True
            self.accept()

    # ------------------------------------------------------------ result
    def boundary(self) -> dict | None:
        """The GeoJSON to save, or None to remove the outline (when removed is True)."""
        ring = self.map.ring_lonlat()
        return None if self.removed or ring is None else {"type": "Polygon", "coordinates": [ring]}
