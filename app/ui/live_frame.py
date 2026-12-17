"""Live Pin Region (Khung dịch trực tiếp) with transparent click-through viewport."""

from __future__ import annotations

import threading
from difflib import SequenceMatcher

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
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
    """Transparent hollow capture viewport; alpha=0 interior stays crystal clear."""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(180, 64)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Crisp glowing thin border ONLY along the perimeter (interior alpha = 0!)
        pen = QPen(QColor(56, 189, 248, 220), 2.0)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        painter.end()


class LiveTranslateFrame(QWidget):
    """Draggable, resizable live auto-translating screen region window."""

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
        self.setMinimumSize(320, 175)

        self._config = config
        self._ocr = ocr_engine
        self._translator = translator
        self._paused = False
        self._busy = False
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

        # Compact draggable top control bar
        self._toolbar = QFrame()
        self._toolbar.setObjectName("LiveToolbar")
        self._toolbar.setFixedHeight(36)
        tb = QHBoxLayout(self._toolbar)
        tb.setContentsMargins(10, 4, 8, 4)
        tb.setSpacing(6)

        self._status_dot = QLabel("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        tb.addWidget(self._status_dot)

        self._badge = QLabel("Đặt khung lên vùng có chữ")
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

        self._pause_btn = QPushButton("⏸")
        self._pause_btn.setObjectName("IconBtn")
        self._pause_btn.setToolTip("Tạm dừng / Tiếp tục")
        self._pause_btn.clicked.connect(self._toggle_pause)
        tb.addWidget(self._pause_btn)

        self._copy_btn = QPushButton("📋")
        self._copy_btn.setObjectName("IconBtn")
        self._copy_btn.setToolTip("Copy bản dịch hiện tại")
        self._copy_btn.clicked.connect(self._copy_current)
        tb.addWidget(self._copy_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("CloseBtn")
        close_btn.setToolTip("Đóng khung dịch trực tiếp (Esc)")
        close_btn.clicked.connect(self.stop_and_hide)
        tb.addWidget(close_btn)

        root.addWidget(self._toolbar)

        # Transparent capture viewport
        self._viewport = _ViewportFrame()
        root.addWidget(self._viewport, 1)

        # Attached bottom live subtitle box
        self._subtitle_frame = QFrame()
        self._subtitle_frame.setObjectName("LiveSubtitle")
        sub_layout = QHBoxLayout(self._subtitle_frame)
        sub_layout.setContentsMargins(12, 8, 8, 8)
        sub_layout.setSpacing(6)

        self._subtitle_label = QLabel("Sẵn sàng dịch tự động khi chữ trong khung thay đổi...")
        self._subtitle_label.setWordWrap(True)
        self._subtitle_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._subtitle_label.setStyleSheet("font-size: 13.5px; color: #F8FAFC;")
        sub_layout.addWidget(self._subtitle_label, 1)

        self._grip = QLabel("◢")
        self._grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._grip.setStyleSheet("color: #64748B; font-size: 14px; padding-top: 12px;")
        self._grip.setToolTip("Kéo góc này để thay đổi kích thước khung")
        sub_layout.addWidget(self._grip, 0, Qt.AlignmentFlag.AlignBottom)

        root.addWidget(self._subtitle_frame)

        self._translationReady.connect(self._apply_result)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def start_around_rect(self, anchor_rect: QRect | None = None) -> None:
        self._paused = False
        self._pause_btn.setText("⏸")
        self._status_dot.setText("● LIVE")
        self._status_dot.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 11px;")
        self._last_thumb = None
        self._last_ocr_text = ""

        if anchor_rect is not None and anchor_rect.width() >= 40 and anchor_rect.height() >= 20:
            vp_w = max(320, anchor_rect.width() + 12)
            vp_h = max(72, anchor_rect.height() + 12)
            total_h = 36 + vp_h + 76
            self.setGeometry(anchor_rect.left() - 6, max(20, anchor_rect.top() - 42), vp_w, total_h)
        else:
            self.resize(520, 220)

        self.setWindowOpacity(self._config.live_opacity)
        self.show()
        self.raise_()
        self._timer.start(max(350, int(self._config.live_interval_ms)))
        QTimer.singleShot(120, self._tick)

    def stop_and_hide(self) -> None:
        self._timer.stop()
        self.hide()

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
            self._badge.setText("Đã copy ✓")
            QTimer.singleShot(1200, lambda: self._badge.setText("Đang theo dõi"))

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

        self._busy = True
        target_lang = str(self._target_combo.currentData())
        source_lang = self._config.source_lang
        ocr_engine_pref = self._config.ocr_engine
        winocr_lang = self._config.winocr_lang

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
                    img.resize((64, 16), Image.Resampling.BILINEAR).convert("L"),
                    dtype=np.float32,
                )
                if self._last_thumb is not None and self._last_thumb.shape == thumb.shape:
                    diff = float(np.mean(np.abs(thumb - self._last_thumb)))
                    if diff < 1.8:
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

                # Skip re-translating if OCR text is virtually identical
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
                        smart_auto_flip=self._config.smart_auto_flip,
                        secondary_lang=self._config.secondary_lang,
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
                        smart_auto_flip=self._config.smart_auto_flip,
                        secondary_lang=self._config.secondary_lang,
                    )
                    badge = f"{tr.detected_source.upper()} → {tr.target_lang.upper()} · {ocr_res.engine}"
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
            self._subtitle_label.setTextFormat(Qt.TextFormat.PlainText)
            self._subtitle_label.setText(error_msg)
        elif rich_html:
            self._last_translated = translated
            self._subtitle_label.setTextFormat(Qt.TextFormat.RichText)
            self._subtitle_label.setText(rich_html)
        elif translated:
            self._last_translated = translated
            self._subtitle_label.setTextFormat(Qt.TextFormat.PlainText)
            self._subtitle_label.setText(translated)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.stop_and_hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        grip_rect = QRect(
            self.width() - 28,
            self.height() - 28,
            28,
            28,
        )
        if grip_rect.contains(pos):
            self._resizing = True
            self._resize_origin = event.globalPosition().toPoint()
            self._resize_start_size = self.size()
            event.accept()
            return
        if self._toolbar.geometry().contains(pos) or self._subtitle_frame.geometry().contains(pos):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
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
        moved_or_resized = self._drag_offset is not None or self._resizing
        self._drag_offset = None
        self._resizing = False
        if moved_or_resized:
            self._last_thumb = None
            QTimer.singleShot(150, self._tick)
        super().mouseReleaseEvent(event)
