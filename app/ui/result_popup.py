"""Floating Fluent-glass translation result popup card with TTS & In-Place mode."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.capture import CaptureRegion
from app.config import TARGET_LANGUAGES
from app.i18n import t
from app.ui.styles import DARK_GLASS_QSS


class ResultPopup(QWidget):
    """Sleek floating translation card anchored smoothly next to the selected region."""

    targetLanguageChanged = Signal(str)
    retranslateRequested = Signal(str, str)  # (original_text, target_lang)
    promoteToLiveRequested = Signal(object, QRect)  # (CaptureRegion, global_rect)
    showInPlaceRequested = Signal()
    speakRequested = Signal(str, str)  # (text, lang)

    def __init__(self, target_lang: str = "vi", expand_original: bool = False) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumWidth(390)
        self.setMaximumWidth(540)

        self._pinned = False
        self._drag_offset: QPoint | None = None
        self._original_text = ""
        self._translated_text = ""
        self._detected_source = "en"
        self._active_target = target_lang
        self._ui_lang = target_lang
        self._last_region: CaptureRegion | None = None
        self._last_anchor_rect: QRect | None = None
        self._show_original = expand_original

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        self._card = QFrame()
        self._card.setObjectName("CardContainer")
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 150))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # Header row (draggable)
        header = QHBoxLayout()
        header.setSpacing(6)

        self._lang_badge = QLabel("Đang nhận diện...")
        self._lang_badge.setObjectName("LangBadge")
        header.addWidget(self._lang_badge)

        header.addStretch(1)

        self._target_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._target_combo.addItem(name, code)
        self._set_combo_by_code(target_lang)
        self._target_combo.setToolTip("Ngôn ngữ đích")
        self._target_combo.currentIndexChanged.connect(self._on_target_changed)
        header.addWidget(self._target_combo)

        self._speak_btn = QPushButton("🔊")
        self._speak_btn.setObjectName("IconBtn")
        self._speak_btn.setToolTip("Nghe phát âm bản dịch")
        self._speak_btn.clicked.connect(self._speak_translation)
        header.addWidget(self._speak_btn)

        self._pin_btn = QPushButton("📌")
        self._pin_btn.setObjectName("IconBtn")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setToolTip("Ghim thẻ kết quả trên màn hình")
        self._pin_btn.toggled.connect(self._on_pin_toggled)
        header.addWidget(self._pin_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("CloseBtn")
        self._close_btn.clicked.connect(self.hide)
        header.addWidget(self._close_btn)

        layout.addLayout(header)

        # Main translated view
        self._translated_edit = QTextEdit()
        self._translated_edit.setObjectName("TranslatedView")
        self._translated_edit.setReadOnly(True)
        self._translated_edit.setMinimumHeight(70)
        self._translated_edit.setMaximumHeight(240)
        self._translated_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        layout.addWidget(self._translated_edit)

        # Collapsible original OCR text row
        orig_hdr = QHBoxLayout()
        orig_hdr.setSpacing(6)
        self._toggle_orig_btn = QPushButton("▸ Xem văn bản gốc (OCR)")
        self._toggle_orig_btn.setObjectName("LinkBtn")
        self._toggle_orig_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_orig_btn.clicked.connect(self._toggle_original)
        orig_hdr.addWidget(self._toggle_orig_btn)
        orig_hdr.addStretch(1)

        self._speak_orig_btn = QPushButton("🔊 Gốc")
        self._speak_orig_btn.setObjectName("LinkBtn")
        self._speak_orig_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._speak_orig_btn.clicked.connect(self._speak_original)
        orig_hdr.addWidget(self._speak_orig_btn)
        layout.addLayout(orig_hdr)

        self._original_edit = QTextEdit()
        self._original_edit.setObjectName("OriginalView")
        self._original_edit.setReadOnly(True)
        self._original_edit.setMaximumHeight(110)
        self._original_edit.setVisible(self._show_original)
        layout.addWidget(self._original_edit)

        # Footer buttons
        footer = QHBoxLayout()
        footer.setSpacing(6)

        self._copy_trans_btn = QPushButton("Copy dịch")
        self._copy_trans_btn.setObjectName("PrimaryBtn")
        self._copy_trans_btn.clicked.connect(self._copy_translation)
        footer.addWidget(self._copy_trans_btn)

        self._copy_orig_btn = QPushButton("Copy gốc")
        self._copy_orig_btn.clicked.connect(self._copy_original)
        footer.addWidget(self._copy_orig_btn)

        self._inplace_btn = QPushButton("Dịch đè")
        self._inplace_btn.setToolTip("Hiển thị bản dịch đè trực tiếp lên vị trí chữ gốc")
        self._inplace_btn.clicked.connect(self._to_inplace)
        footer.addWidget(self._inplace_btn)

        self._live_btn = QPushButton("Live")
        self._live_btn.setToolTip("Chuyển vùng vừa chọn thành khung dịch trực tiếp")
        self._live_btn.clicked.connect(self._promote_live)
        footer.addWidget(self._live_btn)

        footer.addStretch(1)

        self._meta_label = QLabel("")
        self._meta_label.setObjectName("MetaLabel")
        footer.addWidget(self._meta_label)

        layout.addLayout(footer)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(110)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.apply_language(target_lang)

    def apply_language(self, lang: str) -> None:
        self._ui_lang = lang
        self._target_combo.setToolTip(t(lang, "target_tip"))
        self._speak_btn.setToolTip(t(lang, "speak_trans_tip"))
        self._pin_btn.setToolTip(t(lang, "pin_tip"))
        self._close_btn.setToolTip(t(lang, "close_tip"))
        self._speak_orig_btn.setText(t(lang, "speak_orig"))
        self._copy_trans_btn.setText(t(lang, "copy_trans"))
        self._copy_orig_btn.setText(t(lang, "copy_orig"))
        self._inplace_btn.setText(t(lang, "btn_inplace"))
        self._inplace_btn.setToolTip(t(lang, "btn_inplace_tip"))
        self._live_btn.setText(t(lang, "btn_live"))
        self._live_btn.setToolTip(t(lang, "btn_live_tip"))
        self._toggle_orig_btn.setText(
            t(lang, "hide_original")
            if self._original_edit.isVisible()
            else t(lang, "show_original")
        )

    def _set_combo_by_code(self, code: str) -> None:
        self._target_combo.blockSignals(True)
        idx = self._target_combo.findData(code)
        if idx >= 0:
            self._target_combo.setCurrentIndex(idx)
        self._target_combo.blockSignals(False)

    def set_target_lang(self, code: str) -> None:
        self._active_target = code
        self._set_combo_by_code(code)

    def show_loading(self, anchor_rect: QRect, region: CaptureRegion) -> None:
        self._last_region = region
        self._last_anchor_rect = anchor_rect
        self._original_text = ""
        self._translated_text = ""

        self._lang_badge.setText(t(self._ui_lang, "detecting"))
        self._meta_label.setText("")
        self._translated_edit.setPlainText(t(self._ui_lang, "loading_text"))
        self._original_edit.clear()
        self._toggle_orig_btn.setVisible(False)
        self._speak_orig_btn.setVisible(False)
        self._original_edit.setVisible(False)
        self._copy_trans_btn.setEnabled(False)
        self._copy_orig_btn.setEnabled(False)
        self._speak_btn.setEnabled(False)
        self._inplace_btn.setEnabled(False)
        self._live_btn.setEnabled(True)

        self._adjust_and_position(anchor_rect)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()

        self._fade_anim.stop()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def show_result(
        self,
        original_text: str,
        translated_text: str,
        detected_source: str,
        target_lang: str,
        ocr_engine: str,
        elapsed_ms: int,
        auto_copy: bool = False,
        auto_flipped: bool = False,
        has_inplace_blocks: bool = False,
        rich_html: str = "",
    ) -> None:
        self._original_text = original_text
        self._translated_text = translated_text
        self._detected_source = detected_source or "en"
        self._active_target = target_lang
        self._set_combo_by_code(target_lang)

        src_tag = self._detected_source.upper()
        tgt_tag = target_lang.upper()
        arrow = "⇄" if auto_flipped else "→"
        suffix = f" · {t(self._ui_lang, 'auto_flipped')}" if auto_flipped else ""
        self._lang_badge.setText(f"{src_tag} {arrow} {tgt_tag}{suffix}")
        self._meta_label.setText(f"{ocr_engine} · {elapsed_ms}ms")

        if rich_html:
            self._translated_edit.setHtml(rich_html)
        else:
            self._translated_edit.setPlainText(translated_text)
        self._original_edit.setPlainText(original_text)
        has_orig = bool(original_text)
        self._toggle_orig_btn.setVisible(has_orig)
        self._speak_orig_btn.setVisible(has_orig)
        self._original_edit.setVisible(self._show_original and has_orig)
        self._toggle_orig_btn.setText(
            t(self._ui_lang, "hide_original")
            if self._original_edit.isVisible()
            else t(self._ui_lang, "show_original")
        )
        self._copy_trans_btn.setEnabled(bool(translated_text))
        self._copy_orig_btn.setEnabled(has_orig)
        self._speak_btn.setEnabled(bool(translated_text))
        self._inplace_btn.setEnabled(has_inplace_blocks)

        self._resize_text_height()
        if self._last_anchor_rect is not None:
            self._adjust_and_position(self._last_anchor_rect)

        if auto_copy and translated_text:
            self._copy_translation()

    def show_notice(self, title: str, message: str) -> None:
        self._lang_badge.setText(title)
        self._meta_label.setText("")
        self._translated_edit.setPlainText(message)
        self._original_edit.clear()
        self._toggle_orig_btn.setVisible(False)
        self._speak_orig_btn.setVisible(False)
        self._original_edit.setVisible(False)
        self._copy_trans_btn.setEnabled(False)
        self._copy_orig_btn.setEnabled(False)
        self._speak_btn.setEnabled(False)
        self._inplace_btn.setEnabled(False)
        self._resize_text_height()
        if self._last_anchor_rect is not None:
            self._adjust_and_position(self._last_anchor_rect)

    def _resize_text_height(self) -> None:
        doc_h = int(self._translated_edit.document().size().height()) + 16
        self._translated_edit.setFixedHeight(max(64, min(230, doc_h)))
        self.adjustSize()

    def _adjust_and_position(self, anchor_rect: QRect) -> None:
        self.adjustSize()
        w = max(410, min(520, self.sizeHint().width()))
        h = max(180, self.sizeHint().height())
        self.resize(w, h)

        screen = QGuiApplication.screenAt(anchor_rect.center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()

        x = anchor_rect.left()
        y = anchor_rect.bottom() + 10
        if y + h > avail.bottom() - 8:
            y = anchor_rect.top() - h - 10
        if y < avail.top() + 8:
            y = avail.top() + 16

        x = max(avail.left() + 8, min(x, avail.right() - w - 8))
        y = max(avail.top() + 8, min(y, avail.bottom() - h - 8))
        self.move(x, y)

    def _toggle_original(self) -> None:
        self._show_original = not self._original_edit.isVisible()
        self._original_edit.setVisible(self._show_original)
        self._toggle_orig_btn.setText(
            t(self._ui_lang, "hide_original")
            if self._show_original
            else t(self._ui_lang, "show_original")
        )
        self.adjustSize()

    def _on_pin_toggled(self, checked: bool) -> None:
        self._pinned = checked

    def _on_target_changed(self, _index: int) -> None:
        code = str(self._target_combo.currentData())
        self._active_target = code
        self.apply_language(code)
        self.targetLanguageChanged.emit(code)
        if self._original_text:
            self._lang_badge.setText(t(self._ui_lang, "retranslating"))
            self.retranslateRequested.emit(self._original_text, code)

    def _copy_translation(self) -> None:
        if not self._translated_text:
            return
        QApplication.clipboard().setText(self._translated_text)
        self._copy_trans_btn.setText(t(self._ui_lang, "copied"))
        QTimer.singleShot(1400, lambda: self._copy_trans_btn.setText(t(self._ui_lang, "copy_trans")))

    def _copy_original(self) -> None:
        if not self._original_text:
            return
        QApplication.clipboard().setText(self._original_text)
        self._copy_orig_btn.setText(t(self._ui_lang, "copied"))
        QTimer.singleShot(1400, lambda: self._copy_orig_btn.setText(t(self._ui_lang, "copy_orig")))

    def _speak_translation(self) -> None:
        if self._translated_text:
            self.speakRequested.emit(self._translated_text, self._active_target)

    def _speak_original(self) -> None:
        if self._original_text:
            self.speakRequested.emit(self._original_text, self._detected_source)

    def _to_inplace(self) -> None:
        self.hide()
        self.showInPlaceRequested.emit()

    def _promote_live(self) -> None:
        if self._last_region is not None and self._last_anchor_rect is not None:
            self.hide()
            self.promoteToLiveRequested.emit(self._last_region, self._last_anchor_rect)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:
        if (
            event.type() == event.Type.ActivationChange
            and not self.isActiveWindow()
            and not self._pinned
            and not self._target_combo.view().isVisible()
        ):
            self.hide()
        super().changeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
