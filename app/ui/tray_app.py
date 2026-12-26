"""System tray controller orchestrating hotkeys, overlays, OCR, TTS, history, and translation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time

from PIL import Image
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.capture import CaptureRegion, capture_region_image, get_physical_cursor_pos, is_solid_black_frame
from app.chat_parser import format_chat_html, format_chat_plain
from app.config import AppConfig
from app.history import TranslationHistory
from app.hotkeys import GlobalHotkeyManager
from app.i18n import ensure_language_pack_async, t
from app.input_replace import (
    FloatingStatusToast,
    grab_focused_text,
    paste_replacement_text,
    wait_modifiers_released,
)
from app.ocr import HybridOcrEngine
from app.selection_probe import (
    probe_active_selection,
    sample_surround_colors,
    union_phys_rects,
)
from app.text_norm import normalize_for_translation
from app.translator import TranslatorService
from app.tts import TtsSpeaker
from app.ui.history_dialog import HistoryDialog
from app.ui.inplace_overlay import InPlaceOverlay, RenderedBlock
from app.ui.live_frame import LiveTranslateFrame
from app.ui.main_window import MainWindow
from app.ui.result_popup import ResultPopup
from app.ui.settings_dialog import SettingsDialog
from app.ui.snip_overlay import SnipOverlay


def build_tray_icon() -> QIcon:
    """Load the official SnapTranslate app icon (with clean vector fallback)."""
    from pathlib import Path
    from app.config import APP_DIR

    for name in ("snaptranslate.ico", "snaptranslate.png"):
        icon_path = Path(APP_DIR) / "app" / "data" / name
        if icon_path.exists():
            ic = QIcon(str(icon_path))
            if not ic.isNull():
                return ic

    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(14, 165, 233))
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)

    p.setPen(QColor(255, 255, 255))
    font = QFont("Microsoft YaHei UI", 26, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "文")
    p.end()
    return QIcon(pix)


class SnapTranslateController(QObject):
    """Coordinates system tray, global hotkeys, snip/in-place overlays, popup, live frame, TTS & history."""

    _snipDone = Signal(int, str, str, str, str, str, int, bool, object, str)
    _inplaceDone = Signal(int, QRect, object, str)
    _selectionOverlayReady = Signal(QRect, object, str, str, str, str, str, int, bool)
    _liveSnipRequested = Signal()
    _ocrCopyDone = Signal(int, str, str)
    _snipNotice = Signal(int, str, str)
    _toastRequested = Signal(str, bool)
    _localePackReady = Signal(str)

    def __init__(self, app: QApplication, start_minimized: bool = False) -> None:
        super().__init__()
        self._app = app
        self._config = AppConfig.load()
        self._ocr = HybridOcrEngine()
        self._translator = TranslatorService(config=self._config)
        self._history = TranslationHistory()
        self._tts = TtsSpeaker()
        self._hotkeys = GlobalHotkeyManager()
        self._job_seq = 0
        self._snip_mode = "instant"  # "instant" | "inplace" | "live_select" | "ocr_copy"

        self._last_global_rect = QRect()
        self._last_rendered_blocks: list[RenderedBlock] = []
        self._last_raw_blocks = []
        self._last_img_size = (1, 1)
        self._last_full_translated = ""
        self._last_selection_card: dict | None = None
        self._replacing_busy = False
        self._live_probing = False

        self._toast = FloatingStatusToast()
        self._toastRequested.connect(lambda msg, err: self._toast.show_toast(msg, is_error=err))
        self._localePackReady.connect(self._on_locale_pack_ready)

        self._app_icon = build_tray_icon()
        self._app.setWindowIcon(self._app_icon)
        self._main_window = MainWindow(
            config=self._config,
            translator=self._translator,
            history=self._history,
            tts=self._tts,
            winocr_langs=self._ocr.available_winocr_languages(),
            app_icon=self._app_icon,
        )
        self._main_window.snipRequested.connect(self.trigger_instant_snip)
        self._main_window.inplaceRequested.connect(self.trigger_inplace_snip)
        self._main_window.liveRequested.connect(self.trigger_live_select)
        self._main_window.ocrCopyRequested.connect(self.trigger_ocr_copy)
        self._main_window.replaceRequested.connect(self.trigger_input_replace)
        self._main_window.languageChanged.connect(self._on_target_lang_changed)
        self._main_window.hotkeysOrSettingsChanged.connect(self._on_settings_saved)

        self._overlay = SnipOverlay(ui_lang=self._config.target_lang)
        self._overlay.regionSelected.connect(self._on_region_selected)

        self._popup = ResultPopup(
            target_lang=self._config.target_lang,
            expand_original=self._config.show_original_expanded,
        )
        self._popup.targetLanguageChanged.connect(self._on_target_lang_changed)
        self._popup.retranslateRequested.connect(self._on_retranslate)
        self._popup.promoteToLiveRequested.connect(self._open_live_at_rect)
        self._popup.showInPlaceRequested.connect(self._show_cached_inplace)
        self._popup.speakRequested.connect(self._tts.speak)

        self._inplace = InPlaceOverlay(ui_lang=self._config.target_lang)
        self._inplace.switchToCardRequested.connect(self._open_card_from_inplace)

        self._live_frame = LiveTranslateFrame(self._config, self._ocr, self._translator)
        self._live_frame.targetLanguageChanged.connect(self._on_target_lang_changed)

        self._snipDone.connect(self._handle_snip_done)
        self._inplaceDone.connect(self._handle_inplace_done)
        self._selectionOverlayReady.connect(self._handle_selection_overlay_ready)
        self._liveSnipRequested.connect(lambda: self._begin_snip("live_select", "hint_live"))
        self._ocrCopyDone.connect(self._handle_ocr_copy_done)
        self._snipNotice.connect(self._handle_snip_notice)

        self._app.installNativeEventFilter(self._hotkeys)
        self._setup_tray()
        self._register_hotkeys()
        lang = self._config.target_lang
        self._tray.showMessage(
            t(lang, "ready_title"),
            t(
                lang,
                "ready_body",
                snip=self._config.hotkey_snip,
                replace=self._config.hotkey_replace,
                inplace=self._config.hotkey_inplace,
                live=self._config.hotkey_live,
                ocr=self._config.hotkey_ocr_copy,
            ),
            QSystemTrayIcon.MessageIcon.Information,
            4000,
        )

        self._ocr.preload_background()
        self._translator.warmup_background()

        if not start_minimized and not self._config.start_minimized:
            self._main_window.show_and_focus()

    def show_main_window(self, section: str | int | None = None) -> None:
        self._main_window.show_and_focus(section)

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self._app_icon, self)
        menu = QMenu()

        self._act_open_main = QAction("", menu)
        self._act_open_main.triggered.connect(lambda: self.show_main_window(0))
        menu.addAction(self._act_open_main)

        menu.addSeparator()

        self._act_snip = QAction("", menu)
        self._act_snip.triggered.connect(self.trigger_instant_snip)
        menu.addAction(self._act_snip)

        self._act_replace = QAction("", menu)
        self._act_replace.triggered.connect(self.trigger_input_replace)
        menu.addAction(self._act_replace)

        self._act_inplace = QAction("", menu)
        self._act_inplace.triggered.connect(self.trigger_inplace_snip)
        menu.addAction(self._act_inplace)

        self._act_live = QAction("", menu)
        self._act_live.triggered.connect(self.trigger_live_select)
        menu.addAction(self._act_live)

        self._act_ocr = QAction("", menu)
        self._act_ocr.triggered.connect(self.trigger_ocr_copy)
        menu.addAction(self._act_ocr)

        menu.addSeparator()

        self._act_history = QAction("", menu)
        self._act_history.triggered.connect(self.open_history)
        menu.addAction(self._act_history)

        self._act_settings = QAction("", menu)
        self._act_settings.triggered.connect(self.open_settings)
        menu.addAction(self._act_settings)

        self._act_quit = QAction("", menu)
        self._act_quit.triggered.connect(self.quit_app)
        menu.addAction(self._act_quit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _register_with_fallback(
        self, preferred: str, fallbacks: list[str], callback
    ) -> tuple[str, bool, bool]:
        candidates = [preferred] + [c for c in fallbacks if c.upper() != preferred.upper()]
        for idx, combo in enumerate(candidates):
            try:
                _, ok = self._hotkeys.register(combo, callback)
                if ok:
                    return combo, True, idx > 0
            except Exception:
                continue
        return preferred, False, False

    def _register_hotkeys(self) -> None:
        self._hotkeys.unregister_all()
        changed: list[str] = []

        slots = [
            ("hotkey_snip", ["Alt+X", "Ctrl+Alt+Q", "Ctrl+Shift+Q", "F9"], self.trigger_instant_snip),
            ("hotkey_replace", ["Alt+T", "Ctrl+Alt+T", "Ctrl+Shift+T", "F6"], self.trigger_input_replace),
            ("hotkey_inplace", ["Alt+Z", "Ctrl+Alt+Z", "Ctrl+Shift+Z", "F8"], self.trigger_inplace_snip),
            ("hotkey_live", ["Alt+W", "Ctrl+Alt+W", "Ctrl+Shift+W", "F10"], self.trigger_live_select),
            ("hotkey_ocr_copy", ["Alt+C", "Ctrl+Alt+C", "Ctrl+Shift+C", "F7"], self.trigger_ocr_copy),
        ]
        dirty = False
        for attr, fallbacks, cb in slots:
            orig = getattr(self._config, attr)
            combo, ok, fb = self._register_with_fallback(orig, fallbacks, cb)
            if ok and fb:
                setattr(self._config, attr, combo)
                changed.append(f"{orig} → {combo}")
                dirty = True
        if dirty:
            self._config.save()

        self._apply_ui_language()

        if changed:
            self._tray.showMessage(
                t(self._config.target_lang, "hk_changed_title"),
                ", ".join(changed),
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _apply_ui_language(self) -> None:
        """Synchronize the entire application's UI language with the primary target language."""
        lang = self._config.target_lang
        self._act_open_main.setText(t(lang, "tray_open_main"))
        self._act_snip.setText(t(lang, "tray_snip", hk=self._config.hotkey_snip))
        self._act_replace.setText(t(lang, "tray_replace", hk=self._config.hotkey_replace))
        self._act_inplace.setText(t(lang, "tray_inplace", hk=self._config.hotkey_inplace))
        self._act_live.setText(t(lang, "tray_live", hk=self._config.hotkey_live))
        self._act_ocr.setText(t(lang, "tray_ocr", hk=self._config.hotkey_ocr_copy))
        self._act_history.setText(t(lang, "tray_history"))
        self._act_settings.setText(t(lang, "tray_settings"))
        self._act_quit.setText(t(lang, "tray_quit"))
        self._tray.setToolTip(
            t(
                lang,
                "tray_tooltip",
                snip=self._config.hotkey_snip,
                inplace=self._config.hotkey_inplace,
                live=self._config.hotkey_live,
            )
        )
        self._overlay.set_ui_language(lang)
        self._popup.apply_language(lang)
        self._popup.set_target_lang(lang)
        self._inplace.apply_language(lang)
        self._live_frame.apply_language(lang)
        self._main_window.sync_hotkeys_display()
        # If user selected one of the 30+ languages without a bundled pack (e.g. th, id, fr, ar...),
        # auto-generate & cache its full native UI pack in the background and hot-refresh!
        ensure_language_pack_async(lang, self._translator, self._localePackReady.emit)

    def _on_locale_pack_ready(self, ready_lang: str) -> None:
        if ready_lang == self._config.target_lang:
            self._apply_ui_language()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main_window()

    def _begin_snip(self, mode: str, hint_key: str) -> None:
        self._snip_mode = mode
        self._popup.hide()
        self._inplace.hide()
        self._overlay.start_selection(
            t(self._config.target_lang, hint_key),
            freeze_immediately=self._config.freeze_on_snip,
        )

    def trigger_instant_snip(self) -> None:
        self._begin_snip("instant", "hint_instant")

    def trigger_inplace_snip(self) -> None:
        self._begin_snip("inplace", "hint_inplace")

    def trigger_ocr_copy(self) -> None:
        self._begin_snip("ocr_copy", "hint_ocr")

    def trigger_live_select(self) -> None:
        """Smart Alt+W:
        - If Live Frame is open -> close it.
        - If text is currently highlighted (tô đen):
            * Editable field (chat input / Word / Notepad) -> translate & replace selection in place.
            * Read-only surface (webpage / Telegram message / PDF) -> instant AR overlay right over highlight.
        - Otherwise (nothing highlighted) -> open Live Pin Frame selector (with Dịch đè AR).
        """
        if self._live_frame.isVisible():
            self._live_frame.stop_and_hide()
            return
        if self._inplace.isVisible():
            self._inplace.hide()
            return
        if self._live_probing or self._replacing_busy:
            return
        self._live_probing = True

        # Capture exact DPI-matched cursor anchors before entering worker thread
        cursor_qt = QCursor.pos()
        cursor_phys = get_physical_cursor_pos()
        scr = QGuiApplication.screenAt(cursor_qt) or QGuiApplication.primaryScreen()
        dpr = float(scr.devicePixelRatio() or 1.0) if scr else 1.0
        avail = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)

        ui_lang = self._config.target_lang
        source_lang = self._config.source_lang
        secondary_lang = self._config.secondary_lang
        smart_flip = self._config.smart_auto_flip
        replace_mode = self._config.replace_target_lang

        def worker() -> None:
            t0 = time.perf_counter()
            try:
                sel = probe_active_selection()
                if not sel.has_selection or not sel.text.strip():
                    self._liveSnipRequested.emit()
                    return

                if sel.is_editable:
                    # Editable box/document: translate ONLY highlighted span and overwrite directly
                    if replace_mode and replace_mode != "auto_flip":
                        tr = self._translator.translate(
                            sel.text,
                            target_lang=replace_mode,
                            source_lang="auto",
                            smart_auto_flip=False,
                        )
                    else:
                        tr = self._translator.translate(
                            sel.text,
                            target_lang=ui_lang,
                            source_lang="auto",
                            smart_auto_flip=True,
                            secondary_lang=secondary_lang,
                        )
                    translated = tr.translated_text.strip()
                    if not translated:
                        self._toastRequested.emit(t(ui_lang, "err_translate"), True)
                        return

                    if not sel.used_clipboard:
                        wait_modifiers_released()
                    paste_replacement_text(translated, sel.orig_clip)
                    ms = int((time.perf_counter() - t0) * 1000)
                    self._history.add(
                        tr.detected_source, tr.target_lang, sel.text, translated, tr.provider or "Replace"
                    )
                    self._toastRequested.emit(
                        t(
                            ui_lang,
                            "replace_done",
                            src=tr.detected_source.upper(),
                            tgt=tr.target_lang.upper(),
                            ms=ms,
                        ),
                        False,
                    )
                    return

                # Read-only text (browser, Telegram message, PDF, etc.):
                # Translate directly (zero OCR!) and paint AR overlay right on top of highlighted text
                tr = self._translator.translate(
                    sel.text,
                    target_lang=ui_lang,
                    source_lang=source_lang,
                    smart_auto_flip=smart_flip,
                    secondary_lang=secondary_lang,
                )
                translated = tr.translated_text.strip()
                if not translated:
                    self._toastRequested.emit(t(ui_lang, "err_translate"), True)
                    return

                union_p = union_phys_rects(sel.phys_rects)
                if union_p is not None:
                    px, py, pw, ph = union_p
                    bg_rgb, fg_rgb = sample_surround_colors(union_p)
                    lx = int(round(cursor_qt.x() + (px - cursor_phys[0]) / dpr))
                    ly = int(round(cursor_qt.y() + (py - cursor_phys[1]) / dpr))
                    lw = max(84, min(avail.width() - 40, int(round(pw / dpr))))
                    lh = max(24, min(avail.height() - 120, int(round(ph / dpr))))
                    anchor_rect = QRect(lx, ly, lw, lh)
                else:
                    # Fallback for custom apps without UIA TextRange rects (e.g. Qt Telegram bubbles):
                    # sample cleanly above the cursor line and anchor directly over the highlighted phrase
                    bg_rgb, fg_rgb = sample_surround_colors(
                        (cursor_phys[0] - 80, cursor_phys[1] - 34, 160, 18)
                    )
                    est_w = min(460, max(190, len(translated) * 7 + 44))
                    est_lines = max(1, (len(translated) // 48) + 1)
                    est_h = max(30, min(260, est_lines * 24 + 12))
                    lx = max(avail.left() + 10, min(cursor_qt.x() - int(est_w * 0.65), avail.right() - est_w - 10))
                    ly = max(avail.top() + 44, min(cursor_qt.y() - est_h // 2, avail.bottom() - est_h - 10))
                    anchor_rect = QRect(lx, ly, est_w, est_h)

                block = RenderedBlock(
                    rel_x=0.0,
                    rel_y=0.0,
                    rel_w=float(anchor_rect.width()),
                    rel_h=float(anchor_rect.height()),
                    translated=translated,
                    original=sel.text,
                    bg_rgb=bg_rgb,
                    fg_rgb=fg_rgb,
                )
                ms = int((time.perf_counter() - t0) * 1000)
                prov = tr.provider or "Highlight"
                self._history.add(tr.detected_source, tr.target_lang, sel.text, translated, prov)
                self._selectionOverlayReady.emit(
                    anchor_rect,
                    [block],
                    sel.text,
                    translated,
                    tr.detected_source,
                    tr.target_lang,
                    prov,
                    ms,
                    tr.auto_flipped,
                )
            except Exception as exc:
                self._toastRequested.emit(str(exc), True)
            finally:
                self._live_probing = False

        threading.Thread(target=worker, daemon=True, name="alt-w-smart").start()

    def trigger_input_replace(self) -> None:
        """Translate typed/selected text in the active input box and replace it directly in place."""
        if self._replacing_busy:
            return
        self._replacing_busy = True
        ui_lang = self._config.target_lang
        replace_mode = self._config.replace_target_lang
        secondary_lang = self._config.secondary_lang

        def worker() -> None:
            t0 = time.perf_counter()
            try:
                raw_text, orig_clip, _used_all = grab_focused_text()
                if not raw_text.strip():
                    self._toastRequested.emit(t(ui_lang, "replace_empty"), True)
                    return

                if replace_mode and replace_mode != "auto_flip":
                    tr = self._translator.translate(
                        raw_text,
                        target_lang=replace_mode,
                        source_lang="auto",
                        smart_auto_flip=False,
                    )
                else:
                    tr = self._translator.translate(
                        raw_text,
                        target_lang=ui_lang,
                        source_lang="auto",
                        smart_auto_flip=True,
                        secondary_lang=secondary_lang,
                    )

                translated = tr.translated_text.strip()
                if not translated:
                    self._toastRequested.emit(t(ui_lang, "err_translate"), True)
                    return

                paste_replacement_text(translated, orig_clip)
                ms = int((time.perf_counter() - t0) * 1000)
                self._history.add(tr.detected_source, tr.target_lang, raw_text, translated, tr.provider or "Replace")
                self._toastRequested.emit(
                    t(
                        ui_lang,
                        "replace_done",
                        src=tr.detected_source.upper(),
                        tgt=tr.target_lang.upper(),
                        ms=ms,
                    ),
                    False,
                )
            except Exception as exc:
                self._toastRequested.emit(str(exc), True)
            finally:
                self._replacing_busy = False

        threading.Thread(target=worker, daemon=True, name="input-replace").start()

    def _on_region_selected(
        self, region: CaptureRegion, global_rect: QRect, frozen_crop: Image.Image | None
    ) -> None:
        if self._snip_mode == "live_select":
            self._open_live_at_rect(region, global_rect)
            return

        mode = self._snip_mode
        self._job_seq += 1
        job_id = self._job_seq
        self._last_global_rect = global_rect

        cfg = self._config
        target_lang = cfg.target_lang
        secondary_lang = cfg.secondary_lang
        source_lang = cfg.source_lang
        smart_flip = cfg.smart_auto_flip
        ocr_pref = cfg.ocr_engine
        winocr_lang = cfg.winocr_lang

        def start_capture() -> None:
            if job_id != self._job_seq:
                return
            try:
                img = frozen_crop if frozen_crop is not None else capture_region_image(region)
            except Exception as exc:
                self._popup.set_target_lang(target_lang)
                self._popup.show_loading(global_rect, region)
                self._popup.show_notice(t(target_lang, "err_region"), str(exc))
                return

            if mode in ("instant", "inplace"):
                self._popup.set_target_lang(target_lang)
                self._popup.show_loading(global_rect, region)

            def worker() -> None:
                t0 = time.perf_counter()
                try:
                    if is_solid_black_frame(img):
                        self._snipNotice.emit(
                            job_id,
                            t(target_lang, "err_protected_title"),
                            t(target_lang, "err_protected_body"),
                        )
                        return

                    ocr_res = self._ocr.recognize(
                        img, preferred_engine=ocr_pref, winocr_lang=winocr_lang
                    )
                    if not ocr_res.text.strip():
                        self._snipNotice.emit(
                            job_id,
                            t(target_lang, "err_no_text_title"),
                            t(target_lang, "err_no_text_body"),
                        )
                        return

                    if mode == "ocr_copy":
                        self._ocrCopyDone.emit(job_id, ocr_res.text, ocr_res.engine)
                        return

                    # Scale factors to convert physical image block coords -> Qt logical coords
                    sx = global_rect.width() / max(1, img.width)
                    sy = global_rect.height() / max(1, img.height)

                    rich_html = ""
                    original_display = ocr_res.text
                    blocks_to_render: list[RenderedBlock] = []
                    engine_label = ocr_res.engine

                    if ocr_res.is_chat and mode in ("instant", "inplace"):
                        chat_msgs, detected_src, prov = self._translator.translate_chat_messages(
                            ocr_res.chat_messages,
                            target_lang=target_lang,
                            source_lang=source_lang,
                            smart_auto_flip=smart_flip,
                            secondary_lang=secondary_lang,
                        )
                        full_translated = format_chat_plain(chat_msgs, translated=True)
                        original_display = format_chat_plain(chat_msgs, translated=False)
                        rich_html = format_chat_html(chat_msgs, compact=False)
                        final_tgt = target_lang
                        flipped = False
                        engine_label = f"Chat ({len(chat_msgs)}) · {prov}"
                        for msg in chat_msgs:
                            if msg.reply_rect and msg.translated_reply:
                                rx0, ry0, rx1, ry1 = msg.reply_rect
                                blocks_to_render.append(
                                    RenderedBlock(
                                        rel_x=rx0 * sx,
                                        rel_y=ry0 * sy,
                                        rel_w=max(20.0, (rx1 - rx0) * sx),
                                        rel_h=max(14.0, (ry1 - ry0) * sy),
                                        translated=msg.translated_reply,
                                        original=msg.reply_preview,
                                        bg_rgb=msg.body_bg_rgb,
                                        fg_rgb=msg.body_fg_rgb,
                                    )
                                )
                            if msg.body_rect and msg.translated_body:
                                bx0, by0, bx1, by1 = msg.body_rect
                                blocks_to_render.append(
                                    RenderedBlock(
                                        rel_x=bx0 * sx,
                                        rel_y=by0 * sy,
                                        rel_w=max(24.0, (bx1 - bx0) * sx),
                                        rel_h=max(16.0, (by1 - by0) * sy),
                                        translated=msg.translated_body,
                                        original=msg.body,
                                        bg_rgb=msg.body_bg_rgb,
                                        fg_rgb=msg.body_fg_rgb,
                                    )
                                )
                    elif mode == "inplace" and ocr_res.blocks and len(ocr_res.blocks) <= 18:
                        tr_list = self._translator.translate_batch(
                            [blk.text for blk in ocr_res.blocks],
                            target_lang=target_lang,
                            source_lang=source_lang,
                            smart_auto_flip=smart_flip,
                            secondary_lang=secondary_lang,
                        )
                        for blk, tr_b in zip(ocr_res.blocks, tr_list):
                            blocks_to_render.append(
                                RenderedBlock(
                                    rel_x=blk.x * sx,
                                    rel_y=blk.y * sy,
                                    rel_w=blk.width * sx,
                                    rel_h=blk.height * sy,
                                    translated=tr_b.translated_text,
                                    original=blk.text,
                                    bg_rgb=blk.bg_rgb,
                                    fg_rgb=blk.fg_rgb,
                                )
                            )
                        full_translated = "\n".join(b.translated for b in blocks_to_render)
                        first_tr = tr_list[0]
                        detected_src = first_tr.detected_source
                        final_tgt = first_tr.target_lang
                        flipped = first_tr.auto_flipped
                        engine_label = first_tr.provider or engine_label
                    else:
                        # Card Popup (Alt+X): ALWAYS translate the full merged text cohesively in 1 request
                        # so sentences keep full grammar & context instead of fragmenting per-box!
                        tr = self._translator.translate(
                            ocr_res.text,
                            target_lang=target_lang,
                            source_lang=source_lang,
                            smart_auto_flip=smart_flip,
                            secondary_lang=secondary_lang,
                        )
                        full_translated = tr.translated_text
                        detected_src = tr.detected_source
                        final_tgt = tr.target_lang
                        flipped = tr.auto_flipped
                        engine_label = tr.provider or engine_label
                        self._last_raw_blocks = list(ocr_res.blocks)
                        self._last_img_size = (max(1, img.width), max(1, img.height))
                        if len(ocr_res.blocks) == 1:
                            b0 = ocr_res.blocks[0]
                            blocks_to_render.append(
                                RenderedBlock(
                                    rel_x=b0.x * sx,
                                    rel_y=b0.y * sy,
                                    rel_w=b0.width * sx,
                                    rel_h=b0.height * sy,
                                    translated=full_translated,
                                    original=b0.text,
                                    bg_rgb=b0.bg_rgb,
                                    fg_rgb=b0.fg_rgb,
                                )
                            )

                    elapsed_ms = int((time.perf_counter() - t0) * 1000)
                    self._history.add(
                        detected_src, final_tgt, original_display, full_translated, engine_label
                    )

                    self._snipDone.emit(
                        job_id,
                        original_display,
                        full_translated,
                        detected_src,
                        final_tgt,
                        engine_label,
                        elapsed_ms,
                        flipped,
                        blocks_to_render,
                        rich_html,
                    )
                    if mode == "inplace" and blocks_to_render:
                        self._inplaceDone.emit(job_id, global_rect, blocks_to_render, full_translated)
                except Exception as exc:
                    self._snipNotice.emit(job_id, t(target_lang, "err_process"), str(exc))

            threading.Thread(target=worker, daemon=True, name=f"snip-{job_id}").start()

        delay = 0 if frozen_crop is not None else 45
        QTimer.singleShot(delay, start_capture)

    def _handle_snip_done(
        self,
        job_id: int,
        original: str,
        translated: str,
        detected_src: str,
        target_lang: str,
        ocr_engine: str,
        elapsed_ms: int,
        auto_flipped: bool,
        blocks: list[RenderedBlock],
        rich_html: str,
    ) -> None:
        if job_id != self._job_seq:
            return
        self._last_selection_card = None
        self._last_rendered_blocks = blocks
        self._last_full_translated = translated
        self._popup.show_result(
            original_text=original,
            translated_text=translated,
            detected_source=detected_src,
            target_lang=target_lang,
            ocr_engine=ocr_engine,
            elapsed_ms=elapsed_ms,
            auto_copy=self._config.auto_copy_translation,
            auto_flipped=auto_flipped,
            has_inplace_blocks=bool(blocks or self._last_raw_blocks),
            rich_html=rich_html,
        )

    def _handle_inplace_done(
        self,
        job_id: int,
        global_rect: QRect,
        blocks: list[RenderedBlock],
        full_translated: str,
    ) -> None:
        if job_id != self._job_seq:
            return
        self._last_selection_card = None
        self._popup.hide()
        self._inplace.show_blocks(global_rect, blocks, full_translated)

    def _handle_selection_overlay_ready(
        self,
        anchor_rect: QRect,
        blocks: list[RenderedBlock],
        original: str,
        translated: str,
        detected_src: str,
        target_lang: str,
        provider: str,
        elapsed_ms: int,
        auto_flipped: bool,
    ) -> None:
        self._popup.hide()
        self._last_global_rect = anchor_rect
        self._last_rendered_blocks = blocks
        self._last_full_translated = translated
        self._last_selection_card = {
            "anchor_rect": anchor_rect,
            "original": original,
            "translated": translated,
            "detected_src": detected_src,
            "target_lang": target_lang,
            "provider": provider,
            "elapsed_ms": elapsed_ms,
            "auto_flipped": auto_flipped,
        }
        if self._config.auto_copy_translation and translated:
            QApplication.clipboard().setText(translated)
        self._inplace.show_blocks(anchor_rect, blocks, translated)

    def _open_card_from_inplace(self) -> None:
        card = self._last_selection_card
        if card is not None:
            self._popup.set_target_lang(card["target_lang"])
            self._popup.show_loading(card["anchor_rect"], CaptureRegion(0, 0, 10, 10))
            self._popup.show_result(
                original_text=card["original"],
                translated_text=card["translated"],
                detected_source=card["detected_src"],
                target_lang=card["target_lang"],
                ocr_engine=card["provider"],
                elapsed_ms=card["elapsed_ms"],
                auto_copy=False,
                auto_flipped=card["auto_flipped"],
                has_inplace_blocks=True,
                rich_html="",
            )
            return
        self._popup.show()

    def _show_cached_inplace(self) -> None:
        if self._last_rendered_blocks and not self._last_global_rect.isNull():
            self._inplace.show_blocks(
                self._last_global_rect,
                self._last_rendered_blocks,
                self._last_full_translated,
            )
            return
        if not self._last_raw_blocks or self._last_global_rect.isNull():
            return
        # Lazily translate multi-block raw OCR blocks in 1 batch when user clicks In-Place on Card
        job_id = self._job_seq
        rect = QRect(self._last_global_rect)
        raw_blocks = list(self._last_raw_blocks)
        img_w, img_h = self._last_img_size
        target_lang = self._config.target_lang
        source_lang = self._config.source_lang
        smart_flip = self._config.smart_auto_flip
        secondary_lang = self._config.secondary_lang

        def worker() -> None:
            try:
                sx = rect.width() / max(1, img_w)
                sy = rect.height() / max(1, img_h)
                tr_list = self._translator.translate_batch(
                    [b.text for b in raw_blocks[:18]],
                    target_lang=target_lang,
                    source_lang=source_lang,
                    smart_auto_flip=smart_flip,
                    secondary_lang=secondary_lang,
                )
                rendered = [
                    RenderedBlock(
                        rel_x=b.x * sx,
                        rel_y=b.y * sy,
                        rel_w=b.width * sx,
                        rel_h=b.height * sy,
                        translated=tr_b.translated_text,
                        original=b.text,
                        bg_rgb=b.bg_rgb,
                        fg_rgb=b.fg_rgb,
                    )
                    for b, tr_b in zip(raw_blocks[:18], tr_list)
                ]
                self._last_rendered_blocks = rendered
                self._inplaceDone.emit(job_id, rect, rendered, "\n".join(r.translated for r in rendered))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True, name="lazy-inplace").start()

    def _handle_ocr_copy_done(self, job_id: int, text: str, engine: str) -> None:
        if job_id != self._job_seq:
            return
        QApplication.clipboard().setText(text)
        preview = text[:120] + ("…" if len(text) > 120 else "")
        self._tray.showMessage(
            t(self._config.target_lang, "ocr_copied_title", engine=engine),
            preview,
            QSystemTrayIcon.MessageIcon.Information,
            2800,
        )

    def _handle_snip_notice(self, job_id: int, title: str, msg: str) -> None:
        if job_id != self._job_seq:
            return
        if not self._popup.isVisible():
            self._tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Warning, 3500)
            return
        self._popup.show_notice(title, msg)

    def _on_target_lang_changed(self, target_lang: str) -> None:
        self._config.target_lang = target_lang
        self._config.save()
        self._apply_ui_language()

    def _on_retranslate(self, original_text: str, target_lang: str) -> None:
        self._job_seq += 1
        job_id = self._job_seq
        source_lang = self._config.source_lang

        def worker() -> None:
            t0 = time.perf_counter()
            try:
                tr = self._translator.translate(
                    original_text,
                    target_lang=target_lang,
                    source_lang=source_lang,
                )
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                self._snipDone.emit(
                    job_id,
                    original_text,
                    tr.translated_text,
                    tr.detected_source,
                    tr.target_lang,
                    t(target_lang, "retranslate_tag"),
                    elapsed_ms,
                    False,
                    [],
                    "",
                )
            except Exception as exc:
                self._snipNotice.emit(job_id, t(target_lang, "err_translate"), str(exc))

        threading.Thread(target=worker, daemon=True, name=f"retrans-{job_id}").start()

    def _open_live_at_rect(self, _region: CaptureRegion, global_rect: QRect) -> None:
        self._live_frame.start_around_rect(global_rect)

    def open_history(self) -> None:
        self.show_main_window("history")

    def open_settings(self) -> None:
        self.show_main_window("ai")

    def _on_settings_saved(self) -> None:
        self._translator.clear_cache()
        self._register_hotkeys()
        self._apply_ui_language()

    def quit_app(self) -> None:
        self._tts.stop()
        self._toast.hide()
        self._main_window.hide()
        self._live_frame.stop_and_hide()
        self._inplace.hide()
        self._overlay.hide()
        self._popup.hide()
        self._hotkeys.unregister_all()
        self._translator.close()
        self._tray.hide()
        self._app.quit()
