"""Fast free translation client with LRU cache, smart VI<->EN auto-flip, and fallback."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import re
import threading
from typing import Sequence

import httpx

from app.chat_parser import ChatMessage


@dataclass
class TranslationResult:
    translated_text: str
    detected_source: str
    target_lang: str
    provider: str
    auto_flipped: bool = False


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
    # Vietnamese diacritics detection
    if re.search(r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]", text):
        return "vi"
    return "en"


def _same_lang(a: str, b: str) -> bool:
    return a.split("-")[0].lower() == b.split("-")[0].lower()


class TranslatorService:
    """Translates text via Google Translate endpoints with MyMemory fallback."""

    def __init__(self, cache_size: int = 256) -> None:
        self._cache: OrderedDict[tuple[str, str, str], TranslationResult] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()
        self._client = httpx.Client(
            timeout=httpx.Timeout(10.0, connect=5.0),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
            follow_redirects=True,
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def warmup_background(self) -> None:
        """Pre-establish HTTPS keep-alive connection in background so first translation is ~80ms."""
        def _warm() -> None:
            try:
                self._client.get(
                    "https://clients5.google.com/translate_a/t",
                    params={"client": "dict-chrome-ex", "sl": "en", "tl": "vi", "q": "ok"},
                )
            except Exception:
                pass

        threading.Thread(target=_warm, daemon=True, name="translate-warmup").start()

    def translate_batch(
        self,
        texts: Sequence[str],
        target_lang: str = "vi",
        source_lang: str = "auto",
        smart_auto_flip: bool = False,
        secondary_lang: str = "en",
    ) -> list[TranslationResult]:
        """Translate multiple short snippets in ONE single batched HTTP round-trip (~80ms vs ~900ms).

        Checks the LRU cache per item first and stores each result individually so scrolling
        in Live mode hits cache at ~0ms for previously seen messages.
        """
        if not texts:
            return []

        results: list[TranslationResult | None] = [None] * len(texts)
        uncached_indices: list[int] = []
        uncached_clean: list[str] = []

        for idx, raw in enumerate(texts):
            cleaned = " ".join(raw.strip().splitlines()).strip()
            if not cleaned:
                results[idx] = TranslationResult("", source_lang, target_lang, "none")
                continue
            cache_key = (cleaned, source_lang, target_lang)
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
            ):
                results[idx] = cached
            else:
                uncached_indices.append(idx)
                uncached_clean.append(cleaned)

        if not uncached_indices:
            return [r for r in results if r is not None]

        # Single-item fast path or small batch via 1 combined newline-separated request
        batch_ok = False
        if len(uncached_clean) >= 2 and sum(len(s) for s in uncached_clean) <= 1800:
            joined = "\n".join(uncached_clean)
            batch_res = self._translate_google_clients5(joined, target_lang, source_lang)
            if batch_res is not None:
                parts = [p.strip() for p in batch_res.translated_text.splitlines()]
                if len(parts) == len(uncached_clean) and all(parts):
                    batch_ok = True
                    for idx, orig_s, trans_s in zip(uncached_indices, uncached_clean, parts):
                        item_res = TranslationResult(
                            translated_text=trans_s,
                            detected_source=batch_res.detected_source,
                            target_lang=target_lang,
                            provider=batch_res.provider,
                        )
                        # Respect smart_auto_flip if the whole batch was already in target_lang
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
                            with self._lock:
                                self._cache[(orig_s, source_lang, target_lang)] = item_res
                                if len(self._cache) > self._cache_size:
                                    self._cache.popitem(last=False)
                        results[idx] = item_res

        if not batch_ok:
            def _one(idx: int) -> tuple[int, TranslationResult]:
                return idx, self.translate(
                    texts[idx],
                    target_lang=target_lang,
                    source_lang=source_lang,
                    smart_auto_flip=smart_auto_flip,
                    secondary_lang=secondary_lang,
                )

            with ThreadPoolExecutor(max_workers=min(6, len(uncached_indices))) as pool:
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

        res = self._translate_once(cleaned, target_lang, source_lang)

        # Smart Auto-Flip: if source==auto and detected language equals target_lang,
        # automatically translate into secondary_lang (e.g., VI -> EN) instead of echoing!
        if (
            smart_auto_flip
            and source_lang == "auto"
            and secondary_lang
            and not _same_lang(target_lang, secondary_lang)
            and res.detected_source
            and _same_lang(res.detected_source, target_lang)
        ):
            flipped = self._translate_once(cleaned, secondary_lang, res.detected_source)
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
        """Translate all parsed ChatMessage bodies & replies in ONE batched HTTP request (~80ms)."""
        if not messages:
            return [], source_lang, "none"

        # Flatten bodies + optional reply previews into a single batch
        batch_inputs: list[str] = []
        body_slots: list[int] = []
        reply_slots: list[int | None] = []
        for msg in messages:
            body_slots.append(len(batch_inputs))
            batch_inputs.append(msg.body)
            if msg.reply_preview:
                reply_slots.append(len(batch_inputs))
                batch_inputs.append(msg.reply_preview)
            else:
                reply_slots.append(None)

        translated_all = self.translate_batch(
            batch_inputs,
            target_lang=target_lang,
            source_lang=source_lang,
            smart_auto_flip=smart_auto_flip,
            secondary_lang=secondary_lang,
        )

        out_msgs: list[ChatMessage] = []
        detected = source_lang
        provider = "Google Translate"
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

    def _translate_once(
        self, cleaned: str, target_lang: str, source_lang: str
    ) -> TranslationResult:
        cache_key = (cleaned, source_lang, target_lang)
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cached

        result = self._translate_google_clients5(cleaned, target_lang, source_lang)
        if result is None:
            result = self._translate_google_gtx(cleaned, target_lang, source_lang)
        if result is None:
            result = self._translate_mymemory(cleaned, target_lang, source_lang)
        if result is None:
            raise RuntimeError("Không thể kết nối dịch vụ dịch thuật. Kiểm tra mạng Internet.")

        with self._lock:
            self._cache[cache_key] = result
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return result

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
                provider="Google Translate",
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
                provider="Google Translate",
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
