"""Persistent application configuration backed by data-driven language & AI catalogs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = APP_DIR / "config.json"
LANGUAGES_DATA_PATH = Path(__file__).resolve().parent / "data" / "languages.json"
AI_PROVIDERS_DATA_PATH = Path(__file__).resolve().parent / "data" / "ai_providers.json"
CURRENCIES_DATA_PATH = Path(__file__).resolve().parent / "data" / "currencies.json"


def _load_languages_catalog() -> list[dict[str, str]]:
    try:
        return json.loads(LANGUAGES_DATA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return [
            {"code": "vi", "name": "Tiếng Việt", "short": "Việt"},
            {"code": "en", "name": "English", "short": "English"},
        ]


def _load_ai_providers_catalog() -> list[dict[str, Any]]:
    try:
        return json.loads(AI_PROVIDERS_DATA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return [
            {
                "id": "gemini",
                "name": "Google Gemini (Free)",
                "name_en": "Google Gemini (Free)",
                "protocol": "gemini",
                "base_url": "https://generativelanguage.googleapis.com/v1beta",
                "default_model": "gemini-2.5-flash-lite",
                "models": ["gemini-2.5-flash-lite", "gemini-2.5-flash"],
                "key_url": "https://aistudio.google.com/apikey",
                "requires_key": True,
                "show_base_url": False,
                "short_badge": "Gemini",
            }
        ]


def _load_currencies_catalog() -> list[dict[str, str]]:
    try:
        return json.loads(CURRENCIES_DATA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return [
            {"code": "CNY", "symbol": "¥", "name_vi": "CNY — Nhân dân tệ", "name_en": "CNY — Chinese Yuan"},
            {"code": "USD", "symbol": "$", "name_vi": "USD — Đô la Mỹ", "name_en": "USD — US Dollar"},
            {"code": "VND", "symbol": "đ", "name_vi": "VND — Việt Nam Đồng", "name_en": "VND — Vietnamese Dong"},
        ]


LANGUAGES_CATALOG: list[dict[str, str]] = _load_languages_catalog()
TARGET_LANGUAGES: list[tuple[str, str]] = [
    (item["code"], item["name"]) for item in LANGUAGES_CATALOG
]
SOURCE_LANGUAGES: list[tuple[str, str]] = [("auto", "Auto")] + list(TARGET_LANGUAGES)

_SHORT_MAP: dict[str, str] = {item["code"]: item["short"] for item in LANGUAGES_CATALOG}
_NAME_MAP: dict[str, str] = {item["code"]: item["name"] for item in LANGUAGES_CATALOG}
_LANG_CURRENCY_MAP: dict[str, str] = {
    item["code"]: item.get("currency", "USD") for item in LANGUAGES_CATALOG
}

CURRENCIES_CATALOG: list[dict[str, str]] = _load_currencies_catalog()
_CURRENCY_MAP: dict[str, dict[str, str]] = {
    str(item["code"]): item for item in CURRENCIES_CATALOG
}

AI_PROVIDERS_CATALOG: list[dict[str, Any]] = _load_ai_providers_catalog()
_AI_PROVIDER_MAP: dict[str, dict[str, Any]] = {
    str(item["id"]): item for item in AI_PROVIDERS_CATALOG
}


def language_short_name(code: str) -> str:
    return _SHORT_MAP.get(code, code.upper())


def language_display_name(code: str) -> str:
    return _NAME_MAP.get(code, code.upper())


def language_default_currency(code: str) -> str:
    return _LANG_CURRENCY_MAP.get(code, "USD")


def currency_option_label(code: str, ui_lang: str = "vi") -> str:
    info = _CURRENCY_MAP.get(code.upper())
    if not info:
        return code.upper()
    if ui_lang.split("-")[0].lower() == "vi":
        return str(info.get("name_vi") or info.get("name_en") or code)
    return str(info.get("name_en") or info.get("name_vi") or code)


def get_ai_provider(provider_id: str) -> dict[str, Any]:
    return _AI_PROVIDER_MAP.get(provider_id, AI_PROVIDERS_CATALOG[0])


def ai_provider_label(provider_id: str, ui_lang: str = "vi") -> str:
    info = get_ai_provider(provider_id)
    if ui_lang.split("-")[0].lower() == "vi":
        return str(info.get("name") or info.get("name_en") or provider_id)
    return str(info.get("name_en") or info.get("name") or provider_id)


@dataclass
class AppConfig:
    target_lang: str = "vi"
    secondary_lang: str = "en"
    source_lang: str = "auto"
    translation_engine: str = "auto"  # "auto" | "ai" | "microsoft" | "google" | "deepl"
    translation_style: str = "natural"  # "natural" | "formal" | "concise" | "literal"
    ai_provider: str = "gemini"
    ai_api_key: str = ""
    ai_model: str = "gemini-2.5-flash-lite"
    ai_base_url: str = ""
    use_glossary: bool = True
    currency_target: str = "auto"  # "auto" | "off" | "CNY" | "USD" | "VND" | "JPY" | ...
    currency_mode: str = "smart"  # "smart" | "replace" | "annotate"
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
    onboarding_done: bool = False

    def has_ai_ready(self) -> bool:
        info = get_ai_provider(self.ai_provider)
        if not info.get("requires_key", True):
            return bool((self.ai_base_url or info.get("base_url", "")).strip())
        return bool(self.ai_api_key.strip())

    def is_deepl_selected(self) -> bool:
        return self.translation_engine == "deepl" or (
            self.ai_provider == "deepl" and bool(self.ai_api_key.strip())
        )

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
