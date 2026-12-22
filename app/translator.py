"""Multi-engine smart translator: AI Context-Aware (Gemini/Groq/DeepSeek/OpenRouter/OpenAI/Local), DeepL, Microsoft Neural & Google fallback."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import re
import threading
import time
from typing import Sequence

import httpx

from app.ai_translator import AiTranslationClient
from app.chat_parser import ChatMessage
from app.config import AppConfig
from app.currency import CurrencyConverter
from app.glossary import (
    apply_glossary_shield,
    glossary_fingerprint,
    load_glossary,
    restore_glossary_shield,
)
from app.text_norm import is_likely_vietnamese, normalize_for_translation


@dataclass
class TranslationResult:
    translated_text: str
    detected_source: str
    target_lang: str
    provider: str
    auto_flipped: bool = False


_EDGE_TO_MAP: dict[str, str] = {
    "zh-CN": "zh-Hans",
    "zh-TW": "zh-Hant",
    "tl": "fil",
}
_EDGE_FROM_NORM: dict[str, str] = {
    "zh-hans": "zh-CN",
    "zh-hant": "zh-TW",
    "fil": "tl",
}


def _to_edge_lang(code: str) -> str:
    return _EDGE_TO_MAP.get(code, code)


def _norm_edge_detected(code: str) -> str:
    return _EDGE_FROM_NORM.get(code.lower(), code)


def _guess_lang_from_script(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh-CN"
    if re.search(r"[\u0400-\u04ff]", text):
        return "ru"
    if re.search(r"[\u0e00-\u0e7f]", text):
        return "th"
    if re.search(r"[\u0600-\u06ff]", text):
        return "ar"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if is_likely_vietnamese(text):
        return "vi"
    return "en"


def _explicit_script_hint_for_edge(text: str) -> str:
    """Return a strong script hint only when non-Latin/Vietnamese characters are clearly present.

    Prevents Microsoft Edge auto-detect from misclassifying short mixed-script chat messages
    like 'gemini vt3 220%收' as Estonian ('et')!
    """
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh-Hans"
    if re.search(r"[\u0e00-\u0e7f]", text):
        return "th"
    if re.search(r"[\u0400-\u04ff]", text):
        return "ru"
    if re.search(
        r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]", text
    ):
        return "vi"
    return ""


def _same_lang(a: str, b: str) -> bool:
    return a.split("-")[0].lower() == b.split("-")[0].lower()


class TranslatorService:
    """High-accuracy multi-engine translator with AI context mode, Microsoft Neural, DeepL, Glossary & LRU cache."""

    def __init__(
        self,
        config: AppConfig | None = None,
        cache_size: int = 320,
    ) -> None:
        self._config = config or AppConfig()
        self._cache: OrderedDict[tuple[str, ...], TranslationResult] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()
        self._glossary: list[tuple[str, str]] = load_glossary()
        self._glossary_fp: str = glossary_fingerprint(self._glossary)
        self._client = httpx.Client(
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
            follow_redirects=True,
        )
        self._ai = AiTranslationClient(self._client)
        self._currency = CurrencyConverter(http_client=self._client)

    @property
    def currency(self) -> CurrencyConverter:
        return self._currency

    def set_config(self, config: AppConfig) -> None:
        self._config = config
        self.clear_cache()

    def reload_glossary(self) -> list[tuple[str, str]]:
        self._glossary = load_glossary()
        self._glossary_fp = glossary_fingerprint(self._glossary)
        self.clear_cache()
        return list(self._glossary)

    def get_glossary(self) -> list[tuple[str, str]]:
        return list(self._glossary)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def _effective_mode(self) -> str:
        """Resolve which primary engine should run right now: 'ai' | 'deepl' | 'microsoft' | 'google'."""
        cfg = self._config
        eng = (cfg.translation_engine or "auto").lower()
        if eng == "google":
            return "google"
        if eng == "microsoft":
            return "microsoft"
        if eng == "deepl":
            return "deepl" if cfg.ai_api_key.strip() else "microsoft"
        if eng == "ai":
            if cfg.has_ai_ready():
                return "deepl" if cfg.ai_provider == "deepl" else "ai"
            return "microsoft"
        # "auto": Smart priority -> AI / DeepL if configured, else Microsoft Neural
        if cfg.has_ai_ready():
            return "deepl" if cfg.ai_provider == "deepl" else "ai"
        return "microsoft"

    def _cache_signature(self) -> str:
        cfg = self._config
        mode = self._effective_mode()
        g_fp = self._glossary_fp if cfg.use_glossary else "nogloss"
        c_sig = f"{cfg.currency_target}:{cfg.currency_mode}"
        if mode in ("ai", "deepl"):
            return f"{mode}:{cfg.ai_provider}:{cfg.ai_model}:{cfg.translation_style}:{g_fp}:{c_sig}"
        return f"{mode}:{g_fp}:{c_sig}"

    def active_engine_summary(self) -> tuple[str, bool]:
        """Return (short_label, is_ai_or_pro) for UI status pills."""
        mode = self._effective_mode()
        if mode == "ai":
            from app.config import get_ai_provider

            badge = str(get_ai_provider(self._config.ai_provider).get("short_badge", "AI"))
            return f"AI · {badge}", True
        if mode == "deepl":
            return "DeepL", True
        if mode == "google":
            return "Google", False
        return "Microsoft", False

    def warmup_background(self) -> None:
        """Pre-establish HTTPS keep-alive connection & refresh live FX rates in background."""
        self._currency.refresh_async()

        def _warm() -> None:
            try:
                self._client.post(
                    "https://edge.microsoft.com/translate/translatetext",
                    params={"to": "vi", "isEnterpriseClient": "false"},
                    headers={"Content-Type": "application/json"},
                    json=["ok"],
                    timeout=5.0,
                )
            except Exception:
                try:
                    self._client.get(
                        "https://clients5.google.com/translate_a/t",
                        params={"client": "dict-chrome-ex", "sl": "en", "tl": "vi", "q": "ok"},
                        timeout=5.0,
                    )
                except Exception:
                    pass

        threading.Thread(target=_warm, daemon=True, name="translate-warmup").start()

    def list_ai_models(self, override_cfg: AppConfig | None = None) -> list[str]:
        return self._ai.list_models(override_cfg or self._config)

    def test_ai_connection(
        self, override_cfg: AppConfig | None = None, target_lang: str = "vi"
    ) -> tuple[bool, str, int]:
        """Run a real live translation probe against configured AI/DeepL provider."""
        cfg = override_cfg or self._config
        sample = "team 25刀一个席位" if target_lang.startswith("vi") else "Hello, how is your day going?"
        t0 = time.perf_counter()
        try:
            out = self._ai.translate_single(
                cfg=cfg,
                text=sample,
                target_lang=target_lang,
                source_lang="auto",
                smart_auto_flip=False,
                secondary_lang=cfg.secondary_lang,
                glossary_entries=self._glossary,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            return True, f"{out.provider_label}: \"{out.translated_text}\"", ms
        except Exception as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            return False, str(exc), ms

    def translate_batch(
        self,
        texts: Sequence[str],
        target_lang: str = "vi",
        source_lang: str = "auto",
        smart_auto_flip: bool = False,
        secondary_lang: str = "en",
        senders: Sequence[str] | None = None,
        is_chat: bool = False,
    ) -> list[TranslationResult]:
        """Translate multiple short snippets in ONE batched HTTP round-trip with per-item LRU cache."""
        if not texts:
            return []

        sig = self._cache_signature()
        results: list[TranslationResult | None] = [None] * len(texts)
        uncached_indices: list[int] = []
        uncached_clean: list[str] = []
        uncached_senders: list[str] = []

        for idx, raw in enumerate(texts):
            cleaned = " ".join(raw.strip().splitlines()).strip()
            if not cleaned:
                results[idx] = TranslationResult("", source_lang, target_lang, "none")
                continue
            cache_key = (sig, cleaned, source_lang, target_lang)
            with self._lock:
                cached = self._cache.get(cache_key)
                if cached is not None:
                    self._cache.move_to_end(cache_key)
            if cached is not None and not (
                smart_auto_flip
                and source_lang == "auto"
                and secondary_lang
                and not _same_lang(target_lang, secondary_lang)
                and _same_lang(cached.detected_source, target_lang)
                and not cached.auto_flipped
            ):
                results[idx] = cached
            else:
                uncached_indices.append(idx)
                uncached_clean.append(cleaned)
                uncached_senders.append(senders[idx] if senders and idx < len(senders) else "")

        if not uncached_indices:
            return [r for r in results if r is not None]

        mode = self._effective_mode()
        batch_ok = False

        # 1. Context-Aware AI / DeepL Batch Path (best quality, understands conversation flow!)
        if mode in ("ai", "deepl") and len(uncached_clean) >= 2 and sum(len(s) for s in uncached_clean) <= 3500:
            try:
                ai_items = list(zip(uncached_senders, uncached_clean))
                curr_block = self._currency.build_ai_hints(
                    "\n".join(uncached_clean),
                    self._config.currency_target,
                    target_lang,
                    self._config.currency_mode,
                )
                tr_texts, detected, prov = self._ai.translate_batch(
                    cfg=self._config,
                    items=ai_items,
                    target_lang=target_lang,
                    source_lang=source_lang,
                    glossary_entries=self._glossary,
                    is_chat=is_chat,
                    currency_block=curr_block,
                )
                if len(tr_texts) == len(uncached_clean):
                    batch_ok = True
                    for idx, orig_s, trans_s in zip(uncached_indices, uncached_clean, tr_texts):
                        item_res = TranslationResult(
                            translated_text=trans_s,
                            detected_source=detected,
                            target_lang=target_lang,
                            provider=prov,
                        )
                        self._store_cache((sig, orig_s, source_lang, target_lang), item_res)
                        results[idx] = item_res
            except Exception:
                batch_ok = False

        # 2. Microsoft Edge Neural Native Batch Path (zero-key, 1 JSON round-trip, glossary-shielded!)
        if not batch_ok and mode != "google" and len(uncached_clean) >= 2 and sum(len(s) for s in uncached_clean) <= 2800:
            edge_items = self._translate_edge_batch(uncached_clean, target_lang, source_lang)
            if edge_items is not None and len(edge_items) == len(uncached_clean):
                batch_ok = True
                for idx, orig_s, item_res in zip(uncached_indices, uncached_clean, edge_items):
                    if (
                        smart_auto_flip
                        and source_lang == "auto"
                        and secondary_lang
                        and not _same_lang(target_lang, secondary_lang)
                        and _same_lang(item_res.detected_source, target_lang)
                    ):
                        item_res = self.translate(
                            orig_s,
                            target_lang=target_lang,
                            source_lang=source_lang,
                            smart_auto_flip=True,
                            secondary_lang=secondary_lang,
                        )
                    else:
                        self._store_cache((sig, orig_s, source_lang, target_lang), item_res)
                    results[idx] = item_res

        # 3. Google clients5 Newline Batch Fallback
        if not batch_ok and len(uncached_clean) >= 2 and sum(len(s) for s in uncached_clean) <= 1800:
            prepped, restore_lists = self._prep_list_for_mt(uncached_clean, target_lang)
            joined = "\n".join(prepped)
            batch_res = self._translate_google_clients5(joined, target_lang, source_lang)
            if batch_res is not None:
                parts = [p.strip() for p in batch_res.translated_text.splitlines()]
                if len(parts) == len(uncached_clean) and all(parts):
                    batch_ok = True
                    for idx, orig_s, trans_s, restores in zip(
                        uncached_indices, uncached_clean, parts, restore_lists
                    ):
                        clean_t = restore_glossary_shield(trans_s, restores)
                        item_res = TranslationResult(
                            translated_text=clean_t,
                            detected_source=batch_res.detected_source,
                            target_lang=target_lang,
                            provider=batch_res.provider,
                        )
                        if (
                            smart_auto_flip
                            and source_lang == "auto"
                            and secondary_lang
                            and not _same_lang(target_lang, secondary_lang)
                            and _same_lang(item_res.detected_source, target_lang)
                        ):
                            item_res = self.translate(
                                orig_s,
                                target_lang=target_lang,
                                source_lang=source_lang,
                                smart_auto_flip=True,
                                secondary_lang=secondary_lang,
                            )
                        else:
                            self._store_cache((sig, orig_s, source_lang, target_lang), item_res)
                        results[idx] = item_res

        # 4. Individual fallback (single item or failed batch)
        if not batch_ok:
            def _one(idx: int) -> tuple[int, TranslationResult]:
                return idx, self.translate(
                    texts[idx],
                    target_lang=target_lang,
                    source_lang=source_lang,
                    smart_auto_flip=smart_auto_flip,
                    secondary_lang=secondary_lang,
                )

            if len(uncached_indices) == 1:
                i0 = uncached_indices[0]
                _, results[i0] = _one(i0)
            else:
                with ThreadPoolExecutor(max_workers=min(4, len(uncached_indices))) as pool:
                    for idx, tr_res in pool.map(_one, uncached_indices):
                        results[idx] = tr_res

        return [
            r if r is not None else TranslationResult("", source_lang, target_lang, "none")
            for r in results
        ]

    def translate(
        self,
        text: str,
        target_lang: str = "vi",
        source_lang: str = "auto",
        smart_auto_flip: bool = False,
        secondary_lang: str = "en",
    ) -> TranslationResult:
        cleaned = text.strip()
        if not cleaned:
            return TranslationResult("", source_lang, target_lang, "none")

        sig = self._cache_signature()
        mode = self._effective_mode()

        # Single-round-trip Smart Auto-Flip for AI / DeepL!
        if mode in ("ai", "deepl"):
            cache_key = (sig, cleaned, source_lang, target_lang, "flip" if smart_auto_flip else "noflip", secondary_lang)
            cached = self._get_cache(cache_key)
            if cached is not None:
                return cached
            try:
                # Predict effective output language for accurate real-time currency hints even on auto-flip
                eff_tgt = target_lang
                if smart_auto_flip and source_lang == "auto" and secondary_lang and not _same_lang(target_lang, secondary_lang):
                    lh = _explicit_script_hint_for_edge(cleaned) or ("vi" if is_likely_vietnamese(cleaned) else "")
                    if lh and _same_lang(_norm_edge_detected(lh), target_lang):
                        eff_tgt = secondary_lang
                curr_block = self._currency.build_ai_hints(
                    cleaned,
                    self._config.currency_target,
                    eff_tgt,
                    self._config.currency_mode,
                )
                ai_out = self._ai.translate_single(
                    cfg=self._config,
                    text=cleaned,
                    target_lang=target_lang,
                    source_lang=source_lang,
                    smart_auto_flip=smart_auto_flip,
                    secondary_lang=secondary_lang,
                    glossary_entries=self._glossary,
                    currency_block=curr_block,
                )
                res = TranslationResult(
                    translated_text=ai_out.translated_text,
                    detected_source=ai_out.detected_source,
                    target_lang=ai_out.target_lang,
                    provider=ai_out.provider_label,
                    auto_flipped=ai_out.auto_flipped,
                )
                self._store_cache(cache_key, res)
                return res
            except Exception:
                # Graceful silent fallback to free Neural MT so user is NEVER stuck!
                pass

        # Zero-Latency Local Auto-Flip Short-Circuit (1 HTTP hop instead of 2!):
        # When local script detection already knows with high certainty that the input is in target_lang
        # (e.g. Vietnamese diacritics/words when target_lang=='vi', or CJK when target_lang=='zh-CN'),
        # jump straight to translating into secondary_lang in ONE single round-trip!
        if (
            smart_auto_flip
            and source_lang == "auto"
            and secondary_lang
            and not _same_lang(target_lang, secondary_lang)
        ):
            local_hint = _explicit_script_hint_for_edge(cleaned)
            if not local_hint and is_likely_vietnamese(cleaned):
                local_hint = "vi"
            if local_hint and _same_lang(_norm_edge_detected(local_hint), target_lang):
                det_local = _norm_edge_detected(local_hint)
                flipped = self._translate_once_free(
                    cleaned,
                    secondary_lang,
                    det_local,
                    prefer_google=(mode == "google"),
                )
                return TranslationResult(
                    translated_text=flipped.translated_text,
                    detected_source=det_local,
                    target_lang=secondary_lang,
                    provider=flipped.provider,
                    auto_flipped=True,
                )

        res = self._translate_once_free(cleaned, target_lang, source_lang, prefer_google=(mode == "google"))

        # Smart Auto-Flip: if source==auto and detected language equals target_lang,
        # automatically translate into secondary_lang instead of echoing!
        if (
            smart_auto_flip
            and source_lang == "auto"
            and secondary_lang
            and not _same_lang(target_lang, secondary_lang)
            and res.detected_source
            and _same_lang(res.detected_source, target_lang)
        ):
            flipped = self._translate_once_free(
                cleaned,
                secondary_lang,
                res.detected_source,
                prefer_google=(mode == "google"),
            )
            return TranslationResult(
                translated_text=flipped.translated_text,
                detected_source=res.detected_source,
                target_lang=secondary_lang,
                provider=flipped.provider,
                auto_flipped=True,
            )

        return res

    def translate_chat_messages(
        self,
        messages: Sequence[ChatMessage],
        target_lang: str = "vi",
        source_lang: str = "auto",
        smart_auto_flip: bool = False,
        secondary_lang: str = "en",
    ) -> tuple[list[ChatMessage], str, str]:
        """Translate all parsed ChatMessage bodies & replies with conversation context in ONE batch."""
        if not messages:
            return [], source_lang, "none"

        batch_inputs: list[str] = []
        batch_senders: list[str] = []
        body_slots: list[int] = []
        reply_slots: list[int | None] = []
        for msg in messages:
            body_slots.append(len(batch_inputs))
            batch_inputs.append(msg.body)
            batch_senders.append(msg.sender or "")
            if msg.reply_preview:
                reply_slots.append(len(batch_inputs))
                batch_inputs.append(msg.reply_preview)
                batch_senders.append(msg.reply_to_sender or "")
            else:
                reply_slots.append(None)

        translated_all = self.translate_batch(
            batch_inputs,
            target_lang=target_lang,
            source_lang=source_lang,
            smart_auto_flip=smart_auto_flip,
            secondary_lang=secondary_lang,
            senders=batch_senders,
            is_chat=True,
        )

        out_msgs: list[ChatMessage] = []
        detected = source_lang
        provider = "Microsoft"
        for msg, b_idx, r_idx in zip(messages, body_slots, reply_slots):
            b_res = translated_all[b_idx]
            if detected == source_lang and b_res.detected_source and b_res.detected_source != "auto":
                detected = b_res.detected_source
            if b_res.provider and b_res.provider != "none":
                provider = b_res.provider
            r_text = translated_all[r_idx].translated_text if r_idx is not None else ""
            out_msgs.append(
                replace(
                    msg,
                    translated_body=b_res.translated_text,
                    translated_reply=r_text,
                )
            )
        return out_msgs, detected, provider

    def _get_cache(self, key: tuple[str, ...]) -> TranslationResult | None:
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
            return cached

    def _store_cache(self, key: tuple[str, ...], val: TranslationResult) -> None:
        with self._lock:
            self._cache[key] = val
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    def _prep_for_mt(self, text: str, target_lang: str) -> tuple[str, list[tuple[str, str]]]:
        norm = normalize_for_translation(text)
        curr_text, curr_restores = self._currency.prepare_for_mt(
            norm,
            self._config.currency_target,
            target_lang,
            self._config.currency_mode,
        )
        if not self._config.use_glossary or not self._glossary:
            return curr_text, curr_restores
        gloss_text, gloss_restores = apply_glossary_shield(curr_text, self._glossary, target_lang)
        return gloss_text, list(gloss_restores) + list(curr_restores)

    def _prep_list_for_mt(
        self, texts: Sequence[str], target_lang: str
    ) -> tuple[list[str], list[list[tuple[str, str]]]]:
        prepped: list[str] = []
        restores: list[list[tuple[str, str]]] = []
        for txt in texts:
            p, r = self._prep_for_mt(txt, target_lang)
            prepped.append(p)
            restores.append(r)
        return prepped, restores

    def _translate_once_free(
        self,
        cleaned: str,
        target_lang: str,
        source_lang: str,
        prefer_google: bool = False,
    ) -> TranslationResult:
        sig = self._cache_signature()
        cache_key = (sig, "free", cleaned, source_lang, target_lang)
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        prepped, restores = self._prep_for_mt(cleaned, target_lang)
        result: TranslationResult | None = None

        if not prefer_google:
            edge_list = self._translate_edge_batch(
                [cleaned], target_lang, source_lang, already_prepped=[(prepped, restores)]
            )
            if edge_list:
                result = edge_list[0]

        if result is None:
            raw_g = self._translate_google_clients5(prepped, target_lang, source_lang)
            if raw_g is None:
                raw_g = self._translate_google_gtx(prepped, target_lang, source_lang)
            if raw_g is not None:
                result = TranslationResult(
                    translated_text=restore_glossary_shield(raw_g.translated_text, restores),
                    detected_source=raw_g.detected_source,
                    target_lang=target_lang,
                    provider=raw_g.provider,
                )

        if result is None and prefer_google:
            edge_list = self._translate_edge_batch(
                [cleaned], target_lang, source_lang, already_prepped=[(prepped, restores)]
            )
            if edge_list:
                result = edge_list[0]

        if result is None:
            raw_mm = self._translate_mymemory(prepped, target_lang, source_lang)
            if raw_mm is not None:
                result = TranslationResult(
                    translated_text=restore_glossary_shield(raw_mm.translated_text, restores),
                    detected_source=raw_mm.detected_source,
                    target_lang=target_lang,
                    provider=raw_mm.provider,
                )

        if result is None:
            raise RuntimeError("Không thể kết nối dịch vụ dịch thuật. Kiểm tra mạng Internet.")

        self._store_cache(cache_key, result)
        return result

    def _translate_edge_batch(
        self,
        texts: Sequence[str],
        target_lang: str,
        source_lang: str,
        already_prepped: Sequence[tuple[str, list[tuple[str, str]]]] | None = None,
    ) -> list[TranslationResult] | None:
        """Free Microsoft Edge Neural Translator (supports JSON batches + script guard)."""
        try:
            if already_prepped is not None:
                prepped = [p for p, _ in already_prepped]
                restore_lists = [r for _, r in already_prepped]
            else:
                prepped, restore_lists = self._prep_list_for_mt(texts, target_lang)

            params: dict[str, str] = {
                "to": _to_edge_lang(target_lang),
                "isEnterpriseClient": "false",
            }
            if source_lang and source_lang != "auto":
                params["from"] = _to_edge_lang(source_lang)
            else:
                # Script guard: if ALL items share the same strong non-Latin script (e.g. CJK chat),
                # pass `from` explicitly so short mixed messages like 'gemini vt3 220%收' never misdetect!
                hints = {_explicit_script_hint_for_edge(orig) for orig in texts}
                if len(hints) == 1:
                    only_hint = next(iter(hints))
                    if only_hint:
                        params["from"] = only_hint

            resp = self._client.post(
                "https://edge.microsoft.com/translate/translatetext",
                params=params,
                headers={"Content-Type": "application/json"},
                json=prepped,
                timeout=8.0,
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list) or len(data) != len(texts):
                return None

            out: list[TranslationResult] = []
            for item, restores in zip(data, restore_lists):
                translations = item.get("translations") or []
                if not translations:
                    return None
                raw_trans = str(translations[0].get("text", "")).strip()
                if not raw_trans:
                    return None
                det = item.get("detectedLanguage", {}).get("language") or params.get("from") or source_lang
                out.append(
                    TranslationResult(
                        translated_text=restore_glossary_shield(raw_trans, restores),
                        detected_source=_norm_edge_detected(str(det)),
                        target_lang=target_lang,
                        provider="Microsoft",
                    )
                )
            return out
        except Exception:
            return None

    def _translate_google_clients5(
        self, text: str, target_lang: str, source_lang: str
    ) -> TranslationResult | None:
        try:
            resp = self._client.get(
                "https://clients5.google.com/translate_a/t",
                params={
                    "client": "dict-chrome-ex",
                    "sl": source_lang,
                    "tl": target_lang,
                    "q": text,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list) or not data:
                return None

            first = data[0]
            if isinstance(first, list) and first:
                translated = str(first[0])
                detected = str(first[1]) if len(first) > 1 and first[1] else source_lang
            elif isinstance(first, str):
                translated = first
                detected = source_lang
            else:
                return None

            translated = translated.strip()
            if not translated:
                return None
            return TranslationResult(
                translated_text=translated,
                detected_source=detected,
                target_lang=target_lang,
                provider="Google",
            )
        except Exception:
            return None

    def _translate_google_gtx(
        self, text: str, target_lang: str, source_lang: str
    ) -> TranslationResult | None:
        try:
            resp = self._client.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source_lang,
                    "tl": target_lang,
                    "dt": "t",
                    "q": text,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            segments = data[0] if isinstance(data, list) and data else []
            translated = "".join(seg[0] for seg in segments if seg and seg[0])
            detected = data[2] if len(data) > 2 and isinstance(data[2], str) else source_lang
            if not translated:
                return None
            return TranslationResult(
                translated_text=translated.strip(),
                detected_source=detected,
                target_lang=target_lang,
                provider="Google",
            )
        except Exception:
            return None

    def _translate_mymemory(
        self, text: str, target_lang: str, source_lang: str
    ) -> TranslationResult | None:
        try:
            src = _guess_lang_from_script(text) if source_lang == "auto" else source_lang
            resp = self._client.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text[:490], "langpair": f"{src}|{target_lang}"},
            )
            resp.raise_for_status()
            data = resp.json()
            translated = data.get("responseData", {}).get("translatedText", "")
            if not translated:
                return None
            return TranslationResult(
                translated_text=translated.strip(),
                detected_source=src,
                target_lang=target_lang,
                provider="MyMemory",
            )
        except Exception:
            return None
