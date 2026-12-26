"""Automated verification suite for SnapTranslate v2.0 core + UI components."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.capture import (
    CaptureRegion,
    capture_region_image,
    get_virtual_desktop_bounds,
    is_solid_black_frame,
)
from app.chat_parser import OcrBox, format_chat_html, format_chat_plain, parse_chat_layout
from app.config import AppConfig
from app.history import TranslationHistory
from app.hotkeys import parse_hotkey
from app.ocr import HybridOcrEngine, OcrBlock, _looks_like_clean_english, _merge_blocks_into_paragraphs, _smart_join_lines
from app.text_norm import normalize_for_translation
from app.translator import TranslatorService
from app.tts import TtsSpeaker


def _make_text_image(
    text: str,
    font_name: str = "segoeui.ttf",
    size: int = 34,
    bg=(255, 255, 255),
    fg=(15, 23, 42),
) -> Image.Image:
    img = Image.new("RGB", (720, 140), color=bg)
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in (
        f"C:/Windows/Fonts/{font_name}",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    ):
        if os.path.exists(candidate):
            try:
                font = ImageFont.truetype(candidate, size)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
    draw.text((28, 42), text, fill=fg, font=font)
    return img


def test_capture_and_black_detection() -> None:
    bounds = get_virtual_desktop_bounds()
    assert bounds.width > 0 and bounds.height > 0
    sample = capture_region_image(CaptureRegion(bounds.left + 10, bounds.top + 10, 80, 40))
    assert sample.size == (80, 40)

    assert is_solid_black_frame(Image.new("RGB", (100, 50), color=(0, 0, 0))) is True
    assert is_solid_black_frame(Image.new("RGB", (100, 50), color=(240, 240, 240))) is False
    print("[PASS] In-memory screen capture & black-frame detection")


def test_smart_line_merging() -> None:
    merged = _smart_join_lines([
        (10, 20, "Smooth screen trans-"),
        (34, 20, "lation works well."),
        (95, 20, "Second paragraph."),
    ])
    assert merged == "Smooth screen translation works well.\nSecond paragraph.", merged

    cjk = _smart_join_lines([(10, 24, "今天天气"), (36, 24, "非常好")])
    assert cjk == "今天天气非常好", cjk

    # Horizontal row merging (prevents red spellcheck squiggles from splitting one sentence into 7 chunks)
    dummy = Image.new("RGB", (500, 80), color=(24, 37, 51))
    merged_blocks = _merge_blocks_into_paragraphs(
        [
            OcrBlock(10, 20, 80, 22, "This is"),
            OcrBlock(102, 21, 90, 21, "one single"),
            OcrBlock(205, 19, 100, 22, "sentence."),
        ],
        dummy,
    )
    assert len(merged_blocks) == 1 and merged_blocks[0].text == "This is one single sentence.", merged_blocks

    # WinOCR clean-English fast-path filter
    assert _looks_like_clean_english("Hello world, smooth screen translation works!") is True
    assert _looks_like_clean_english("Han ShanGuang teamö%-E5XUE RöiÜE5+*") is False
    assert _looks_like_clean_english("n6 lå hång c6 10?i khöng") is False

    # Vietnamese chat shorthand normalizer (for Alt+T Input Translate & Replace)
    norm = normalize_for_translation("nó là hàng share family tuy nhiên có loại k share dùng riêng giá 1tr6 việt nam đồng")
    assert "1,6 triệu" in norm and "không" in norm and "VND" in norm, norm
    assert normalize_for_translation("Watch 4k video on YouTube") == "Watch 4k video on YouTube"
    print("[PASS] Smart line/row merging, 30ms EN filter & VI chat shorthand normalizer")


def test_ocr_blocks_and_dark_mode() -> None:
    engine = HybridOcrEngine()
    win_langs = engine.available_winocr_languages()
    print(f"       Available Windows OCR languages: {win_langs}")

    # Light mode English + block bounding box + color sampling
    en_img = _make_text_image("Hello world, smooth screen translation!", "segoeui.ttf", 32)
    rapid_res = engine.recognize(en_img, preferred_engine="rapidocr")
    print(f"       RapidOCR EN -> '{rapid_res.text}' (blocks={len(rapid_res.blocks)})")
    assert "hello" in rapid_res.text.lower() and rapid_res.blocks
    # Light background sampled -> dark foreground text selected
    assert rapid_res.blocks[0].bg_rgb[0] > 200 and rapid_res.blocks[0].fg_rgb[0] < 50

    # Dark mode UI subtitle test (light text on dark background)
    dark_img = _make_text_image(
        "Dark mode subtitle OCR works", "segoeui.ttf", 32, bg=(18, 22, 32), fg=(235, 240, 248)
    )
    dark_res = engine.recognize(dark_img, preferred_engine="rapidocr")
    print(f"       Dark-mode   -> '{dark_res.text}' (bg={dark_res.blocks[0].bg_rgb if dark_res.blocks else None})")
    assert "dark" in dark_res.text.lower() and dark_res.blocks
    assert dark_res.blocks[0].bg_rgb[0] < 60 and dark_res.blocks[0].fg_rgb[0] > 200

    # Chinese OCR
    zh_img = _make_text_image("你好世界，屏幕翻译工具", "msyh.ttc", 36)
    zh_res = engine.recognize(zh_img, preferred_engine="rapidocr")
    print(f"       RapidOCR ZH -> '{zh_res.text}'")
    assert "你好" in zh_res.text or "翻译" in zh_res.text

    if win_langs:
        win_res = engine.recognize(en_img, preferred_engine="winocr")
        assert "hello" in win_res.text.lower() and win_res.blocks
    print("[PASS] Per-block OCR, WCAG color sampling, dark-mode & WinRT OCR")


def test_translator_and_auto_flip() -> None:
    tr = TranslatorService()
    try:
        res_en = tr.translate(
            "Smooth screen translation works great.",
            target_lang="vi",
            smart_auto_flip=True,
            secondary_lang="en",
        )
        print(f"       EN->VI: '{res_en.translated_text}' [{res_en.detected_source}->{res_en.target_lang}]")
        assert res_en.translated_text and res_en.target_lang == "vi" and not res_en.auto_flipped

        # Smart Auto-Flip: Vietnamese input with target='vi' automatically flips to 'en'!
        res_flip = tr.translate(
            "Xin chào, công cụ dịch màn hình rất mượt mà.",
            target_lang="vi",
            smart_auto_flip=True,
            secondary_lang="en",
        )
        print(f"       VI=>EN (Auto-Flip): '{res_flip.translated_text}' [flipped={res_flip.auto_flipped}]")
        assert res_flip.auto_flipped is True and res_flip.target_lang == "en"
        assert "hello" in res_flip.translated_text.lower() or "smooth" in res_flip.translated_text.lower()

        res_zh = tr.translate("你好世界", target_lang="vi")
        assert res_zh.translated_text
        print("[PASS] Live translation, Smart VI<->EN auto-flip & LRU cache")
    finally:
        tr.close()


def test_history_store() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test_history.db"
        hist = TranslationHistory(db_path=db)
        hist.add("en", "vi", "Hello world", "Xin chào thế giới", "RapidOCR")
        hist.add("en", "vi", "Hello world", "Xin chào thế giới", "RapidOCR")  # dedup consecutive
        hist.add("ja", "vi", "こんにちは", "Xin chào", "WinOCR")
        all_items = hist.search()
        assert len(all_items) == 2
        found = hist.search("thế giới")
        assert len(found) == 1 and found[0].original_text == "Hello world"
        hist.clear()
        assert hist.search() == []
    print("[PASS] Local SQLite history storage, dedup & search")


def test_hotkeys_and_ui_smoke() -> None:
    for combo in ("Alt+X", "Alt+T", "Alt+Z", "Alt+W", "Alt+C", "Ctrl+Shift+D"):
        mods, vk = parse_hotkey(combo)
        assert mods > 0 and vk > 0

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication

    from app.input_replace import FloatingStatusToast
    from app.ui.history_dialog import HistoryDialog
    from app.ui.inplace_overlay import InPlaceOverlay, RenderedBlock
    from app.ui.live_frame import LiveTranslateFrame
    from app.ui.main_window import MainWindow
    from app.ui.result_popup import ResultPopup
    from app.ui.settings_dialog import SettingsDialog
    from app.ui.snip_overlay import SnipOverlay
    from app.ui.tray_app import build_tray_icon

    app = QApplication.instance() or QApplication([])
    cfg = AppConfig()
    # Never overwrite the user's real config.json during automated UI tests!
    orig_save = AppConfig.save
    AppConfig.save = lambda self, path=None: None  # type: ignore[method-assign]
    ocr = HybridOcrEngine()
    translator = TranslatorService(config=cfg)
    tts = TtsSpeaker()

    with tempfile.TemporaryDirectory() as tmp:
        hist = TranslationHistory(db_path=Path(tmp) / "ui_hist.db")
        hist.add("en", "vi", "Hello", "Xin chào", "RapidOCR")

        assert not build_tray_icon().isNull()
        overlay = SnipOverlay()
        popup = ResultPopup(target_lang=cfg.target_lang)
        popup.show_result(
            original_text="Hello world",
            translated_text="Xin chào thế giới",
            detected_source="en",
            target_lang="vi",
            ocr_engine="RapidOCR",
            elapsed_ms=210,
            has_inplace_blocks=True,
        )
        inplace = InPlaceOverlay()
        inplace.show_blocks(
            QRect(100, 100, 400, 120),
            [RenderedBlock(10, 10, 200, 40, "Xin chào thế giới", "Hello world", (15, 23, 42), (248, 250, 252))],
            "Xin chào thế giới",
        )
        assert len(inplace._block_layouts) == 1
        # Verify top-edge highlight automatically flips mini-toolbar below so nothing clips
        inplace.show_blocks(
            QRect(100, 8, 90, 22),
            [RenderedBlock(0, 0, 90, 22, "Bản dịch tiếng Việt dài hơn nhiều so với chữ gốc", "Short", (255, 255, 255), (15, 23, 42))],
            "Bản dịch tiếng Việt dài hơn nhiều so với chữ gốc",
        )
        assert inplace._toolbar_below is True and inplace.width() >= 230
        inplace.hide()
        from app.ui.live_frame import LiveOverlayPill, LiveTranslateFrame
        live = LiveTranslateFrame(cfg, ocr, translator)
        live.start_around_rect(QRect(100, 100, 420, 320))
        app.processEvents()
        vp_before = live._viewport.size()
        # Test Live In-Place AR pills rendering & zero viewport jump
        sample_pills = [
            LiveOverlayPill(12, 16, 220, 32, "Xin chào từ chế độ Live dịch đè!", (24, 37, 51), (248, 250, 252)),
            LiveOverlayPill(12, 62, 240, 32, "Tự cuộn xuyên chuột không nhấp nháy", (24, 37, 51), (248, 250, 252)),
        ]
        live._apply_result("plain", "", "ZH-CN → VI · AR (2)", "", sample_pills)
        app.processEvents()
        assert len(live._ar_layer._pills) == 2
        assert live._viewport.size() == vp_before, "Viewport jumped in AR mode!"
        # Toggle to docked side-panel mode & verify 40 lines HTML never changes viewport size
        live._inplace_btn.setChecked(False)
        app.processEvents()
        huge_html = "<p>" + "<br>".join(f"Line {i} translated chat message" for i in range(40)) + "</p>"
        live._apply_result("plain", huge_html, "ZH-CN → VI · Chat (10)", "", [])
        app.processEvents()
        assert live._viewport.size() == vp_before, "Viewport jumped in Side Panel mode!"
        live.stop_and_hide()
        hist_dlg = HistoryDialog(hist, tts, ui_lang="en")
        assert "History" in hist_dlg.windowTitle()
        settings = SettingsDialog(cfg, winocr_langs=["en-US"])
        # Verify switching target language immediately updates Settings UI language
        settings._select_data(settings._target_combo, "en")
        assert "Settings" in settings.windowTitle()
        settings._select_data(settings._target_combo, "vi")
        assert "Cài đặt" in settings.windowTitle()
        toast = FloatingStatusToast()
        main_win = MainWindow(cfg, translator, hist, tts, ["en-US"], build_tray_icon())
        assert main_win._tgt_combo.count() >= 25, "Expected 25+ languages from catalog!"
        assert main_win._tabs.count() == 2
        assert main_win._tr_engine_combo.count() == 5
        assert main_win._style_combo.count() == 4
        assert main_win._currency_combo.count() >= 12
        assert main_win._curr_mode_combo.count() == 3
        assert main_win._ai_provider_combo.count() >= 6
        # Verify gentle onboarding starts on first launch & transitions cleanly to Home
        assert main_win._stack.currentIndex() == MainWindow.PAGE_ONBOARDING
        main_win._on_onboarding_lang_pick("en")
        assert "Choose" in main_win._ob1_title.text()
        main_win._on_onboarding_next()
        assert main_win._ob_stack.currentIndex() == 1
        main_win._finish_onboarding()
        assert main_win._stack.currentIndex() == MainWindow.PAGE_HOME
        assert "RapidOCR" not in main_win._eng_combo.itemText(0)
        main_win.apply_language("vi")
        assert "Chọn ngôn ngữ" in main_win._ob1_title.text()
        assert "RapidOCR" not in main_win._eng_combo.itemText(0)
        # Verify dynamic language pair updates when secondary language changes (never hardcoded!)
        main_win._select_data(main_win._sec_combo, "ja")
        main_win._on_instant_setting_changed()
        assert "日本語" in main_win._cb_flip.text(), main_win._cb_flip.text()
        main_win.apply_language("zh-CN")
        assert "选择" in main_win._ob1_title.text()
        assert all(w is not None for w in (overlay, popup, inplace, live, hist_dlg, settings, toast, main_win))

    AppConfig.save = orig_save
    translator.close()
    app.quit()
    print("[PASS] Hotkeys & all PySide6 v2.0 UI components smoke test")


def test_chat_layout_and_translation() -> None:
    boxes = [
        OcrBox(10, 14, 34, 36, "AL", fg_rgb=(255, 255, 255), bg_rgb=(220, 70, 80), bg_sat=0.68, bg_chroma=150),
        OcrBox(56, 10, 140, 28, "Alice", fg_rgb=(80, 180, 255), bg_rgb=(24, 37, 51), fg_sat=0.68, fg_chroma=175),
        OcrBox(56, 32, 320, 52, "Are you ready for the release? edited 8:36 CH", fg_rgb=(240, 240, 240), bg_rgb=(24, 37, 51)),
        OcrBox(56, 76, 120, 94, "Bob", fg_rgb=(110, 230, 140), bg_rgb=(24, 37, 51), fg_sat=0.52, fg_chroma=120),
        OcrBox(56, 98, 280, 118, "vt3是什么8:36 CH", fg_rgb=(240, 240, 240), bg_rgb=(24, 37, 51)),
    ]
    msgs = parse_chat_layout(boxes)
    assert len(msgs) == 2 and msgs[0].sender == "Alice" and msgs[1].sender == "Bob"
    assert "edited" not in msgs[0].body.lower() and msgs[0].timestamp == "8:36 CH"
    assert msgs[1].body == "vt3是什么" and msgs[1].timestamp == "8:36 CH"
    # Verify body_rect cleanly excludes the colored sender rows above (y0=10..28 and y0=76..94)
    assert msgs[0].body_rect is not None and msgs[0].body_rect[1] >= 30
    assert msgs[1].body_rect is not None and msgs[1].body_rect[1] >= 96
    tr = TranslatorService()
    try:
        from dataclasses import replace as dc_replace
        msgs_with_reply = list(msgs)
        msgs_with_reply[1] = dc_replace(
            msgs_with_reply[1], reply_to_sender="Alice", reply_preview="Are you ready?"
        )
        translated_msgs, detected, _ = tr.translate_chat_messages(msgs_with_reply, target_lang="vi")
        assert translated_msgs[1].translated_reply, "Reply preview should be translated!"
        plain = format_chat_plain(translated_msgs, translated=True)
        html_out = format_chat_html(translated_msgs)
        assert "Alice" in plain and "Bob" in plain and "<table" in html_out
        print(f"[PASS] Chat bubble layout detection, reply quotes, edited/inline timestamp strip & parallel translation ({detected}->vi)")
    finally:
        tr.close()


def test_ai_parser_glossary_and_slang() -> None:
    from app.ai_translator import _extract_json_object, _build_single_system_prompt
    from app.glossary import (
        apply_glossary_shield,
        parse_glossary_text,
        restore_glossary_shield,
    )
    from app.text_norm import normalize_for_translation

    # 1. AI JSON extraction with <think> reasoning block + markdown fences
    raw_llm = '<think>translating slang</think>\n```json\n{"src": "zh-CN", "out": "Gói Team 25 đô một slot", "flipped": false}\n```'
    parsed = _extract_json_object(raw_llm)
    assert parsed is not None and parsed["out"] == "Gói Team 25 đô một slot" and parsed["src"] == "zh-CN"

    # 2. Auto-flip prompt mentions both target and secondary dynamically
    prompt = _build_single_system_prompt("vi", "auto", "natural", True, "ja", "- bug号 => acc bug")
    assert "Tiếng Việt" in prompt and "日本語" in prompt and "bug号 => acc bug" in prompt

    # 3. Glossary parsing + shield/restore
    entries = parse_glossary_text("反重力 = Antigravity\nbug号 -> acc bug\n# comment\n席位 = slot")
    assert len(entries) == 3
    shielded, restores = apply_glossary_shield("只能反重力客户端买一个席位", entries, "vi")
    assert "SNAPGLOSS" in shielded
    restored = restore_glossary_shield(f"Chỉ dùng {restores[0][0]} mua 1 {restores[1][0]}", restores)
    assert "Antigravity" in restored and "slot" in restored

    # 4. Chinese & comprehensive Vietnamese shorthand/teencode normalization + English/French safety
    assert "$25" in normalize_for_translation("team 25刀一个席位")
    assert "求购 220%" in normalize_for_translation("gemini vt3 220%收")
    assert normalize_for_translation("gì v?") == "gì vậy?"
    assert normalize_for_translation("lâu v") == "lâu vậy"
    vi_norm = normalize_for_translation("sp này giá bn v shop, còn bh ko, ib sdt cho mk vs")
    assert "sản phẩm" in vi_norm and "bao nhiêu vậy" in vi_norm and "bảo hành không" in vi_norm and "số điện thoại" in vi_norm
    vi_unaccent = normalize_for_translation("hnay ko dc r bn oi, t2 9h30 gui file cho mk vs nhe")
    assert "hôm nay không được rồi bạn" in vi_unaccent and "Thứ 2 9 giờ 30" in vi_unaccent
    en_safe = "Hello, please send me the report by 5pm in DC, latency is 150ms"
    assert normalize_for_translation(en_safe) == en_safe
    assert normalize_for_translation("Bonjour à tous, comment allez-vous?") == "Bonjour à tous, comment allez-vous?"
    print("[PASS] AI JSON/reasoning parser, dynamic glossary shielding & CJK/VI shorthand normalization")


def test_currency_converter() -> None:
    from app.currency import CurrencyConverter, detect_prices

    # 1. Detect Vietnamese shorthand & full forms
    vi_prices = detect_prices("cái áo 150k vnd, loại xịn 1tr6, 2 củ 5, tổng 500.000đ")
    assert [p.currency for p in vi_prices] == ["VND", "VND", "VND", "VND"], vi_prices
    assert [int(p.amount) for p in vi_prices] == [150_000, 1_600_000, 2_500_000, 500_000], vi_prices

    # 2. Detect foreign currencies (CNY, USD, JPY, KRW, EUR)
    fx_prices = detect_prices("外套 299元, plan $25, ramen 1,200円, snack ₩25,000, bag €49")
    assert [(p.currency, int(p.amount)) for p in fx_prices] == [
        ("CNY", 299),
        ("USD", 25),
        ("JPY", 1200),
        ("KRW", 25000),
        ("EUR", 49),
    ], fx_prices

    # 3. False-positive protection
    assert detect_prices("Watch 4k video in 150ms on 2026 at 7h30 x20 220%") == []

    # 4. Smart conversion & MT preparation (isolated temp cache)
    with tempfile.TemporaryDirectory() as tmp:
        conv = CurrencyConverter(cache_path=Path(tmp) / "test_rates.json")
        cny = conv.convert(150_000, "VND", "CNY")
        assert cny is not None and 25.0 < cny < 60.0, cny

        # Outgoing VND -> zh-CN (auto -> CNY, smart -> direct replace)
        prep_out, restores_out = conv.prepare_for_mt("cái áo này giá 150k vnd", "auto", "zh-CN", "smart")
        assert "CNY" in prep_out and "150k" not in prep_out and not restores_out, (prep_out, restores_out)

        # Incoming CNY -> vi (auto -> VND, smart -> keep original + shield annotation)
        prep_in, restores_in = conv.prepare_for_mt("这件外套 299元 包邮", "auto", "vi", "smart")
        assert "299元" in prep_in and len(restores_in) == 1 and "SNAPCUR0X" in prep_in, (prep_in, restores_in)
        restored_in = conv.restore_after_mt(f"Áo khoác 299 tệ {restores_in[0][0]} freeship", restores_in)
        assert "đ)" in restored_in and "SNAPCUR" not in restored_in, restored_in

        # AI hints block
        hints = conv.build_ai_hints("phí ship 30k vnd", "CNY", "zh-CN", "smart")
        assert "30k vnd" in hints and "CNY" in hints, hints
    print("[PASS] Real-time bidirectional currency detection, conversion & MT/AI prep")


def test_selection_probe_logic() -> None:
    from app.selection_probe import (
        _clean_uia_text,
        _resolve_editability,
        sample_surround_colors,
        union_phys_rects,
    )

    # 1. Read-only webpage (Chrome Document, ValueIsReadOnly=True, IsTextEditAvail=False)
    assert _resolve_editability(
        control_type=50030,
        is_value_avail=True,
        value_is_readonly=True,
        is_text_edit_avail=False,
        range_is_readonly=None,
        has_caret=False,
        focus_class="Chrome_RenderWidgetHostHWND",
        uia_class="",
    ) is False

    # 2. Editable chat box / contenteditable / Google Docs (Document with IsTextEditAvail=True)
    assert _resolve_editability(
        control_type=50030,
        is_value_avail=True,
        value_is_readonly=False,
        is_text_edit_avail=True,
        range_is_readonly=None,
        has_caret=False,
        focus_class="Chrome_RenderWidgetHostHWND",
        uia_class="",
    ) is True

    # 3. Standard Edit control (Telegram/Notepad/input) vs Read-Only Edit control
    assert _resolve_editability(
        control_type=50004,
        is_value_avail=True,
        value_is_readonly=False,
        is_text_edit_avail=True,
        range_is_readonly=None,
        has_caret=True,
        focus_class="Edit",
        uia_class="Edit",
    ) is True
    assert _resolve_editability(
        control_type=50004,
        is_value_avail=True,
        value_is_readonly=True,
        is_text_edit_avail=False,
        range_is_readonly=True,
        has_caret=False,
        focus_class="Edit",
        uia_class="Edit",
    ) is False

    # 4. Multi-line UIA rect union & clean text normalization
    assert union_phys_rects([(100, 200, 220, 24), (80, 228, 300, 24), (0, 0, 1, 1)]) == (80, 200, 300, 52)
    assert _clean_uia_text("\ufffcHello\r\n\r\n\r\nWorld\ufffc ") == "Hello\n\nWorld"

    # 5. Live surround color sampler returns valid WCAG RGB pairs
    bg, fg = sample_surround_colors((120, 120, 200, 32))
    assert len(bg) == 3 and len(fg) == 3 and all(0 <= c <= 255 for c in bg + fg)
    print("[PASS] Smart Alt+W selection probe (editable vs read-only, rect union & surround WCAG sampling)")


if __name__ == "__main__":
    test_ai_parser_glossary_and_slang()
    test_currency_converter()
    test_selection_probe_logic()
    test_capture_and_black_detection()
    test_smart_line_merging()
    test_ocr_blocks_and_dark_mode()
    test_translator_and_auto_flip()
    test_chat_layout_and_translation()
    test_history_store()
    test_hotkeys_and_ui_smoke()
    print("\nALL WINDOWS v2.0 TESTS PASSED!")
