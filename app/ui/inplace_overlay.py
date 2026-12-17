"""In-Place AR Translation Overlay: renders translated text directly over each OCR block."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget

from app.i18n import t
from app.ui.styles import DARK_GLASS_QSS


@dataclass
class RenderedBlock:
    """Block rect relative to the selected logical region."""

    rel_x: float
    rel_y: float
    rel_w: float
    rel_h: float
    translated: str
    original: str
    bg_rgb: tuple[int, int, int]
    fg_rgb: tuple[int, int, int]


class InPlaceOverlay(QWidget):
    """Paints color-matched translated pills directly on top of original screen text."""

    switchToCardRequested = Signal()

    def __init__(self, ui_lang: str = "vi") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)

        self._ui_lang = ui_lang
        self._blocks: list[RenderedBlock] = []
        self._all_translated = ""
        self._toolbar_h = 34
        self._pad = 8

        # Compact floating control bar above the overlaid region
        self._bar = QWidget(self)
        self._bar.setStyleSheet(
            "background-color: rgba(15, 23, 42, 235); "
            "border: 1px solid rgba(56, 189, 248, 120); border-radius: 9px;"
        )
        bar_layout = QHBoxLayout(self._bar)
        bar_layout.setContentsMargins(6, 3, 6, 3)
        bar_layout.setSpacing(6)

        self._copy_btn = QPushButton()
        self._copy_btn.setObjectName("PrimaryBtn")
        self._copy_btn.clicked.connect(self._copy_all)
        bar_layout.addWidget(self._copy_btn)

        self._card_btn = QPushButton()
        self._card_btn.clicked.connect(self._to_card)
        bar_layout.addWidget(self._card_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("CloseBtn")
        self._close_btn.clicked.connect(self.hide)
        bar_layout.addWidget(self._close_btn)

        self.apply_language(ui_lang)

        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(110)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply_language(self, lang: str) -> None:
        self._ui_lang = lang
        self._copy_btn.setText(t(lang, "copy_all"))
        self._card_btn.setText(t(lang, "view_card"))
        self._close_btn.setToolTip(t(lang, "close_tip"))
        self._bar.adjustSize()

    def show_blocks(
        self,
        global_rect: QRect,
        blocks: list[RenderedBlock],
        full_translated: str,
    ) -> None:
        self._blocks = blocks
        self._all_translated = full_translated

        w = max(230, global_rect.width() + self._pad * 2)
        h = global_rect.height() + self._toolbar_h + self._pad * 2
        x = global_rect.left() - self._pad
        y = max(4, global_rect.top() - self._toolbar_h - self._pad)

        self.setGeometry(x, y, w, h)
        self._bar.adjustSize()
        self._bar.move(max(0, w - self._bar.width() - self._pad), 0)

        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self.update()

    def _copy_all(self) -> None:
        if self._all_translated:
            QApplication.clipboard().setText(self._all_translated)
            self._copy_btn.setText(t(self._ui_lang, "copied"))
            QTimer.singleShot(1200, lambda: self._copy_btn.setText(t(self._ui_lang, "copy_all")))

    def _to_card(self) -> None:
        self.hide()
        self.switchToCardRequested.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.hide()
            return
        super().mousePressEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            self.hide()
        super().changeEvent(event)

    @staticmethod
    def _fit_font(text: str, box_w: float, box_h: float) -> QFont:
        """Pick the largest legible Segoe UI font that cleanly fits inside the block box."""
        max_pt = max(9, min(20, int(box_h * 0.58)))
        for pt in range(max_pt, 7, -1):
            font = QFont("Segoe UI", pt, QFont.Weight.DemiBold)
            fm = QFontMetrics(font)
            bound = fm.boundingRect(
                QRect(0, 0, max(30, int(box_w - 8)), 2000),
                Qt.TextFlag.TextWordWrap,
                text,
            )
            if bound.height() <= box_h + 10:
                return font
        return QFont("Segoe UI", 8, QFont.Weight.DemiBold)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        ox = float(self._pad)
        oy = float(self._toolbar_h + self._pad)

        for blk in self._blocks:
            bx = ox + blk.rel_x - 4.0
            by = oy + blk.rel_y - 3.0
            bw = max(48.0, blk.rel_w + 10.0)
            bh = max(22.0, blk.rel_h + 8.0)

            font = self._fit_font(blk.translated, bw, bh)
            painter.setFont(font)
            fm = QFontMetrics(font)
            needed = fm.boundingRect(
                QRect(0, 0, int(bw - 10), 2000),
                Qt.TextFlag.TextWordWrap,
                blk.translated,
            )
            # Expand height gently if Vietnamese translation wraps slightly taller than source
            draw_h = max(bh, float(needed.height() + 10))
            draw_w = max(bw, float(min(self.width() - bx - 4, needed.width() + 16)))

            rect = QRectF(bx, by, draw_w, draw_h)
            r, g, b = blk.bg_rgb
            fr, fg, fb = blk.fg_rgb

            painter.setBrush(QColor(r, g, b, 242))
            painter.setPen(QPen(QColor(56, 189, 248, 120), 1.0))
            painter.drawRoundedRect(rect, 6.0, 6.0)

            painter.setPen(QColor(fr, fg, fb))
            painter.drawText(
                rect.adjusted(6.0, 3.0, -6.0, -3.0),
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextWordWrap,
                blk.translated,
            )

        painter.end()
