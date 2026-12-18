"""Main Fluent Dark Dashboard Window for SnapTranslate Windows Desktop."""

from __future__ import annotations

from datetime import datetime
import os
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.autostart import is_autostart_enabled, set_autostart
from app.config import (
    AppConfig,
    SOURCE_LANGUAGES,
    TARGET_LANGUAGES,
    language_short_name,
)
from app.history import TranslationHistory
from app.i18n import t
from app.text_norm import normalize_for_translation
from app.translator import TranslatorService
from app.tts import TtsSpeaker
from app.ui.styles import DARK_GLASS_QSS


class MainWindow(QMainWindow):
    """Primary desktop control center for languages, modes, hotkeys, quick text translate & history."""

    snipRequested = Signal()
    inplaceRequested = Signal()
    liveRequested = Signal()
    ocrCopyRequested = Signal()
    replaceRequested = Signal()
    languageChanged = Signal(str)
    hotkeysOrSettingsChanged = Signal()
    _quickResultReady = Signal(str, str, str)  # (translated, badge, err)

    def __init__(
        self,
        config: AppConfig,
        translator: TranslatorService,
        history: TranslationHistory,
        tts: TtsSpeaker,
        winocr_langs: list[str],
        app_icon: QIcon,
    ) -> None:
        super().__init__()
        self._config = config
        self._translator = translator
        self._history = history
        self._tts = tts
        self._winocr_langs = winocr_langs
        self._last_quick_lang = config.target_lang
        self._last_quick_text = ""

        self.setWindowTitle("SnapTranslate")
        self.setWindowIcon(app_icon)
        self.setStyleSheet(DARK_GLASS_QSS)
        self.resize(820, 700)
        self.setMinimumSize(720, 610)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(12)

        # ---- Top Header Bar ----
        header = QHBoxLayout()
        header.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        brand = QLabel("✦ SnapTranslate")
        brand.setStyleSheet("font-size: 21px; font-weight: 800; color: #38BDF8;")
        title_col.addWidget(brand)

        self._status_lbl = QLabel()
        self._status_lbl.setStyleSheet("font-size: 12px; color: #22C55E; font-weight: 600;")
        title_col.addWidget(self._status_lbl)
        header.addLayout(title_col, 1)

        # Quick primary language switcher right in the header
        self._hdr_lang_combo = QComboBox()
        self._hdr_lang_combo.setMinimumWidth(155)
        for code, name in TARGET_LANGUAGES:
            self._hdr_lang_combo.addItem(name, code)
        self._select_data(self._hdr_lang_combo, config.target_lang)
        self._hdr_lang_combo.currentIndexChanged.connect(self._on_header_lang_changed)
        header.addWidget(self._hdr_lang_combo, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(header)

        # ---- 3 Main Tabs ----
        self._tabs = QTabWidget()
        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs, 1)

        self._build_dashboard_tab()
        self._build_advanced_tab()
        self._build_history_tab()

        # ---- Footer Hint ----
        self._footer_hint = QLabel()
        self._footer_hint.setStyleSheet("font-size: 11.5px; color: #64748B;")
        root.addWidget(self._footer_hint)

        self._quickResultReady.connect(self._apply_quick_result)
        self.apply_language(config.target_lang)

    # ------------------------------------------------------------------
    # TAB 1: DASHBOARD (Quick Actions + Language Controls + Quick Box)
    # ------------------------------------------------------------------
    def _build_dashboard_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        # 1) Quick Action Tiles
        self._lbl_quick_actions = QLabel()
        self._lbl_quick_actions.setStyleSheet("font-size: 13px; font-weight: 700; color: #CBD5E1;")
        lay.addWidget(self._lbl_quick_actions)

        tiles_row = QGridLayout()
        tiles_row.setSpacing(8)

        self._tile_snip = QPushButton()
        self._tile_snip.setObjectName("ActionTile")
        self._tile_snip.setMinimumHeight(58)
        self._tile_snip.clicked.connect(lambda: self._run_overlay_action(self.snipRequested))
        tiles_row.addWidget(self._tile_snip, 0, 0)

        self._tile_live = QPushButton()
        self._tile_live.setObjectName("ActionTile")
        self._tile_live.setMinimumHeight(58)
        self._tile_live.clicked.connect(lambda: self._run_overlay_action(self.liveRequested))
        tiles_row.addWidget(self._tile_live, 0, 1)

        self._tile_inplace = QPushButton()
        self._tile_inplace.setObjectName("ActionTile")
        self._tile_inplace.setMinimumHeight(58)
        self._tile_inplace.clicked.connect(lambda: self._run_overlay_action(self.inplaceRequested))
        tiles_row.addWidget(self._tile_inplace, 0, 2)

        self._tile_replace = QPushButton()
        self._tile_replace.setObjectName("ActionTile")
        self._tile_replace.setMinimumHeight(52)
        self._tile_replace.clicked.connect(lambda: self._tabs.setCurrentIndex(1))
        tiles_row.addWidget(self._tile_replace, 1, 0, 1, 2)

        self._tile_ocr = QPushButton()
        self._tile_ocr.setObjectName("ActionTile")
        self._tile_ocr.setMinimumHeight(52)
        self._tile_ocr.clicked.connect(lambda: self._run_overlay_action(self.ocrCopyRequested))
        tiles_row.addWidget(self._tile_ocr, 1, 2)

        lay.addLayout(tiles_row)

        # 2) Language & Engine Control Card
        lang_card = QFrame()
        lang_card.setObjectName("SectionCard")
        lc = QVBoxLayout(lang_card)
        lc.setContentsMargins(14, 12, 14, 12)
        lc.setSpacing(10)

        self._lbl_lang_section = QLabel()
        self._lbl_lang_section.setStyleSheet("font-size: 13.5px; font-weight: 700; color: #F8FAFC;")
        lc.addWidget(self._lbl_lang_section)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        self._lbl_src = QLabel()
        self._lbl_src.setObjectName("MetaLabel")
        self._src_combo = QComboBox()
        for code, name in SOURCE_LANGUAGES:
            self._src_combo.addItem(name, code)
        self._select_data(self._src_combo, self._config.source_lang)
        self._src_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        grid.addWidget(self._lbl_src, 0, 0)
        grid.addWidget(self._src_combo, 1, 0)

        self._lbl_tgt = QLabel()
        self._lbl_tgt.setObjectName("MetaLabel")
        self._tgt_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._tgt_combo.addItem(name, code)
        self._select_data(self._tgt_combo, self._config.target_lang)
        self._tgt_combo.currentIndexChanged.connect(self._on_dash_target_changed)
        grid.addWidget(self._lbl_tgt, 0, 1)
        grid.addWidget(self._tgt_combo, 1, 1)

        self._lbl_sec = QLabel()
        self._lbl_sec.setObjectName("MetaLabel")
        self._sec_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._sec_combo.addItem(name, code)
        self._select_data(self._sec_combo, self._config.secondary_lang)
        self._sec_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        grid.addWidget(self._lbl_sec, 0, 2)
        grid.addWidget(self._sec_combo, 1, 2)

        self._lbl_rep_lang = QLabel()
        self._lbl_rep_lang.setObjectName("MetaLabel")
        self._rep_combo = QComboBox()
        self._rep_combo.addItem("", "auto_flip")
        for code, name in TARGET_LANGUAGES:
            self._rep_combo.addItem(name, code)
        self._select_data(self._rep_combo, self._config.replace_target_lang)
        self._rep_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        grid.addWidget(self._lbl_rep_lang, 2, 0)
        grid.addWidget(self._rep_combo, 3, 0)

        self._lbl_eng = QLabel()
        self._lbl_eng.setObjectName("MetaLabel")
        self._eng_combo = QComboBox()
        self._eng_combo.addItem("", "auto")
        self._eng_combo.addItem("", "rapidocr")
        self._eng_combo.addItem("", "winocr")
        self._select_data(self._eng_combo, self._config.ocr_engine)
        self._eng_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        grid.addWidget(self._lbl_eng, 2, 1)
        grid.addWidget(self._eng_combo, 3, 1)

        self._lbl_winocr_dash = QLabel()
        self._lbl_winocr_dash.setObjectName("MetaLabel")
        win_row = QHBoxLayout()
        win_row.setSpacing(6)
        self._winocr_combo = QComboBox()
        self._winocr_combo.addItem("", "auto")
        for tag in self._winocr_langs:
            self._winocr_combo.addItem(tag, tag)
        self._select_data(self._winocr_combo, self._config.winocr_lang)
        self._winocr_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        win_row.addWidget(self._winocr_combo, 1)

        self._add_win_btn = QPushButton("+ Thêm")
        self._add_win_btn.setFixedHeight(28)
        self._add_win_btn.setMinimumWidth(68)
        self._add_win_btn.clicked.connect(lambda: os.startfile("ms-settings:regionlanguage"))
        win_row.addWidget(self._add_win_btn)
        grid.addWidget(self._lbl_winocr_dash, 2, 2)
        grid.addLayout(win_row, 3, 2)

        lc.addLayout(grid)
        lc.addSpacing(4)

        # Quick Toggle Checkboxes (2x2)
        toggles = QGridLayout()
        toggles.setHorizontalSpacing(18)
        toggles.setVerticalSpacing(8)

        self._cb_live_ar = QCheckBox()
        self._cb_live_ar.setChecked(self._config.live_in_place)
        self._cb_live_ar.toggled.connect(self._on_instant_setting_changed)
        toggles.addWidget(self._cb_live_ar, 0, 0)

        self._cb_flip = QCheckBox()
        self._cb_flip.setChecked(self._config.smart_auto_flip)
        self._cb_flip.toggled.connect(self._on_instant_setting_changed)
        toggles.addWidget(self._cb_flip, 0, 1)

        self._cb_autocopy = QCheckBox()
        self._cb_autocopy.setChecked(self._config.auto_copy_translation)
        self._cb_autocopy.toggled.connect(self._on_instant_setting_changed)
        toggles.addWidget(self._cb_autocopy, 1, 0)

        self._cb_autostart = QCheckBox()
        self._cb_autostart.setChecked(is_autostart_enabled())
        self._cb_autostart.toggled.connect(self._on_autostart_toggled)
        toggles.addWidget(self._cb_autostart, 1, 1)

        lc.addLayout(toggles)
        lay.addWidget(lang_card)

        # 3) Built-in Quick Text Translator Box
        quick_card = QFrame()
        quick_card.setObjectName("SectionCard")
        qc = QVBoxLayout(quick_card)
        qc.setContentsMargins(14, 10, 14, 12)
        qc.setSpacing(8)

        qhdr = QHBoxLayout()
        self._lbl_quick_box = QLabel()
        self._lbl_quick_box.setStyleSheet("font-size: 13px; font-weight: 700; color: #F8FAFC;")
        qhdr.addWidget(self._lbl_quick_box)
        qhdr.addStretch(1)

        self._quick_badge = QLabel("")
        self._quick_badge.setObjectName("LangBadge")
        self._quick_badge.setVisible(False)
        qhdr.addWidget(self._quick_badge)

        self._quick_speak_btn = QPushButton("🔊")
        self._quick_speak_btn.setObjectName("IconBtn")
        self._quick_speak_btn.clicked.connect(
            lambda: self._tts.speak(self._last_quick_text, self._last_quick_lang)
        )
        qhdr.addWidget(self._quick_speak_btn)

        self._quick_copy_btn = QPushButton()
        self._quick_copy_btn.clicked.connect(self._copy_quick_output)
        qhdr.addWidget(self._quick_copy_btn)

        self._quick_go_btn = QPushButton()
        self._quick_go_btn.setObjectName("PrimaryBtn")
        self._quick_go_btn.clicked.connect(self._run_quick_translate)
        qhdr.addWidget(self._quick_go_btn)
        qc.addLayout(qhdr)

        qboxes = QHBoxLayout()
        qboxes.setSpacing(10)
        self._quick_in = QTextEdit()
        self._quick_in.setObjectName("QuickInput")
        self._quick_in.setMinimumHeight(88)
        self._quick_in.setMaximumHeight(112)
        qboxes.addWidget(self._quick_in, 1)

        self._quick_out = QTextEdit()
        self._quick_out.setObjectName("QuickOutput")
        self._quick_out.setReadOnly(True)
        self._quick_out.setMinimumHeight(88)
        self._quick_out.setMaximumHeight(112)
        qboxes.addWidget(self._quick_out, 1)
        qc.addLayout(qboxes)

        lay.addWidget(quick_card, 1)
        self._tabs.addTab(tab, "")

    # ------------------------------------------------------------------
    # TAB 2: HOTKEYS & ADVANCED SETTINGS
    # ------------------------------------------------------------------
    def _build_advanced_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._lbl_hk_snip = QLabel()
        self._hk_snip = QLineEdit(self._config.hotkey_snip)
        form.addRow(self._lbl_hk_snip, self._hk_snip)

        self._lbl_hk_replace = QLabel()
        self._hk_replace = QLineEdit(self._config.hotkey_replace)
        form.addRow(self._lbl_hk_replace, self._hk_replace)

        self._lbl_hk_live = QLabel()
        self._hk_live = QLineEdit(self._config.hotkey_live)
        form.addRow(self._lbl_hk_live, self._hk_live)

        self._lbl_hk_inplace = QLabel()
        self._hk_inplace = QLineEdit(self._config.hotkey_inplace)
        form.addRow(self._lbl_hk_inplace, self._hk_inplace)

        self._lbl_hk_ocr = QLabel()
        self._hk_ocr = QLineEdit(self._config.hotkey_ocr_copy)
        form.addRow(self._lbl_hk_ocr, self._hk_ocr)

        self._lbl_interval = QLabel()
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(120, 3000)
        self._interval_spin.setSingleStep(50)
        self._interval_spin.setSuffix(" ms")
        self._interval_spin.setValue(self._config.live_interval_ms)
        form.addRow(self._lbl_interval, self._interval_spin)

        lay.addLayout(form)

        self._cb_freeze = QCheckBox()
        self._cb_freeze.setChecked(self._config.freeze_on_snip)
        lay.addWidget(self._cb_freeze)

        self._cb_expand_orig = QCheckBox()
        self._cb_expand_orig.setChecked(self._config.show_original_expanded)
        lay.addWidget(self._cb_expand_orig)

        self._cb_start_min = QCheckBox()
        self._cb_start_min.setChecked(self._config.start_minimized)
        lay.addWidget(self._cb_start_min)

        self._adv_note = QLabel()
        self._adv_note.setWordWrap(True)
        self._adv_note.setStyleSheet("color: #94A3B8; font-size: 11.5px; padding-top: 4px;")
        lay.addWidget(self._adv_note)

        lay.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._apply_adv_btn = QPushButton()
        self._apply_adv_btn.setObjectName("PrimaryBtn")
        self._apply_adv_btn.clicked.connect(self._save_advanced)
        btn_row.addWidget(self._apply_adv_btn)
        lay.addLayout(btn_row)

        self._tabs.addTab(tab, "")

    # ------------------------------------------------------------------
    # TAB 3: EMBEDDED SEARCHABLE HISTORY
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self._hist_search = QLineEdit()
        self._hist_search.textChanged.connect(self.refresh_history)
        top.addWidget(self._hist_search, 1)

        self._hist_clear_btn = QPushButton()
        self._hist_clear_btn.clicked.connect(self._clear_history)
        top.addWidget(self._hist_clear_btn)
        lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        self._hist_container = QWidget()
        self._hist_layout = QVBoxLayout(self._hist_container)
        self._hist_layout.setContentsMargins(0, 0, 4, 0)
        self._hist_layout.setSpacing(8)
        scroll.setWidget(self._hist_container)
        lay.addWidget(scroll, 1)

        self._tabs.addTab(tab, "")

    # ------------------------------------------------------------------
    # SYNC & LANGUAGE UPDATES
    # ------------------------------------------------------------------
    def apply_language(self, lang: str) -> None:
        self._select_data(self._hdr_lang_combo, lang)
        self._select_data(self._tgt_combo, lang)

        self._status_lbl.setText(t(lang, "dash_status_on"))
        self._tabs.setTabText(0, t(lang, "tab_dashboard"))
        self._tabs.setTabText(1, t(lang, "tab_advanced"))
        self._tabs.setTabText(2, t(lang, "tab_history"))

        self._lbl_quick_actions.setText(t(lang, "dash_quick_actions"))
        self._tile_snip.setText(
            f"✦  {t(lang, 'dash_card_snip')}  [{self._config.hotkey_snip}]\n"
            f"    {t(lang, 'dash_card_snip_sub')}"
        )
        self._tile_live.setText(
            f"▣  {t(lang, 'dash_card_live')}  [{self._config.hotkey_live}]\n"
            f"    {t(lang, 'dash_card_live_sub')}"
        )
        self._tile_inplace.setText(
            f"🧩  {t(lang, 'dash_card_inplace')}  [{self._config.hotkey_inplace}]\n"
            f"    {t(lang, 'dash_card_inplace_sub')}"
        )
        self._tile_replace.setText(
            f"✎  {t(lang, 'dash_card_replace')}  [{self._config.hotkey_replace}]  —  "
            f"{t(lang, 'dash_card_replace_sub')}"
        )
        self._tile_ocr.setText(
            f"📋  {t(lang, 'dash_card_ocr')}  [{self._config.hotkey_ocr_copy}]\n"
            f"    {t(lang, 'dash_card_ocr_sub')}"
        )

        pair = f"{language_short_name(lang)} ⇄ {language_short_name(self._config.secondary_lang)}"

        self._lbl_lang_section.setText(t(lang, "dash_lang_section"))
        self._lbl_src.setText(t(lang, "lbl_source_lang"))
        self._lbl_tgt.setText(t(lang, "lbl_target_lang"))
        self._lbl_sec.setText(t(lang, "lbl_secondary_lang"))
        self._lbl_rep_lang.setText(t(lang, "lbl_replace_lang", hk=self._config.hotkey_replace))
        self._lbl_eng.setText(t(lang, "lbl_ocr_engine"))
        self._lbl_winocr_dash.setText(t(lang, "lbl_winocr_lang"))

        self._src_combo.setItemText(0, t(lang, "src_auto"))
        self._rep_combo.setItemText(0, t(lang, "replace_lang_auto", pair=pair))
        self._eng_combo.setItemText(0, t(lang, "eng_auto"))
        self._eng_combo.setItemText(1, t(lang, "eng_rapid"))
        self._eng_combo.setItemText(2, t(lang, "eng_win"))
        self._winocr_combo.setItemText(0, t(lang, "winocr_auto"))
        self._add_win_btn.setText(t(lang, "btn_add_win_lang"))
        self._add_win_btn.setToolTip(t(lang, "btn_add_win_lang_tip"))

        self._cb_live_ar.setText(t(lang, "cb_live_ar_short"))
        self._cb_flip.setText(t(lang, "cb_flip_short", pair=pair))
        self._cb_autocopy.setText(t(lang, "cb_autocopy_short"))
        self._cb_autostart.setText(t(lang, "cb_autostart_short"))

        self._lbl_quick_box.setText(t(lang, "dash_quick_box_title"))
        self._quick_in.setPlaceholderText(t(lang, "dash_quick_input_ph"))
        self._quick_go_btn.setText(t(lang, "dash_quick_btn"))
        self._quick_copy_btn.setText(t(lang, "btn_copy"))
        self._quick_speak_btn.setToolTip(t(lang, "speak_trans_tip"))

        self._lbl_hk_snip.setText(t(lang, "lbl_hk_snip"))
        self._lbl_hk_replace.setText(t(lang, "lbl_hk_replace"))
        self._lbl_hk_live.setText(t(lang, "lbl_hk_live"))
        self._lbl_hk_inplace.setText(t(lang, "lbl_hk_inplace"))
        self._lbl_hk_ocr.setText(t(lang, "lbl_hk_ocr"))
        self._lbl_interval.setText(t(lang, "lbl_live_interval"))
        self._cb_freeze.setText(t(lang, "cb_freeze"))
        self._cb_expand_orig.setText(t(lang, "cb_expand_orig"))
        self._cb_start_min.setText(t(lang, "cb_start_minimized"))
        self._adv_note.setText(t(lang, "settings_note"))
        self._apply_adv_btn.setText(t(lang, "btn_apply_hotkeys"))

        self._hist_search.setPlaceholderText(t(lang, "history_search"))
        self._hist_clear_btn.setText(t(lang, "btn_clear_all"))
        self._footer_hint.setText(t(lang, "dash_minimize_hint"))

        if self._tabs.currentIndex() == 2:
            self.refresh_history()

    def sync_hotkeys_display(self) -> None:
        self._hk_snip.setText(self._config.hotkey_snip)
        self._hk_replace.setText(self._config.hotkey_replace)
        self._hk_live.setText(self._config.hotkey_live)
        self._hk_inplace.setText(self._config.hotkey_inplace)
        self._hk_ocr.setText(self._config.hotkey_ocr_copy)
        self.apply_language(self._config.target_lang)

    def _run_overlay_action(self, sig: Signal) -> None:
        self.hide()
        QTimer.singleShot(110, sig.emit)

    def _on_header_lang_changed(self, _idx: int) -> None:
        code = str(self._hdr_lang_combo.currentData())
        self._commit_target_lang(code)

    def _on_dash_target_changed(self, _idx: int) -> None:
        code = str(self._tgt_combo.currentData())
        self._commit_target_lang(code)

    def _commit_target_lang(self, code: str) -> None:
        if code == self._config.target_lang:
            return
        self._config.target_lang = code
        self._config.save()
        self.languageChanged.emit(code)

    def _on_instant_setting_changed(self, *_args) -> None:
        self._config.source_lang = str(self._src_combo.currentData())
        self._config.secondary_lang = str(self._sec_combo.currentData())
        self._config.replace_target_lang = str(self._rep_combo.currentData())
        self._config.ocr_engine = str(self._eng_combo.currentData())
        self._config.winocr_lang = str(self._winocr_combo.currentData())
        self._config.live_in_place = self._cb_live_ar.isChecked()
        self._config.smart_auto_flip = self._cb_flip.isChecked()
        self._config.auto_copy_translation = self._cb_autocopy.isChecked()
        self._config.save()
        # Refresh dynamic {pair} labels immediately when secondary language changes!
        pair = f"{language_short_name(self._config.target_lang)} ⇄ {language_short_name(self._config.secondary_lang)}"
        self._cb_flip.setText(t(self._config.target_lang, "cb_flip_short", pair=pair))
        self._rep_combo.setItemText(0, t(self._config.target_lang, "replace_lang_auto", pair=pair))

    def _on_autostart_toggled(self, checked: bool) -> None:
        set_autostart(checked)

    def _save_advanced(self) -> None:
        self._config.hotkey_snip = self._hk_snip.text().strip() or "Alt+X"
        self._config.hotkey_replace = self._hk_replace.text().strip() or "Alt+T"
        self._config.hotkey_live = self._hk_live.text().strip() or "Alt+W"
        self._config.hotkey_inplace = self._hk_inplace.text().strip() or "Alt+Z"
        self._config.hotkey_ocr_copy = self._hk_ocr.text().strip() or "Alt+C"
        self._config.live_interval_ms = int(self._interval_spin.value())
        self._config.freeze_on_snip = self._cb_freeze.isChecked()
        self._config.show_original_expanded = self._cb_expand_orig.isChecked()
        self._config.start_minimized = self._cb_start_min.isChecked()
        self._config.save()
        self.hotkeysOrSettingsChanged.emit()

        lang = self._config.target_lang
        self._apply_adv_btn.setText(t(lang, "saved_ok"))
        QTimer.singleShot(
            1300,
            lambda: self._apply_adv_btn.setText(t(self._config.target_lang, "btn_apply_hotkeys")),
        )

    def _run_quick_translate(self) -> None:
        raw = self._quick_in.toPlainText().strip()
        if not raw:
            return
        self._quick_out.setPlainText(t(self._config.target_lang, "loading_text"))
        tgt = self._config.target_lang
        src = self._config.source_lang
        flip = self._config.smart_auto_flip
        sec = self._config.secondary_lang

        def worker() -> None:
            try:
                norm = normalize_for_translation(raw)
                res = self._translator.translate(
                    norm,
                    target_lang=tgt,
                    source_lang=src,
                    smart_auto_flip=flip,
                    secondary_lang=sec,
                )
                arrow = "⇄" if res.auto_flipped else "→"
                badge = f"{res.detected_source.upper()} {arrow} {res.target_lang.upper()}"
                self._last_quick_lang = res.target_lang
                self._history.add(res.detected_source, res.target_lang, raw, res.translated_text, "Quick Box")
                self._quickResultReady.emit(res.translated_text, badge, "")
            except Exception as exc:
                self._quickResultReady.emit("", "", str(exc))

        threading.Thread(target=worker, daemon=True, name="quick-box-tr").start()

    def _apply_quick_result(self, translated: str, badge: str, err: str) -> None:
        if err:
            self._quick_out.setPlainText(err)
            return
        self._last_quick_text = translated
        self._quick_out.setPlainText(translated)
        if badge:
            self._quick_badge.setText(badge)
            self._quick_badge.setVisible(True)

    def _copy_quick_output(self) -> None:
        txt = self._quick_out.toPlainText().strip()
        if not txt:
            return
        QApplication.clipboard().setText(txt)
        lang = self._config.target_lang
        self._quick_copy_btn.setText(t(lang, "copied"))
        QTimer.singleShot(1200, lambda: self._quick_copy_btn.setText(t(self._config.target_lang, "btn_copy")))

    def _on_tab_changed(self, idx: int) -> None:
        if idx == 2:
            self.refresh_history()

    def _clear_history(self) -> None:
        self._history.clear()
        self.refresh_history()

    def refresh_history(self) -> None:
        while self._hist_layout.count():
            item = self._hist_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        lang = self._config.target_lang
        entries = self._history.search(self._hist_search.text(), limit=80)
        if not entries:
            empty = QLabel(t(lang, "history_empty"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #64748B; padding: 36px; font-size: 13px;")
            self._hist_layout.addWidget(empty)
            self._hist_layout.addStretch(1)
            return

        copy_txt = t(lang, "btn_copy")
        speak_tip = t(lang, "speak_trans_tip")

        for entry in entries:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #162238; border: 1px solid rgba(148,163,184,42); "
                "border-radius: 10px; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(6)

            hdr = QHBoxLayout()
            ts = datetime.fromtimestamp(entry.created_at).strftime("%d/%m %H:%M")
            badge = QLabel(f"{entry.source_lang.upper()} → {entry.target_lang.upper()}")
            badge.setObjectName("LangBadge")
            hdr.addWidget(badge)

            meta = QLabel(f"{ts} · {entry.ocr_engine}")
            meta.setObjectName("MetaLabel")
            hdr.addWidget(meta)
            hdr.addStretch(1)

            speak_btn = QPushButton("🔊")
            speak_btn.setObjectName("IconBtn")
            speak_btn.setToolTip(speak_tip)
            speak_btn.clicked.connect(
                lambda _=False, txt=entry.translated_text, l=entry.target_lang: self._tts.speak(txt, l)
            )
            hdr.addWidget(speak_btn)

            copy_btn = QPushButton(copy_txt)
            copy_btn.clicked.connect(
                lambda _=False, txt=entry.translated_text: QApplication.clipboard().setText(txt)
            )
            hdr.addWidget(copy_btn)
            cl.addLayout(hdr)

            trans_lbl = QLabel(entry.translated_text)
            trans_lbl.setWordWrap(True)
            trans_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            trans_lbl.setStyleSheet("font-size: 13px; color: #F8FAFC; border: none;")
            cl.addWidget(trans_lbl)

            orig_lbl = QLabel(entry.original_text)
            orig_lbl.setWordWrap(True)
            orig_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            orig_lbl.setStyleSheet("font-size: 11.5px; color: #94A3B8; border: none;")
            cl.addWidget(orig_lbl)

            self._hist_layout.addWidget(card)

        self._hist_layout.addStretch(1)

    def show_and_focus(self, tab_index: int | None = None) -> None:
        if tab_index is not None:
            self._tabs.setCurrentIndex(tab_index)
        if tab_index == 2 or self._tabs.currentIndex() == 2:
            self.refresh_history()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        # Hide cleanly to System Tray instead of quitting so global hotkeys stay active
        event.ignore()
        self.hide()

    @staticmethod
    def _select_data(combo: QComboBox, value: str) -> None:
        combo.blockSignals(True)
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)
