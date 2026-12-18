"""Persistent application configuration backed by data-driven language catalog."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = APP_DIR / "config.json"
LANGUAGES_DATA_PATH = Path(__file__).resolve().parent / "data" / "languages.json"


def _load_languages_catalog() -> list[dict[str, str]]:
    try:
        return json.loads(LANGUAGES_DATA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return [
            {"code": "vi", "name": "Tiếng Việt", "short": "Việt"},
            {"code": "en", "name": "English", "short": "English"},
        ]


LANGUAGES_CATALOG: list[dict[str, str]] = _load_languages_catalog()
TARGET_LANGUAGES: list[tuple[str, str]] = [
    (item["code"], item["name"]) for item in LANGUAGES_CATALOG
]
SOURCE_LANGUAGES: list[tuple[str, str]] = [("auto", "Auto")] + list(TARGET_LANGUAGES)

_SHORT_MAP: dict[str, str] = {item["code"]: item["short"] for item in LANGUAGES_CATALOG}
_NAME_MAP: dict[str, str] = {item["code"]: item["name"] for item in LANGUAGES_CATALOG}


def language_short_name(code: str) -> str:
    return _SHORT_MAP.get(code, code.upper())


def language_display_name(code: str) -> str:
    return _NAME_MAP.get(code, code.upper())


@dataclass
class AppConfig:
    target_lang: str = "vi"
    secondary_lang: str = "en"
    source_lang: str = "auto"
    ocr_engine: str = "auto"  # "auto" | "rapidocr" | "winocr"
    winocr_lang: str = "auto"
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
    replace_target_lang: str = "auto_flip"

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
