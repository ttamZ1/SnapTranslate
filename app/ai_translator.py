"""Context-aware AI & DeepL translation client (Gemini, Groq, DeepSeek, OpenRouter, OpenAI, DeepL, Local AI)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Sequence

import httpx

from app.config import AppConfig, get_ai_provider, language_display_name
from app.glossary import format_glossary_for_ai


@dataclass
class AiTranslationOutput:
    translated_text: str
    detected_source: str
    target_lang: str
    provider_label: str
    auto_flipped: bool = False


_STYLE_GUIDES: dict[str, str] = {
    "natural": (
        "Translate into smooth, idiomatic, everyday {target_name} just like a native speaker "
        "chatting naturally. Understand internet slang, Vietnamese texting abbreviations/teencode "
        "(e.g. ko/k=không, đc/dc=được, mk=mình, mng=mọi người, bn=bạn/bao nhiêu, chx=chưa, nma=nhưng mà, "
        "hnay=hôm nay, trc=trước, v=vậy, r=rồi, 1tr6=1.6 triệu, 7h30=7:30), and colloquial phrases "
        "by meaning—NEVER translate idioms or slang word-for-word. Keep brand names, app names, "
        "usernames, @mentions, URLs, code, and common borrowed tech terms intact where natural."
    ),
    "formal": (
        "Translate into clear, polished, professional {target_name} suitable for business, "
        "articles, or technical documentation. Preserve precision and natural formal grammar."
    ),
    "concise": (
        "Translate into crisp, punchy, natural {target_name} suitable for subtitles, game UI, "
        "or on-screen overlay boxes. Keep it concise without losing core meaning."
    ),
    "literal": (
        "Translate accurately into clear {target_name} while staying close to the original "
        "structure and phrasing for language learners."
    ),
}

_DEEPL_TARGET_MAP: dict[str, str] = {
    "vi": "VI",
    "en": "EN-US",
    "zh-CN": "ZH-HANS",
    "zh-TW": "ZH-HANT",
    "ja": "JA",
    "ko": "KO",
    "fr": "FR",
    "de": "DE",
    "es": "ES",
    "pt": "PT-BR",
    "it": "IT",
    "ru": "RU",
    "uk": "UK",
    "ar": "AR",
    "tr": "TR",
    "pl": "PL",
    "nl": "NL",
    "sv": "SV",
    "cs": "CS",
    "el": "EL",
    "he": "HE",
    "id": "ID",
    "th": "TH",
}

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _strip_reasoning_and_fences(raw: str) -> str:
    cleaned = _THINK_TAG_RE.sub("", raw or "").strip()
    cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    return cleaned


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    cleaned = _strip_reasoning_and_fences(raw)
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def _lang_name_for_prompt(code: str) -> str:
    display = language_display_name(code)
    return f"{display} ({code})"


def _build_single_system_prompt(
    target_lang: str,
    source_lang: str,
    style: str,
    smart_auto_flip: bool,
    secondary_lang: str,
    glossary_block: str,
    currency_block: str = "",
) -> str:
    target_name = _lang_name_for_prompt(target_lang)
    guide = _STYLE_GUIDES.get(style, _STYLE_GUIDES["natural"]).format(target_name=target_name)
    parts = [
        "You are an expert bilingual translator.",
        guide,
    ]
    if source_lang and source_lang != "auto":
        parts.append(f"The source language is {_lang_name_for_prompt(source_lang)}.")
    if (
        smart_auto_flip
        and source_lang == "auto"
        and secondary_lang
        and secondary_lang.split("-")[0].lower() != target_lang.split("-")[0].lower()
    ):
        sec_name = _lang_name_for_prompt(secondary_lang)
        parts.append(
            f"Auto-reverse rule: If the input text is ALREADY primarily in {target_name}, "
            f"translate it into {sec_name} instead and set \"flipped\": true; otherwise set \"flipped\": false."
        )
    if glossary_block:
        parts.append(glossary_block)
    if currency_block:
        parts.append(currency_block)
    parts.append(
        'Output ONLY a compact JSON object with keys: '
        '{"src": "<detected ISO code like en, vi, zh-CN, ja>", "out": "<translated text>", "flipped": false}. '
        "No explanations, no commentary, no markdown."
    )
    return "\n".join(parts)


def _build_batch_system_prompt(
    target_lang: str,
    source_lang: str,
    style: str,
    glossary_block: str,
    is_chat: bool,
    currency_block: str = "",
) -> str:
    target_name = _lang_name_for_prompt(target_lang)
    guide = _STYLE_GUIDES.get(style, _STYLE_GUIDES["natural"]).format(target_name=target_name)
    parts = [
        "You are an expert bilingual translator.",
        guide,
    ]
    if is_chat:
        parts.append(
            "You are translating a live conversation. Use surrounding messages for context, "
            "slang resolution, and pronouns, while returning one accurate translation per message."
        )
    if source_lang and source_lang != "auto":
        parts.append(f"Source language: {_lang_name_for_prompt(source_lang)}.")
    if glossary_block:
        parts.append(glossary_block)
    if currency_block:
        parts.append(currency_block)
    parts.append(
        'Input is a JSON array of items [{"id": 0, "text": "..."}]. '
        'Output ONLY a compact JSON object: {"src": "<main detected ISO code>", "items": ["<trans 0>", "<trans 1>", ...]}. '
        "The 'items' array MUST have the exact same length and order as the input. No commentary."
    )
    return "\n".join(parts)


class AiTranslationClient:
    """Calls Gemini, OpenAI-compatible AI services, local Ollama/LM Studio, or DeepL."""

    def __init__(self, http_client: httpx.Client) -> None:
        self._client = http_client

    def _resolve_endpoint(self, cfg: AppConfig) -> tuple[str, str, str, str, str]:
        """Return (protocol, base_url, api_key, model, short_badge)."""
        info = get_ai_provider(cfg.ai_provider)
        protocol = str(info.get("protocol", "openai"))
        if cfg.translation_engine == "deepl":
            protocol = "deepl"
            info = get_ai_provider("deepl")
        base_url = (
            cfg.ai_base_url.strip()
            if info.get("show_base_url") and cfg.ai_base_url.strip()
            else str(info.get("base_url", "")).strip()
        ).rstrip("/")
        api_key = cfg.ai_api_key.strip()
        model = (cfg.ai_model or str(info.get("default_model", ""))).strip()
        badge = str(info.get("short_badge", "AI"))
        return protocol, base_url, api_key, model, badge

    def translate_single(
        self,
        cfg: AppConfig,
        text: str,
        target_lang: str,
        source_lang: str,
        smart_auto_flip: bool,
        secondary_lang: str,
        glossary_entries: Sequence[tuple[str, str]],
        currency_block: str = "",
    ) -> AiTranslationOutput:
        protocol, base_url, api_key, model, badge = self._resolve_endpoint(cfg)
        if protocol == "deepl":
            return self._deepl_single(
                api_key, text, target_lang, source_lang, cfg.translation_style, smart_auto_flip, secondary_lang
            )

        glossary_block = format_glossary_for_ai(text, glossary_entries) if cfg.use_glossary else ""
        sys_prompt = _build_single_system_prompt(
            target_lang=target_lang,
            source_lang=source_lang,
            style=cfg.translation_style,
            smart_auto_flip=smart_auto_flip,
            secondary_lang=secondary_lang,
            glossary_block=glossary_block,
            currency_block=currency_block,
        )
        raw = self._call_llm(protocol, base_url, api_key, model, sys_prompt, text, expect_json=True)
        parsed = _extract_json_object(raw)
        if parsed and isinstance(parsed.get("out"), str) and parsed["out"].strip():
            out_text = parsed["out"].strip()
            detected = str(parsed.get("src") or source_lang or "auto").strip() or "auto"
            flipped = bool(parsed.get("flipped", False))
            actual_target = secondary_lang if (flipped and smart_auto_flip and secondary_lang) else target_lang
            return AiTranslationOutput(
                translated_text=out_text,
                detected_source=detected,
                target_lang=actual_target,
                provider_label=f"AI · {badge}",
                auto_flipped=flipped,
            )

        # Fallback if a small local model returned clean plain text instead of JSON
        plain = _strip_reasoning_and_fences(raw).strip().strip('"')
        if not plain:
            raise RuntimeError("AI returned an empty translation.")
        return AiTranslationOutput(
            translated_text=plain,
            detected_source=source_lang if source_lang != "auto" else "auto",
            target_lang=target_lang,
            provider_label=f"AI · {badge}",
            auto_flipped=False,
        )

    def translate_batch(
        self,
        cfg: AppConfig,
        items: Sequence[tuple[str, str]],  # list of (sender_or_empty, text)
        target_lang: str,
        source_lang: str,
        glossary_entries: Sequence[tuple[str, str]],
        is_chat: bool = False,
        currency_block: str = "",
    ) -> tuple[list[str], str, str]:
        """Translate multiple messages with shared conversation context in 1 single call."""
        protocol, base_url, api_key, model, badge = self._resolve_endpoint(cfg)
        texts_only = [t for _, t in items]
        if protocol == "deepl":
            out, det = self._deepl_batch(api_key, texts_only, target_lang, source_lang, cfg.translation_style)
            return out, det, "DeepL"

        combined_text = "\n".join(texts_only)
        glossary_block = format_glossary_for_ai(combined_text, glossary_entries) if cfg.use_glossary else ""
        sys_prompt = _build_batch_system_prompt(
            target_lang=target_lang,
            source_lang=source_lang,
            style=cfg.translation_style,
            glossary_block=glossary_block,
            is_chat=is_chat,
            currency_block=currency_block,
        )
        payload = []
        for idx, (sender, txt) in enumerate(items):
            entry: dict[str, Any] = {"id": idx, "text": txt}
            if sender:
                entry["sender"] = sender
            payload.append(entry)
        user_msg = json.dumps(payload, ensure_ascii=False)

        raw = self._call_llm(protocol, base_url, api_key, model, sys_prompt, user_msg, expect_json=True)
        parsed = _extract_json_object(raw)
        if parsed and isinstance(parsed.get("items"), list) and len(parsed["items"]) == len(items):
            translated_list = [str(x).strip() for x in parsed["items"]]
            if all(translated_list):
                detected = str(parsed.get("src") or source_lang or "auto").strip() or "auto"
                return translated_list, detected, f"AI · {badge}"
        raise RuntimeError("AI batch response format mismatch.")

    def list_models(self, cfg: AppConfig) -> list[str]:
        """Fetch live model IDs from an OpenAI-compatible or Gemini endpoint."""
        protocol, base_url, api_key, _model, _badge = self._resolve_endpoint(cfg)
        if protocol == "deepl":
            return ["deepl"]
        if protocol == "gemini":
            if not api_key:
                return list(get_ai_provider("gemini").get("models", []))
            resp = self._client.get(
                f"{base_url}/models",
                params={"key": api_key},
                timeout=8.0,
            )
            resp.raise_for_status()
            models = []
            for item in resp.json().get("models", []):
                name = str(item.get("name", "")).replace("models/", "")
                methods = item.get("supportedGenerationMethods", [])
                if "generateContent" in methods and "gemini" in name.lower():
                    models.append(name)
            return models[:25] or list(get_ai_provider("gemini").get("models", []))

        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = self._client.get(f"{base_url}/models", headers=headers, timeout=8.0)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        ids = [str(item.get("id", "")).strip() for item in data if isinstance(item, dict) and item.get("id")]
        return ids[:40]

    def _call_llm(
        self,
        protocol: str,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_content: str,
        expect_json: bool = True,
    ) -> str:
        if protocol == "gemini":
            if not api_key:
                raise RuntimeError("Missing Gemini API key.")
            url = f"{base_url}/models/{model}:generateContent"
            gen_cfg: dict[str, Any] = {
                "temperature": 0.15,
                "maxOutputTokens": 2048,
            }
            if expect_json:
                gen_cfg["responseMimeType"] = "application/json"
            body = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": gen_cfg,
            }
            resp = self._client.post(url, params={"key": api_key}, json=body, timeout=18.0)
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError("Gemini returned no candidates.")
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(str(p.get("text", "")) for p in parts).strip()

        # OpenAI-compatible Chat Completions (Groq, DeepSeek, OpenRouter, OpenAI, Ollama, LM Studio, custom)
        url = f"{base_url}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in base_url.lower():
            headers["HTTP-Referer"] = "https://github.com/ttamZ1/SnapTranslate"
            headers["X-Title"] = "SnapTranslate"

        body: dict[str, Any] = {
            "model": model,
            "temperature": 0.15,
            "max_tokens": 2048,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        if expect_json and any(
            host in base_url.lower()
            for host in ("api.openai.com", "api.deepseek.com", "api.groq.com")
        ):
            body["response_format"] = {"type": "json_object"}

        resp = self._client.post(url, headers=headers, json=body, timeout=22.0)
        if resp.status_code == 400 and "response_format" in body:
            body.pop("response_format", None)
            resp = self._client.post(url, headers=headers, json=body, timeout=22.0)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("AI server returned no choices.")
        return str(choices[0].get("message", {}).get("content", "")).strip()

    def _deepl_url(self, api_key: str) -> str:
        if api_key.endswith(":fx"):
            return "https://api-free.deepl.com/v2/translate"
        return "https://api.deepl.com/v2/translate"

    def _deepl_batch(
        self,
        api_key: str,
        texts: Sequence[str],
        target_lang: str,
        source_lang: str,
        style: str,
    ) -> tuple[list[str], str]:
        if not api_key:
            raise RuntimeError("Missing DeepL API key.")
        tgt = _DEEPL_TARGET_MAP.get(target_lang, target_lang.split("-")[0].upper())
        payload: dict[str, Any] = {
            "text": list(texts),
            "target_lang": tgt,
        }
        if source_lang and source_lang != "auto":
            payload["source_lang"] = source_lang.split("-")[0].upper()
        if style == "formal":
            payload["formality"] = "prefer_more"
        elif style == "natural":
            payload["formality"] = "prefer_less"

        resp = self._client.post(
            self._deepl_url(api_key),
            headers={"Authorization": f"DeepL-Auth-Key {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=15.0,
        )
        resp.raise_for_status()
        translations = resp.json().get("translations") or []
        if len(translations) != len(texts):
            raise RuntimeError("DeepL returned incomplete batch.")
        out = [str(item.get("text", "")).strip() for item in translations]
        detected = str(translations[0].get("detected_source_language", source_lang)).lower()
        return out, detected

    def _deepl_single(
        self,
        api_key: str,
        text: str,
        target_lang: str,
        source_lang: str,
        style: str,
        smart_auto_flip: bool,
        secondary_lang: str,
    ) -> AiTranslationOutput:
        out_list, detected = self._deepl_batch(api_key, [text], target_lang, source_lang, style)
        if (
            smart_auto_flip
            and source_lang == "auto"
            and secondary_lang
            and secondary_lang.split("-")[0].lower() != target_lang.split("-")[0].lower()
            and detected.split("-")[0].lower() == target_lang.split("-")[0].lower()
        ):
            flipped_list, _ = self._deepl_batch(api_key, [text], secondary_lang, detected, style)
            return AiTranslationOutput(
                translated_text=flipped_list[0],
                detected_source=detected,
                target_lang=secondary_lang,
                provider_label="DeepL",
                auto_flipped=True,
            )
        return AiTranslationOutput(
            translated_text=out_list[0],
            detected_source=detected,
            target_lang=target_lang,
            provider_label="DeepL",
            auto_flipped=False,
        )
