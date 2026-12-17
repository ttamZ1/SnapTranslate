"""Buttery-smooth translucent screen region selector with instant Space freeze-frame mode."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from app.capture import (
    CaptureRegion,
    capture_region_image,
    get_physical_cursor_pos,
    get_virtual_desktop_bounds,
)
from app.i18n import t


def _pil_to_qpixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


class SnipOverlay(QWidget):
    """Full-virtual-desktop overlay supporting live mode + optional Space freeze-frame in RAM."""

    # Emits (physical CaptureRegion, logical global QRect, optional pre-cropped frozen PIL Image)
    regionSelected = Signal(object, QRect, object)
    cancelled = Signal()

    def __init__(self, mode_hint: str = "", ui_lang: str = "vi") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self._ui_lang = ui_lang
        self._mode_hint = mode_hint or t(ui_lang, "hint_instant")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        self._dragging = False
        self._start_local = QPoint()
        self._current_local = QPoint()
        self._start_phys = (0, 0)
        self._end_phys = (0, 0)

        self._frozen_pil: Image.Image | None = None
        self._frozen_pixmap: QPixmap | None = None
        self._frozen_bounds: CaptureRegion | None = None

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(85)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def set_ui_language(self, lang: str) -> None:
        self._ui_lang = lang

    def start_selection(
        self, mode_hint: str | None = None, freeze_immediately: bool = False
    ) -> None:
        if mode_hint:
            self._mode_hint = mode_hint
        self._dragging = False
        self._start_local = QPoint()
        self._current_local = QPoint()
        self._frozen_pil = None
        self._frozen_pixmap = None
        self._frozen_bounds = None

        if freeze_immediately:
            self._capture_freeze_in_ram()

        virtual_geo = QGuiApplication.primaryScreen().virtualGeometry()
        self.setGeometry(virtual_geo)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

        self._fade_anim.stop()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()
        self.update()

    def _capture_freeze_in_ram(self) -> None:
        """Freeze the desktop purely in RAM (never saves to disk) for snipping moving text."""
        try:
            bounds = get_virtual_desktop_bounds()
            img = capture_region_image(bounds)
            self._frozen_pil = img
            self._frozen_pixmap = _pil_to_qpixmap(img)
            self._frozen_bounds = bounds
        except Exception:
            self._frozen_pil = None
            self._frozen_pixmap = None
            self._frozen_bounds = None

    def _toggle_freeze(self) -> None:
        if self._frozen_pil is not None:
            self._frozen_pil = None
            self._frozen_pixmap = None
            self._frozen_bounds = None
            self.update()
            return
        # Briefly hide so the freeze frame doesn't contain the dark mask
        self.hide()
        QGuiApplication.processEvents()
        self._capture_freeze_in_ram()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self.update()

    def _selection_rect(self) -> QRect:
        if not self._dragging:
            return QRect()
        return QRect(self._start_local, self._current_local).normalized()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
            return
        if event.key() == Qt.Key.Key_Space and not self._dragging:
            self._toggle_freeze()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_local = event.position().toPoint()
            self._current_local = self._start_local
            self._start_phys = get_physical_cursor_pos()
            self._end_phys = self._start_phys
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._current_local = event.position().toPoint()
            self._end_phys = get_physical_cursor_pos()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        self._current_local = event.position().toPoint()
        self._end_phys = get_physical_cursor_pos()

        local_rect = QRect(self._start_local, self._current_local).normalized()
        global_top_left = self.mapToGlobal(local_rect.topLeft())
        global_rect = QRect(global_top_left, local_rect.size())

        phys_left = min(self._start_phys[0], self._end_phys[0])
        phys_top = min(self._start_phys[1], self._end_phys[1])
        phys_w = abs(self._end_phys[0] - self._start_phys[0])
        phys_h = abs(self._end_phys[1] - self._start_phys[1])
        region = CaptureRegion(phys_left, phys_top, phys_w, phys_h)

        frozen_crop: Image.Image | None = None
        if self._frozen_pil is not None and self._frozen_bounds is not None and region.is_valid:
            cx0 = max(0, region.left - self._frozen_bounds.left)
            cy0 = max(0, region.top - self._frozen_bounds.top)
            cx1 = min(self._frozen_pil.width, cx0 + region.width)
            cy1 = min(self._frozen_pil.height, cy0 + region.height)
            if cx1 - cx0 >= 6 and cy1 - cy0 >= 6:
                frozen_crop = self._frozen_pil.crop((cx0, cy0, cx1, cy1)).copy()

        # Immediately discard full frozen desktop frame from RAM
        self._frozen_pil = None
        self._frozen_pixmap = None
        self._frozen_bounds = None

        self.hide()
        QGuiApplication.processEvents()

        if region.is_valid:
            self.regionSelected.emit(region, global_rect, frozen_crop)
        else:
            self.cancelled.emit()

    def _cancel(self) -> None:
        self._dragging = False
        self._frozen_pil = None
        self._frozen_pixmap = None
        self._frozen_bounds = None
        self.hide()
        self.cancelled.emit()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        full_rect = QRectF(self.rect())
        sel = self._selection_rect()

        if self._frozen_pixmap is not None:
            painter.drawPixmap(self.rect(), self._frozen_pixmap)

        dim_path = QPainterPath()
        dim_path.setFillRule(Qt.FillRule.OddEvenFill)
        dim_path.addRect(full_rect)

        if not sel.isNull() and sel.width() > 2 and sel.height() > 2:
            dim_path.addRoundedRect(QRectF(sel), 6.0, 6.0)

        painter.fillPath(dim_path, QColor(9, 13, 24, 112))

        primary = QGuiApplication.primaryScreen().geometry()
        primary_local = QRect(
            self.mapFromGlobal(primary.topLeft()),
            primary.size(),
        )
        freeze_tag = (
            t(self._ui_lang, "hud_freeze_on")
            if self._frozen_pixmap
            else t(self._ui_lang, "hud_freeze_off")
        )
        pill_text = f"✦ {self._mode_hint}  ·  {freeze_tag}  ·  {t(self._ui_lang, 'hud_esc')}"
        hud_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(hud_font)
        fm = painter.fontMetrics()
        pill_w = fm.horizontalAdvance(pill_text) + 34
        pill_h = 34
        pill_x = primary_local.center().x() - pill_w // 2
        pill_y = primary_local.top() + 26
        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)

        painter.setPen(QPen(QColor(56, 189, 248, 135), 1.2))
        painter.setBrush(QColor(15, 23, 42, 226))
        painter.drawRoundedRect(pill_rect, 17.0, 17.0)

        painter.setPen(QColor(226, 232, 240))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        if not sel.isNull() and sel.width() > 2 and sel.height() > 2:
            sel_f = QRectF(sel)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(56, 189, 248, 70), 5.0))
            painter.drawRoundedRect(sel_f, 6.0, 6.0)

            painter.setPen(QPen(QColor(56, 189, 248, 245), 1.8))
            painter.drawRoundedRect(sel_f, 6.0, 6.0)

            corner_len = min(14, max(6, min(sel.width(), sel.height()) // 3))
            bracket_pen = QPen(QColor(224, 242, 254, 255), 2.6)
            bracket_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(bracket_pen)
            l, t, r, b = sel.left(), sel.top(), sel.right(), sel.bottom()
            painter.drawLine(l, t, l + corner_len, t)
            painter.drawLine(l, t, l, t + corner_len)
            painter.drawLine(r, t, r - corner_len, t)
            painter.drawLine(r, t, r, t + corner_len)
            painter.drawLine(l, b, l + corner_len, b)
            painter.drawLine(l, b, l, b - corner_len)
            painter.drawLine(r, b, r - corner_len, b)
            painter.drawLine(r, b, r, b - corner_len)

            pw = abs(self._end_phys[0] - self._start_phys[0])
            ph = abs(self._end_phys[1] - self._start_phys[1])
            badge_text = f"{pw} × {ph}"
            badge_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            painter.setFont(badge_font)
            bfm = painter.fontMetrics()
            bw = bfm.horizontalAdvance(badge_text) + 16
            bh = 22
            bx = sel.left()
            by = sel.top() - bh - 8
            if by < primary_local.top() + 8:
                by = sel.bottom() + 8
            badge_rect = QRectF(bx, by, bw, bh)
            painter.setPen(QPen(QColor(56, 189, 248, 120), 1.0))
            painter.setBrush(QColor(15, 23, 42, 230))
            painter.drawRoundedRect(badge_rect, 6.0, 6.0)
            painter.setPen(QColor(125, 211, 252))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        painter.end()
