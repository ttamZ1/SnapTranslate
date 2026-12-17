"""Settings dialog for SnapTranslate."""

from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.autostart import is_autostart_enabled, set_autostart
from app.config import AppConfig, SOURCE_LANGUAGES, TARGET_LANGUAGES
from app.ui.styles import DARK_GLASS_QSS


class SettingsDialog(QDialog):
    settingsSaved = Signal()

    def __init__(self, config: AppConfig, winocr_langs: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt — SnapTranslate")
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumWidth(470)
        self._config = config

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        title = QLabel("Cài đặt SnapTranslate")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(9)

        self._target_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._target_combo.addItem(name, code)
        self._select_data(self._target_combo, config.target_lang)
        form.addRow("Dịch sang ngôn ngữ:", self._target_combo)

        self._secondary_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._secondary_combo.addItem(name, code)
        self._select_data(self._secondary_combo, config.secondary_lang)
        form.addRow("Ngôn ngữ tự đảo (khi trùng đích):", self._secondary_combo)

        self._source_combo = QComboBox()
        for code, name in SOURCE_LANGUAGES:
            self._source_combo.addItem(name, code)
        self._select_data(self._source_combo, config.source_lang)
        form.addRow("Ngôn ngữ nguồn:", self._source_combo)

        self._engine_combo = QComboBox()
        self._engine_combo.addItem("Tự động (RapidOCR + Windows OCR)", "auto")
        self._engine_combo.addItem("RapidOCR (Đa ngôn ngữ Anh / Trung / UI)", "rapidocr")
        self._engine_combo.addItem("Windows OCR (Siêu nhanh theo gói Windows)", "winocr")
        self._select_data(self._engine_combo, config.ocr_engine)
        form.addRow("Bộ nhận diện chữ (OCR):", self._engine_combo)

        winocr_row = QHBoxLayout()
        self._winocr_combo = QComboBox()
        self._winocr_combo.addItem("Tự động (Mặc định Windows)", "auto")
        for tag in winocr_langs:
            self._winocr_combo.addItem(tag, tag)
        self._select_data(self._winocr_combo, config.winocr_lang)
        winocr_row.addWidget(self._winocr_combo, 1)

        add_lang_btn = QPushButton("+ Gói ngôn ngữ Win")
        add_lang_btn.setToolTip("Mở Windows Settings để cài thêm gói OCR Nhật / Hàn / Pháp...")
        add_lang_btn.clicked.connect(lambda: os.startfile("ms-settings:regionlanguage"))
        winocr_row.addWidget(add_lang_btn)
        form.addRow("Gói Windows OCR:", winocr_row)

        self._hk_snip = QLineEdit(config.hotkey_snip)
        self._hk_snip.setPlaceholderText("Ví dụ: Alt+X hoặc Ctrl+Alt+Q")
        form.addRow("Phím tắt dịch nhanh (Thẻ nổi):", self._hk_snip)

        self._hk_inplace = QLineEdit(config.hotkey_inplace)
        self._hk_inplace.setPlaceholderText("Ví dụ: Alt+Z")
        form.addRow("Phím tắt dịch đè tại chỗ (AR):", self._hk_inplace)

        self._hk_live = QLineEdit(config.hotkey_live)
        self._hk_live.setPlaceholderText("Ví dụ: Alt+W")
        form.addRow("Phím tắt khung dịch trực tiếp:", self._hk_live)

        self._hk_ocr = QLineEdit(config.hotkey_ocr_copy)
        self._hk_ocr.setPlaceholderText("Ví dụ: Alt+C")
        form.addRow("Phím tắt OCR copy chữ nhanh:", self._hk_ocr)

        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(350, 3000)
        self._interval_spin.setSingleStep(100)
        self._interval_spin.setSuffix(" ms")
        self._interval_spin.setValue(config.live_interval_ms)
        form.addRow("Tốc độ cập nhật khung Live:", self._interval_spin)

        layout.addLayout(form)

        self._flip_cb = QCheckBox("Dịch đảo thông minh (ví dụ: khoanh tiếng Việt → tự dịch sang Anh)")
        self._flip_cb.setChecked(config.smart_auto_flip)
        layout.addWidget(self._flip_cb)

        self._freeze_cb = QCheckBox("Mặc định đóng băng màn hình khi khoanh (hoặc bấm Space lúc khoanh)")
        self._freeze_cb.setChecked(config.freeze_on_snip)
        layout.addWidget(self._freeze_cb)

        self._live_inplace_cb = QCheckBox("Mặc định bật Dịch đè AR trực tiếp trong chế độ Khung Live")
        self._live_inplace_cb.setChecked(config.live_in_place)
        layout.addWidget(self._live_inplace_cb)

        self._auto_copy_cb = QCheckBox("Tự động copy bản dịch vào clipboard sau khi khoanh")
        self._auto_copy_cb.setChecked(config.auto_copy_translation)
        layout.addWidget(self._auto_copy_cb)

        self._expand_orig_cb = QCheckBox("Mặc định hiện sẵn văn bản gốc (OCR) trong thẻ kết quả")
        self._expand_orig_cb.setChecked(config.show_original_expanded)
        layout.addWidget(self._expand_orig_cb)

        self._autostart_cb = QCheckBox("Tự khởi động SnapTranslate cùng Windows")
        self._autostart_cb.setChecked(is_autostart_enabled())
        layout.addWidget(self._autostart_cb)

        note = QLabel(
            "Ảnh vùng chọn chỉ xử lý tạm trên RAM và tự hủy ngay, không lưu ra ổ cứng.\n"
            "Ứng dụng dùng API chuẩn Windows nên tuân thủ cơ chế bảo vệ chống chụp (DRM/HDCP)."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #94A3B8; font-size: 11px; padding-top: 2px;")
        layout.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        save_btn = QPushButton("Lưu cài đặt")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        btns.addWidget(save_btn)
        layout.addLayout(btns)

    @staticmethod
    def _select_data(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _save(self) -> None:
        self._config.target_lang = str(self._target_combo.currentData())
        self._config.secondary_lang = str(self._secondary_combo.currentData())
        self._config.source_lang = str(self._source_combo.currentData())
        self._config.ocr_engine = str(self._engine_combo.currentData())
        self._config.winocr_lang = str(self._winocr_combo.currentData())
        self._config.hotkey_snip = self._hk_snip.text().strip() or "Alt+X"
        self._config.hotkey_inplace = self._hk_inplace.text().strip() or "Alt+Z"
        self._config.hotkey_live = self._hk_live.text().strip() or "Alt+W"
        self._config.hotkey_ocr_copy = self._hk_ocr.text().strip() or "Alt+C"
        self._config.live_interval_ms = int(self._interval_spin.value())
        self._config.smart_auto_flip = self._flip_cb.isChecked()
        self._config.freeze_on_snip = self._freeze_cb.isChecked()
        self._config.live_in_place = self._live_inplace_cb.isChecked()
        self._config.auto_copy_translation = self._auto_copy_cb.isChecked()
        self._config.show_original_expanded = self._expand_orig_cb.isChecked()
        self._config.save()

        set_autostart(self._autostart_cb.isChecked())
        self.settingsSaved.emit()
        self.accept()
