"""
ui/components/charts.py

Lightweight, high-DPI vector charts (QPainter) for desktop business analytics:
  - HorizontalBarChart: product earnings, top customers, stock cover days, top sellers
  - GroupedBarChart: current vs previous period comparison
  - DonutChart: GST split, expense categories, revenue vs costs breakdown
  - TrendChart: month-by-month sales, costs & profit trend
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from ui.theme import Colors

PALETTE = [
    Colors.BRAND_BROWN,
    Colors.BRAND_GOLD,
    Colors.SUCCESS,
    "#2E6F95",
    "#8E4A88",
    "#C86428",
]


def _card_frame(widget: QFrame) -> None:
    widget.setStyleSheet(
        """
        QFrame#chartCard {
            background-color: #FFFFFF;
            border: 1px solid #E8DCC8;
            border-radius: 10px;
        }
        """
    )
    widget.setObjectName("chartCard")


class _ChartBase(QFrame):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        _card_frame(self)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(6)

        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet(
            f"font-size: 14px; font-weight: 700; color: {Colors.BRAND_BROWN}; border: none;"
        )
        self._layout.addWidget(self.title_lbl)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setStyleSheet(
            "font-size: 11px; color: #7A5A3C; border: none;"
        )
        self.sub_lbl.setVisible(bool(subtitle))
        self._layout.addWidget(self.sub_lbl)


class _BarCanvas(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._items: list[tuple[str, float, str, str]] = []
        self.setMinimumHeight(140)

    def set_items(self, items: list[tuple[str, float, str, str | None]]) -> None:
        self._items = [
            (lbl, float(val), txt, col or PALETTE[i % len(PALETTE)])
            for i, (lbl, val, txt, col) in enumerate(items)
        ]
        self.setMinimumHeight(max(110, 34 * max(1, len(self._items)) + 16))
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._items:
            p.setPen(QColor("#7A5A3C"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No data to chart yet.")
            return

        w, h = self.width(), self.height()
        left_w = min(170, max(110, int(w * 0.28)))
        right_w = 95
        bar_area = max(40, w - left_w - right_w - 16)
        max_val = max((abs(v) for _, v, _, _ in self._items), default=1.0) or 1.0
        row_h = min(34, max(24, (h - 8) // len(self._items)))

        font = QFont(p.font())
        font.setPointSize(9)
        p.setFont(font)

        for i, (lbl, val, txt, col) in enumerate(self._items):
            y = 6 + i * row_h
            # Label
            p.setPen(QColor("#3A1B04"))
            elided = p.fontMetrics().elidedText(lbl, Qt.TextElideMode.ElideRight, left_w - 10)
            p.drawText(QRectF(0, y, left_w - 8, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

            # Track
            bar_y = y + (row_h - 14) / 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FBF6EC"))
            p.drawRoundedRect(QRectF(left_w, bar_y, bar_area, 14), 5, 5)

            # Fill
            frac = max(0.0, min(1.0, abs(val) / max_val))
            fill_w = max(4.0 if val != 0 else 0.0, bar_area * frac)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(left_w, bar_y, fill_w, 14), 5, 5)

            # Value
            p.setPen(QColor("#3A1B04"))
            p.drawText(
                QRectF(left_w + bar_area + 8, y, right_w - 4, row_h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                txt,
            )


class HorizontalBarChart(_ChartBase):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(title, subtitle, parent)
        self.canvas = _BarCanvas(self)
        self._layout.addWidget(self.canvas)

    def set_data(self, items: list[tuple[str, float, str, str | None]]) -> None:
        self.canvas.set_items(items)


class _GroupedCanvas(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._groups: list[tuple[str, float, float, str, str]] = []
        self._legend = ("Current", "Previous")
        self.setMinimumHeight(180)

    def set_data(
        self,
        groups: list[tuple[str, float, float, str, str]],
        legend: tuple[str, str] = ("This period", "Before"),
    ) -> None:
        self._groups = groups
        self._legend = legend
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._groups:
            p.setPen(QColor("#7A5A3C"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No comparison data yet.")
            return

        w, h = self.width(), self.height()
        # Legend at top right
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(Colors.BRAND_BROWN))
        p.drawRoundedRect(QRectF(w - 190, 4, 10, 10), 2, 2)
        p.setBrush(QColor("#D9C5A3"))
        p.drawRoundedRect(QRectF(w - 95, 4, 10, 10), 2, 2)
        p.setPen(QColor("#3A1B04"))
        p.drawText(QRectF(w - 175, 0, 75, 18), Qt.AlignmentFlag.AlignVCenter, self._legend[0])
        p.drawText(QRectF(w - 80, 0, 75, 18), Qt.AlignmentFlag.AlignVCenter, self._legend[1])

        top_y = 26
        bot_y = h - 30
        plot_h = max(40, bot_y - top_y)
        n = len(self._groups)
        slot_w = max(60, w // max(1, n))

        for i, (label, cur, prev, cur_txt, prev_txt) in enumerate(self._groups):
            cx = i * slot_w + slot_w / 2
            local_max = max(cur, prev, 1.0)
            bar_w = min(26, max(12, int(slot_w * 0.22)))

            # Baseline
            p.setPen(QPen(QColor("#E8DCC8"), 1))
            p.drawLine(QPointF(i * slot_w + 8, bot_y), QPointF((i + 1) * slot_w - 8, bot_y))

            # Current bar
            h1 = max(3.0 if cur > 0 else 0.0, plot_h * 0.78 * (cur / local_max))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(Colors.BRAND_BROWN))
            p.drawRoundedRect(QRectF(cx - bar_w - 3, bot_y - h1, bar_w, h1), 4, 4)

            # Previous bar
            h2 = max(3.0 if prev > 0 else 0.0, plot_h * 0.78 * (prev / local_max))
            p.setBrush(QColor("#D9C5A3"))
            p.drawRoundedRect(QRectF(cx + 3, bot_y - h2, bar_w, h2), 4, 4)

            # Value labels
            p.setPen(QColor("#3A1B04"))
            f = QFont(p.font())
            f.setPointSize(8)
            p.setFont(f)
            p.drawText(QRectF(i * slot_w + 4, bot_y - max(h1, h2) - 18, slot_w - 8, 16), Qt.AlignmentFlag.AlignCenter, cur_txt)

            # X label
            p.setPen(QColor("#7A5A3C"))
            p.drawText(QRectF(i * slot_w + 4, bot_y + 4, slot_w - 8, 22), Qt.AlignmentFlag.AlignCenter, label)


class GroupedBarChart(_ChartBase):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(title, subtitle, parent)
        self.canvas = _GroupedCanvas(self)
        self._layout.addWidget(self.canvas)

    def set_data(
        self,
        groups: list[tuple[str, float, float, str, str]],
        legend: tuple[str, str] = ("This period", "Before"),
    ) -> None:
        self.canvas.set_data(groups, legend)


class _DonutCanvas(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._slices: list[tuple[str, float, str, str]] = []
        self.setMinimumHeight(165)

    def set_slices(self, slices: list[tuple[str, float, str, str]]) -> None:
        self._slices = [s for s in slices if s[1] > 0]
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._slices:
            p.setPen(QColor("#7A5A3C"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No breakdown available yet.")
            return

        w, h = self.width(), self.height()
        total = sum(s[1] for s in self._slices) or 1.0
        size = min(140, h - 16, max(90, int(w * 0.35)))
        ring_rect = QRectF(10, (h - size) / 2, size, size)

        start_angle = 90 * 16
        for _lbl, val, _txt, col in self._slices:
            span = round(-(val / total) * 360 * 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawPie(ring_rect, start_angle, span)
            start_angle += span

        # Inner cutout
        pad = size * 0.28
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(ring_rect.adjusted(pad, pad, -pad, -pad))

        # Legend
        lx = ring_rect.right() + 20
        lw = max(80, w - lx - 8)
        row_h = min(26, max(20, (h - 12) // len(self._slices)))
        y0 = max(6.0, (h - row_h * len(self._slices)) / 2)
        for i, (lbl, val, txt, col) in enumerate(self._slices):
            y = y0 + i * row_h
            pct = (val / total) * 100
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(lx, y + (row_h - 10) / 2, 10, 10), 3, 3)
            p.setPen(QColor("#3A1B04"))
            text = f"{lbl}  ·  {txt} ({pct:.0f}%)"
            elided = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(lw - 16))
            p.drawText(QRectF(lx + 16, y, lw - 16, row_h), Qt.AlignmentFlag.AlignVCenter, elided)


class DonutChart(_ChartBase):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(title, subtitle, parent)
        self.canvas = _DonutCanvas(self)
        self._layout.addWidget(self.canvas)

    def set_data(self, slices: list[tuple[str, float, str, str | None]]) -> None:
        normalized = [
            (lbl, float(val), txt, col or PALETTE[i % len(PALETTE)])
            for i, (lbl, val, txt, col) in enumerate(slices)
        ]
        self.canvas.set_slices(normalized)


class _TrendCanvas(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._labels: list[str] = []
        self._series: list[tuple[str, list[float], str]] = []
        self.setMinimumHeight(200)

    def set_data(self, labels: list[str], series: list[tuple[str, list[float], str]]) -> None:
        self._labels = labels
        self._series = series
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._labels or not self._series:
            p.setPen(QColor("#7A5A3C"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No monthly trend data yet.")
            return

        w, h = self.width(), self.height()
        # Legend
        lx = 12.0
        for name, _vals, col in self._series:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(lx, 4, 10, 10), 2, 2)
            p.setPen(QColor("#3A1B04"))
            p.drawText(QRectF(lx + 14, 0, 90, 18), Qt.AlignmentFlag.AlignVCenter, name)
            lx += 105

        pad_l, pad_r, pad_t, pad_b = 16.0, 16.0, 28.0, 28.0
        pw = max(40.0, w - pad_l - pad_r)
        ph = max(40.0, h - pad_t - pad_b)

        all_vals = [v for _, vals, _ in self._series for v in vals] + [0.0]
        vmin, vmax = min(all_vals), max(all_vals)
        span = (vmax - vmin) or 1.0

        # Gridlines
        p.setPen(QPen(QColor("#EFE6D5"), 1))
        for g in range(4):
            gy = pad_t + ph * (g / 3.0)
            p.drawLine(QPointF(pad_l, gy), QPointF(pad_l + pw, gy))

        n = len(self._labels)
        for _name, vals, col in self._series:
            if not vals:
                continue
            pts = []
            for i, v in enumerate(vals):
                x = pad_l + (pw * i / max(1, n - 1)) if n > 1 else pad_l + pw / 2
                y = pad_t + ph * (1.0 - (v - vmin) / span)
                pts.append(QPointF(x, y))
            path = QPainterPath()
            path.moveTo(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            p.setPen(QPen(QColor(col), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

            p.setBrush(QColor(col))
            p.setPen(Qt.PenStyle.NoPen)
            for pt in pts:
                p.drawEllipse(pt, 3.5, 3.5)

        # X labels (show up to 6 evenly spaced)
        p.setPen(QColor("#7A5A3C"))
        step = max(1, n // 6)
        for i in range(0, n, step):
            x = pad_l + (pw * i / max(1, n - 1)) if n > 1 else pad_l + pw / 2
            p.drawText(QRectF(x - 32, h - 22, 64, 18), Qt.AlignmentFlag.AlignCenter, self._labels[i])


class TrendChart(_ChartBase):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(title, subtitle, parent)
        self.canvas = _TrendCanvas(self)
        self._layout.addWidget(self.canvas)

    def set_data(self, labels: list[str], series: list[tuple[str, list[float], str]]) -> None:
        self.canvas.set_data(labels, series)
