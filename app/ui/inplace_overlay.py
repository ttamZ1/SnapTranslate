"""In-Place AR Translation Overlay: renders translated text directly over each OCR block."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPen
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
        self._toolbar_below = False
        self._block_layouts: list[tuple[RenderedBlock, QRectF, QFont]] = []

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

    def _compute_layouts(
        self, global_rect: QRect, blocks: list[RenderedBlock], max_screen_w: int, max_screen_h: int
    ) -> tuple[int, int, list[tuple[RenderedBlock, QRectF, QFont]]]:
        """Pre-compute pill rects & fonts so wrapped Vietnamese text never clips."""
        layouts: list[tuple[RenderedBlock, QRectF, QFont]] = []
        single_block = len(blocks) == 1
        max_w = max(240, min(max_screen_w - 24, max(global_rect.width() + 20, 520 if single_block else global_rect.width() + 20)))

        req_w = max(230, global_rect.width() + self._pad * 2)
        req_content_h = max(28, global_rect.height())

        for blk in blocks:
            bx = float(self._pad) + blk.rel_x - 4.0
            by_rel = blk.rel_y - 3.0
            base_bw = max(56.0, blk.rel_w + 12.0)
            bh = max(24.0, blk.rel_h + 8.0)

            if single_block:
                # Let a single short highlighted word/phrase widen smoothly so it doesn't wrap into a thin column
                probe_font = QFont("Segoe UI", max(10, min(14, int(bh * 0.54))), QFont.Weight.DemiBold)
                probe_fm = QFontMetrics(probe_font)
                one_line_w = float(probe_fm.horizontalAdvance(blk.translated) + 22)
                bw = min(float(max_w - self._pad * 2), max(base_bw, min(one_line_w, 520.0)))
            else:
                bw = min(float(max_w - self._pad * 2), base_bw)

            font = self._fit_font(blk.translated, bw, bh)
            fm = QFontMetrics(font)
            needed = fm.boundingRect(
                QRect(0, 0, max(40, int(bw - 12)), 2400),
                Qt.TextFlag.TextWordWrap,
                blk.translated,
            )
            draw_w = min(float(max_w - self._pad * 2), max(bw, float(needed.width() + 18)))
            draw_h = min(float(max_screen_h - self._toolbar_h - 40), max(bh, float(needed.height() + 12)))

            layouts.append((blk, QRectF(max(2.0, bx), by_rel, draw_w, draw_h), font))
            req_w = max(req_w, int(max(2.0, bx) + draw_w + self._pad + 4))
            req_content_h = max(req_content_h, int(max(0.0, by_rel) + draw_h + 6))

        return req_w, req_content_h, layouts

    def show_blocks(
        self,
        global_rect: QRect,
        blocks: list[RenderedBlock],
        full_translated: str,
    ) -> None:
        self._blocks = blocks
        self._all_translated = full_translated

        screen = QGuiApplication.screenAt(global_rect.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

        w, content_h, layouts = self._compute_layouts(global_rect, blocks, avail.width(), avail.height())
        self._block_layouts = layouts

        h = content_h + self._toolbar_h + self._pad * 2
        x = global_rect.left() - self._pad
        if global_rect.top() - self._toolbar_h - self._pad >= avail.top() + 4:
            self._toolbar_below = False
            y = global_rect.top() - self._toolbar_h - self._pad
        else:
            self._toolbar_below = True
            y = max(avail.top() + 4, global_rect.top() - self._pad)

        x = max(avail.left() + 4, min(x, avail.right() - w - 4))
        y = max(avail.top() + 4, min(y, avail.bottom() - h - 4))

        self.setGeometry(x, y, w, h)
        self._bar.adjustSize()
        bar_x = max(2, w - self._bar.width() - self._pad)
        bar_y = (content_h + self._pad + 2) if self._toolbar_below else 0
        self._bar.move(bar_x, bar_y)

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

        oy = float(self._pad) if self._toolbar_below else float(self._toolbar_h + self._pad)

        for blk, base_rect, font in self._block_layouts:
            rect = QRectF(base_rect.left(), oy + base_rect.top(), base_rect.width(), base_rect.height())
            r, g, b = blk.bg_rgb
            fr, fg, fb = blk.fg_rgb

            painter.setBrush(QColor(r, g, b, 246))
            painter.setPen(QPen(QColor(56, 189, 248, 130), 1.1))
            painter.drawRoundedRect(rect, 6.0, 6.0)

            painter.setFont(font)
            painter.setPen(QColor(fr, fg, fb))
            painter.drawText(
                rect.adjusted(7.0, 3.0, -7.0, -3.0),
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextWordWrap,
                blk.translated,
            )

        painter.end()
