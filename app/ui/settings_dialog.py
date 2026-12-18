"""Settings dialog with live UI language preview synced to the primary target language."""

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
from app.config import AppConfig, SOURCE_LANGUAGES, TARGET_LANGUAGES, language_short_name
from app.i18n import t
from app.ui.styles import DARK_GLASS_QSS


class SettingsDialog(QDialog):
    settingsSaved = Signal()

    def __init__(self, config: AppConfig, winocr_langs: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.setMinimumWidth(490)
        self._config = config
        self._winocr_langs = winocr_langs

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self._title_lbl = QLabel()
        self._title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        layout.addWidget(self._title_lbl)

        form = QFormLayout()
        form.setSpacing(9)

        self._lbl_target = QLabel()
        self._target_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._target_combo.addItem(name, code)
        self._select_data(self._target_combo, config.target_lang)
        self._target_combo.currentIndexChanged.connect(self._on_target_preview)
        form.addRow(self._lbl_target, self._target_combo)

        self._lbl_secondary = QLabel()
        self._secondary_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._secondary_combo.addItem(name, code)
        self._select_data(self._secondary_combo, config.secondary_lang)
        self._secondary_combo.currentIndexChanged.connect(self._on_target_preview)
        form.addRow(self._lbl_secondary, self._secondary_combo)

        self._lbl_source = QLabel()
        self._source_combo = QComboBox()
        for code, name in SOURCE_LANGUAGES:
            self._source_combo.addItem(name, code)
        self._select_data(self._source_combo, config.source_lang)
        form.addRow(self._lbl_source, self._source_combo)

        self._lbl_engine = QLabel()
        self._engine_combo = QComboBox()
        self._engine_combo.addItem("", "auto")
        self._engine_combo.addItem("", "rapidocr")
        self._engine_combo.addItem("", "winocr")
        self._select_data(self._engine_combo, config.ocr_engine)
        form.addRow(self._lbl_engine, self._engine_combo)

        self._lbl_winocr = QLabel()
        winocr_row = QHBoxLayout()
        self._winocr_combo = QComboBox()
        self._winocr_combo.addItem("", "auto")
        for tag in winocr_langs:
            self._winocr_combo.addItem(tag, tag)
        self._select_data(self._winocr_combo, config.winocr_lang)
        winocr_row.addWidget(self._winocr_combo, 1)

        self._add_lang_btn = QPushButton()
        self._add_lang_btn.clicked.connect(lambda: os.startfile("ms-settings:regionlanguage"))
        winocr_row.addWidget(self._add_lang_btn)
        form.addRow(self._lbl_winocr, winocr_row)

        self._lbl_replace_lang = QLabel()
        self._replace_lang_combo = QComboBox()
        self._replace_lang_combo.addItem("", "auto_flip")
        for code, name in TARGET_LANGUAGES:
            self._replace_lang_combo.addItem(name, code)
        self._select_data(self._replace_lang_combo, config.replace_target_lang)
        form.addRow(self._lbl_replace_lang, self._replace_lang_combo)

        self._lbl_hk_replace = QLabel()
        self._hk_replace = QLineEdit(config.hotkey_replace)
        self._hk_replace.setPlaceholderText("Alt+T")
        form.addRow(self._lbl_hk_replace, self._hk_replace)

        self._lbl_hk_snip = QLabel()
        self._hk_snip = QLineEdit(config.hotkey_snip)
        self._hk_snip.setPlaceholderText("Alt+X / Ctrl+Alt+Q")
        form.addRow(self._lbl_hk_snip, self._hk_snip)

        self._lbl_hk_inplace = QLabel()
        self._hk_inplace = QLineEdit(config.hotkey_inplace)
        self._hk_inplace.setPlaceholderText("Alt+Z")
        form.addRow(self._lbl_hk_inplace, self._hk_inplace)

        self._lbl_hk_live = QLabel()
        self._hk_live = QLineEdit(config.hotkey_live)
        self._hk_live.setPlaceholderText("Alt+W")
        form.addRow(self._lbl_hk_live, self._hk_live)

        self._lbl_hk_ocr = QLabel()
        self._hk_ocr = QLineEdit(config.hotkey_ocr_copy)
        self._hk_ocr.setPlaceholderText("Alt+C")
        form.addRow(self._lbl_hk_ocr, self._hk_ocr)

        self._lbl_interval = QLabel()
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(120, 3000)
        self._interval_spin.setSingleStep(50)
        self._interval_spin.setSuffix(" ms")
        self._interval_spin.setValue(config.live_interval_ms)
        form.addRow(self._lbl_interval, self._interval_spin)

        layout.addLayout(form)

        self._flip_cb = QCheckBox()
        self._flip_cb.setChecked(config.smart_auto_flip)
        layout.addWidget(self._flip_cb)

        self._freeze_cb = QCheckBox()
        self._freeze_cb.setChecked(config.freeze_on_snip)
        layout.addWidget(self._freeze_cb)

        self._live_inplace_cb = QCheckBox()
        self._live_inplace_cb.setChecked(config.live_in_place)
        layout.addWidget(self._live_inplace_cb)

        self._auto_copy_cb = QCheckBox()
        self._auto_copy_cb.setChecked(config.auto_copy_translation)
        layout.addWidget(self._auto_copy_cb)

        self._expand_orig_cb = QCheckBox()
        self._expand_orig_cb.setChecked(config.show_original_expanded)
        layout.addWidget(self._expand_orig_cb)

        self._autostart_cb = QCheckBox()
        self._autostart_cb.setChecked(is_autostart_enabled())
        layout.addWidget(self._autostart_cb)

        self._note_lbl = QLabel()
        self._note_lbl.setWordWrap(True)
        self._note_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; padding-top: 2px;")
        layout.addWidget(self._note_lbl)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self._cancel_btn = QPushButton()
        self._cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self._cancel_btn)

        self._save_btn = QPushButton()
        self._save_btn.setObjectName("PrimaryBtn")
        self._save_btn.clicked.connect(self._save)
        btns.addWidget(self._save_btn)
        layout.addLayout(btns)

        self._apply_language(config.target_lang)

    def _on_target_preview(self, _index: int) -> None:
        lang = str(self._target_combo.currentData())
        self._apply_language(lang)

    def _apply_language(self, lang: str) -> None:
        sec = str(self._secondary_combo.currentData() or self._config.secondary_lang)
        pair = f"{language_short_name(lang)} ⇄ {language_short_name(sec)}"
        self.setWindowTitle(t(lang, "settings_title"))
        self._title_lbl.setText(t(lang, "settings_heading"))
        self._lbl_target.setText(t(lang, "lbl_target_lang"))
        self._lbl_secondary.setText(t(lang, "lbl_secondary_lang"))
        self._lbl_source.setText(t(lang, "lbl_source_lang"))
        self._lbl_engine.setText(t(lang, "lbl_ocr_engine"))
        self._lbl_winocr.setText(t(lang, "lbl_winocr_lang"))
        self._lbl_replace_lang.setText(t(lang, "lbl_replace_lang", hk=self._hk_replace.text().strip() or "Alt+T"))
        self._replace_lang_combo.setItemText(0, t(lang, "replace_lang_auto", pair=pair))
        self._lbl_hk_replace.setText(t(lang, "lbl_hk_replace"))
        self._lbl_hk_snip.setText(t(lang, "lbl_hk_snip"))
        self._lbl_hk_inplace.setText(t(lang, "lbl_hk_inplace"))
        self._lbl_hk_live.setText(t(lang, "lbl_hk_live"))
        self._lbl_hk_ocr.setText(t(lang, "lbl_hk_ocr"))
        self._lbl_interval.setText(t(lang, "lbl_live_interval"))

        self._source_combo.setItemText(0, t(lang, "src_auto"))
        self._engine_combo.setItemText(0, t(lang, "eng_auto"))
        self._engine_combo.setItemText(1, t(lang, "eng_rapid"))
        self._engine_combo.setItemText(2, t(lang, "eng_win"))
        self._winocr_combo.setItemText(0, t(lang, "winocr_auto"))
        self._add_lang_btn.setText(t(lang, "btn_add_win_lang"))

        self._flip_cb.setText(t(lang, "cb_auto_flip", pair=pair))
        self._freeze_cb.setText(t(lang, "cb_freeze"))
        self._live_inplace_cb.setText(t(lang, "cb_live_inplace"))
        self._auto_copy_cb.setText(t(lang, "cb_auto_copy"))
        self._expand_orig_cb.setText(t(lang, "cb_expand_orig"))
        self._autostart_cb.setText(t(lang, "cb_autostart"))
        self._note_lbl.setText(t(lang, "settings_note"))
        self._cancel_btn.setText(t(lang, "btn_cancel"))
        self._save_btn.setText(t(lang, "btn_save"))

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
        self._config.replace_target_lang = str(self._replace_lang_combo.currentData())
        self._config.hotkey_replace = self._hk_replace.text().strip() or "Alt+T"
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
