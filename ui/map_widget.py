"""
ui/map_widget.py

A small slippy map in plain Qt (no web engine): street or satellite tiles, drag to pan,
wheel to zoom, and a polygon you draw by clicking corners. Click the first corner (or
double-click) to close the loop; drag a corner to move it; right-click a corner to delete it.

The maths (Web Mercator) is in module-level functions so it is tested without a window.
"""

import math
import os

from PyQt6.QtCore import QPointF, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import QWidget

TILE = 256
MIN_ZOOM, MAX_ZOOM = 3, 20
# The closest tiles each layer really has; nearer than this the last one is enlarged. (Satellite
# pictures often stop at 18 outside big cities and answer "no data" beyond it.)
NATIVE_MAX = {"street": 19, "satellite": 18}
HIT_PX = 10  # how close a click must be to a corner to grab it
# Street: OpenStreetMap. Satellite: Esri World Imagery. Both need their credit shown (drawn
# bottom-right). Heavy use of the free OSM server is against its policy: set these to your own
# provider (for example a paid key) with the environment variables.
LAYERS = {
    "street": (
        os.environ.get("VRIKSHA_MAP_STREET_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
        "© OpenStreetMap contributors",
    ),
    "satellite": (
        os.environ.get(
            "VRIKSHA_MAP_SATELLITE_URL",
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        ),
        "Imagery © Esri",
    ),
}


def to_world(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Pixel position on the whole-world map at this zoom."""
    n = TILE * 2**zoom
    lat = max(-85.0511, min(85.0511, lat))
    x = (lon + 180.0) / 360.0 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def from_world(x: float, y: float, zoom: int) -> tuple[float, float]:
    n = TILE * 2**zoom
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lon


def zoom_to_fit(points: list[tuple[float, float]], width: int, height: int, margin: int = 40) -> int:
    """The closest zoom at which all (lat, lon) points fit in the window."""
    for z in range(MAX_ZOOM, MIN_ZOOM - 1, -1):
        xs, ys = zip(*(to_world(la, lo, z) for la, lo in points))
        if max(xs) - min(xs) <= width - 2 * margin and max(ys) - min(ys) <= height - 2 * margin:
            return z
    return MIN_ZOOM


class MapView(QWidget):
    changed = pyqtSignal()  # the outline being drawn changed
    point_clicked = pyqtSignal(float, float)  # in "test" mode: lat, lon

    def __init__(self, parent=None, tiles: bool = True):
        super().__init__(parent)
        self.setMinimumSize(560, 420)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.lat, self.lon, self.zoom = 12.97, 77.59, 17
        self.layer = "satellite"
        self.mode = "draw"  # or "test"
        self.points: list[tuple[float, float]] = []  # (lat, lon) corners being drawn
        self.closed = False
        self.valid = True  # the dialog sets this; an invalid loop is painted red
        self.others: list[tuple[str, list[tuple[float, float]]]] = []  # (name, corners): other places
        self.marker: tuple[float, float] | None = None  # the point the user tested
        self._tiles_on = tiles
        self._cache: dict[tuple, QPixmap] = {}
        self._pending: set[tuple] = set()
        self._net = QNetworkAccessManager(self) if tiles else None
        self._drag = None  # ("pan", last_pos) | ("vertex", index) | None
        self._moved = False
        self._wheel = 0  # wheel movement not yet worth a zoom step (touchpads send many small ones)

    # ------------------------------------------------------------ outline
    def set_ring(self, ring_lonlat: list | None) -> None:
        """Load a closed GeoJSON ring ([lon, lat] corners, first repeated last), or clear."""
        if ring_lonlat:
            self.points = [(la, lo) for lo, la in ring_lonlat[:-1]]
            self.closed = True
        else:
            self.points, self.closed = [], False
        self.changed.emit()
        self.update()

    def ring_lonlat(self) -> list | None:
        """The closed ring to save, or None while the loop is not closed."""
        if not self.closed or len(self.points) < 3:
            return None
        ring = [[lo, la] for la, lo in self.points]
        return ring + [ring[0]]

    def undo(self) -> None:
        if self.points:
            self.points.pop()
            self.closed = self.closed and len(self.points) >= 3
            self.changed.emit()
            self.update()

    def clear(self) -> None:
        self.set_ring(None)

    def close_loop(self) -> bool:
        if len(self.points) >= 3:
            self.closed = True
            self.changed.emit()
            self.update()
        return self.closed

    def fit(self, extra: list[tuple[float, float]] | None = None) -> None:
        pts = list(self.points) + list(extra or [])
        for _name, ring in self.others:
            pts += ring
        if not pts:
            return
        self.lat = (max(p[0] for p in pts) + min(p[0] for p in pts)) / 2
        self.lon = (max(p[1] for p in pts) + min(p[1] for p in pts)) / 2
        self.zoom = zoom_to_fit(pts, self.width(), self.height()) if len(pts) > 1 else 17
        self.update()

    def set_layer(self, layer: str) -> None:
        self.layer = layer
        self.update()

    # ------------------------------------------------------------ geometry
    def _origin(self) -> tuple[float, float]:
        cx, cy = to_world(self.lat, self.lon, self.zoom)
        return cx - self.width() / 2, cy - self.height() / 2

    def to_screen(self, lat: float, lon: float) -> QPointF:
        ox, oy = self._origin()
        x, y = to_world(lat, lon, self.zoom)
        return QPointF(x - ox, y - oy)

    def to_geo(self, pos) -> tuple[float, float]:
        ox, oy = self._origin()
        return from_world(pos.x() + ox, pos.y() + oy, self.zoom)

    def _vertex_at(self, pos) -> int | None:
        for i, (la, lo) in enumerate(self.points):
            p = self.to_screen(la, lo)
            if math.hypot(p.x() - pos.x(), p.y() - pos.y()) <= HIT_PX:
                return i
        return None

    # ------------------------------------------------------------ tiles
    def _tile(self, key: tuple) -> QPixmap | None:
        if key in self._cache:
            return self._cache[key]
        if not self._tiles_on or key in self._pending:
            return None
        layer, z, x, y = key
        url = LAYERS[layer][0].format(z=z, x=x, y=y)
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"User-Agent", b"NakamaDesktop/1.0 (place map)")
        reply = self._net.get(req)
        self._pending.add(key)
        reply.finished.connect(lambda r=reply, k=key: self._tile_done(r, k))
        return None

    def _tile_done(self, reply: QNetworkReply, key: tuple) -> None:
        self._pending.discard(key)
        pix = QPixmap()
        if reply.error() == QNetworkReply.NetworkError.NoError and pix.loadFromData(reply.readAll()):
            if len(self._cache) > 400:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = pix
            self.update()
        reply.deleteLater()

    def _picture(self, layer: str, zoom: int, x: int, y: int):
        """(pixmap, the part of it) for a tile: the tile itself, or while it is loading (or the
        layer has nothing that close) the matching corner of a farther one, enlarged."""
        native = NATIVE_MAX.get(layer, MAX_ZOOM)
        for up in range(0, 6):
            z = zoom - up
            if z < MIN_ZOOM:
                break
            if z > native:
                continue
            key = (layer, z, x >> up, y >> up)
            # ask for the closest tile that exists; farther ones are only used if already here
            first_real = z == min(zoom, native)
            pix = self._tile(key) if first_real else self._cache.get(key)
            if pix is None:
                continue
            side = pix.width() / 2**up
            return pix, QRectF((x % 2**up) * side, (y % 2**up) * side, side, side)
        return None, None

    # ------------------------------------------------------------ painting
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#e8e6e1"))
        ox, oy = self._origin()
        n = 2**self.zoom
        for tx in range(int(ox // TILE), int((ox + self.width()) // TILE) + 1):
            for ty in range(int(oy // TILE), int((oy + self.height()) // TILE) + 1):
                if not 0 <= ty < n:
                    continue
                pix, part = self._picture(self.layer, self.zoom, tx % n, ty)
                target = QRectF(tx * TILE - ox, ty * TILE - oy, TILE, TILE)
                if pix is not None:
                    p.drawPixmap(target, pix, part)
                else:
                    p.setPen(QPen(QColor("#d6d3cc")))
                    p.drawRect(target)
        for name, ring in self.others:
            self._polygon(p, ring, QColor(120, 120, 120, 70), QColor("#555555"), closed=True)
            if ring:
                c = self.to_screen(sum(r[0] for r in ring) / len(ring), sum(r[1] for r in ring) / len(ring))
                p.setPen(QColor("#222222"))
                p.drawText(QRectF(c.x() - 80, c.y() - 10, 160, 20), int(Qt.AlignmentFlag.AlignCenter), name)
        good, bad = QColor("#1f9d8a"), QColor("#d64545")
        edge = good if self.valid else bad
        fill = QColor(edge.red(), edge.green(), edge.blue(), 70)
        self._polygon(p, self.points, fill if self.closed else Qt.GlobalColor.transparent, edge, closed=self.closed)
        for i, (la, lo) in enumerate(self.points):
            c = self.to_screen(la, lo)
            first_open = i == 0 and not self.closed and len(self.points) >= 3
            p.setBrush(QBrush(QColor("#ffd23f") if first_open else Qt.GlobalColor.white))
            p.setPen(QPen(edge, 2))
            r = 7 if first_open else 5
            p.drawEllipse(c, r, r)
        if self.marker:
            c = self.to_screen(*self.marker)
            p.setPen(QPen(QColor("#222222"), 2))
            p.setBrush(QBrush(QColor("#ff5a36")))
            p.drawEllipse(c, 7, 7)
        credit = LAYERS[self.layer][1]
        p.setPen(QColor("#222222"))
        p.fillRect(QRectF(self.width() - 190, self.height() - 18, 190, 18), QColor(255, 255, 255, 170))
        p.drawText(QRectF(self.width() - 188, self.height() - 18, 186, 18), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), credit)
        p.end()

    def _polygon(self, p: QPainter, ring, fill, edge, closed: bool) -> None:
        if len(ring) < 2:
            return
        pts = QPolygonF([self.to_screen(la, lo) for la, lo in ring])
        p.setPen(QPen(edge, 2))
        if closed and len(ring) >= 3:
            p.setBrush(QBrush(fill))
            p.drawPolygon(pts)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(pts)

    # ------------------------------------------------------------ mouse and keys
    def mousePressEvent(self, e):
        self.setFocus()
        self._moved = False
        if e.button() == Qt.MouseButton.RightButton:
            i = self._vertex_at(e.position())
            if i is not None:
                del self.points[i]
                self.closed = self.closed and len(self.points) >= 3
                self.changed.emit()
                self.update()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.mode == "test":
            self._drag = ("pan", e.position())
            return
        i = self._vertex_at(e.position())
        self._drag = ("vertex", i) if i is not None else ("pan", e.position())

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        kind, ref = self._drag
        if kind == "pan":
            d = e.position() - ref
            if abs(d.x()) + abs(d.y()) < 4 and not self._moved:
                return
            self._moved = True
            cx, cy = to_world(self.lat, self.lon, self.zoom)
            self.lat, self.lon = from_world(cx - d.x(), cy - d.y(), self.zoom)
            self._drag = ("pan", e.position())
        else:
            self._moved = True
            self.points[ref] = self.to_geo(e.position())
            self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e):
        drag, moved, self._drag = self._drag, self._moved, None
        if e.button() != Qt.MouseButton.LeftButton or drag is None or moved:
            return
        kind, ref = drag
        if self.mode == "test":
            lat, lon = self.to_geo(e.position())
            self.marker = (lat, lon)
            self.point_clicked.emit(lat, lon)
            self.update()
        elif kind == "vertex":
            if ref == 0 and not self.closed:
                self.close_loop()  # clicking the first corner closes the loop
        elif not self.closed:
            self.points.append(self.to_geo(e.position()))
            self.changed.emit()
            self.update()

    def mouseDoubleClickEvent(self, _e):
        # the first click of the double-click already placed the last corner
        if self.mode == "draw" and not self.closed and self.points:
            self.close_loop()

    def zoom_by(self, steps: int, at: QPointF | None = None) -> None:
        """Zoom in (positive) or out, keeping the point at `at` (default: the middle) still."""
        new = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom + steps))
        if new == self.zoom:
            return
        at = at or QPointF(self.width() / 2, self.height() / 2)
        under = self.to_geo(at)
        self.zoom = new
        ux, uy = to_world(*under, self.zoom)
        self.lat, self.lon = from_world(ux - (at.x() - self.width() / 2), uy - (at.y() - self.height() / 2), self.zoom)
        self.update()

    def wheelEvent(self, e):
        e.accept()
        delta = e.angleDelta().y()
        if delta * self._wheel < 0:  # turned the other way: forget what was left over
            self._wheel = 0
        self._wheel += delta
        steps = int(self._wheel / 120)  # one notch of a mouse wheel; sideways movement adds nothing
        if steps:
            self._wheel -= steps * 120
            self.zoom_by(steps, e.position())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1)
        elif e.key() == Qt.Key.Key_Minus:
            self.zoom_by(-1)
        elif e.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and self.mode == "draw":
            self.undo()
        else:
            super().keyPressEvent(e)
