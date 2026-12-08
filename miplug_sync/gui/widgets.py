from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .icons import svg_icon, svg_pixmap
from .theme import AMBER, BLUE, CYAN, GREEN, MUTED, RED, WHITE


class ToggleSwitch(QAbstractButton):
    """Compact painter-drawn switch with a high-contrast white slider."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(46, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        return QSize(46, 24)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        radius = rect.height() / 2
        if self.isChecked():
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, QColor(BLUE))
            gradient.setColorAt(1.0, QColor(CYAN))
            if not self.isEnabled():
                gradient.setColorAt(0.0, QColor(47, 128, 255, 120))
                gradient.setColorAt(1.0, QColor(56, 217, 245, 120))
            painter.setBrush(gradient)
        else:
            track = QColor("#1F2D46")
            if not self.isEnabled():
                track.setAlpha(120)
            painter.setBrush(track)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, radius, radius)

        if self.underMouse() and self.isEnabled():
            painter.setPen(QPen(QColor(CYAN), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), radius, radius)

        diameter = self.height() - 6
        x = rect.right() - diameter - 3 if self.isChecked() else rect.left() + 3
        slider = QRectF(x, rect.center().y() - diameter / 2, diameter, diameter)
        painter.setBrush(QColor(WHITE))
        painter.drawEllipse(slider)

    def slider_rect(self) -> QRectF:
        rect = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        diameter = self.height() - 6
        x = rect.right() - diameter - 3 if self.isChecked() else rect.left() + 3
        return QRectF(x, rect.center().y() - diameter / 2, diameter, diameter)



class PowerButton(QPushButton):
    """Circular power control with on/off/unknown visual states."""

    state_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PowerButton")
        self.setCheckable(True)
        self.setFixedSize(84, 84)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击切换插座通电状态")
        self._state = "unknown"
        self._icon_cache = {
            "on": svg_pixmap("power", "#F0F6FF", 34),
            "off": svg_pixmap("power", "#94A3B8", 32),
            "unknown": svg_pixmap("power", "#F87171", 30),
        }

    def set_state(self, state: str) -> None:
        normalized = state if state in {"on", "off", "unknown"} else "unknown"
        if normalized == self._state:
            return
        self._state = normalized
        self.setChecked(normalized == "on")
        self.state_changed.emit(normalized)
        self.update()

    def state(self) -> str:
        return self._state

    def icon_rect(self) -> QRectF:
        icon = self._icon_cache[self._state]
        logical_width = icon.width() / max(1.0, icon.devicePixelRatio())
        logical_height = icon.height() / max(1.0, icon.devicePixelRatio())
        return QRectF(
            (self.width() - logical_width) / 2,
            (self.height() - logical_height) / 2,
            logical_width,
            logical_height,
        )

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        outer = QRectF(4, 4, self.width() - 8, self.height() - 8)

        if self._state == "on":
            glow = QRadialGradient(center, 43)
            glow.setColorAt(0.0, QColor(56, 217, 245, 70))
            glow.setColorAt(0.62, QColor(47, 128, 255, 28))
            glow.setColorAt(1.0, QColor(47, 128, 255, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QRectF(-6, -6, self.width() + 12, self.height() + 12))

            gradient = QLinearGradient(outer.topLeft(), outer.bottomRight())
            gradient.setColorAt(0.0, QColor(BLUE))
            gradient.setColorAt(1.0, QColor(CYAN))
            painter.setBrush(gradient)
            painter.setPen(QPen(QColor(120, 236, 250, 170), 1.0))
        elif self._state == "off":
            painter.setBrush(QColor("#1B263B"))
            painter.setPen(QPen(QColor("#334155"), 1.2))
        else:
            painter.setBrush(QColor("#141C2A"))
            pen = QPen(QColor("#3B4A61"), 1.2)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)

        painter.drawEllipse(outer)
        icon = self._icon_cache[self._state]
        if not self.isEnabled():
            painter.setOpacity(0.45)
        rect = self.icon_rect()
        painter.drawPixmap(int(rect.x()), int(rect.y()), icon)


class StatusPill(QLabel):
    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("StatusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        normalized = tone if tone in {"success", "warning", "error", "neutral", "info"} else "neutral"
        self.setProperty("tone", normalized)
        self.style().unpolish(self)
        self.style().polish(self)


class StatusCard(QFrame):
    def __init__(
        self,
        title: str,
        icon_name: str,
        parent: QWidget | None = None,
        *,
        show_status: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 16, 18, 16)
        self._layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        icon_label = QLabel()
        icon_label.setPixmap(svg_pixmap(icon_name, MUTED, 16))
        header.addWidget(icon_label)
        title_label = QLabel(title)
        title_label.setObjectName("CardTitle")
        header.addWidget(title_label)
        header.addStretch(1)
        self.status_pill: StatusPill | None = StatusPill() if show_status else None
        if self.status_pill is not None:
            header.addWidget(self.status_pill)
        self._layout.addLayout(header)

        self.content = QVBoxLayout()
        self.content.setSpacing(10)
        self._layout.addLayout(self.content)

    def set_status(self, text: str, tone: str = "neutral") -> None:
        if self.status_pill is not None:
            self.status_pill.setText(text)
            self.status_pill.set_tone(tone)


class GradientBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(8)
        self._value = 0
        self._warning = False

    def set_value(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))
        self.update()

    def set_warning(self, warning: bool) -> None:
        self._warning = bool(warning)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#1E2A40"))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        if self._value <= 0:
            return
        fill_width = max(rect.height(), rect.width() * self._value / 100)
        fill = QRectF(0, 0, fill_width, rect.height())
        if self._warning:
            painter.setBrush(QColor(AMBER))
        else:
            gradient = QLinearGradient(fill.topLeft(), fill.topRight())
            gradient.setColorAt(0.0, QColor(BLUE))
            gradient.setColorAt(1.0, QColor(CYAN))
            painter.setBrush(gradient)
        path = QPainterPath()
        path.addRoundedRect(fill, rect.height() / 2, rect.height() / 2)
        painter.drawPath(path)


class NavButton(QPushButton):
    def __init__(self, text: str, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Nav")
        self.setCheckable(True)
        self.setFixedHeight(40)
        self.setIcon(svg_icon(icon_name, MUTED, 16))
        self.setIconSize(QSize(16, 16))
        self._icon_name = icon_name
        self.toggled.connect(self._update_icon)

    def _update_icon(self, checked: bool) -> None:
        self.setIcon(svg_icon(self._icon_name, CYAN if checked else MUTED, 16))

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().paintEvent(event)
        if not self.isChecked():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 10, 0, 30)
        gradient.setColorAt(0.0, QColor(BLUE))
        gradient.setColorAt(1.0, QColor(CYAN))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(0, 10, 3, 20), 1.5, 1.5)


class ServiceStatusPill(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ServicePill")
        self.setProperty("stopped", False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(7)
        self.dot = QLabel("●")
        self.dot.setObjectName("ServiceDot")
        self.text = QLabel("服务运行中")
        self.text.setObjectName("ServiceText")
        layout.addWidget(self.dot)
        layout.addWidget(self.text)

    def set_running(self, running: bool) -> None:
        self.setProperty("stopped", not running)
        self.text.setText("服务运行中" if running else "服务已停止")
        self.dot.setStyleSheet(f"color: {GREEN if running else RED};")
        self.style().unpolish(self)
        self.style().polish(self)


class IconButton(QPushButton):
    def __init__(self, text: str, icon_name: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setIcon(svg_icon(icon_name, MUTED, 15))
        self.setIconSize(QSize(15, 15))
        self.setToolTip(text)


class NoWheelSpinBox(QSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setAccelerated(False)

    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt API)
        event.ignore()


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setAccelerated(False)

    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt API)
        event.ignore()


class TitleBarButton(QPushButton):
    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBarButton")
        self.setFixedSize(46, 34)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(tooltip)
        self._icon_name = icon_name
        self._icon_color = MUTED
        self.setIcon(svg_icon(icon_name, MUTED, 16))
        self.setIconSize(QSize(16, 16))

    def set_icon_name(self, icon_name: str) -> None:
        self._icon_name = icon_name
        self.setIcon(svg_icon(icon_name, self._icon_color, 16))

    def enterEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self._icon_color = WHITE
        self.setIcon(svg_icon(self._icon_name, WHITE, 16))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self._icon_color = MUTED
        self.setIcon(svg_icon(self._icon_name, MUTED, 16))
        super().leaveEvent(event)


class TitleBar(QFrame):
    minimize_requested = Signal()
    maximize_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(34)
        self.setMouseTracking(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch(1)

        self.minimize_button = self._button("minimize", "最小化")
        self.maximize_button = self._button("maximize", "最大化")
        self.close_button = self._button("close", "关闭")
        self.close_button.setObjectName("TitleBarClose")
        self.minimize_button.clicked.connect(self.minimize_requested.emit)
        self.maximize_button.clicked.connect(self.maximize_requested.emit)
        self.close_button.clicked.connect(self.close_requested.emit)
        layout.addWidget(self.minimize_button)
        layout.addWidget(self.maximize_button)
        layout.addWidget(self.close_button)

    def _button(self, icon_name: str, tooltip: str) -> TitleBarButton:
        return TitleBarButton(icon_name, tooltip, self)

    def set_maximized(self, maximized: bool) -> None:
        self.maximize_button.set_icon_name("restore" if maximized else "maximize")
        self.maximize_button.setToolTip("还原" if maximized else "最大化")

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_requested.emit()
            return
        super().mouseDoubleClickEvent(event)
