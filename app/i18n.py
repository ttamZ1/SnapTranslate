"""Everyday, jargon-free runtime UI localization supporting all 30+ languages.

- Bundles native, user-friendly packs for major languages with zero technical jargon
  (no "RapidOCR", "WinRT", "AR", "OCR", "clipboard", "RAM", "DRM" jargon in everyday buttons).
- Uses dynamic placeholders for language pairs (never hardcodes "Việt <-> Anh").
- For any other language in app/data/languages.json (e.g. Bahasa Indonesia, Filipino,
  Português, العربية, हिन्दी, Türkçe, Polski...), automatically translates and caches
  a local JSON pack in background so every language gets a native UI!
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable

from app.config import APP_DIR

_LOCALE_CACHE_DIR = APP_DIR / "locale_cache"

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "ready_title": "SnapTranslate Ready",
        "ready_body": "{snip}: Quick Translate · {replace}: Replace in Chat · {live}: Live Translate · {inplace}: Translate Over Text",
        "tray_open_main": "🪟 Open SnapTranslate",
        "tray_snip": "✦ Quick Translate ({hk})",
        "tray_replace": "✎ Translate & Replace in Text Box ({hk})",
        "tray_inplace": "🧩 Translate Directly Over Text ({hk})",
        "tray_live": "▣ Live Translate Frame ({hk})",
        "tray_ocr": "📋 Copy Text From Screen ({hk})",
        "tray_history": "📜 Translation History...",
        "tray_settings": "⚙ Settings...",
        "tray_quit": "Quit SnapTranslate",
        "tray_tooltip": "SnapTranslate — {snip} (Translate) · {replace} (Replace) · {live} (Live)",
        "hk_changed_title": "Adjusted conflicting shortcuts",
        "tab_dashboard": "Home",
        "tab_advanced": "Shortcuts && More",
        "tab_history": "History",
        "dash_status_on": "● Running in background · Shortcuts ready",
        "dash_quick_actions": "Quick Actions (or press shortcuts anywhere)",
        "dash_card_snip": "Quick Translate",
        "dash_card_snip_sub": "Select area → popup card",
        "dash_card_replace": "Translate & Replace in Chat",
        "dash_card_replace_sub": "Type in your language → auto-replace right inside the text box",
        "dash_card_live": "Live Translate",
        "dash_card_live_sub": "Auto-translate directly over live chat or video",
        "dash_card_inplace": "Translate Over Text",
        "dash_card_inplace_sub": "Place translation right on top of original words",
        "dash_card_ocr": "Copy Screen Text",
        "dash_card_ocr_sub": "Grab text from images or apps",
        "dash_lang_section": "Languages & Reading Mode",
        "dash_quick_box_title": "Quick Text Box (try translating right here)",
        "dash_quick_input_ph": "Type or paste any text here...",
        "dash_quick_btn": "Translate",
        "dash_minimize_hint": "Closing this window keeps SnapTranslate running quietly in the bottom-right tray.",
        "hint_instant": "Drag over text to translate",
        "hint_inplace": "Drag over text to translate directly on top",
        "hint_ocr": "Drag over text to copy it",
        "hint_live": "Drag to place the Live Translate frame",
        "hud_freeze_on": "❄ Screen paused (Space to resume)",
        "hud_freeze_off": "Space: Pause screen",
        "hud_esc": "Esc: Cancel",
        "detecting": "✦ Reading & translating...",
        "loading_text": "Reading text and translating...",
        "retranslating": "✦ Translating again...",
        "auto_flipped": "Reversed",
        "retranslate_tag": "Updated",
        "show_original": "▸ Show original text",
        "hide_original": "▾ Hide original text",
        "speak_orig": "🔊 Listen original",
        "speak_trans_tip": "Listen to translation",
        "pin_tip": "Keep this card on top",
        "close_tip": "Close (Esc)",
        "target_tip": "Main translation & app language",
        "copy_trans": "Copy",
        "copy_orig": "Copy original",
        "copied": "Copied ✓",
        "btn_inplace": "Over text",
        "btn_inplace_tip": "Show translation directly over the original words",
        "btn_live": "Live",
        "btn_live_tip": "Keep translating this area live",
        "copy_all": "Copy all",
        "view_card": "Card view",
        "live_ar_btn": "Over text",
        "live_ar_tip": "On: Place translation right over text (scroll & click through) · Off: Show side panel",
        "live_ar_badge": "Over text",
        "live_panel_badge": "Side panel",
        "live_panel_title": "✦ Live Translation",
        "live_panel_wait": "Place the blue frame over any text to translate automatically...",
        "live_panel_hint": "Drag top bar to move · Scroll to read more",
        "live_scanning": "✦ Watching...",
        "live_pause_tip": "Pause / Resume",
        "live_copy_tip": "Copy current translation",
        "live_close_tip": "Close Live Translate (Esc)",
        "replace_done": "✦ {src} → {tgt} · {ms}ms · Replaced ✓",
        "replace_empty": "No text found (highlight text or click inside a chat box)",
        "err_region": "Area too small",
        "err_protected_title": "Protected Content",
        "err_protected_body": "Cannot read this area (blank screen).\nSome protected apps (like banking or streaming apps) block screen reading.",
        "err_no_text_title": "No Text Found",
        "err_no_text_body": "Couldn't find readable text in that area.\nTry selecting a slightly wider area or press Space to pause moving text.",
        "err_process": "Something went wrong",
        "err_translate": "Translation failed",
        "err_network": "Connection issue",
        "ocr_copied_title": "Copied text from screen",
        "live_protected_badge": "Protected screen",
        "live_protected_body": "This app blocks screen reading for security.",
        # Settings & Options (plain human language)
        "settings_title": "Settings — SnapTranslate",
        "settings_heading": "SnapTranslate Settings",
        "lbl_target_lang": "Translate into (& app language):",
        "lbl_secondary_lang": "Reverse language (when already in main language):",
        "lbl_source_lang": "Original language:",
        "lbl_replace_lang": "Language when replacing in chat ({hk}):",
        "lbl_ocr_engine": "Text reading mode:",
        "lbl_winocr_lang": "Fast system reading language:",
        "lbl_hk_snip": "Quick Translate shortcut:",
        "lbl_hk_replace": "Replace in chat shortcut:",
        "lbl_hk_inplace": "Translate over text shortcut:",
        "lbl_hk_live": "Live Translate shortcut:",
        "lbl_hk_ocr": "Copy screen text shortcut:",
        "lbl_live_interval": "Live update speed:",
        "src_auto": "Auto-detect",
        "replace_lang_auto": "Auto reverse ({pair})",
        "eng_auto": "Auto (Recommended)",
        "eng_rapid": "Multilingual (Chinese / Mixed / Games)",
        "eng_win": "Ultra-fast (uses Windows language packs)",
        "winocr_auto": "Automatic",
        "btn_add_win_lang": "+ Add",
        "btn_add_win_lang_tip": "Open Windows Language Settings to install extra fast-reading packs",
        "cb_live_ar_short": "Translate directly over text in Live mode",
        "cb_flip_short": "Auto reverse ({pair})",
        "cb_autocopy_short": "Auto-copy translation",
        "cb_autostart_short": "Start automatically with Windows",
        "cb_auto_flip": "Auto reverse translation ({pair})",
        "cb_freeze": "Pause screen automatically while selecting (or press Space)",
        "cb_live_inplace": "Translate directly over text by default in Live mode",
        "cb_auto_copy": "Automatically copy every translation",
        "cb_expand_orig": "Always show original text in popup card",
        "cb_start_minimized": "Start quietly minimized in the bottom-right tray",
        "cb_autostart": "Start SnapTranslate automatically with Windows",
        "settings_note": "No screenshots are ever saved to your computer.\nSome apps with privacy protection (like banking or Netflix) cannot be read.",
        "btn_cancel": "Cancel",
        "btn_save": "Save",
        "btn_apply_hotkeys": "Save Shortcuts & Options",
        "saved_ok": "Saved ✓",
        "history_title": "History — SnapTranslate",
        "history_heading": "📜 Translation History",
        "btn_clear_all": "Clear all",
        "history_search": "Search past translations...",
        "history_empty": "No translations yet.",
        "btn_copy": "Copy",
        "chat_cont": "↳ cont.",
    },
    "vi": {
        "ready_title": "SnapTranslate đã sẵn sàng",
        "ready_body": "{snip}: Dịch nhanh · {replace}: Thay chữ ô chat · {live}: Dịch trực tiếp · {inplace}: Dịch đè",
        "tray_open_main": "🪟 Mở bảng điều khiển SnapTranslate",
        "tray_snip": "✦ Khoanh vùng dịch nhanh ({hk})",
        "tray_replace": "✎ Dịch & thay thẳng trong ô chat ({hk})",
        "tray_inplace": "🧩 Khoanh dịch đè lên chữ ({hk})",
        "tray_live": "▣ Khung dịch trực tiếp ({hk})",
        "tray_ocr": "📋 Lấy chữ từ màn hình ({hk})",
        "tray_history": "📜 Lịch sử dịch...",
        "tray_settings": "⚙ Cài đặt...",
        "tray_quit": "Thoát SnapTranslate",
        "tray_tooltip": "SnapTranslate — {snip} (Dịch) · {replace} (Thay chữ) · {live} (Trực tiếp)",
        "hk_changed_title": "Đã tự đổi phím tắt bị trùng",
        "tab_dashboard": "Trang chính",
        "tab_advanced": "Phím tắt && Tùy chỉnh",
        "tab_history": "Lịch sử dịch",
        "dash_status_on": "● Đang chạy nền · Sẵn sàng bấm phím tắt ở mọi nơi",
        "dash_quick_actions": "Chọn nhanh tính năng (hoặc bấm phím tắt ở bất kỳ đâu)",
        "dash_card_snip": "Khoanh dịch nhanh",
        "dash_card_snip_sub": "Kéo chọn vùng chữ → hiện thẻ dịch",
        "dash_card_replace": "Dịch & thay thẳng trong ô chat",
        "dash_card_replace_sub": "Gõ ngôn ngữ của bạn → tự đổi sang ngôn ngữ đích ngay trong ô nhập",
        "dash_card_live": "Dịch trực tiếp",
        "dash_card_live_sub": "Tự dịch đè lên tin nhắn, phụ đề, game (cuộn bình thường)",
        "dash_card_inplace": "Khoanh dịch đè",
        "dash_card_inplace_sub": "Hiện bản dịch đè ngay lên vị trí chữ gốc",
        "dash_card_ocr": "Lấy chữ trên màn hình",
        "dash_card_ocr_sub": "Sao chép chữ từ ảnh, video, tài liệu",
        "dash_lang_section": "Ngôn ngữ & Chế độ đọc chữ",
        "dash_quick_box_title": "Ô dịch nhanh (gõ hoặc dán chữ thử ngay tại đây)",
        "dash_quick_input_ph": "Gõ hoặc dán bất kỳ đoạn chữ nào vào đây...",
        "dash_quick_btn": "Dịch ngay",
        "dash_minimize_hint": "Khi bấm X đóng cửa sổ, SnapTranslate vẫn chạy gọn ở góc dưới màn hình để dùng phím tắt.",
        "hint_instant": "Kéo khoanh vùng chữ cần dịch",
        "hint_inplace": "Kéo khoanh vùng để dịch đè lên chữ gốc",
        "hint_ocr": "Kéo khoanh vùng chữ cần sao chép",
        "hint_live": "Kéo đặt khung dịch trực tiếp",
        "hud_freeze_on": "❄ Đang dừng hình (bấm Space để chạy tiếp)",
        "hud_freeze_off": "Space: Tạm dừng màn hình",
        "hud_esc": "Esc: Hủy",
        "detecting": "✦ Đang đọc chữ & dịch...",
        "loading_text": "Đang đọc chữ và dịch...",
        "retranslating": "✦ Đang dịch lại...",
        "auto_flipped": "Tự đảo chiều",
        "retranslate_tag": "Đã dịch lại",
        "show_original": "▸ Xem chữ gốc",
        "hide_original": "▾ Ẩn chữ gốc",
        "speak_orig": "🔊 Nghe chữ gốc",
        "speak_trans_tip": "Nghe đọc bản dịch",
        "pin_tip": "Giữ thẻ này nổi trên màn hình",
        "close_tip": "Đóng (Esc)",
        "target_tip": "Ngôn ngữ dịch chính & ngôn ngữ hiển thị phần mềm",
        "copy_trans": "Sao chép",
        "copy_orig": "Chép chữ gốc",
        "copied": "Đã chép ✓",
        "btn_inplace": "Dịch đè",
        "btn_inplace_tip": "Hiện bản dịch đè trực tiếp lên vị trí chữ gốc",
        "btn_live": "Trực tiếp",
        "btn_live_tip": "Theo dõi và dịch tự động vùng này",
        "copy_all": "Chép tất cả",
        "view_card": "Xem dạng thẻ",
        "live_ar_btn": "Dịch đè",
        "live_ar_tip": "Bật: Dịch đè trực tiếp lên chữ (cuộn/bấm bình thường) · Tắt: Hiện bảng bên cạnh",
        "live_ar_badge": "Dịch đè",
        "live_panel_badge": "Bảng bên cạnh",
        "live_panel_title": "✦ Bản dịch trực tiếp",
        "live_panel_wait": "Đặt khung xanh lên vùng có chữ để tự động dịch...",
        "live_panel_hint": "Kéo thanh trên để di chuyển · Cuộn để xem thêm",
        "live_scanning": "✦ Đang theo dõi...",
        "live_pause_tip": "Tạm dừng / Tiếp tục",
        "live_copy_tip": "Sao chép bản dịch hiện tại",
        "live_close_tip": "Đóng khung dịch trực tiếp (Esc)",
        "replace_done": "✦ {src} → {tgt} · {ms}ms · Đã thay chữ ✓",
        "replace_empty": "Chưa thấy chữ (hãy bôi đen chữ hoặc đặt con trỏ trong ô nhập)",
        "err_region": "Vùng chọn quá nhỏ",
        "err_protected_title": "Nội dung được bảo vệ",
        "err_protected_body": "Không đọc được vùng này (màn hình đen).\nMột số ứng dụng bảo mật (ngân hàng, phim bản quyền...) chặn đọc màn hình.",
        "err_no_text_title": "Không thấy chữ",
        "err_no_text_body": "Chưa nhận diện được chữ trong vùng vừa chọn.\nThử khoanh rộng hơn một chút hoặc bấm Space để tạm dừng màn hình đang chạy.",
        "err_process": "Không thể xử lý",
        "err_translate": "Chưa dịch được",
        "err_network": "Lỗi kết nối mạng",
        "ocr_copied_title": "Đã sao chép chữ trên màn hình",
        "live_protected_badge": "Ứng dụng chặn đọc",
        "live_protected_body": "Ứng dụng này bật chế độ bảo vệ chống đọc màn hình.",
        "settings_title": "Cài đặt — SnapTranslate",
        "settings_heading": "Cài đặt SnapTranslate",
        "lbl_target_lang": "Dịch sang (& ngôn ngữ phần mềm):",
        "lbl_secondary_lang": "Ngôn ngữ dịch ngược (khi trùng ngôn ngữ chính):",
        "lbl_source_lang": "Ngôn ngữ gốc:",
        "lbl_replace_lang": "Ngôn ngữ khi thay chữ ô chat ({hk}):",
        "lbl_ocr_engine": "Chế độ đọc chữ:",
        "lbl_winocr_lang": "Ngôn ngữ đọc nhanh trên máy:",
        "lbl_hk_snip": "Phím tắt khoanh dịch nhanh:",
        "lbl_hk_replace": "Phím tắt dịch & thay chữ ô chat:",
        "lbl_hk_inplace": "Phím tắt khoanh dịch đè:",
        "lbl_hk_live": "Phím tắt khung dịch trực tiếp:",
        "lbl_hk_ocr": "Phím tắt lấy chữ từ màn hình:",
        "lbl_live_interval": "Tốc độ quét khi dịch trực tiếp:",
        "src_auto": "Tự động nhận diện",
        "replace_lang_auto": "Tự động đảo ({pair})",
        "eng_auto": "Tự động (Khuyên dùng)",
        "eng_rapid": "Đa ngôn ngữ (Trung / Nhật / Anh / Game)",
        "eng_win": "Siêu nhanh (dùng gói ngôn ngữ trên máy)",
        "winocr_auto": "Tự động",
        "btn_add_win_lang": "+ Thêm",
        "btn_add_win_lang_tip": "Mở cài đặt Windows để tải thêm gói đọc chữ siêu nhanh",
        "cb_live_ar_short": "Dịch đè trực tiếp lên chữ khi dùng khung trực tiếp",
        "cb_flip_short": "Tự động dịch ngược ({pair})",
        "cb_autocopy_short": "Tự động sao chép kết quả dịch",
        "cb_autostart_short": "Tự khởi động cùng Windows",
        "cb_auto_flip": "Tự động dịch ngược ({pair})",
        "cb_freeze": "Tự tạm dừng màn hình khi khoanh (hoặc bấm Space)",
        "cb_live_inplace": "Mặc định dịch đè lên chữ khi bật khung trực tiếp",
        "cb_auto_copy": "Tự động sao chép kết quả sau khi dịch",
        "cb_expand_orig": "Luôn mở sẵn chữ gốc trong thẻ kết quả",
        "cb_start_minimized": "Khởi động thu gọn ở góc dưới màn hình",
        "cb_autostart": "Tự khởi động SnapTranslate cùng Windows",
        "settings_note": "Phần mềm không bao giờ lưu ảnh chụp màn hình vào máy.\nMột số ứng dụng bảo mật (ngân hàng, phim bản quyền...) sẽ không đọc được nội dung.",
        "btn_cancel": "Hủy",
        "btn_save": "Lưu",
        "btn_apply_hotkeys": "Lưu phím tắt & tùy chỉnh",
        "saved_ok": "Đã lưu ✓",
        "history_title": "Lịch sử dịch — SnapTranslate",
        "history_heading": "📜 Lịch sử dịch",
        "btn_clear_all": "Xóa tất cả",
        "history_search": "Tìm lại câu đã dịch...",
        "history_empty": "Chưa có lịch sử dịch nào.",
        "btn_copy": "Sao chép",
        "chat_cont": "↳ tiếp",
    },
    "zh-CN": {
        "ready_title": "SnapTranslate 已就绪",
        "ready_body": "{snip}: 快速翻译 · {replace}: 替换输入框 · {live}: 实时翻译 · {inplace}: 覆盖翻译",
        "tray_open_main": "🪟 打开 SnapTranslate 主界面",
        "tray_snip": "✦ 框选快速翻译 ({hk})",
        "tray_replace": "✎ 翻译并替换输入框文字 ({hk})",
        "tray_inplace": "🧩 框选直接覆盖翻译 ({hk})",
        "tray_live": "▣ 实时翻译框 ({hk})",
        "tray_ocr": "📋 提取屏幕文字 ({hk})",
        "tray_history": "📜 翻译历史...",
        "tray_settings": "⚙ 设置...",
        "tray_quit": "退出 SnapTranslate",
        "tray_tooltip": "SnapTranslate — {snip} (翻译) · {replace} (替换输入) · {live} (实时)",
        "tab_dashboard": "主页",
        "tab_advanced": "快捷键与更多",
        "tab_history": "历史记录",
        "dash_status_on": "● 后台运行中 · 快捷键随时可用",
        "dash_quick_actions": "快捷功能（或随时按下快捷键）",
        "dash_card_snip": "框选翻译",
        "dash_card_snip_sub": "选择区域 → 显示译文卡片",
        "dash_card_replace": "翻译并替换聊天输入",
        "dash_card_replace_sub": "直接输入母语 → 在输入框内自动替换为译文",
        "dash_card_live": "实时翻译",
        "dash_card_live_sub": "在聊天/字幕/游戏上自动覆盖翻译（可正常滚动）",
        "dash_card_inplace": "框选覆盖翻译",
        "dash_card_inplace_sub": "在原文位置直接显示译文",
        "dash_card_ocr": "提取屏幕文字",
        "dash_card_ocr_sub": "从图片、视频或软件复制文字",
        "dash_lang_section": "语言与识字模式",
        "dash_quick_box_title": "快捷文本翻译",
        "dash_quick_input_ph": "在此输入或粘贴任意文字...",
        "dash_quick_btn": "立即翻译",
        "dash_minimize_hint": "关闭窗口后，SnapTranslate 仍会在右下角托盘运行以响应快捷键。",
        "lbl_target_lang": "目标语言（同步界面语言）:",
        "lbl_secondary_lang": "反向翻译语言:",
        "lbl_source_lang": "原文语言:",
        "lbl_replace_lang": "替换输入目标语言 ({hk}):",
        "lbl_ocr_engine": "识字模式:",
        "lbl_winocr_lang": "系统高速识字语言:",
        "src_auto": "自动识别",
        "replace_lang_auto": "自动互译 ({pair})",
        "eng_auto": "自动（推荐）",
        "eng_rapid": "多语言模式（中/日/英/游戏）",
        "eng_win": "极速模式（使用系统语言包）",
        "winocr_auto": "自动",
        "btn_add_win_lang": "+ 添加",
        "cb_live_ar_short": "实时模式直接覆盖原文显示",
        "cb_flip_short": "自动双向互译 ({pair})",
        "cb_autocopy_short": "翻译后自动复制",
        "cb_autostart_short": "开机自动启动",
        "copy_trans": "复制",
        "copied": "已复制 ✓",
        "btn_copy": "复制",
        "btn_apply_hotkeys": "保存快捷键与设置",
        "saved_ok": "已保存 ✓",
        "history_search": "搜索历史译文...",
        "history_empty": "暂无翻译记录。",
        "btn_clear_all": "清空",
    },
    "ja": {
        "tray_open_main": "🪟 SnapTranslate を開く",
        "tray_snip": "✦ 範囲を選んで翻訳 ({hk})",
        "tray_replace": "✎ 入力欄の文字を翻訳して置換 ({hk})",
        "tray_inplace": "🧩 文字の上に直接翻訳 ({hk})",
        "tray_live": "▣ ライブ翻訳フレーム ({hk})",
        "tray_ocr": "📋 画面から文字をコピー ({hk})",
        "tray_history": "📜 翻訳履歴...",
        "tray_settings": "⚙ 設定...",
        "tray_quit": "SnapTranslate を終了",
        "tab_dashboard": "ホーム",
        "tab_advanced": "ショートカット && 詳細",
        "tab_history": "履歴",
        "dash_status_on": "● バックグラウンド実行中 · ショートカット準備完了",
        "dash_quick_actions": "クイック操作（どこからでもショートカット実行可）",
        "dash_card_snip": "クイック翻訳",
        "dash_card_snip_sub": "範囲選択 → カードで翻訳表示",
        "dash_card_replace": "チャット入力を翻訳・置換",
        "dash_card_replace_sub": "入力中の文章をその場で相手言語に自動変換",
        "dash_card_live": "ライブ翻訳",
        "dash_card_live_sub": "チャットや字幕の上に自動で重ねて翻訳",
        "dash_card_inplace": "文字の上に直接翻訳",
        "dash_card_inplace_sub": "元の文章の位置にそのまま翻訳表示",
        "dash_card_ocr": "画面の文字をコピー",
        "dash_card_ocr_sub": "画像やアプリから文字を抽出",
        "dash_lang_section": "言語と文字読み取りモード",
        "dash_quick_box_title": "クイックテキスト翻訳",
        "dash_quick_input_ph": "ここにテキストを入力または貼り付け...",
        "dash_quick_btn": "翻訳する",
        "dash_minimize_hint": "閉じても右下のトレイで動作し、ショートカットが引き続き使えます。",
        "lbl_target_lang": "翻訳先（＆アプリ表示言語）:",
        "lbl_secondary_lang": "逆翻訳する言語:",
        "lbl_source_lang": "元の言語:",
        "lbl_replace_lang": "入力置換の翻訳先 ({hk}):",
        "lbl_ocr_engine": "文字の読み取りモード:",
        "lbl_winocr_lang": "高速システム読み取り言語:",
        "src_auto": "自動検出",
        "replace_lang_auto": "自動反転 ({pair})",
        "eng_auto": "自動（おすすめ）",
        "eng_rapid": "多言語（中国語・日本語・ゲーム等）",
        "eng_win": "超高速（システム言語パック使用）",
        "winocr_auto": "自動",
        "btn_add_win_lang": "+ 追加",
        "cb_live_ar_short": "ライブ時に文字の上へ直接表示",
        "cb_flip_short": "自動逆翻訳 ({pair})",
        "cb_autocopy_short": "翻訳結果を自動コピー",
        "cb_autostart_short": "Windows 起動時に自動開始",
        "copy_trans": "コピー",
        "copied": "コピー済 ✓",
        "btn_copy": "コピー",
        "btn_apply_hotkeys": "ショートカットと設定を保存",
        "saved_ok": "保存しました ✓",
        "history_search": "過去の翻訳を検索...",
        "history_empty": "履歴はまだありません。",
        "btn_clear_all": "すべて削除",
    },
    "ko": {
        "tray_open_main": "🪟 SnapTranslate 열기",
        "tray_snip": "✦ 영역 선택 빠른 번역 ({hk})",
        "tray_replace": "✎ 입력창 글자 번역 후 바로 바꾸기 ({hk})",
        "tray_inplace": "🧩 원문 위에 바로 덮어쓰기 ({hk})",
        "tray_live": "▣ 실시간 번역 프레임 ({hk})",
        "tray_ocr": "📋 화면 글자 복사 ({hk})",
        "tray_history": "📜 번역 기록...",
        "tray_settings": "⚙ 설정...",
        "tray_quit": "SnapTranslate 종료",
        "tab_dashboard": "홈",
        "tab_advanced": "단축키 && 추가 설정",
        "tab_history": "기록",
        "dash_status_on": "● 백그라운드 실행 중 · 어디서나 단축키 사용 가능",
        "dash_quick_actions": "빠른 기능 (또는 어디서나 단축키 입력)",
        "dash_card_snip": "빠른 영역 번역",
        "dash_card_snip_sub": "영역 선택 → 번역 카드 표시",
        "dash_card_replace": "채팅창 글자 번역 및 자동 교체",
        "dash_card_replace_sub": "입력한 글을 그 자리에서 바로 번역된 문장으로 교체",
        "dash_card_live": "실시간 번역",
        "dash_card_live_sub": "채팅·자막·게임 위에 실시간으로 자동 번역",
        "dash_card_inplace": "원문 위 덮어쓰기",
        "dash_card_inplace_sub": "원래 글자 위치에 바로 번역 표시",
        "dash_card_ocr": "화면 글자 복사",
        "dash_card_ocr_sub": "이미지나 앱에서 글자만 복사",
        "dash_lang_section": "언어 및 글자 읽기 모드",
        "dash_quick_box_title": "간편 텍스트 번역",
        "dash_quick_input_ph": "여기에 텍스트를 입력하거나 붙여넣으세요...",
        "dash_quick_btn": "번역하기",
        "dash_minimize_hint": "창을 닫아도 오른쪽 아래 트레이에서 계속 실행됩니다.",
        "lbl_target_lang": "번역할 언어 (& 앱 표시 언어):",
        "lbl_secondary_lang": "자동 반전 언어:",
        "lbl_source_lang": "원본 언어:",
        "lbl_replace_lang": "입력창 교체 언어 ({hk}):",
        "lbl_ocr_engine": "글자 읽기 모드:",
        "lbl_winocr_lang": "시스템 고속 읽기 언어:",
        "src_auto": "자동 감지",
        "replace_lang_auto": "자동 반전 ({pair})",
        "eng_auto": "자동 (추천)",
        "eng_rapid": "다국어 모드 (중/일/영/게임)",
        "eng_win": "초고속 모드 (시스템 언어 팩 사용)",
        "winocr_auto": "자동",
        "btn_add_win_lang": "+ 추가",
        "cb_live_ar_short": "실시간 모드에서 원문 위에 바로 표시",
        "cb_flip_short": "자동 양방향 번역 ({pair})",
        "cb_autocopy_short": "번역 결과 자동 복사",
        "cb_autostart_short": "Windows 시작 시 자동 실행",
        "copy_trans": "복사",
        "copied": "복사됨 ✓",
        "btn_copy": "복사",
        "btn_apply_hotkeys": "단축키 및 설정 저장",
        "saved_ok": "저장됨 ✓",
        "history_search": "번역 기록 검색...",
        "history_empty": "번역 기록이 없습니다.",
        "btn_clear_all": "모두 지우기",
    },
}

_dynamic_cache: dict[str, dict[str, str]] = {}
_translating_langs: set[str] = set()
_lock = threading.Lock()


def _load_cached_pack(lang: str) -> dict[str, str] | None:
    if lang in _dynamic_cache:
        return _dynamic_cache[lang]
    path = _LOCALE_CACHE_DIR / f"{lang}.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _dynamic_cache[lang] = data
                return data
        except Exception:
            pass
    return None


def ensure_language_pack_async(
    lang: str,
    translator,
    on_ready: Callable[[str], None] | None = None,
) -> None:
    """For languages without a bundled dict (e.g. id, th, ar, hi, pt, fr...), auto-translate
    the English UI pack once in background and cache it to locale_cache/<lang>.json."""
    if lang in _STRINGS or _load_cached_pack(lang) is not None:
        return
    with _lock:
        if lang in _translating_langs:
            return
        _translating_langs.add(lang)

    def worker() -> None:
        try:
            en_items = list(_STRINGS["en"].items())
            keys = [k for k, _ in en_items]
            # Mask format placeholders like {hk}, {pair} with tokens before translating
            masked_vals = []
            for _, v in en_items:
                masked_vals.append(v.replace("\n", " // "))

            translated_pack: dict[str, str] = {}
            chunk_size = 24
            for i in range(0, len(keys), chunk_size):
                k_chunk = keys[i : i + chunk_size]
                v_chunk = masked_vals[i : i + chunk_size]
                res_list = translator.translate_batch(v_chunk, target_lang=lang, source_lang="en")
                for k, orig_en, tr_res in zip(k_chunk, [en_items[j][1] for j in range(i, i + len(k_chunk))], res_list):
                    val = tr_res.translated_text.replace(" // ", "\n").strip()
                    # Safety: ensure format placeholders didn't get mangled; fall back to English if broken
                    orig_placeholders = {p for p in ("{hk}", "{pair}", "{snip}", "{replace}", "{live}", "{inplace}", "{ocr}", "{src}", "{tgt}", "{ms}") if p in orig_en}
                    if all(p in val for p in orig_placeholders):
                        translated_pack[k] = val
                    else:
                        translated_pack[k] = orig_en

            _LOCALE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            (_LOCALE_CACHE_DIR / f"{lang}.json").write_text(
                json.dumps(translated_pack, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            with _lock:
                _dynamic_cache[lang] = translated_pack
            if on_ready is not None:
                on_ready(lang)
        except Exception:
            pass
        finally:
            with _lock:
                _translating_langs.discard(lang)

    threading.Thread(target=worker, daemon=True, name=f"i18n-{lang}").start()


def t(lang: str, key: str, **kwargs) -> str:
    """Lookup user-friendly UI text for any of the 30+ languages (bundled -> cached -> English)."""
    table = _STRINGS.get(lang)
    if table is None:
        table = _load_cached_pack(lang)
    if table is None and "-" in lang:
        base = lang.split("-")[0].lower()
        table = _STRINGS.get(base) or _load_cached_pack(base)
    raw = (table.get(key) if table else None) or _STRINGS["en"].get(key, key)
    if kwargs:
        try:
            return raw.format(**kwargs)
        except Exception:
            return raw
    return raw
