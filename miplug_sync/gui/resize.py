from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget


RESIZE_MARGIN = 6
TOP_LEFT = Qt.Edge.TopEdge | Qt.Edge.LeftEdge
TOP_RIGHT = Qt.Edge.TopEdge | Qt.Edge.RightEdge
BOTTOM_LEFT = Qt.Edge.BottomEdge | Qt.Edge.LeftEdge
BOTTOM_RIGHT = Qt.Edge.BottomEdge | Qt.Edge.RightEdge


def edge_for_position(window_geometry, global_pos: QPoint, margin: int = RESIZE_MARGIN) -> Qt.Edge:
    if not window_geometry.contains(global_pos):
        return Qt.Edge(0)

    left = global_pos.x() - window_geometry.left()
    top = global_pos.y() - window_geometry.top()
    right = window_geometry.right() - global_pos.x()
    bottom = window_geometry.bottom() - global_pos.y()

    on_left = left <= margin
    on_right = right <= margin
    on_top = top <= margin
    on_bottom = bottom <= margin

    if on_top and on_left:
        return TOP_LEFT
    if on_top and on_right:
        return TOP_RIGHT
    if on_bottom and on_left:
        return BOTTOM_LEFT
    if on_bottom and on_right:
        return BOTTOM_RIGHT
    if on_left:
        return Qt.Edge.LeftEdge
    if on_right:
        return Qt.Edge.RightEdge
    if on_top:
        return Qt.Edge.TopEdge
    if on_bottom:
        return Qt.Edge.BottomEdge
    return Qt.Edge(0)


_CURSORS = {
    Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor,
    Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
    Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor,
    Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
    TOP_LEFT: Qt.CursorShape.SizeFDiagCursor,
    BOTTOM_RIGHT: Qt.CursorShape.SizeFDiagCursor,
    TOP_RIGHT: Qt.CursorShape.SizeBDiagCursor,
    BOTTOM_LEFT: Qt.CursorShape.SizeBDiagCursor,
}


class FramelessWindowResizer(QObject):
    """Provide native edge resizing for a frameless Qt window."""

    def __init__(self, window, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.window = window
        self._edge = Qt.Edge(0)
        if hasattr(window, "destroyed"):
            window.destroyed.connect(self._on_window_destroyed)

    def _on_window_destroyed(self) -> None:
        self.window = None
        self._edge = Qt.Edge(0)

    def _window_alive(self) -> bool:
        if self.window is None:
            return False
        try:
            import shiboken6

            return shiboken6.isValid(self.window)
        except Exception:
            return True

    def _clear_edge(self) -> None:
        if self._edge != Qt.Edge(0):
            self._edge = Qt.Edge(0)
            if self._window_alive():
                self.window.unsetCursor()

    def _belongs_to_window(self, watched: object) -> bool:
        if not self._window_alive():
            return False
        if isinstance(watched, QWidget):
            return watched.window() is self.window
        window_handle = self.window.windowHandle()
        return window_handle is not None and watched is window_handle

    def _is_resizing_blocked(self) -> bool:
        if not self._window_alive():
            return True
        if self.window.isMaximized() or not self.window.isVisible():
            return True
        if QApplication.activePopupWidget() is not None:
            return True
        active_modal = QApplication.activeModalWidget()
        return active_modal is not None and active_modal is not self.window

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        if not self._window_alive():
            self._edge = Qt.Edge(0)
            return False
        event_type = event.type()
        if event_type in {QEvent.Type.Hide, QEvent.Type.WindowDeactivate}:
            if self._belongs_to_window(watched):
                self._clear_edge()
            return False

        if event_type not in {
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.Leave,
        }:
            return False

        if not self._belongs_to_window(watched) or self._is_resizing_blocked():
            # Never intercept events for separate top-level widgets (such as the
            # tray context menu, combo popups, or modal dialogs) or while one is active.
            self._clear_edge()
            return False

        if event_type == QEvent.Type.MouseMove:
            if isinstance(event, QMouseEvent):
                if event.buttons() != Qt.MouseButton.NoButton:
                    self._clear_edge()
                    return False
                edge = edge_for_position(self.window.geometry(), event.globalPosition().toPoint())
                if edge == Qt.Edge(0):
                    self._clear_edge()
                else:
                    self._edge = edge
                    self.window.setCursor(_CURSORS[edge])
            return False

        if event_type == QEvent.Type.MouseButtonPress:
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                edge = edge_for_position(self.window.geometry(), event.globalPosition().toPoint())
                if edge != Qt.Edge(0):
                    self._edge = edge
                    handle = self.window.windowHandle()
                    if handle is not None:
                        handle.startSystemResize(edge)
                    return True
                self._clear_edge()
            return False

        self._clear_edge()
        return False
