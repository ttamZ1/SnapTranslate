"""Minimalist Fluent Dark Window for SnapTranslate: Gentle 3-Step Welcome + Clean Home + Tucked Settings/AI/History."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import os
import threading
import time
import webbrowser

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
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.autostart import is_autostart_enabled, set_autostart
from app.config import (
    AI_PROVIDERS_CATALOG,
    AppConfig,
    CURRENCIES_CATALOG,
    SOURCE_LANGUAGES,
    TARGET_LANGUAGES,
    ai_provider_label,
    currency_option_label,
    get_ai_provider,
    language_short_name,
)
from app.glossary import entries_to_text, parse_glossary_text, reset_glossary, save_glossary
from app.history import TranslationHistory
from app.i18n import t
from app.translator import TranslatorService
from app.tts import TtsSpeaker
from app.ui.styles import DARK_GLASS_QSS

_QUICK_LANG_PILLS: list[tuple[str, str]] = [
    ("vi", "Tiếng Việt"),
    ("en", "English"),
    ("zh-CN", "中文 (简体)"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("th", "ไทย"),
]


class _ShortcutRowWidget(QPushButton):
    """Minimalist Raycast-style clickable row: icon + short title on left, crisp keycap on right."""

    def __init__(self, icon_text: str) -> None:
        super().__init__()
        self.setObjectName("ShortcutRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 12, 0)
        row.setSpacing(10)

        self._icon_lbl = QLabel(icon_text)
        self._icon_lbl.setStyleSheet("font-size: 14px; background: transparent; border: none;")
        self._icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self._icon_lbl)

        self._title_lbl = QLabel()
        self._title_lbl.setStyleSheet(
            "font-size: 13px; font-weight: 600; color: #F8FAFC; background: transparent; border: none;"
        )
        self._title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self._title_lbl, 1)

        self._key_lbl = QLabel()
        self._key_lbl.setObjectName("KeyCap")
        self._key_lbl.setFixedHeight(24)
        self._key_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self._key_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_content(self, title: str, hotkey: str) -> None:
        # Clean Qt mnemonic double-ampersands for QLabel display
        self._title_lbl.setText(title.replace("&&", "&"))
        self._key_lbl.setText(hotkey)


class MainWindow(QMainWindow):
    """Ultra-clean control center with gentle 3-step Welcome walkthrough, Minimalist Home, and tucked Settings/AI/History."""

    PAGE_HOME = 0
    PAGE_SETTINGS = 1
    PAGE_HISTORY = 2
    PAGE_ONBOARDING = 3

    snipRequested = Signal()
    inplaceRequested = Signal()
    liveRequested = Signal()
    ocrCopyRequested = Signal()
    replaceRequested = Signal()
    languageChanged = Signal(str)
    hotkeysOrSettingsChanged = Signal()
    _quickResultReady = Signal(str, str, str)
    _aiTestDone = Signal(bool, str, int)
    _modelsLoaded = Signal(object, str)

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
        self.resize(560, 560)
        self.setMinimumSize(500, 490)

        self._stack = QStackedWidget()
        self.setCentralWidget(self._stack)

        self._build_home_page()
        self._build_settings_page()
        self._build_history_page()
        self._build_onboarding_page()

        self._quickResultReady.connect(self._apply_quick_result)
        self._aiTestDone.connect(self._on_ai_test_done)
        self._modelsLoaded.connect(self._on_models_loaded)

        self.apply_language(config.target_lang)
        if not config.onboarding_done:
            self._open_onboarding(step=0)
        else:
            self._stack.setCurrentIndex(self.PAGE_HOME)

    # ------------------------------------------------------------------
    # PAGE 0: MINIMALIST HOME (Low text, high clarity, instant actions)
    # ------------------------------------------------------------------
    def _build_home_page(self) -> None:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        # Compact Header
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        brand = QLabel("✦ SnapTranslate")
        brand.setStyleSheet("font-size: 19px; font-weight: 800; color: #38BDF8;")
        hdr.addWidget(brand)

        self._status_lbl = QLabel()
        self._status_lbl.setStyleSheet("font-size: 11.5px; color: #22C55E; font-weight: 600;")
        hdr.addWidget(self._status_lbl)
        hdr.addStretch(1)

        self._btn_guide = QPushButton("?")
        self._btn_guide.setObjectName("IconBtn")
        self._btn_guide.setFixedSize(32, 32)
        self._btn_guide.clicked.connect(lambda: self._open_onboarding(step=0))
        hdr.addWidget(self._btn_guide)

        self._btn_hist = QPushButton("📜")
        self._btn_hist.setObjectName("IconBtn")
        self._btn_hist.setFixedSize(32, 32)
        self._btn_hist.clicked.connect(self._open_history_page)
        hdr.addWidget(self._btn_hist)

        self._btn_settings = QPushButton("⚙")
        self._btn_settings.setObjectName("IconBtn")
        self._btn_settings.setFixedSize(32, 32)
        self._btn_settings.clicked.connect(lambda: self._open_settings_page(0))
        hdr.addWidget(self._btn_settings)

        root.addLayout(hdr)

        # Single-Row Language Switcher Pill Card (Auto -> Target <-> Secondary)
        lang_card = QFrame()
        lang_card.setObjectName("SectionCard")
        lc = QHBoxLayout(lang_card)
        lc.setContentsMargins(12, 10, 12, 10)
        lc.setSpacing(8)

        self._src_combo = QComboBox()
        for code, name in SOURCE_LANGUAGES:
            self._src_combo.addItem(name, code)
        self._select_data(self._src_combo, self._config.source_lang)
        self._src_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        lc.addWidget(self._src_combo, 1)

        arrow1 = QLabel("→")
        arrow1.setStyleSheet("color: #64748B; font-weight: 700; font-size: 13px; border: none;")
        lc.addWidget(arrow1)

        self._tgt_combo = QComboBox()
        self._tgt_combo.setStyleSheet(
            "QComboBox { border: 1.5px solid rgba(56, 189, 248, 150); font-weight: 600; color: #FFFFFF; }"
        )
        for code, name in TARGET_LANGUAGES:
            self._tgt_combo.addItem(name, code)
        self._select_data(self._tgt_combo, self._config.target_lang)
        self._tgt_combo.currentIndexChanged.connect(self._on_dash_target_changed)
        lc.addWidget(self._tgt_combo, 1)

        arrow2 = QLabel("⇄")
        arrow2.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 13px; border: none;")
        lc.addWidget(arrow2)

        self._sec_combo = QComboBox()
        for code, name in TARGET_LANGUAGES:
            self._sec_combo.addItem(name, code)
        self._select_data(self._sec_combo, self._config.secondary_lang)
        self._sec_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        lc.addWidget(self._sec_combo, 1)

        root.addWidget(lang_card)

        # 5 Clean Shortcut Action Rows
        rows_box = QVBoxLayout()
        rows_box.setSpacing(7)

        self._row_snip = _ShortcutRowWidget("✦")
        self._row_snip.clicked.connect(lambda: self._run_overlay_action(self.snipRequested))
        rows_box.addWidget(self._row_snip)

        self._row_live = _ShortcutRowWidget("▣")
        self._row_live.clicked.connect(lambda: self._run_overlay_action(self.liveRequested))
        rows_box.addWidget(self._row_live)

        self._row_inplace = _ShortcutRowWidget("🧩")
        self._row_inplace.clicked.connect(lambda: self._run_overlay_action(self.inplaceRequested))
        rows_box.addWidget(self._row_inplace)

        self._row_replace = _ShortcutRowWidget("✎")
        self._row_replace.clicked.connect(lambda: self._open_settings_page(1))
        rows_box.addWidget(self._row_replace)

        self._row_ocr = _ShortcutRowWidget("📋")
        self._row_ocr.clicked.connect(lambda: self._run_overlay_action(self.ocrCopyRequested))
        rows_box.addWidget(self._row_ocr)

        root.addLayout(rows_box)

        # Compact 1-Line Quick Translate Strip (expands only when translating)
        q_card = QFrame()
        q_card.setObjectName("SectionCard")
        ql = QVBoxLayout(q_card)
        ql.setContentsMargins(10, 9, 10, 9)
        ql.setSpacing(8)

        q_in_row = QHBoxLayout()
        q_in_row.setSpacing(8)
        self._quick_in = QLineEdit()
        self._quick_in.returnPressed.connect(self._run_quick_translate)
        q_in_row.addWidget(self._quick_in, 1)

        self._quick_go_btn = QPushButton()
        self._quick_go_btn.setObjectName("PrimaryBtn")
        self._quick_go_btn.clicked.connect(self._run_quick_translate)
        q_in_row.addWidget(self._quick_go_btn)
        ql.addLayout(q_in_row)

        self._quick_out_wrap = QWidget()
        self._quick_out_wrap.setVisible(False)
        qow = QVBoxLayout(self._quick_out_wrap)
        qow.setContentsMargins(2, 2, 2, 0)
        qow.setSpacing(5)

        self._quick_out = QLabel()
        self._quick_out.setWordWrap(True)
        self._quick_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._quick_out.setStyleSheet("font-size: 13.5px; color: #F8FAFC; padding: 2px 0;")
        qow.addWidget(self._quick_out)

        q_meta = QHBoxLayout()
        q_meta.setSpacing(6)
        self._quick_badge = QLabel("")
        self._quick_badge.setObjectName("LangBadge")
        q_meta.addWidget(self._quick_badge)
        q_meta.addStretch(1)

        self._quick_speak_btn = QPushButton("🔊")
        self._quick_speak_btn.setObjectName("IconBtn")
        self._quick_speak_btn.clicked.connect(
            lambda: self._tts.speak(self._last_quick_text, self._last_quick_lang)
        )
        q_meta.addWidget(self._quick_speak_btn)

        self._quick_copy_btn = QPushButton()
        self._quick_copy_btn.clicked.connect(self._copy_quick_output)
        q_meta.addWidget(self._quick_copy_btn)
        qow.addLayout(q_meta)

        ql.addWidget(self._quick_out_wrap)
        root.addWidget(q_card)
        root.addStretch(1)

        # Minimal Footer: Active Engine Pill + Short Tray Hint
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self._engine_pill_btn = QPushButton()
        self._engine_pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._engine_pill_btn.clicked.connect(lambda: self._open_settings_page(0))
        footer.addWidget(self._engine_pill_btn)
        footer.addStretch(1)

        self._footer_hint = QLabel()
        self._footer_hint.setStyleSheet("font-size: 11px; color: #64748B;")
        footer.addWidget(self._footer_hint)
        root.addLayout(footer)

        self._stack.addWidget(page)

    # ------------------------------------------------------------------
    # PAGE 1: TUCKED SETTINGS (Tab 0: AI & Glossary | Tab 1: Hotkeys & More)
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> None:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        self._btn_settings_back = QPushButton()
        self._btn_settings_back.clicked.connect(lambda: self._stack.setCurrentIndex(self.PAGE_HOME))
        top.addWidget(self._btn_settings_back)

        self._lbl_settings_hdr = QLabel()
        self._lbl_settings_hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC; padding-left: 6px;")
        top.addWidget(self._lbl_settings_hdr)
        top.addStretch(1)
        root.addLayout(top)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        # ---- Tab 0: Smart AI & Glossary ----
        scroll_ai = QScrollArea()
        scroll_ai.setWidgetResizable(True)
        scroll_ai.setFrameShape(QFrame.Shape.NoFrame)
        scroll_ai.setStyleSheet("QScrollArea, QWidget#ScrollInner { background: transparent; }")
        inner_ai = QWidget()
        inner_ai.setObjectName("ScrollInner")
        ai_lay = QVBoxLayout(inner_ai)
        ai_lay.setContentsMargins(12, 12, 12, 12)
        ai_lay.setSpacing(10)

        # Engine & Tone quick selector card
        mode_card = QFrame()
        mode_card.setObjectName("SectionCard")
        mc = QFormLayout(mode_card)
        mc.setContentsMargins(12, 10, 12, 10)
        mc.setSpacing(8)

        self._lbl_tr_engine = QLabel()
        self._tr_engine_combo = QComboBox()
        for val in ("auto", "ai", "microsoft", "google", "deepl"):
            self._tr_engine_combo.addItem("", val)
        self._select_data(self._tr_engine_combo, self._config.translation_engine)
        self._tr_engine_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        mc.addRow(self._lbl_tr_engine, self._tr_engine_combo)

        self._lbl_tr_style = QLabel()
        self._style_combo = QComboBox()
        for val in ("natural", "formal", "concise", "literal"):
            self._style_combo.addItem("", val)
        self._select_data(self._style_combo, self._config.translation_style)
        self._style_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        mc.addRow(self._lbl_tr_style, self._style_combo)

        self._lbl_currency = QLabel()
        self._currency_combo = QComboBox()
        self._currency_combo.addItem("", "auto")
        self._currency_combo.addItem("", "off")
        for cur in CURRENCIES_CATALOG:
            self._currency_combo.addItem(cur["name_vi"], cur["code"])
        self._select_data(self._currency_combo, self._config.currency_target)
        self._currency_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        mc.addRow(self._lbl_currency, self._currency_combo)

        self._lbl_curr_mode = QLabel()
        self._curr_mode_combo = QComboBox()
        for val in ("smart", "replace", "annotate"):
            self._curr_mode_combo.addItem("", val)
        self._select_data(self._curr_mode_combo, self._config.currency_mode)
        self._curr_mode_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        mc.addRow(self._lbl_curr_mode, self._curr_mode_combo)

        self._lbl_fx_summary = QLabel()
        self._lbl_fx_summary.setStyleSheet("font-size: 11px; color: #7DD3FC;")
        mc.addRow("", self._lbl_fx_summary)
        ai_lay.addWidget(mode_card)

        # AI Setup card
        ai_card = QFrame()
        ai_card.setObjectName("SectionCard")
        ac = QVBoxLayout(ai_card)
        ac.setContentsMargins(12, 11, 12, 11)
        ac.setSpacing(8)

        self._lbl_ai_title = QLabel()
        self._lbl_ai_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #38BDF8;")
        ac.addWidget(self._lbl_ai_title)

        ai_form = QFormLayout()
        ai_form.setSpacing(7)

        self._lbl_ai_provider = QLabel()
        self._ai_provider_combo = QComboBox()
        for p in AI_PROVIDERS_CATALOG:
            self._ai_provider_combo.addItem(str(p["name"]), str(p["id"]))
        self._select_data(self._ai_provider_combo, self._config.ai_provider)
        self._ai_provider_combo.currentIndexChanged.connect(self._on_ai_provider_changed)
        ai_form.addRow(self._lbl_ai_provider, self._ai_provider_combo)

        self._lbl_ai_key = QLabel()
        key_row = QHBoxLayout()
        key_row.setSpacing(5)
        self._ai_key_edit = QLineEdit(self._config.ai_api_key)
        self._ai_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        key_row.addWidget(self._ai_key_edit, 1)

        self._toggle_key_btn = QPushButton()
        self._toggle_key_btn.setCheckable(True)
        self._toggle_key_btn.setFixedWidth(48)
        self._toggle_key_btn.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self._toggle_key_btn)

        self._get_key_btn = QPushButton()
        self._get_key_btn.clicked.connect(self._open_provider_key_url)
        key_row.addWidget(self._get_key_btn)
        ai_form.addRow(self._lbl_ai_key, key_row)

        self._lbl_ai_model = QLabel()
        model_row = QHBoxLayout()
        model_row.setSpacing(5)
        self._ai_model_combo = QComboBox()
        self._ai_model_combo.setEditable(True)
        self._populate_models_for_provider(self._config.ai_provider, self._config.ai_model)
        model_row.addWidget(self._ai_model_combo, 1)

        self._load_models_btn = QPushButton()
        self._load_models_btn.clicked.connect(self._fetch_live_models)
        model_row.addWidget(self._load_models_btn)
        ai_form.addRow(self._lbl_ai_model, model_row)

        self._lbl_ai_url = QLabel()
        self._ai_url_edit = QLineEdit(self._config.ai_base_url)
        self._ai_url_edit.setPlaceholderText("http://localhost:11434/v1")
        ai_form.addRow(self._lbl_ai_url, self._ai_url_edit)
        self._sync_url_visibility()

        ac.addLayout(ai_form)

        self._ai_test_status = QLabel("")
        self._ai_test_status.setWordWrap(True)
        self._ai_test_status.setVisible(False)
        ac.addWidget(self._ai_test_status)

        ai_btns = QHBoxLayout()
        self._test_ai_btn = QPushButton()
        self._test_ai_btn.clicked.connect(self._run_ai_test)
        ai_btns.addWidget(self._test_ai_btn)
        ai_btns.addStretch(1)
        self._save_ai_btn = QPushButton()
        self._save_ai_btn.setObjectName("PrimaryBtn")
        self._save_ai_btn.clicked.connect(self._save_ai_settings)
        ai_btns.addWidget(self._save_ai_btn)
        ac.addLayout(ai_btns)
        ai_lay.addWidget(ai_card)

        # Glossary Card
        gloss_card = QFrame()
        gloss_card.setObjectName("SectionCard")
        gc = QVBoxLayout(gloss_card)
        gc.setContentsMargins(12, 11, 12, 11)
        gc.setSpacing(7)

        self._cb_use_glossary = QCheckBox()
        self._cb_use_glossary.setChecked(self._config.use_glossary)
        self._cb_use_glossary.toggled.connect(self._on_glossary_toggled)
        gc.addWidget(self._cb_use_glossary)

        self._glossary_edit = QTextEdit()
        self._glossary_edit.setObjectName("QuickInput")
        self._glossary_edit.setMinimumHeight(86)
        self._glossary_edit.setMaximumHeight(110)
        self._glossary_edit.setPlainText(entries_to_text(self._translator.get_glossary()))
        gc.addWidget(self._glossary_edit)

        g_btns = QHBoxLayout()
        self._reset_gloss_btn = QPushButton()
        self._reset_gloss_btn.clicked.connect(self._reset_glossary)
        g_btns.addWidget(self._reset_gloss_btn)
        g_btns.addStretch(1)
        self._save_gloss_btn = QPushButton()
        self._save_gloss_btn.setObjectName("PrimaryBtn")
        self._save_gloss_btn.clicked.connect(self._save_glossary)
        g_btns.addWidget(self._save_gloss_btn)
        gc.addLayout(g_btns)
        ai_lay.addWidget(gloss_card)
        ai_lay.addStretch(1)

        scroll_ai.setWidget(inner_ai)
        self._tabs.addTab(scroll_ai, "")

        # ---- Tab 1: Hotkeys & Preferences ----
        scroll_adv = QScrollArea()
        scroll_adv.setWidgetResizable(True)
        scroll_adv.setFrameShape(QFrame.Shape.NoFrame)
        scroll_adv.setStyleSheet("QScrollArea, QWidget#ScrollInner { background: transparent; }")
        inner_adv = QWidget()
        inner_adv.setObjectName("ScrollInner")
        adv_lay = QVBoxLayout(inner_adv)
        adv_lay.setContentsMargins(12, 12, 12, 12)
        adv_lay.setSpacing(10)

        hk_card = QFrame()
        hk_card.setObjectName("SectionCard")
        form = QFormLayout(hk_card)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(7)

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

        self._lbl_rep_lang = QLabel()
        self._rep_combo = QComboBox()
        self._rep_combo.addItem("", "auto_flip")
        for code, name in TARGET_LANGUAGES:
            self._rep_combo.addItem(name, code)
        self._select_data(self._rep_combo, self._config.replace_target_lang)
        self._rep_combo.currentIndexChanged.connect(self._on_instant_setting_changed)
        form.addRow(self._lbl_rep_lang, self._rep_combo)

        self._lbl_eng = QLabel()
        self._eng_combo = QComboBox()
        self._eng_combo.addItem("", "auto")
        self._eng_combo.addItem("", "rapidocr")
        self._eng_combo.addItem("", "winocr")
        self._select_data(self._eng_combo, self._config.ocr_engine)
        form.addRow(self._lbl_eng, self._eng_combo)

        self._lbl_winocr_dash = QLabel()
        win_row = QHBoxLayout()
        win_row.setSpacing(6)
        self._winocr_combo = QComboBox()
        self._winocr_combo.addItem("", "auto")
        for tag in self._winocr_langs:
            self._winocr_combo.addItem(tag, tag)
        self._select_data(self._winocr_combo, self._config.winocr_lang)
        win_row.addWidget(self._winocr_combo, 1)

        self._add_win_btn = QPushButton("+")
        self._add_win_btn.setFixedHeight(28)
        self._add_win_btn.clicked.connect(lambda: os.startfile("ms-settings:regionlanguage"))
        win_row.addWidget(self._add_win_btn)
        form.addRow(self._lbl_winocr_dash, win_row)

        self._lbl_interval = QLabel()
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(120, 3000)
        self._interval_spin.setSingleStep(50)
        self._interval_spin.setSuffix(" ms")
        self._interval_spin.setValue(self._config.live_interval_ms)
        form.addRow(self._lbl_interval, self._interval_spin)
        adv_lay.addWidget(hk_card)

        opts_card = QFrame()
        opts_card.setObjectName("SectionCard")
        ol = QVBoxLayout(opts_card)
        ol.setContentsMargins(12, 10, 12, 10)
        ol.setSpacing(7)

        self._cb_live_ar = QCheckBox()
        self._cb_live_ar.setChecked(self._config.live_in_place)
        self._cb_live_ar.toggled.connect(self._on_instant_setting_changed)
        ol.addWidget(self._cb_live_ar)

        self._cb_flip = QCheckBox()
        self._cb_flip.setChecked(self._config.smart_auto_flip)
        self._cb_flip.toggled.connect(self._on_instant_setting_changed)
        ol.addWidget(self._cb_flip)

        self._cb_autocopy = QCheckBox()
        self._cb_autocopy.setChecked(self._config.auto_copy_translation)
        self._cb_autocopy.toggled.connect(self._on_instant_setting_changed)
        ol.addWidget(self._cb_autocopy)

        self._cb_freeze = QCheckBox()
        self._cb_freeze.setChecked(self._config.freeze_on_snip)
        ol.addWidget(self._cb_freeze)

        self._cb_expand_orig = QCheckBox()
        self._cb_expand_orig.setChecked(self._config.show_original_expanded)
        ol.addWidget(self._cb_expand_orig)

        self._cb_start_min = QCheckBox()
        self._cb_start_min.setChecked(self._config.start_minimized)
        ol.addWidget(self._cb_start_min)

        self._cb_autostart = QCheckBox()
        self._cb_autostart.setChecked(is_autostart_enabled())
        self._cb_autostart.toggled.connect(self._on_autostart_toggled)
        ol.addWidget(self._cb_autostart)
        adv_lay.addWidget(opts_card)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._apply_adv_btn = QPushButton()
        self._apply_adv_btn.setObjectName("PrimaryBtn")
        self._apply_adv_btn.clicked.connect(self._save_advanced)
        btn_row.addWidget(self._apply_adv_btn)
        adv_lay.addLayout(btn_row)
        adv_lay.addStretch(1)

        scroll_adv.setWidget(inner_adv)
        self._tabs.addTab(scroll_adv, "")

        self._stack.addWidget(page)

    # ------------------------------------------------------------------
    # PAGE 2: HISTORY
    # ------------------------------------------------------------------
    def _build_history_page(self) -> None:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        self._btn_hist_back = QPushButton()
        self._btn_hist_back.clicked.connect(lambda: self._stack.setCurrentIndex(self.PAGE_HOME))
        top.addWidget(self._btn_hist_back)

        self._lbl_hist_hdr = QLabel()
        self._lbl_hist_hdr.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC; padding-left: 6px;")
        top.addWidget(self._lbl_hist_hdr)
        top.addStretch(1)

        self._hist_clear_btn = QPushButton()
        self._hist_clear_btn.clicked.connect(self._clear_history)
        top.addWidget(self._hist_clear_btn)
        root.addLayout(top)

        self._hist_search = QLineEdit()
        self._hist_search.textChanged.connect(self.refresh_history)
        root.addWidget(self._hist_search)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea, QWidget#ScrollInner { background: transparent; }")
        self._hist_container = QWidget()
        self._hist_container.setObjectName("ScrollInner")
        self._hist_layout = QVBoxLayout(self._hist_container)
        self._hist_layout.setContentsMargins(0, 0, 4, 0)
        self._hist_layout.setSpacing(8)
        scroll.setWidget(self._hist_container)
        root.addWidget(scroll, 1)

        self._stack.addWidget(page)

    # ------------------------------------------------------------------
    # PAGE 3: GENTLE 3-STEP WELCOME WALKTHROUGH (Language -> Shortcuts -> Ready)
    # ------------------------------------------------------------------
    def _build_onboarding_page(self) -> None:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Top Bar: Brand + Skip
        top = QHBoxLayout()
        brand = QLabel("✦ SnapTranslate")
        brand.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        top.addWidget(brand)
        top.addStretch(1)

        self._ob_skip_btn = QPushButton()
        self._ob_skip_btn.setObjectName("LinkBtn")
        self._ob_skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ob_skip_btn.clicked.connect(self._finish_onboarding)
        top.addWidget(self._ob_skip_btn)
        root.addLayout(top)

        self._ob_stack = QStackedWidget()
        root.addWidget(self._ob_stack, 1)

        # --- Step 1: Pick Main Language ---
        s1 = QWidget()
        s1l = QVBoxLayout(s1)
        s1l.setContentsMargins(4, 14, 4, 4)
        s1l.setSpacing(10)

        self._ob1_title = QLabel()
        self._ob1_title.setStyleSheet("font-size: 21px; font-weight: 800; color: #F8FAFC;")
        self._ob1_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s1l.addWidget(self._ob1_title)

        self._ob1_sub = QLabel()
        self._ob1_sub.setWordWrap(True)
        self._ob1_sub.setStyleSheet("font-size: 13px; color: #94A3B8;")
        self._ob1_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s1l.addWidget(self._ob1_sub)
        s1l.addSpacing(8)

        pill_grid = QGridLayout()
        pill_grid.setSpacing(10)
        self._ob_lang_pills: dict[str, QPushButton] = {}
        for idx, (code, label) in enumerate(_QUICK_LANG_PILLS):
            btn = QPushButton(label)
            btn.setObjectName("LangPill")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=code: self._on_onboarding_lang_pick(c))
            self._ob_lang_pills[code] = btn
            pill_grid.addWidget(btn, idx // 3, idx % 3)
        s1l.addLayout(pill_grid)

        s1l.addSpacing(6)
        self._ob_more_lang_combo = QComboBox()
        self._ob_more_lang_combo.addItem("", "")
        for code, name in TARGET_LANGUAGES:
            self._ob_more_lang_combo.addItem(name, code)
        self._ob_more_lang_combo.currentIndexChanged.connect(self._on_onboarding_combo_pick)
        s1l.addWidget(self._ob_more_lang_combo)
        s1l.addStretch(1)
        self._ob_stack.addWidget(s1)

        # --- Step 2: 5 Effortless Shortcuts ---
        s2 = QWidget()
        s2l = QVBoxLayout(s2)
        s2l.setContentsMargins(4, 10, 4, 4)
        s2l.setSpacing(8)

        self._ob2_title = QLabel()
        self._ob2_title.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC;")
        self._ob2_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s2l.addWidget(self._ob2_title)

        self._ob2_sub = QLabel()
        self._ob2_sub.setStyleSheet("font-size: 12.5px; color: #94A3B8;")
        self._ob2_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s2l.addWidget(self._ob2_sub)
        s2l.addSpacing(6)

        self._ob_hk_rows: list[tuple[QLabel, QLabel]] = []
        card_hk = QFrame()
        card_hk.setObjectName("SectionCard")
        chk = QVBoxLayout(card_hk)
        chk.setContentsMargins(16, 12, 16, 12)
        chk.setSpacing(10)
        for icon in ("✦", "▣", "🧩", "✎", "📋", "❄"):
            r = QHBoxLayout()
            r.setSpacing(10)
            ic = QLabel(icon)
            ic.setStyleSheet("font-size: 14px; border: none;")
            ic.setFixedWidth(22)
            r.addWidget(ic)
            desc = QLabel()
            desc.setStyleSheet("font-size: 13px; color: #F1F5F9; font-weight: 500; border: none;")
            r.addWidget(desc, 1)
            cap = QLabel()
            cap.setObjectName("KeyCap")
            r.addWidget(cap)
            chk.addLayout(r)
            self._ob_hk_rows.append((desc, cap))
        s2l.addWidget(card_hk)
        s2l.addStretch(1)
        self._ob_stack.addWidget(s2)

        # --- Step 3: Ready + Optional Free AI Key ---
        s3 = QWidget()
        s3l = QVBoxLayout(s3)
        s3l.setContentsMargins(4, 18, 4, 4)
        s3l.setSpacing(10)

        done_ic = QLabel("✦")
        done_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        done_ic.setStyleSheet("font-size: 36px; color: #38BDF8;")
        s3l.addWidget(done_ic)

        self._ob3_title = QLabel()
        self._ob3_title.setStyleSheet("font-size: 21px; font-weight: 800; color: #F8FAFC;")
        self._ob3_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s3l.addWidget(self._ob3_title)

        self._ob3_sub = QLabel()
        self._ob3_sub.setWordWrap(True)
        self._ob3_sub.setStyleSheet("font-size: 13px; color: #94A3B8;")
        self._ob3_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s3l.addWidget(self._ob3_sub)
        s3l.addSpacing(10)

        opt_card = QFrame()
        opt_card.setObjectName("SectionCard")
        ol = QHBoxLayout(opt_card)
        ol.setContentsMargins(12, 10, 12, 10)
        ol.setSpacing(8)
        self._ob_opt_key = QLineEdit(self._config.ai_api_key)
        self._ob_opt_key.setEchoMode(QLineEdit.EchoMode.Password)
        ol.addWidget(self._ob_opt_key, 1)
        self._ob_get_key_btn = QPushButton()
        self._ob_get_key_btn.clicked.connect(
            lambda: webbrowser.open(str(get_ai_provider("gemini").get("key_url", "")))
        )
        ol.addWidget(self._ob_get_key_btn)
        s3l.addWidget(opt_card)
        s3l.addStretch(1)
        self._ob_stack.addWidget(s3)

        # Bottom Navigation Bar (Step dots + Back + Next/Start)
        nav = QHBoxLayout()
        nav.setSpacing(8)
        self._ob_dots = QLabel("●  ○  ○")
        self._ob_dots.setStyleSheet("font-size: 13px; color: #38BDF8; letter-spacing: 2px;")
        nav.addWidget(self._ob_dots)
        nav.addStretch(1)

        self._ob_back_btn = QPushButton()
        self._ob_back_btn.clicked.connect(self._on_onboarding_back)
        nav.addWidget(self._ob_back_btn)

        self._ob_next_btn = QPushButton()
        self._ob_next_btn.setObjectName("PrimaryBtn")
        self._ob_next_btn.setMinimumWidth(116)
        self._ob_next_btn.clicked.connect(self._on_onboarding_next)
        nav.addWidget(self._ob_next_btn)
        root.addLayout(nav)

        self._stack.addWidget(page)

    # ------------------------------------------------------------------
    # ONBOARDING NAVIGATION
    # ------------------------------------------------------------------
    def _open_onboarding(self, step: int = 0) -> None:
        self._ob_opt_key.setText(self._config.ai_api_key)
        self._ob_stack.setCurrentIndex(step)
        self._sync_onboarding_nav()
        self._stack.setCurrentIndex(self.PAGE_ONBOARDING)

    def _sync_onboarding_nav(self) -> None:
        idx = self._ob_stack.currentIndex()
        lang = self._config.target_lang
        dots = ["●" if i == idx else "○" for i in range(3)]
        self._ob_dots.setText("  ".join(dots))
        self._ob_back_btn.setVisible(idx > 0)
        self._ob_next_btn.setText(t(lang, "btn_start_now") if idx == 2 else t(lang, "btn_next"))

    def _on_onboarding_lang_pick(self, code: str) -> None:
        for c, btn in self._ob_lang_pills.items():
            btn.blockSignals(True)
            btn.setChecked(c == code)
            btn.blockSignals(False)
        self._commit_target_lang(code)

    def _on_onboarding_combo_pick(self, idx: int) -> None:
        code = str(self._ob_more_lang_combo.itemData(idx) or "")
        if code:
            self._on_onboarding_lang_pick(code)

    def _on_onboarding_back(self) -> None:
        idx = self._ob_stack.currentIndex()
        if idx > 0:
            self._ob_stack.setCurrentIndex(idx - 1)
            self._sync_onboarding_nav()

    def _on_onboarding_next(self) -> None:
        idx = self._ob_stack.currentIndex()
        if idx < 2:
            self._ob_stack.setCurrentIndex(idx + 1)
            self._sync_onboarding_nav()
        else:
            opt_key = self._ob_opt_key.text().strip()
            if opt_key and opt_key != self._config.ai_api_key:
                self._config.ai_provider = "gemini"
                self._config.ai_api_key = opt_key
                self._ai_key_edit.setText(opt_key)
                self._select_data(self._ai_provider_combo, "gemini")
                self._translator.clear_cache()
            self._finish_onboarding()

    def _finish_onboarding(self) -> None:
        self._config.onboarding_done = True
        self._config.save()
        self._update_engine_pill(self._config.target_lang)
        self._stack.setCurrentIndex(self.PAGE_HOME)

    # ------------------------------------------------------------------
    # SUB-PAGE NAVIGATION
    # ------------------------------------------------------------------
    def _open_settings_page(self, tab_idx: int = 0) -> None:
        self._tabs.setCurrentIndex(tab_idx)
        self._stack.setCurrentIndex(self.PAGE_SETTINGS)

    def _open_history_page(self) -> None:
        self.refresh_history()
        self._stack.setCurrentIndex(self.PAGE_HISTORY)

    # ------------------------------------------------------------------
    # SYNC & LANGUAGE UPDATES
    # ------------------------------------------------------------------
    def _update_engine_pill(self, lang: str) -> None:
        eng_name, is_pro = self._translator.active_engine_summary()
        if is_pro:
            self._engine_pill_btn.setText(t(lang, "dash_engine_pill_ai", engine=eng_name))
            self._engine_pill_btn.setStyleSheet(
                "QPushButton { background-color: rgba(16, 185, 129, 38); color: #6EE7B7; "
                "border: 1px solid rgba(16, 185, 129, 115); border-radius: 10px; "
                "padding: 3px 10px; font-size: 11.5px; font-weight: 600; }"
                "QPushButton:hover { background-color: rgba(16, 185, 129, 70); }"
            )
        else:
            self._engine_pill_btn.setText(t(lang, "dash_engine_pill_free", engine=eng_name))
            self._engine_pill_btn.setStyleSheet(
                "QPushButton { background-color: rgba(56, 189, 248, 26); color: #7DD3FC; "
                "border: 1px solid rgba(56, 189, 248, 90); border-radius: 10px; "
                "padding: 3px 10px; font-size: 11.5px; font-weight: 600; }"
                "QPushButton:hover { background-color: rgba(56, 189, 248, 56); }"
            )

    def apply_language(self, lang: str) -> None:
        self._select_data(self._tgt_combo, lang)
        self._update_engine_pill(lang)

        for c, btn in self._ob_lang_pills.items():
            btn.blockSignals(True)
            btn.setChecked(c == lang)
            btn.blockSignals(False)

        # Home page (ultra-minimal)
        self._status_lbl.setText(t(lang, "dash_status_on"))
        self._btn_guide.setToolTip(t(lang, "tip_guide"))
        self._btn_hist.setToolTip(t(lang, "tip_history"))
        self._btn_settings.setToolTip(t(lang, "tip_settings"))

        self._src_combo.setItemText(0, t(lang, "src_auto"))
        self._src_combo.setToolTip(t(lang, "lbl_source_lang"))
        self._tgt_combo.setToolTip(t(lang, "lbl_target_lang"))
        self._sec_combo.setToolTip(t(lang, "lbl_secondary_lang"))

        self._row_snip.set_content(t(lang, "dash_card_snip"), self._config.hotkey_snip)
        self._row_live.set_content(t(lang, "dash_card_live"), self._config.hotkey_live)
        self._row_inplace.set_content(t(lang, "dash_card_inplace"), self._config.hotkey_inplace)
        self._row_replace.set_content(t(lang, "dash_card_replace"), self._config.hotkey_replace)
        self._row_ocr.set_content(t(lang, "dash_card_ocr"), self._config.hotkey_ocr_copy)

        self._quick_in.setPlaceholderText(t(lang, "mini_quick_ph"))
        self._quick_go_btn.setText(t(lang, "dash_quick_btn"))
        self._quick_copy_btn.setText(t(lang, "btn_copy"))
        self._quick_speak_btn.setToolTip(t(lang, "speak_trans_tip"))
        self._footer_hint.setText(t(lang, "mini_footer"))

        # Settings page
        self._btn_settings_back.setText(t(lang, "btn_back"))
        self._lbl_settings_hdr.setText(t(lang, "tip_settings"))
        self._tabs.setTabText(0, t(lang, "tab_ai"))
        self._tabs.setTabText(1, t(lang, "tab_advanced"))

        pair = f"{language_short_name(lang)} ⇄ {language_short_name(self._config.secondary_lang)}"
        self._lbl_tr_engine.setText(t(lang, "lbl_tr_engine"))
        self._lbl_tr_style.setText(t(lang, "lbl_tr_style"))
        self._tr_engine_combo.setItemText(0, t(lang, "tr_eng_auto"))
        self._tr_engine_combo.setItemText(1, t(lang, "tr_eng_ai"))
        self._tr_engine_combo.setItemText(2, t(lang, "tr_eng_ms"))
        self._tr_engine_combo.setItemText(3, t(lang, "tr_eng_google"))
        self._tr_engine_combo.setItemText(4, t(lang, "tr_eng_deepl"))

        self._style_combo.setItemText(0, t(lang, "style_natural"))
        self._style_combo.setItemText(1, t(lang, "style_formal"))
        self._style_combo.setItemText(2, t(lang, "style_concise"))
        self._style_combo.setItemText(3, t(lang, "style_literal"))

        self._lbl_currency.setText(t(lang, "lbl_currency"))
        self._currency_combo.setItemText(0, t(lang, "curr_auto"))
        self._currency_combo.setItemText(1, t(lang, "curr_off"))
        for idx, cur in enumerate(CURRENCIES_CATALOG):
            self._currency_combo.setItemText(idx + 2, currency_option_label(cur["code"], lang))
        self._lbl_curr_mode.setText(t(lang, "lbl_curr_mode"))
        self._curr_mode_combo.setItemText(0, t(lang, "curr_mode_smart"))
        self._curr_mode_combo.setItemText(1, t(lang, "curr_mode_replace"))
        self._curr_mode_combo.setItemText(2, t(lang, "curr_mode_annotate"))
        self._lbl_fx_summary.setText(self._translator.currency.summary_rate_line(lang))

        self._lbl_ai_title.setText(t(lang, "ai_card_title"))
        self._lbl_ai_provider.setText(t(lang, "lbl_ai_provider"))
        for idx, p in enumerate(AI_PROVIDERS_CATALOG):
            self._ai_provider_combo.setItemText(idx, ai_provider_label(str(p["id"]), lang))
        self._lbl_ai_key.setText(t(lang, "lbl_ai_key"))
        self._ai_key_edit.setPlaceholderText(t(lang, "ai_key_ph"))
        self._toggle_key_btn.setText(
            t(lang, "btn_hide_key") if self._toggle_key_btn.isChecked() else t(lang, "btn_show_key")
        )
        self._get_key_btn.setText(t(lang, "btn_get_key"))
        self._lbl_ai_model.setText(t(lang, "lbl_ai_model"))
        self._load_models_btn.setText(t(lang, "btn_load_models"))
        self._lbl_ai_url.setText(t(lang, "lbl_ai_url"))
        self._test_ai_btn.setText(t(lang, "btn_test_ai"))
        self._save_ai_btn.setText(t(lang, "btn_save_ai"))

        self._cb_use_glossary.setText(t(lang, "cb_use_glossary"))
        self._reset_gloss_btn.setText(t(lang, "btn_reset_gloss"))
        self._save_gloss_btn.setText(t(lang, "btn_save_gloss"))

        self._lbl_hk_snip.setText(t(lang, "lbl_hk_snip"))
        self._lbl_hk_replace.setText(t(lang, "lbl_hk_replace"))
        self._lbl_hk_live.setText(t(lang, "lbl_hk_live"))
        self._lbl_hk_inplace.setText(t(lang, "lbl_hk_inplace"))
        self._lbl_hk_ocr.setText(t(lang, "lbl_hk_ocr"))
        self._lbl_rep_lang.setText(t(lang, "lbl_replace_lang", hk=self._config.hotkey_replace))
        self._rep_combo.setItemText(0, t(lang, "replace_lang_auto", pair=pair))
        self._lbl_eng.setText(t(lang, "lbl_ocr_engine"))
        self._lbl_winocr_dash.setText(t(lang, "lbl_winocr_lang"))
        self._eng_combo.setItemText(0, t(lang, "eng_auto"))
        self._eng_combo.setItemText(1, t(lang, "eng_rapid"))
        self._eng_combo.setItemText(2, t(lang, "eng_win"))
        self._winocr_combo.setItemText(0, t(lang, "winocr_auto"))
        self._add_win_btn.setText(t(lang, "btn_add_win_lang"))
        self._add_win_btn.setToolTip(t(lang, "btn_add_win_lang_tip"))
        self._lbl_interval.setText(t(lang, "lbl_live_interval"))

        self._cb_live_ar.setText(t(lang, "cb_live_ar_short"))
        self._cb_flip.setText(t(lang, "cb_flip_short", pair=pair))
        self._cb_autocopy.setText(t(lang, "cb_autocopy_short"))
        self._cb_freeze.setText(t(lang, "cb_freeze"))
        self._cb_expand_orig.setText(t(lang, "cb_expand_orig"))
        self._cb_start_min.setText(t(lang, "cb_start_minimized"))
        self._cb_autostart.setText(t(lang, "cb_autostart_short"))
        self._apply_adv_btn.setText(t(lang, "btn_apply_hotkeys"))

        # History page
        self._btn_hist_back.setText(t(lang, "btn_back"))
        self._lbl_hist_hdr.setText(t(lang, "tab_history"))
        self._hist_search.setPlaceholderText(t(lang, "history_search"))
        self._hist_clear_btn.setText(t(lang, "btn_clear_all"))

        # Onboarding page
        self._ob_skip_btn.setText(t(lang, "btn_skip"))
        self._ob_back_btn.setText(t(lang, "btn_back"))
        self._ob1_title.setText(t(lang, "ob_step1_title"))
        self._ob1_sub.setText(t(lang, "ob_step1_sub"))
        self._ob_more_lang_combo.setItemText(0, t(lang, "ob_other_lang"))
        self._ob2_title.setText(t(lang, "ob_step2_title"))
        self._ob2_sub.setText(t(lang, "ob_step2_sub"))
        ob_items = [
            (t(lang, "dash_card_snip"), self._config.hotkey_snip),
            (t(lang, "dash_card_live"), self._config.hotkey_live),
            (t(lang, "dash_card_inplace"), self._config.hotkey_inplace),
            (t(lang, "dash_card_replace").replace("&&", "&"), self._config.hotkey_replace),
            (t(lang, "dash_card_ocr"), self._config.hotkey_ocr_copy),
            (t(lang, "ob_tip_space"), "Space"),
        ]
        for (desc_lbl, cap_lbl), (title_s, key_s) in zip(self._ob_hk_rows, ob_items):
            desc_lbl.setText(title_s)
            cap_lbl.setText(key_s)

        self._ob3_title.setText(t(lang, "ob_step3_title"))
        self._ob3_sub.setText(t(lang, "ob_step3_sub"))
        self._ob_opt_key.setPlaceholderText(t(lang, "ob_opt_key_ph"))
        self._ob_get_key_btn.setText(t(lang, "btn_get_key"))
        self._sync_onboarding_nav()

        if self._stack.currentIndex() == self.PAGE_HISTORY:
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

    def _on_dash_target_changed(self, _idx: int) -> None:
        code = str(self._tgt_combo.currentData())
        self._commit_target_lang(code)

    def _commit_target_lang(self, code: str) -> None:
        if code == self._config.target_lang:
            return
        self._config.target_lang = code
        self._config.save()
        self.apply_language(code)
        self.languageChanged.emit(code)

    def _on_instant_setting_changed(self, *_args) -> None:
        self._config.source_lang = str(self._src_combo.currentData())
        self._config.secondary_lang = str(self._sec_combo.currentData())
        self._config.translation_engine = str(self._tr_engine_combo.currentData())
        self._config.translation_style = str(self._style_combo.currentData())
        self._config.currency_target = str(self._currency_combo.currentData())
        self._config.currency_mode = str(self._curr_mode_combo.currentData())
        self._config.replace_target_lang = str(self._rep_combo.currentData())
        self._config.live_in_place = self._cb_live_ar.isChecked()
        self._config.smart_auto_flip = self._cb_flip.isChecked()
        self._config.auto_copy_translation = self._cb_autocopy.isChecked()
        self._config.save()
        self._translator.clear_cache()

        pair = f"{language_short_name(self._config.target_lang)} ⇄ {language_short_name(self._config.secondary_lang)}"
        self._cb_flip.setText(t(self._config.target_lang, "cb_flip_short", pair=pair))
        self._rep_combo.setItemText(0, t(self._config.target_lang, "replace_lang_auto", pair=pair))
        self._update_engine_pill(self._config.target_lang)

    def _on_autostart_toggled(self, checked: bool) -> None:
        set_autostart(checked)

    # ------------------------------------------------------------------
    # AI & GLOSSARY ACTIONS
    # ------------------------------------------------------------------
    def _populate_models_for_provider(self, provider_id: str, selected_model: str = "") -> None:
        info = get_ai_provider(provider_id)
        models = list(info.get("models", []))
        self._ai_model_combo.blockSignals(True)
        self._ai_model_combo.clear()
        for m in models:
            self._ai_model_combo.addItem(str(m))
        target = selected_model or str(info.get("default_model", ""))
        idx = self._ai_model_combo.findText(target)
        if idx >= 0:
            self._ai_model_combo.setCurrentIndex(idx)
        else:
            self._ai_model_combo.setEditText(target)
        self._ai_model_combo.blockSignals(False)

    def _sync_url_visibility(self) -> None:
        pid = str(self._ai_provider_combo.currentData() or "gemini")
        info = get_ai_provider(pid)
        show_url = bool(info.get("show_base_url", False))
        self._lbl_ai_url.setVisible(show_url)
        self._ai_url_edit.setVisible(show_url)
        if show_url and not self._ai_url_edit.text().strip():
            self._ai_url_edit.setText(str(info.get("base_url", "")))

    def _on_ai_provider_changed(self, _idx: int) -> None:
        pid = str(self._ai_provider_combo.currentData() or "gemini")
        self._populate_models_for_provider(pid)
        self._sync_url_visibility()

    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self._ai_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        lang = self._config.target_lang
        self._toggle_key_btn.setText(t(lang, "btn_hide_key" if checked else "btn_show_key"))

    def _open_provider_key_url(self) -> None:
        pid = str(self._ai_provider_combo.currentData() or "gemini")
        url = str(get_ai_provider(pid).get("key_url", "")).strip()
        if url:
            webbrowser.open(url)

    def _draft_ai_config(self) -> AppConfig:
        pid = str(self._ai_provider_combo.currentData() or "gemini")
        return replace(
            self._config,
            ai_provider=pid,
            ai_api_key=self._ai_key_edit.text().strip(),
            ai_model=self._ai_model_combo.currentText().strip()
            or str(get_ai_provider(pid).get("default_model", "")),
            ai_base_url=self._ai_url_edit.text().strip(),
        )

    def _fetch_live_models(self) -> None:
        draft = self._draft_ai_config()
        self._load_models_btn.setEnabled(False)

        def worker() -> None:
            try:
                models = self._translator.list_ai_models(draft)
                self._modelsLoaded.emit(models, "")
            except Exception as exc:
                self._modelsLoaded.emit([], str(exc))

        threading.Thread(target=worker, daemon=True, name="ai-list-models").start()

    def _on_models_loaded(self, models: object, err: str) -> None:
        self._load_models_btn.setEnabled(True)
        if err:
            self._ai_test_status.setStyleSheet("font-size: 12px; color: #F87171;")
            self._ai_test_status.setText(t(self._config.target_lang, "ai_test_fail", err=err))
            self._ai_test_status.setVisible(True)
            return
        if isinstance(models, list) and models:
            cur = self._ai_model_combo.currentText().strip()
            self._ai_model_combo.blockSignals(True)
            self._ai_model_combo.clear()
            for m in models:
                self._ai_model_combo.addItem(str(m))
            idx = self._ai_model_combo.findText(cur)
            self._ai_model_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self._ai_model_combo.blockSignals(False)

    def _run_ai_test(self) -> None:
        draft = self._draft_ai_config()
        lang = self._config.target_lang
        self._ai_test_status.setStyleSheet("font-size: 12px; color: #7DD3FC;")
        self._ai_test_status.setText(t(lang, "ai_testing"))
        self._ai_test_status.setVisible(True)
        self._test_ai_btn.setEnabled(False)

        def worker() -> None:
            ok, msg, ms = self._translator.test_ai_connection(draft, target_lang=lang)
            self._aiTestDone.emit(ok, msg, ms)

        threading.Thread(target=worker, daemon=True, name="ai-test").start()

    def _on_ai_test_done(self, ok: bool, msg: str, ms: int) -> None:
        self._test_ai_btn.setEnabled(True)
        lang = self._config.target_lang
        if ok:
            self._ai_test_status.setStyleSheet("font-size: 12px; color: #4ADE80; font-weight: 600;")
            self._ai_test_status.setText(t(lang, "ai_test_ok", ms=ms, sample=msg))
        else:
            self._ai_test_status.setStyleSheet("font-size: 12px; color: #F87171;")
            self._ai_test_status.setText(t(lang, "ai_test_fail", err=msg))
        self._ai_test_status.setVisible(True)

    def _save_ai_settings(self) -> None:
        draft = self._draft_ai_config()
        self._config.ai_provider = draft.ai_provider
        self._config.ai_api_key = draft.ai_api_key
        self._config.ai_model = draft.ai_model
        self._config.ai_base_url = draft.ai_base_url
        if self._config.has_ai_ready() and self._config.translation_engine in ("microsoft", "google"):
            self._config.translation_engine = "auto"
            self._select_data(self._tr_engine_combo, "auto")
        self._config.save()
        self._translator.clear_cache()
        self._update_engine_pill(self._config.target_lang)

        lang = self._config.target_lang
        self._save_ai_btn.setText(t(lang, "saved_ok"))
        QTimer.singleShot(
            1300, lambda: self._save_ai_btn.setText(t(self._config.target_lang, "btn_save_ai"))
        )

    def _on_glossary_toggled(self, checked: bool) -> None:
        self._config.use_glossary = checked
        self._config.save()
        self._translator.clear_cache()

    def _save_glossary(self) -> None:
        entries = parse_glossary_text(self._glossary_edit.toPlainText())
        save_glossary(entries)
        self._translator.reload_glossary()
        self._glossary_edit.setPlainText(entries_to_text(entries))

        lang = self._config.target_lang
        self._save_gloss_btn.setText(t(lang, "saved_ok"))
        QTimer.singleShot(
            1300, lambda: self._save_gloss_btn.setText(t(self._config.target_lang, "btn_save_gloss"))
        )

    def _reset_glossary(self) -> None:
        entries = reset_glossary()
        self._translator.reload_glossary()
        self._glossary_edit.setPlainText(entries_to_text(entries))

    def _save_advanced(self) -> None:
        self._config.hotkey_snip = self._hk_snip.text().strip() or "Alt+X"
        self._config.hotkey_replace = self._hk_replace.text().strip() or "Alt+T"
        self._config.hotkey_live = self._hk_live.text().strip() or "Alt+W"
        self._config.hotkey_inplace = self._hk_inplace.text().strip() or "Alt+Z"
        self._config.hotkey_ocr_copy = self._hk_ocr.text().strip() or "Alt+C"
        self._config.ocr_engine = str(self._eng_combo.currentData())
        self._config.winocr_lang = str(self._winocr_combo.currentData())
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

    # ------------------------------------------------------------------
    # COMPACT QUICK TRANSLATE & HISTORY
    # ------------------------------------------------------------------
    def _run_quick_translate(self) -> None:
        raw = self._quick_in.text().strip()
        if not raw:
            return
        self._quick_out_wrap.setVisible(True)
        self._quick_out.setText(t(self._config.target_lang, "loading_text"))
        tgt = self._config.target_lang
        src = self._config.source_lang
        flip = self._config.smart_auto_flip
        sec = self._config.secondary_lang

        def worker() -> None:
            t0 = time.perf_counter()
            try:
                res = self._translator.translate(
                    raw,
                    target_lang=tgt,
                    source_lang=src,
                    smart_auto_flip=flip,
                    secondary_lang=sec,
                )
                ms = int((time.perf_counter() - t0) * 1000)
                arrow = "⇄" if res.auto_flipped else "→"
                badge = f"{res.detected_source.upper()} {arrow} {res.target_lang.upper()} · {res.provider} · {ms}ms"
                self._last_quick_lang = res.target_lang
                self._history.add(
                    res.detected_source, res.target_lang, raw, res.translated_text, res.provider
                )
                self._quickResultReady.emit(res.translated_text, badge, "")
            except Exception as exc:
                self._quickResultReady.emit("", "", str(exc))

        threading.Thread(target=worker, daemon=True, name="quick-box-tr").start()

    def _apply_quick_result(self, translated: str, badge: str, err: str) -> None:
        self._quick_out_wrap.setVisible(True)
        if err:
            self._quick_out.setText(err)
            return
        self._last_quick_text = translated
        self._quick_out.setText(translated)
        if badge:
            self._quick_badge.setText(badge)

    def _copy_quick_output(self) -> None:
        txt = self._last_quick_text.strip()
        if not txt:
            return
        QApplication.clipboard().setText(txt)
        lang = self._config.target_lang
        self._quick_copy_btn.setText(t(lang, "copied"))
        QTimer.singleShot(1200, lambda: self._quick_copy_btn.setText(t(self._config.target_lang, "btn_copy")))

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

    def show_and_focus(self, section: str | int | None = None) -> None:
        if section == "history" or section == 3:
            self._open_history_page()
        elif section == "settings" or section == 2:
            self._open_settings_page(1)
        elif section == "ai" or section == 1:
            self._open_settings_page(0)
        elif section == "onboarding":
            self._open_onboarding(0)
        elif section == "home" or section == 0:
            self._stack.setCurrentIndex(self.PAGE_HOME)
        elif not self._config.onboarding_done:
            self._open_onboarding(0)
        else:
            self._stack.setCurrentIndex(self.PAGE_HOME)

        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()

    @staticmethod
    def _select_data(combo: QComboBox, value: str) -> None:
        combo.blockSignals(True)
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)
