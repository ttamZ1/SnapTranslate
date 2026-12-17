"""Live Pin Region (Khung dịch trực tiếp) with BOTH:
1. Flicker-free, click-through Live In-Place AR Overlay (dịch đè trực tiếp lên chữ gốc)
   powered by WDA_EXCLUDEFROMCAPTURE on our own overlay windows (zero blinking, zero self-capture).
2. Docked scrollable Side Panel mode (bảng dịch ghép cạnh) for easy copy/chat cards.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import threading

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.capture import (
    CaptureRegion,
    capture_region_image,
    exclude_own_window_from_capture,
    get_window_physical_rect,
    is_solid_black_frame,
)
from app.chat_parser import (
    _TIMESTAMP_ONLY_RE,
    _extract_trailing_timestamp,
    format_chat_html,
    format_chat_plain,
)
from app.config import AppConfig, TARGET_LANGUAGES
from app.i18n import t
from app.ocr import HybridOcrEngine
from app.translator import TranslatorService
from app.ui.styles import DARK_GLASS_QSS

_AVATAR_INITIALS_RE = re.compile(r"^[A-Z]{1,2}$")
_PURE_PUNCT_NUM_RE = re.compile(r"^[\d\s:.,/+\-•·✓✔↩↪←→|@#%]+$")


@dataclass
class LiveOverlayPill:
    """Translated text pill positioned directly over an OCR block in viewport logical coords."""

    x: float
    y: float
    w: float
    h: float
    translated: str
    bg_rgb: tuple[int, int, int]
    fg_rgb: tuple[int, int, int]
    is_chat_body: bool = False
    is_reply: bool = False


class _LiveInPlaceLayer(QWidget):
    """Click-through, scroll-through, capture-excluded AR layer painting pills over live text."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pills: list[LiveOverlayPill] = []
        self._excluded_from_capture = False

    def ensure_capture_excluded(self) -> None:
        if not self._excluded_from_capture:
            self._excluded_from_capture = exclude_own_window_from_capture(int(self.winId()))

    def set_pills(self, pills: list[LiveOverlayPill]) -> None:
        self._pills = pills
        self.update()

    def clear_pills(self) -> None:
        if self._pills:
            self._pills = []
            self.update()

    @staticmethod
    def _fit_font(text: str, box_w: float, box_h: float, prefer_single_line: bool = False) -> QFont:
        max_pt = max(9, min(14 if prefer_single_line else 18, int(box_h * 0.62)))
        for pt in range(max_pt, 7, -1):
            font = QFont("Segoe UI", pt, QFont.Weight.Normal if prefer_single_line else QFont.Weight.DemiBold)
            fm = QFontMetrics(font)
            bound = fm.boundingRect(
                QRect(0, 0, max(44, int(box_w - 10)), 2000),
                Qt.TextFlag.TextWordWrap,
                text,
            )
            if bound.height() <= box_h + (4 if prefer_single_line else 8):
                return font
        return QFont("Segoe UI", 8, QFont.Weight.Normal if prefer_single_line else QFont.Weight.DemiBold)

    def paintEvent(self, _event) -> None:
        if not self._pills:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        max_w = float(self.width())
        max_h = float(self.height())
        placed_rects: list[QRectF] = []

        for pill in self._pills:
            bx = max(2.0, pill.x - 4.0)
            by = max(1.0, pill.y - 2.0)
            avail_w = max(60.0, max_w - bx - 6.0)
            bh = max(20.0, pill.h + 5.0)

            if pill.is_chat_body or pill.is_reply:
                # For Telegram/Discord/Slack chat bodies: expand horizontally across the bubble row
                # first so Vietnamese fits cleanly without vertically spilling onto the next username!
                base_pt = 9 if pill.is_reply else max(9, min(11, int(pill.h * 0.56)))
                probe_font = QFont("Segoe UI", base_pt, QFont.Weight.Normal)
                probe_fm = QFontMetrics(probe_font)
                single_w = float(probe_fm.horizontalAdvance(pill.translated) + 16)
                target_w = min(avail_w, max(pill.w + 10.0, single_w))
                font = self._fit_font(pill.translated, target_w, bh, prefer_single_line=True)
                painter.setFont(font)
                fm = QFontMetrics(font)
                needed = fm.boundingRect(
                    QRect(0, 0, max(44, int(target_w - 10)), 2000),
                    Qt.TextFlag.TextWordWrap,
                    pill.translated,
                )
                draw_w = min(avail_w, max(pill.w + 10.0, float(needed.width() + 14)))
                draw_h = max(bh, float(needed.height() + 6))
            else:
                bw = max(54.0, min(avail_w, pill.w + 14.0))
                font = self._fit_font(pill.translated, bw, bh, prefer_single_line=False)
                painter.setFont(font)
                fm = QFontMetrics(font)
                needed = fm.boundingRect(
                    QRect(0, 0, max(40, int(bw - 10)), 2000),
                    Qt.TextFlag.TextWordWrap,
                    pill.translated,
                )
                draw_w = max(bw, min(avail_w, float(needed.width() + 14)))
                draw_h = max(bh, float(needed.height() + 8))

            rect = QRectF(bx, by, draw_w, draw_h)
            for prev in placed_rects:
                if rect.intersects(prev) and abs(rect.left() - prev.left()) < max(rect.width(), prev.width()) * 0.8:
                    rect.moveTop(prev.bottom() + 2.0)

            if rect.bottom() > max_h - 2.0:
                rect.setHeight(max(18.0, max_h - rect.top() - 2.0))
            if rect.top() >= max_h - 14.0:
                continue

            placed_rects.append(rect)

            r, g, b = pill.bg_rgb
            fr, fg, fb = pill.fg_rgb
            if pill.is_chat_body or pill.is_reply:
                # Blend seamlessly into native chat bubble while keeping native colored username above untouched
                painter.setBrush(QColor(r, g, b, 252))
                painter.setPen(QPen(QColor(56, 189, 248, 52), 0.9))
                painter.drawRoundedRect(rect, 5.0, 5.0)
                if pill.is_reply:
                    painter.setPen(QColor(180, 196, 214))
                else:
                    painter.setPen(QColor(fr, fg, fb))
            else:
                painter.setBrush(QColor(r, g, b, 246))
                painter.setPen(QPen(QColor(56, 189, 248, 95), 1.0))
                painter.drawRoundedRect(rect, 6.0, 6.0)
                painter.setPen(QColor(fr, fg, fb))

            painter.drawText(
                rect.adjusted(5.0, 1.0, -5.0, -1.0),
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextWordWrap,
                pill.translated,
            )

        painter.end()


