"""Rock-solid Live Pin Region (Khung dịch trực tiếp) with separate docked result panel.

Architecture:
- LiveTranslateFrame is ONLY the locked transparent capture frame (top toolbar + hollow viewport).
  Its geometry NEVER auto-resizes when translations arrive, eliminating viewport jumping and
  preventing self-capture feedback loops.
- _LiveResultPanel is an independent scrollable dark-glass window docked cleanly beside (or below)
  the capture frame, keeping original text and live translations crystal clear side-by-side.
"""

from __future__ import annotations

import threading
from difflib import SequenceMatcher

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPen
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
    get_window_physical_rect,
    is_solid_black_frame,
)
from app.chat_parser import format_chat_html, format_chat_plain
from app.config import AppConfig, TARGET_LANGUAGES
from app.ocr import HybridOcrEngine
from app.translator import TranslatorService
from app.ui.styles import DARK_GLASS_QSS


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

        # Crisp cyan capture perimeter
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

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumSize(280, 120)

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

        # Header bar
        self._header = QWidget()
        hdr = QHBoxLayout(self._header)
        hdr.setContentsMargins(2, 0, 2, 0)
        hdr.setSpacing(6)

        self._title_badge = QLabel("✦ Bản dịch trực tiếp")
        self._title_badge.setObjectName("LangBadge")
        hdr.addWidget(self._title_badge)

        hdr.addStretch(1)

        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setToolTip("Copy bản dịch hiện tại")
        self._copy_btn.clicked.connect(self.copyRequested.emit)
        hdr.addWidget(self._copy_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("CloseBtn")
        close_btn.setToolTip("Đóng khung dịch trực tiếp (Esc)")
        close_btn.clicked.connect(self.closeRequested.emit)
        hdr.addWidget(close_btn)

        layout.addWidget(self._header)

        # Scrollable rich-text output — NEVER forces parent window resize!
        self._viewer = QTextBrowser()
        self._viewer.setObjectName("TranslatedView")
        self._viewer.setOpenLinks(False)
        self._viewer.setFrameShape(QFrame.Shape.NoFrame)
        self._viewer.setPlainText("Đặt khung xanh lên vùng có chữ để dịch tự động...")
        layout.addWidget(self._viewer, 1)

        # Subtle bottom-right resize grip row
        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 0, 0)
        self._hint_lbl = QLabel("Kéo thanh trên để di chuyển · Cuộn để xem thêm")
        self._hint_lbl.setObjectName("MetaLabel")
        foot.addWidget(self._hint_lbl, 1)

        self._grip = QLabel("◢")
        self._grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._grip.setStyleSheet("color: #64748B; font-size: 13px;")
        foot.addWidget(self._grip)
        layout.addLayout(foot)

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

    def set_copy_feedback(self, copied: bool) -> None:
        self._copy_btn.setText("Đã copy ✓" if copied else "Copy")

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
    """Locked transparent capture frame paired with a non-overlapping scrollable Result Panel."""

    _translationReady = Signal(str, str, str, str)  # (plain, html, status_badge, error_msg)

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
        self.setMinimumSize(260, 100)

        self._config = config
        self._ocr = ocr_engine
        self._translator = translator
        self._paused = False
        self._busy = False
        self._docked = True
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
        tb.setContentsMargins(10, 4, 8, 4)
        tb.setSpacing(6)

        self._status_dot = QLabel("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        tb.addWidget(self._status_dot)

        self._badge = QLabel("Khung quét cố định")
        self._badge.setObjectName("MetaLabel")
        tb.addWidget(self._badge)
        tb.addStretch(1)

        self._target_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._target_combo.addItem(name, code)
        idx = self._target_combo.findData(config.target_lang)
        if idx >= 0:
            self._target_combo.setCurrentIndex(idx)
        self._target_combo.currentIndexChanged.connect(self._on_lang_changed)
        tb.addWidget(self._target_combo)

        self._dock_btn = QPushButton("🔗")
        self._dock_btn.setObjectName("IconBtn")
        self._dock_btn.setCheckable(True)
        self._dock_btn.setChecked(True)
        self._dock_btn.setToolTip("Tự động ghép bảng dịch sát cạnh khung quét")
        self._dock_btn.toggled.connect(self._on_dock_toggled)
        tb.addWidget(self._dock_btn)

        self._pause_btn = QPushButton("⏸")
        self._pause_btn.setObjectName("IconBtn")
        self._pause_btn.setToolTip("Tạm dừng / Tiếp tục")
        self._pause_btn.clicked.connect(self._toggle_pause)
        tb.addWidget(self._pause_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("CloseBtn")
        close_btn.setToolTip("Đóng khung dịch trực tiếp (Esc)")
        close_btn.clicked.connect(self.stop_and_hide)
        tb.addWidget(close_btn)

        root.addWidget(self._toolbar)

        # Transparent capture viewport fills 100% of remaining space — NEVER resizes on its own!
        self._viewport = _ViewportFrame()
        root.addWidget(self._viewport, 1)

        # Companion scrollable result panel
        self._result_panel = _LiveResultPanel()
        self._result_panel.copyRequested.connect(self._copy_current)
        self._result_panel.closeRequested.connect(self.stop_and_hide)

        self._translationReady.connect(self._apply_result)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def start_around_rect(self, anchor_rect: QRect | None = None) -> None:
        self._paused = False
        self._docked = True
        self._dock_btn.setChecked(True)
        self._result_panel.manually_moved = False
        self._pause_btn.setText("⏸")
        self._status_dot.setText("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        self._last_thumb = None
        self._last_ocr_text = ""

        if anchor_rect is not None and anchor_rect.width() >= 40 and anchor_rect.height() >= 20:
            w = max(280, anchor_rect.width() + 8)
            h = 36 + max(64, anchor_rect.height() + 8)
            x = anchor_rect.left() - 4
            y = max(8, anchor_rect.top() - 40)
            self.setGeometry(x, y, w, h)
        else:
            self.resize(480, 220)

        self.setWindowOpacity(self._config.live_opacity)
        self._result_panel.setWindowOpacity(self._config.live_opacity)
        self._result_panel.set_content(
            "✦ Đang quét...", "Đang đọc chữ và dịch tự động trong khung xanh..."
        )

        self.show()
        self.raise_()
        self._position_result_panel(force=True)
        self._result_panel.show()
        self._result_panel.raise_()

        self._timer.start(max(350, int(self._config.live_interval_ms)))
        QTimer.singleShot(120, self._tick)

    def _position_result_panel(self, force: bool = False) -> None:
        """Dock Result Panel cleanly outside the capture frame (side-by-side or below)."""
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

        # Prefer side-by-side docking for tall regions (chat/manga/documents) when space allows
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
            # Fallback: dock right/bottom clamped cleanly
            pw = min(400, max(300, avail.width() // 3))
            ph = min(240, max(160, avail.height() // 3))
            px = max(avail.left() + 8, avail.right() - pw - 12)
            py = max(avail.top() + 8, avail.bottom() - ph - 12)

        self._result_panel.setGeometry(px, py, pw, ph)

    def stop_and_hide(self) -> None:
        self._timer.stop()
        self._result_panel.hide()
        self.hide()

    def _on_dock_toggled(self, checked: bool) -> None:
        self._docked = checked
        if checked:
            self._result_panel.manually_moved = False
            self._position_result_panel(force=True)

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
        self._config.target_lang = str(self._target_combo.currentData())
        self._config.save()
        self._last_thumb = None
        self._last_ocr_text = ""
        self._tick()

    def _copy_current(self) -> None:
        if self._last_translated:
            QApplication.clipboard().setText(self._last_translated)
            self._result_panel.set_copy_feedback(True)
            QTimer.singleShot(1200, lambda: self._result_panel.set_copy_feedback(False))

    def _compute_viewport_physical_region(self) -> CaptureRegion:
        win_rect = get_window_physical_rect(int(self.winId()))
        dpr = max(1.0, float(self.devicePixelRatioF()))
        vp_geo = self._viewport.geometry()
        inset = max(4, int(round(4 * dpr)))
        left = win_rect.left + int(round(vp_geo.left() * dpr)) + inset
        top = win_rect.top + int(round(vp_geo.top() * dpr)) + inset
        width = int(round(vp_geo.width() * dpr)) - 2 * inset
        height = int(round(vp_geo.height() * dpr)) - 2 * inset
        return CaptureRegion(left, top, max(0, width), max(0, height))

    def _tick(self) -> None:
        if self._paused or self._busy or not self.isVisible():
            return
        if self._drag_offset is not None or self._resizing:
            return

        region = self._compute_viewport_physical_region()
        if not region.is_valid:
            return

        # Guard against self-capture if user manually dragged the result panel over the capture box
        if self._result_panel.isVisible():
            vp_global = QRect(
                self.mapToGlobal(self._viewport.geometry().topLeft()),
                self._viewport.size(),
            )
            if vp_global.intersects(self._result_panel.frameGeometry()):
                return

        self._busy = True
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
                    self._translationReady.emit(
                        "",
                        "",
                        "Vùng đen / bị bảo vệ",
                        "Không đọc được nội dung (vùng đen hoặc ứng dụng bật bảo vệ chống chụp).",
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
                self._last_thumb = thumb

                ocr_res = self._ocr.recognize(
                    img,
                    preferred_engine=ocr_engine_pref,
                    winocr_lang=winocr_lang,
                )
                text = ocr_res.text.strip()
                if not text:
                    return

                if self._last_ocr_text:
                    ratio = SequenceMatcher(None, self._last_ocr_text, text).ratio()
                    if ratio >= 0.96:
                        return
                self._last_ocr_text = text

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
                    self._translationReady.emit(plain_out, html_out, badge, "")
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
                    self._translationReady.emit(tr.translated_text, "", badge, "")
            except Exception as exc:
                self._translationReady.emit("", "", "Lỗi kết nối", str(exc))
            finally:
                self._busy = False

        threading.Thread(target=worker, daemon=True, name="live-translate").start()

    def _apply_result(self, translated: str, rich_html: str, badge: str, error_msg: str) -> None:
        if badge:
            self._badge.setText(badge)
        if error_msg:
            self._result_panel.set_content(badge or "Thông báo", error_msg)
        elif rich_html:
            self._last_translated = translated
            self._result_panel.set_content(badge, translated, rich_html)
        elif translated:
            self._last_translated = translated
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
            event.accept()
            return
        if self._toolbar.geometry().contains(pos):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._resizing:
            delta = event.globalPosition().toPoint() - self._resize_origin
            new_w = max(self.minimumWidth(), self._resize_start_size.width() + delta.x())
            new_h = max(self.minimumHeight(), self._resize_start_size.height() + delta.y())
            self.resize(new_w, new_h)
            self._position_result_panel()
            event.accept()
        elif self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            self._position_result_panel()
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        moved_or_resized = self._drag_offset is not None or self._resizing
        self._drag_offset = None
        self._resizing = False
        if moved_or_resized:
            self._last_thumb = None
            self._last_ocr_text = ""
            QTimer.singleShot(150, self._tick)
        super().mouseReleaseEvent(event)
