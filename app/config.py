"""Persistent application configuration for SnapTranslate."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = APP_DIR / "config.json"

TARGET_LANGUAGES: list[tuple[str, str]] = [
    ("vi", "Tiếng Việt"),
    ("en", "English"),
    ("zh-CN", "中文 (Giản thể)"),
    ("ja", "日本語 (Nhật)"),
    ("ko", "한국어 (Hàn)"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("ru", "Русский"),
    ("es", "Español"),
    ("th", "ไทย"),
]

SOURCE_LANGUAGES: list[tuple[str, str]] = [
    ("auto", "Tự động phát hiện"),
    ("en", "English"),
    ("zh-CN", "中文"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("vi", "Tiếng Việt"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("ru", "Русский"),
    ("es", "Español"),
]


@dataclass
class AppConfig:
    target_lang: str = "vi"
    secondary_lang: str = "en"  # Used when smart_auto_flip triggers (e.g. VI -> EN)
    source_lang: str = "auto"
    ocr_engine: str = "auto"  # "auto" | "rapidocr" | "winocr"
    winocr_lang: str = "auto"  # e.g. "en-US", "ja", or "auto"
    smart_auto_flip: bool = True
    auto_copy_translation: bool = False
    show_original_expanded: bool = False
    freeze_on_snip: bool = False
    live_in_place: bool = True
    start_minimized: bool = False
    live_interval_ms: int = 220
    live_opacity: float = 0.94
    hotkey_snip: str = "Alt+X"
    hotkey_inplace: str = "Alt+Z"
    hotkey_live: str = "Alt+W"
    hotkey_ocr_copy: str = "Alt+C"
    hotkey_replace: str = "Alt+T"
    replace_target_lang: str = "auto_flip"  # "auto_flip" | explicit lang code e.g. "en", "zh-CN"

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            cfg = cls()
            cfg.save(path)
            return cfg
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**valid)
        except Exception:
            return cls()

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