class _ViewportFrame(QWidget):
    """Transparent hollow capture viewport; alpha=0 interior stays crystal clear & click-through."""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(160, 56)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self.rect().adjusted(1, 1, -2, -2)

        painter.setPen(QPen(QColor(56, 189, 248, 225), 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(r)

        # Solid translucent bottom-right corner grip so mouse hit-testing always grabs cleanly
        gx, gy = r.right(), r.bottom()
        grip_box = QRect(gx - 22, gy - 22, 22, 22)
        painter.setPen(QPen(QColor(56, 189, 248, 220), 1.2))
        painter.setBrush(QColor(15, 23, 42, 225))
        painter.drawRoundedRect(grip_box, 5, 5)

        grip_pen = QPen(QColor(125, 211, 252, 255), 2.0)
        grip_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(grip_pen)
        painter.drawLine(gx - 15, gy - 5, gx - 5, gy - 15)
        painter.drawLine(gx - 10, gy - 5, gx - 5, gy - 10)
        painter.end()


class _LiveResultPanel(QWidget):
    """Separate scrollable dark-glass translation panel docked beside/below the capture frame."""

    copyRequested = Signal()
    closeRequested = Signal()

    def __init__(self, ui_lang: str = "vi") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumSize(280, 120)

        self._ui_lang = ui_lang
        self._drag_offset: QPoint | None = None
        self._resizing = False
        self._resize_origin = QPoint()
        self._resize_start_size = self.size()
        self.manually_moved = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._card = QFrame()
        self._card.setObjectName("CardContainer")
        outer.addWidget(self._card)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self._header = QWidget()
        hdr = QHBoxLayout(self._header)
        hdr.setContentsMargins(2, 0, 2, 0)
        hdr.setSpacing(6)

        self._title_badge = QLabel()
        self._title_badge.setObjectName("LangBadge")
        hdr.addWidget(self._title_badge)
        hdr.addStretch(1)

        self._copy_btn = QPushButton()
        self._copy_btn.clicked.connect(self.copyRequested.emit)
        hdr.addWidget(self._copy_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("CloseBtn")
        self._close_btn.clicked.connect(self.closeRequested.emit)
        hdr.addWidget(self._close_btn)

        layout.addWidget(self._header)

        self._viewer = QTextBrowser()
        self._viewer.setObjectName("TranslatedView")
        self._viewer.setOpenLinks(False)
        self._viewer.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(self._viewer, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 0, 0)
        self._hint_lbl = QLabel()
        self._hint_lbl.setObjectName("MetaLabel")
        foot.addWidget(self._hint_lbl, 1)

        self._grip = QLabel("◢")
        self._grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._grip.setStyleSheet("color: #64748B; font-size: 13px;")
        foot.addWidget(self._grip)
        layout.addLayout(foot)

        self.apply_language(ui_lang)
        self._viewer.setPlainText(t(ui_lang, "live_panel_wait"))

    def apply_language(self, lang: str) -> None:
        self._ui_lang = lang
        self._title_badge.setText(t(lang, "live_panel_title"))
        self._copy_btn.setText(t(lang, "btn_copy"))
        self._copy_btn.setToolTip(t(lang, "live_copy_tip"))
        self._close_btn.setToolTip(t(lang, "live_close_tip"))
        self._hint_lbl.setText(t(lang, "live_panel_hint"))

    def set_copy_feedback(self, copied: bool) -> None:
        self._copy_btn.setText(t(self._ui_lang, "copied") if copied else t(self._ui_lang, "btn_copy"))

    def set_content(self, badge: str, plain_text: str, rich_html: str = "") -> None:
        if badge:
            self._title_badge.setText(badge)
        sb = self._viewer.verticalScrollBar()
        was_at_bottom = sb.value() >= sb.maximum() - 12
        if rich_html:
            self._viewer.setHtml(rich_html)
        else:
            self._viewer.setPlainText(plain_text)
        if was_at_bottom:
            sb.setValue(sb.maximum())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.closeRequested.emit()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        grip_rect = QRect(self.width() - 28, self.height() - 28, 28, 28)
        if grip_rect.contains(pos):
            self._resizing = True
            self._resize_origin = event.globalPosition().toPoint()
            self._resize_start_size = self.size()
            event.accept()
            return
        if pos.y() <= 44:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.manually_moved = True
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._resizing:
            delta = event.globalPosition().toPoint() - self._resize_origin
            new_w = max(self.minimumWidth(), self._resize_start_size.width() + delta.x())
            new_h = max(self.minimumHeight(), self._resize_start_size.height() + delta.y())
            self.resize(new_w, new_h)
            event.accept()
        elif self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        self._resizing = False
        super().mouseReleaseEvent(event)


class LiveTranslateFrame(QWidget):
    """Locked transparent capture frame supporting Live In-Place AR Overlay & Docked Side Panel."""

    targetLanguageChanged = Signal(str)
    _translationReady = Signal(str, str, str, str, object)  # (plain, html, badge, error, pills)
    _clearStalePills = Signal()

    def __init__(
        self,
        config: AppConfig,
        ocr_engine: HybridOcrEngine,
        translator: TranslatorService,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumSize(290, 100)

        self._config = config
        self._ocr = ocr_engine
        self._translator = translator
        self._paused = False
        self._busy = False
        self._in_place_mode = bool(config.live_in_place)
        self._docked = True
        self._excluded_from_capture = False
        self._last_thumb: np.ndarray | None = None
        self._last_ocr_text = ""
        self._last_translated = ""

        self._drag_offset: QPoint | None = None
        self._resizing = False
        self._resize_origin = QPoint()
        self._resize_start_size = self.size()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Compact draggable top control bar (fixed height 36px)
        self._toolbar = QFrame()
        self._toolbar.setObjectName("LiveToolbar")
        self._toolbar.setFixedHeight(36)
        tb = QHBoxLayout(self._toolbar)
        tb.setContentsMargins(8, 4, 6, 4)
        tb.setSpacing(5)

        self._status_dot = QLabel("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        tb.addWidget(self._status_dot)

        self._badge = QLabel("Dịch đè AR")
        self._badge.setObjectName("MetaLabel")
        tb.addWidget(self._badge)
        tb.addStretch(1)

        self._inplace_btn = QPushButton("Dịch đè")
        self._inplace_btn.setObjectName("IconBtn")
        self._inplace_btn.setCheckable(True)
        self._inplace_btn.setChecked(self._in_place_mode)
        self._inplace_btn.setToolTip("Bật: Dịch đè trực tiếp lên chữ gốc (xuyên chuột/cuộn) · Tắt: Hiện bảng cạnh")
        self._inplace_btn.toggled.connect(self._on_inplace_toggled)
        tb.addWidget(self._inplace_btn)

        self._target_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._target_combo.addItem(name, code)
        idx = self._target_combo.findData(config.target_lang)
        if idx >= 0:
            self._target_combo.setCurrentIndex(idx)
        self._target_combo.currentIndexChanged.connect(self._on_lang_changed)
        tb.addWidget(self._target_combo)

        self._copy_btn = QPushButton("📋")
        self._copy_btn.setObjectName("IconBtn")
        self._copy_btn.setToolTip("Copy toàn bộ bản dịch hiện tại")
        self._copy_btn.clicked.connect(self._copy_current)
        tb.addWidget(self._copy_btn)

        self._pause_btn = QPushButton("⏸")
        self._pause_btn.setObjectName("IconBtn")
        self._pause_btn.setToolTip("Tạm dừng / Tiếp tục")
        self._pause_btn.clicked.connect(self._toggle_pause)
        tb.addWidget(self._pause_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("CloseBtn")
        self._close_btn.clicked.connect(self.stop_and_hide)
        tb.addWidget(self._close_btn)

        root.addWidget(self._toolbar)

        # Transparent capture viewport fills 100% of remaining space — NEVER resizes on its own!
        self._viewport = _ViewportFrame()
        root.addWidget(self._viewport, 1)

        # Click-through AR pill layer (aligned pixel-for-pixel with _viewport)
        self._ar_layer = _LiveInPlaceLayer()

        # Companion scrollable result panel (used when Dịch đè is OFF)
        self._result_panel = _LiveResultPanel(ui_lang=config.target_lang)
        self._result_panel.copyRequested.connect(self._copy_current)
        self._result_panel.closeRequested.connect(self.stop_and_hide)

        self._translationReady.connect(self._apply_result)
        self._clearStalePills.connect(self._ar_layer.clear_pills)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.apply_language(config.target_lang)

    def apply_language(self, lang: str) -> None:
        self._target_combo.blockSignals(True)
        idx = self._target_combo.findData(lang)
        if idx >= 0:
            self._target_combo.setCurrentIndex(idx)
        self._target_combo.blockSignals(False)

        self._inplace_btn.setText(t(lang, "live_ar_btn"))
        self._inplace_btn.setToolTip(t(lang, "live_ar_tip"))
        self._copy_btn.setToolTip(t(lang, "live_copy_tip"))
        self._pause_btn.setToolTip(t(lang, "live_pause_tip"))
        self._close_btn.setToolTip(t(lang, "live_close_tip"))
        self._badge.setText(t(lang, "live_ar_badge") if self._in_place_mode else t(lang, "live_panel_badge"))
        self._result_panel.apply_language(lang)

    def _ensure_capture_excluded(self) -> None:
        if not self._excluded_from_capture:
            self._excluded_from_capture = exclude_own_window_from_capture(int(self.winId()))
            exclude_own_window_from_capture(int(self._result_panel.winId()))
        self._ar_layer.ensure_capture_excluded()

    def start_around_rect(self, anchor_rect: QRect | None = None) -> None:
        self._paused = False
        self._in_place_mode = bool(self._config.live_in_place)
        self._inplace_btn.blockSignals(True)
        self._inplace_btn.setChecked(self._in_place_mode)
        self._inplace_btn.blockSignals(False)

        self._docked = True
        self._result_panel.manually_moved = False
        self._pause_btn.setText("⏸")
        self._status_dot.setText("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        self._last_thumb = None
        self._last_ocr_text = ""
        self._ar_layer.clear_pills()

        if anchor_rect is not None and anchor_rect.width() >= 40 and anchor_rect.height() >= 20:
            w = max(300, anchor_rect.width() + 8)
            h = 36 + max(64, anchor_rect.height() + 8)
            x = anchor_rect.left() - 4
            y = max(8, anchor_rect.top() - 40)
            self.setGeometry(x, y, w, h)
        else:
            self.resize(480, 260)

        self.setWindowOpacity(self._config.live_opacity)
        self._ar_layer.setWindowOpacity(self._config.live_opacity)
        self._result_panel.setWindowOpacity(self._config.live_opacity)
        self._result_panel.set_content(
            t(self._config.target_lang, "live_scanning"),
            t(self._config.target_lang, "live_panel_wait"),
        )

        self.show()
        self.raise_()
        self._ensure_capture_excluded()
        self._sync_companion_windows(force_dock=True)

        self._timer.start(max(350, int(self._config.live_interval_ms)))
        QTimer.singleShot(100, self._tick)

    def _sync_companion_windows(self, force_dock: bool = False) -> None:
        """Keep _ar_layer pixel-aligned with _viewport, or dock _result_panel outside."""
        vp_top_left = self.mapToGlobal(self._viewport.geometry().topLeft())
        vp_rect = QRect(vp_top_left, self._viewport.size()).adjusted(3, 3, -3, -3)
        self._ar_layer.setGeometry(vp_rect)

        if self._in_place_mode:
            self._result_panel.hide()
            if self.isVisible():
                self._ar_layer.show()
                self._ar_layer.ensure_capture_excluded()
                self._ar_layer.raise_()
                self.raise_()
        else:
            self._ar_layer.hide()
            self._position_result_panel(force=force_dock)
            if self.isVisible():
                self._result_panel.show()
                self._result_panel.raise_()

    def _position_result_panel(self, force: bool = False) -> None:
        if not force and (not self._docked or self._result_panel.manually_moved):
            return

        frame = self.frameGeometry()
        screen = QGuiApplication.screenAt(frame.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        gap = 8

        right_space = avail.right() - frame.right() - gap
        left_space = frame.left() - avail.left() - gap
        bottom_space = avail.bottom() - frame.bottom() - gap
        top_space = frame.top() - avail.top() - gap

        is_tall = frame.height() >= 190
        if is_tall and right_space >= 320:
            pw = min(460, max(320, min(frame.width(), right_space - 6)))
            ph = max(200, min(frame.height(), avail.height() - 24))
            px = frame.right() + gap
            py = max(avail.top() + 8, min(frame.top(), avail.bottom() - ph - 8))
        elif is_tall and left_space >= 320:
            pw = min(460, max(320, min(frame.width(), left_space - 6)))
            ph = max(200, min(frame.height(), avail.height() - 24))
            px = frame.left() - gap - pw
            py = max(avail.top() + 8, min(frame.top(), avail.bottom() - ph - 8))
        elif bottom_space >= 150:
            pw = max(340, min(frame.width(), avail.width() - 24))
            ph = min(260, max(150, bottom_space - 10))
            px = max(avail.left() + 8, min(frame.left(), avail.right() - pw - 8))
            py = frame.bottom() + gap
        elif top_space >= 150:
            pw = max(340, min(frame.width(), avail.width() - 24))
            ph = min(260, max(150, top_space - 10))
            px = max(avail.left() + 8, min(frame.left(), avail.right() - pw - 8))
            py = frame.top() - gap - ph
        else:
            pw = min(400, max(300, avail.width() // 3))
            ph = min(240, max(160, avail.height() // 3))
            px = max(avail.left() + 8, avail.right() - pw - 12)
            py = max(avail.top() + 8, avail.bottom() - ph - 12)

        self._result_panel.setGeometry(px, py, pw, ph)

    def stop_and_hide(self) -> None:
        self._timer.stop()
        self._ar_layer.clear_pills()
        self._ar_layer.hide()
        self._result_panel.hide()
        self.hide()

    def _on_inplace_toggled(self, checked: bool) -> None:
        self._in_place_mode = checked
        self._config.live_in_place = checked
        self._config.save()
        self._last_thumb = None
        self._last_ocr_text = ""
        self._ar_layer.clear_pills()
        self._sync_companion_windows(force_dock=True)
        self._badge.setText(
            t(self._config.target_lang, "live_ar_badge")
            if checked
            else t(self._config.target_lang, "live_panel_badge")
        )
        QTimer.singleShot(80, self._tick)

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        if self._paused:
            self._pause_btn.setText("▶")
            self._status_dot.setText("● PAUSED")
            self._status_dot.setStyleSheet("color: #F59E0B; font-weight: 700; font-size: 11px;")
        else:
            self._pause_btn.setText("⏸")
            self._status_dot.setText("● LIVE")
            self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
            self._last_thumb = None
            self._tick()

    def _on_lang_changed(self, _idx: int) -> None:
        new_lang = str(self._target_combo.currentData())
        self._config.target_lang = new_lang
        self._config.save()
        self.apply_language(new_lang)
        self.targetLanguageChanged.emit(new_lang)
        self._last_thumb = None
        self._last_ocr_text = ""
        self._ar_layer.clear_pills()
        self._tick()

    def _copy_current(self) -> None:
        if self._last_translated:
            QApplication.clipboard().setText(self._last_translated)
            prev_badge = self._badge.text()
            self._badge.setText(t(self._config.target_lang, "copied"))
            self._result_panel.set_copy_feedback(True)
            QTimer.singleShot(1200, lambda: self._badge.setText(prev_badge))
            QTimer.singleShot(1200, lambda: self._result_panel.set_copy_feedback(False))

    def _compute_viewport_physical_region(self) -> CaptureRegion:
        win_rect = get_window_physical_rect(int(self.winId()))
        dpr = max(1.0, float(self.devicePixelRatioF()))
        vp_geo = self._viewport.geometry()
        inset = max(3, int(round(3 * dpr)))
        left = win_rect.left + int(round(vp_geo.left() * dpr)) + inset
        top = win_rect.top + int(round(vp_geo.top() * dpr)) + inset
        width = int(round(vp_geo.width() * dpr)) - 2 * inset
        height = int(round(vp_geo.height() * dpr)) - 2 * inset
        return CaptureRegion(left, top, max(0, width), max(0, height))

    @staticmethod
    def _clean_block_for_overlay(raw_text: str) -> str:
        """Strip pure timestamps/avatar initials so AR pills only cover real message text."""
        t = raw_text.strip()
        if not t:
            return ""
        if _TIMESTAMP_ONLY_RE.match(t) or _AVATAR_INITIALS_RE.match(t) or _PURE_PUNCT_NUM_RE.match(t):
            return ""
        body, _ts = _extract_trailing_timestamp(t)
        return body.strip()

    def _tick(self) -> None:
        if self._paused or self._busy or not self.isVisible():
            return
        if self._drag_offset is not None or self._resizing:
            return

        region = self._compute_viewport_physical_region()
        if not region.is_valid:
            return

        self._busy = True
        in_place = self._in_place_mode
        vp_logical_w = max(1, self._ar_layer.width() or self._viewport.width() - 6)
        vp_logical_h = max(1, self._ar_layer.height() or self._viewport.height() - 6)
        target_lang = str(self._target_combo.currentData())
        source_lang = self._config.source_lang
        ocr_engine_pref = self._config.ocr_engine
        winocr_lang = self._config.winocr_lang
        smart_flip = self._config.smart_auto_flip
        secondary_lang = self._config.secondary_lang

        def worker() -> None:
            try:
                img = capture_region_image(region)
                if is_solid_black_frame(img):
                    self._clearStalePills.emit()
                    self._translationReady.emit(
                        "",
                        "",
                        t(target_lang, "live_protected_badge"),
                        t(target_lang, "live_protected_body"),
                        [],
                    )
                    return

                thumb = np.asarray(
                    img.resize((96, 48), Image.Resampling.BILINEAR).convert("L"),
                    dtype=np.float32,
                )
                if self._last_thumb is not None and self._last_thumb.shape == thumb.shape:
                    diff = float(np.mean(np.abs(thumb - self._last_thumb)))
                    if diff < 1.6:
                        return
                    # Big scroll or scene jump: clear stale pills immediately so old text doesn't linger
                    if in_place and diff > 13.0:
                        self._clearStalePills.emit()
                self._last_thumb = thumb

                ocr_res = self._ocr.recognize(
                    img,
                    preferred_engine=ocr_engine_pref,
                    winocr_lang=winocr_lang,
                )
                text = ocr_res.text.strip()
                if not text:
                    self._clearStalePills.emit()
                    self._last_ocr_text = ""
                    return

                if self._last_ocr_text:
                    ratio = SequenceMatcher(None, self._last_ocr_text, text).ratio()
                    if ratio >= 0.96:
                        return
                self._last_ocr_text = text

                if in_place and ocr_res.is_chat:
                    # Chat-aware Live In-Place AR: leave native colored usernames & timestamps untouched
                    # and replace ONLY each message body (and reply preview) in place!
                    sx = vp_logical_w / max(1, img.width)
                    sy = vp_logical_h / max(1, img.height)

                    chat_msgs, detected_src, _provider = self._translator.translate_chat_messages(
                        ocr_res.chat_messages,
                        target_lang=target_lang,
                        source_lang=source_lang,
                        smart_auto_flip=smart_flip,
                        secondary_lang=secondary_lang,
                    )
                    pills: list[LiveOverlayPill] = []
                    for msg in chat_msgs:
                        if msg.reply_rect and msg.translated_reply:
                            rx0, ry0, rx1, ry1 = msg.reply_rect
                            pills.append(
                                LiveOverlayPill(
                                    x=rx0 * sx,
                                    y=ry0 * sy,
                                    w=max(20.0, (rx1 - rx0) * sx),
                                    h=max(14.0, (ry1 - ry0) * sy),
                                    translated=msg.translated_reply,
                                    bg_rgb=msg.body_bg_rgb,
                                    fg_rgb=msg.body_fg_rgb,
                                    is_chat_body=True,
                                    is_reply=True,
                                )
                            )
                        if msg.body_rect and msg.translated_body:
                            bx0, by0, bx1, by1 = msg.body_rect
                            pills.append(
                                LiveOverlayPill(
                                    x=bx0 * sx,
                                    y=by0 * sy,
                                    w=max(24.0, (bx1 - bx0) * sx),
                                    h=max(16.0, (by1 - by0) * sy),
                                    translated=msg.translated_body,
                                    bg_rgb=msg.body_bg_rgb,
                                    fg_rgb=msg.body_fg_rgb,
                                    is_chat_body=True,
                                )
                            )

                    plain_out = format_chat_plain(chat_msgs, translated=True)
                    badge = f"{detected_src.upper()} → {target_lang.upper()} · Chat AR ({len(chat_msgs)})"
                    self._translationReady.emit(plain_out, "", badge, "", pills)
                    return

                if in_place and ocr_res.blocks:
                    sx = vp_logical_w / max(1, img.width)
                    sy = vp_logical_h / max(1, img.height)

                    valid_blocks = []
                    for blk in ocr_res.blocks[:22]:
                        cleaned = self._clean_block_for_overlay(blk.text)
                        if cleaned:
                            valid_blocks.append((blk, cleaned))

                    if not valid_blocks:
                        self._clearStalePills.emit()
                        return

                    def tr_one(pair):
                        blk, cleaned = pair
                        res = self._translator.translate(
                            cleaned,
                            target_lang=target_lang,
                            source_lang=source_lang,
                            smart_auto_flip=smart_flip,
                            secondary_lang=secondary_lang,
                        )
                        return blk, res

                    with ThreadPoolExecutor(max_workers=min(6, len(valid_blocks))) as pool:
                        translated_pairs = list(pool.map(tr_one, valid_blocks))

                    pills: list[LiveOverlayPill] = []
                    lines_plain: list[str] = []
                    for blk, tr_res in translated_pairs:
                        pills.append(
                            LiveOverlayPill(
                                x=blk.x * sx,
                                y=blk.y * sy,
                                w=blk.width * sx,
                                h=blk.height * sy,
                                translated=tr_res.translated_text,
                                bg_rgb=blk.bg_rgb,
                                fg_rgb=blk.fg_rgb,
                            )
                        )
                        lines_plain.append(tr_res.translated_text)

                    first = translated_pairs[0][1]
                    arrow = "⇄" if first.auto_flipped else "→"
                    badge = f"{first.detected_source.upper()} {arrow} {first.target_lang.upper()} · AR ({len(pills)})"
                    self._translationReady.emit("\n".join(lines_plain), "", badge, "", pills)
                    return

                # Side-panel mode (rich chat cards or plain text)
                if ocr_res.is_chat:
                    chat_msgs, detected_src, _provider = self._translator.translate_chat_messages(
                        ocr_res.chat_messages,
                        target_lang=target_lang,
                        source_lang=source_lang,
                        smart_auto_flip=smart_flip,
                        secondary_lang=secondary_lang,
                    )
                    plain_out = format_chat_plain(chat_msgs, translated=True)
                    html_out = format_chat_html(chat_msgs, compact=True)
                    badge = (
                        f"{detected_src.upper()} → {target_lang.upper()} · "
                        f"Chat ({len(chat_msgs)})"
                    )
                    self._translationReady.emit(plain_out, html_out, badge, "", [])
                else:
                    tr = self._translator.translate(
                        text,
                        target_lang=target_lang,
                        source_lang=source_lang,
                        smart_auto_flip=smart_flip,
                        secondary_lang=secondary_lang,
                    )
                    arrow = "⇄" if tr.auto_flipped else "→"
                    badge = f"{tr.detected_source.upper()} {arrow} {tr.target_lang.upper()} · {ocr_res.engine}"
                    self._translationReady.emit(tr.translated_text, "", badge, "", [])
            except Exception as exc:
                self._translationReady.emit("", "", t(target_lang, "err_network"), str(exc), [])
            finally:
                self._busy = False

        threading.Thread(target=worker, daemon=True, name="live-translate").start()

    def _apply_result(
        self,
        translated: str,
        rich_html: str,
        badge: str,
        error_msg: str,
        pills: list[LiveOverlayPill],
    ) -> None:
        if badge:
            self._badge.setText(badge)
        if translated:
            self._last_translated = translated

        if self._in_place_mode:
            if error_msg:
                self._ar_layer.clear_pills()
            elif pills:
                self._ar_layer.set_pills(pills)
            return

        if error_msg:
            self._result_panel.set_content(badge or "Thông báo", error_msg)
        elif rich_html:
            self._result_panel.set_content(badge, translated, rich_html)
        elif translated:
            self._result_panel.set_content(badge, translated)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.stop_and_hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        grip_rect = QRect(self.width() - 28, self.height() - 28, 28, 28)
        if grip_rect.contains(pos):
            self._resizing = True
            self._resize_origin = event.globalPosition().toPoint()
            self._resize_start_size = self.size()
            self._ar_layer.clear_pills()
            event.accept()
            return
        if self._toolbar.geometry().contains(pos):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._ar_layer.clear_pills()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._resizing:
            delta = event.globalPosition().toPoint() - self._resize_origin
            new_w = max(self.minimumWidth(), self._resize_start_size.width() + delta.x())
            new_h = max(self.minimumHeight(), self._resize_start_size.height() + delta.y())
            self.resize(new_w, new_h)
            self._sync_companion_windows()
            event.accept()
        elif self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            self._sync_companion_windows()
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        moved_or_resized = self._drag_offset is not None or self._resizing
        self._drag_offset = None
        self._resizing = False
        if moved_or_resized:
            self._sync_companion_windows()
            self._last_thumb = None
            self._last_ocr_text = ""
            QTimer.singleShot(140, self._tick)
        super().mouseReleaseEvent(event)
