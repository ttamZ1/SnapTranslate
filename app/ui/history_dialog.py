"""Local searchable translation history dialog (auto-localized to target language)."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.history import TranslationHistory
from app.i18n import t
from app.tts import TtsSpeaker
from app.ui.styles import DARK_GLASS_QSS


class HistoryDialog(QDialog):
    def __init__(
        self,
        history: TranslationHistory,
        tts: TtsSpeaker,
        ui_lang: str = "vi",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._ui_lang = ui_lang
        self.setWindowTitle(t(ui_lang, "history_title"))
        self.setStyleSheet(DARK_GLASS_QSS)
        self.resize(560, 520)
        self._history = history
        self._tts = tts

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel(t(ui_lang, "history_heading"))
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        top.addWidget(title)
        top.addStretch(1)

        clear_btn = QPushButton(t(ui_lang, "btn_clear_all"))
        clear_btn.clicked.connect(self._clear_all)
        top.addWidget(clear_btn)
        root.addLayout(top)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText(t(ui_lang, "history_search"))
        self._search_input.textChanged.connect(self._reload)
        root.addWidget(self._search_input)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("background: transparent;")

        self._container = QWidget()
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(8)
        self._scroll.setWidget(self._container)
        root.addWidget(self._scroll, 1)

        self._reload()

    def _clear_all(self) -> None:
        self._history.clear()
        self._reload()

    def _reload(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        entries = self._history.search(self._search_input.text(), limit=80)
        if not entries:
            empty = QLabel(t(self._ui_lang, "history_empty"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #64748B; padding: 36px; font-size: 13px;")
            self._list_layout.addWidget(empty)
            self._list_layout.addStretch(1)
            return

        copy_txt = t(self._ui_lang, "btn_copy")
        speak_tip = t(self._ui_lang, "speak_trans_tip")

        for entry in entries:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #1E293B; border: 1px solid rgba(148,163,184,45); "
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

            self._list_layout.addWidget(card)

        self._list_layout.addStretch(1)
