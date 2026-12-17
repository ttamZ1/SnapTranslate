"""System tray controller orchestrating hotkeys, overlays, OCR, TTS, history, and translation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time

from PIL import Image
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.capture import CaptureRegion, capture_region_image, is_solid_black_frame
from app.chat_parser import format_chat_html, format_chat_plain
from app.config import AppConfig
from app.history import TranslationHistory
from app.hotkeys import GlobalHotkeyManager
from app.ocr import HybridOcrEngine
from app.translator import TranslatorService
from app.tts import TtsSpeaker
from app.ui.history_dialog import HistoryDialog
from app.ui.inplace_overlay import InPlaceOverlay, RenderedBlock
from app.ui.live_frame import LiveTranslateFrame
from app.ui.result_popup import ResultPopup
from app.ui.settings_dialog import SettingsDialog
from app.ui.snip_overlay import SnipOverlay


def build_tray_icon() -> QIcon:
    """Render a crisp vector icon for the Windows System Tray."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(14, 165, 233))
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)

    p.setPen(QColor(255, 255, 255))
    font = QFont("Segoe UI", 26, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "文")
    p.end()
    return QIcon(pix)


class SnapTranslateController(QObject):
    """Coordinates system tray, global hotkeys, snip/in-place overlays, popup, live frame, TTS & history."""

    _snipDone = Signal(int, str, str, str, str, str, int, bool, object, str)
    _inplaceDone = Signal(int, QRect, object, str)
    _ocrCopyDone = Signal(int, str, str)
    _snipNotice = Signal(int, str, str)

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._config = AppConfig.load()
        self._ocr = HybridOcrEngine()
        self._translator = TranslatorService()
        self._history = TranslationHistory()
        self._tts = TtsSpeaker()
        self._hotkeys = GlobalHotkeyManager()
        self._job_seq = 0
        self._snip_mode = "instant"  # "instant" | "inplace" | "live_select" | "ocr_copy"

        self._last_global_rect = QRect()
        self._last_rendered_blocks: list[RenderedBlock] = []
        self._last_full_translated = ""

        self._overlay = SnipOverlay()
        self._overlay.regionSelected.connect(self._on_region_selected)

        self._popup = ResultPopup(
            target_lang=self._config.target_lang,
            expand_original=self._config.show_original_expanded,
        )
        self._popup.targetLanguageChanged.connect(self._on_popup_lang_changed)
        self._popup.retranslateRequested.connect(self._on_retranslate)
        self._popup.promoteToLiveRequested.connect(self._open_live_at_rect)
        self._popup.showInPlaceRequested.connect(self._show_cached_inplace)
        self._popup.speakRequested.connect(self._tts.speak)

        self._inplace = InPlaceOverlay()
        self._inplace.switchToCardRequested.connect(self._popup.show)

        self._live_frame = LiveTranslateFrame(self._config, self._ocr, self._translator)

        self._snipDone.connect(self._handle_snip_done)
        self._inplaceDone.connect(self._handle_inplace_done)
        self._ocrCopyDone.connect(self._handle_ocr_copy_done)
        self._snipNotice.connect(self._handle_snip_notice)

        self._app.installNativeEventFilter(self._hotkeys)
        self._setup_tray()
        self._register_hotkeys()
        self._tray.showMessage(
            "SnapTranslate đã sẵn sàng",
            f"{self._config.hotkey_snip}: Dịch nhanh · {self._config.hotkey_inplace}: Dịch đè tại chỗ · "
            f"{self._config.hotkey_live}: Khung live · {self._config.hotkey_ocr_copy}: OCR Copy",
            QSystemTrayIcon.MessageIcon.Information,
            4000,
        )

        self._ocr.preload_background()

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(build_tray_icon(), self)
        menu = QMenu()

        self._act_snip = QAction("", menu)
        self._act_snip.triggered.connect(self.trigger_instant_snip)
        menu.addAction(self._act_snip)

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

        act_history = QAction("📜 Lịch sử dịch...", menu)
        act_history.triggered.connect(self.open_history)
        menu.addAction(act_history)

        act_settings = QAction("⚙ Cài đặt...", menu)
        act_settings.triggered.connect(self.open_settings)
        menu.addAction(act_settings)

        act_quit = QAction("Thoát SnapTranslate", menu)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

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

        self._act_snip.setText(f"✦ Dịch nhanh dạng thẻ ({self._config.hotkey_snip})")
        self._act_inplace.setText(f"🧩 Dịch đè tại chỗ AR ({self._config.hotkey_inplace})")
        self._act_live.setText(f"▣ Khung dịch trực tiếp ({self._config.hotkey_live})")
        self._act_ocr.setText(f"📋 OCR copy chữ nhanh ({self._config.hotkey_ocr_copy})")
        self._tray.setToolTip(
            f"SnapTranslate — {self._config.hotkey_snip} (Dịch) · "
            f"{self._config.hotkey_inplace} (Dịch đè) · {self._config.hotkey_live} (Live)"
        )

        if changed:
            self._tray.showMessage(
                "Đã tự đổi phím tắt tránh trùng",
                ", ".join(changed),
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.trigger_instant_snip()

    def _begin_snip(self, mode: str, hint: str) -> None:
        self._snip_mode = mode
        self._popup.hide()
        self._inplace.hide()
        self._overlay.start_selection(hint, freeze_immediately=self._config.freeze_on_snip)

    def trigger_instant_snip(self) -> None:
        self._begin_snip("instant", "Kéo để khoanh vùng dịch nhanh")

    def trigger_inplace_snip(self) -> None:
        self._begin_snip("inplace", "Kéo để dịch đè trực tiếp lên chữ gốc")

    def trigger_ocr_copy(self) -> None:
        self._begin_snip("ocr_copy", "Kéo để nhận diện và copy chữ gốc")

    def trigger_live_select(self) -> None:
        if self._live_frame.isVisible():
            self._live_frame.stop_and_hide()
            return
        self._begin_snip("live_select", "Kéo để đặt khung dịch trực tiếp")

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
                self._popup.show_notice("Lỗi vùng chọn", str(exc))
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
                            "Vùng được bảo vệ",
                            "Không đọc được hình ảnh trong vùng chọn (màn hình đen).\n"
                            "Cửa sổ này có thể đang bật bảo vệ chống chụp/quay (DRM/HDCP hoặc Windows Display Affinity).",
                        )
                        return

                    ocr_res = self._ocr.recognize(
                        img, preferred_engine=ocr_pref, winocr_lang=winocr_lang
                    )
                    if not ocr_res.text.strip():
                        self._snipNotice.emit(
                            job_id,
                            "Không thấy chữ",
                            "Không nhận diện được văn bản trong vùng vừa khoanh.\n"
                            "Thử khoanh rộng hơn một chút hoặc bật đóng băng bằng phím Space khi khoanh.",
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
                        chat_msgs, detected_src, _prov = self._translator.translate_chat_messages(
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
                        engine_label = f"Chat ({len(chat_msgs)}) · {ocr_res.engine}"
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
                    elif ocr_res.blocks and len(ocr_res.blocks) <= 18:
                        def tr_block(blk):
                            res = self._translator.translate(
                                blk.text,
                                target_lang=target_lang,
                                source_lang=source_lang,
                                smart_auto_flip=smart_flip,
                                secondary_lang=secondary_lang,
                            )
                            return blk, res

                        with ThreadPoolExecutor(max_workers=min(6, len(ocr_res.blocks))) as pool:
                            block_results = list(pool.map(tr_block, ocr_res.blocks))

                        for blk, tr_b in block_results:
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
                        first_tr = block_results[0][1]
                        detected_src = first_tr.detected_source
                        final_tgt = first_tr.target_lang
                        flipped = first_tr.auto_flipped
                    else:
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
                    self._snipNotice.emit(job_id, "Lỗi xử lý", str(exc))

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
            has_inplace_blocks=bool(blocks),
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
        self._popup.hide()
        self._inplace.show_blocks(global_rect, blocks, full_translated)

    def _show_cached_inplace(self) -> None:
        if self._last_rendered_blocks and not self._last_global_rect.isNull():
            self._inplace.show_blocks(
                self._last_global_rect,
                self._last_rendered_blocks,
                self._last_full_translated,
            )

    def _handle_ocr_copy_done(self, job_id: int, text: str, engine: str) -> None:
        if job_id != self._job_seq:
            return
        QApplication.clipboard().setText(text)
        preview = text[:120] + ("…" if len(text) > 120 else "")
        self._tray.showMessage(
            f"Đã copy chữ ({engine})",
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

    def _on_popup_lang_changed(self, target_lang: str) -> None:
        self._config.target_lang = target_lang
        self._config.save()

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
                    "Dịch lại",
                    elapsed_ms,
                    False,
                    [],
                    "",
                )
            except Exception as exc:
                self._snipNotice.emit(job_id, "Lỗi dịch", str(exc))

        threading.Thread(target=worker, daemon=True, name=f"retrans-{job_id}").start()

    def _open_live_at_rect(self, _region: CaptureRegion, global_rect: QRect) -> None:
        self._live_frame.start_around_rect(global_rect)

    def open_history(self) -> None:
        dlg = HistoryDialog(self._history, self._tts)
        dlg.exec()

    def open_settings(self) -> None:
        dlg = SettingsDialog(
            self._config,
            winocr_langs=self._ocr.available_winocr_languages(),
        )
        dlg.settingsSaved.connect(self._register_hotkeys)
        dlg.exec()

    def quit_app(self) -> None:
        self._tts.stop()
        self._live_frame.stop_and_hide()
        self._inplace.hide()
        self._overlay.hide()
        self._popup.hide()
        self._hotkeys.unregister_all()
        self._translator.close()
        self._tray.hide()
        self._app.quit()
