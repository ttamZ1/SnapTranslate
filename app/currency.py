"""Real-time currency converter with free zero-key live rates, disk caching, and smart text detection.

Supports:
- Vietnamese shorthand & full money expressions: 150k vnd, 150k, 1tr6, 1,6 triệu, 2 củ 5, 150.000đ, 500 nghìn
- Foreign prices: 299元, 299块, 299 CNY/RMB, ¥299, $25, 25 USD, 25刀, 3,800円, ₩25,000, €49, £20, ฿350, NT$500...
- Smart direction & mode:
  * VND -> Foreign (outgoing chat/pricing): cleanly converts right into target currency (e.g. ~38.5 CNY / ~38.5元 / ~$5.75)
  * Foreign -> VND (reading foreign screens): keeps original price + clean inline VND equivalent (e.g. 299元 (~1,16 triệu đ))
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import threading
import time
from typing import Sequence

import httpx

from app.config import APP_DIR, language_default_currency
from app.text_norm import is_likely_vietnamese

RATES_CACHE_PATH = APP_DIR / "rates_cache.json"
RATES_TTL_SEC = 6 * 3600  # Refresh live rates every 6 hours

# Offline fallback rates relative to 1 USD (updated immediately in background on startup)
_FALLBACK_USD_RATES: dict[str, float] = {
    "USD": 1.0,
    "VND": 26000.0,
    "CNY": 6.75,
    "TWD": 32.0,
    "JPY": 158.0,
    "KRW": 1430.0,
    "EUR": 0.91,
    "GBP": 0.78,
    "THB": 33.8,
    "SGD": 1.33,
    "AUD": 1.54,
    "CAD": 1.39,
    "HKD": 7.78,
    "IDR": 16200.0,
    "MYR": 4.42,
    "PHP": 58.0,
    "RUB": 92.0,
    "UAH": 41.5,
    "INR": 86.0,
    "PLN": 3.95,
    "SEK": 10.6,
    "TRY": 36.0,
    "BRL": 5.8,
    "SAR": 3.75,
    "KHR": 4050.0,
    "LAK": 21800.0,
    "MMK": 2100.0,
    "BDT": 121.0,
    "CZK": 23.4,
    "RON": 4.55,
}

_ZERO_DECIMAL_CURRENCIES = {"VND", "JPY", "KRW", "IDR", "KHR", "LAK", "MMK"}
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_JP_KANA_RE = re.compile(r"[\u3040-\u30ff]")


@dataclass
class DetectedPrice:
    start: int
    end: int
    raw_text: str
    amount: float
    currency: str


def _parse_number(raw: str, is_vnd_integer: bool = False) -> float | None:
    s = raw.strip().replace(" ", "")
    if not s:
        return None
    # Vietnamese thousands format like 150.000 or 1.500.000
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        return float(s.replace(".", ""))
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", s):
        return float(s.replace(",", ""))
    if is_vnd_integer and re.fullmatch(r"\d{4,}", s):
        return float(s)
    # Standard decimal with comma or dot (e.g. 1,6 or 49.99)
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


# Ordered regex patterns (longest/most explicit first to avoid partial matches)
_VN_TR_DEC_RE = re.compile(
    r"(?<!\w)(\d+)\s*(?:tr|triệu|củ)\s*(\d{1,2})(?:\s*(?:vnd|vnđ|đồng|đ))?(?!\w)",
    re.IGNORECASE,
)
_VN_TR_RE = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d{1,2})?)\s*(?:tr|triệu|củ)(?:\s*(?:vnd|vnđ|đồng|đ))?(?!\w)",
    re.IGNORECASE,
)
_VN_K_EXPL_RE = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d{1,2})?)\s*(?:k|nghìn|ngàn)\s*(?:vnd|vnđ|đồng|đ)(?!\w)",
    re.IGNORECASE,
)
_VN_K_BARE_RE = re.compile(
    r"(?<!\w)(\d{1,4}(?:[.,]\d)?)\s*(?:k|nghìn|ngàn)(?!\w)",
    re.IGNORECASE,
)
_VN_FULL_RE = re.compile(
    r"(?<!\w)(\d{1,3}(?:[.,]\d{3})+|\d{4,11})\s*(?:vnd|vnđ|việt\s+nam\s+đồng|đồng|đ|₫)(?!\w)",
    re.IGNORECASE,
)

# Foreign currency patterns
_FOREIGN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<!\w)NT\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "TWD"),
    (re.compile(r"(?<!\w)S\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "SGD"),
    (re.compile(r"(?<!\w)A\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "AUD"),
    (re.compile(r"(?<!\w)HK\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "HKD"),
    (re.compile(r"(?<!\w)US\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "USD"),
    (re.compile(r"(?<!\w)\$\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "USD"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:USD|đô(?:\s*la)?|刀)(?!\w)", re.IGNORECASE), "USD"),
    (re.compile(r"(?<!\w)CN[¥￥]\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "CNY"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:CNY|RMB|元|块|人民币|tệ)(?!\w)", re.IGNORECASE), "CNY"),
    (re.compile(r"(?<!\w)JP[¥￥]\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)", re.IGNORECASE), "JPY"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:JPY|円|yên)(?!\w)", re.IGNORECASE), "JPY"),
    # Bare ¥ / ￥: disambiguated dynamically (JPY if Japanese Kana present, else CNY)
    (re.compile(r"(?<!\w)[¥￥]\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "YEN_OR_YUAN"),
    (re.compile(r"(?<!\w)₩\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "KRW"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:KRW|원|won)(?!\w)", re.IGNORECASE), "KRW"),
    (re.compile(r"(?<!\w)€\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "EUR"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:EUR|euro)(?!\w)", re.IGNORECASE), "EUR"),
    (re.compile(r"(?<!\w)£\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "GBP"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:GBP|bảng\s*anh)(?!\w)", re.IGNORECASE), "GBP"),
    (re.compile(r"(?<!\w)฿\s*(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"), "THB"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:THB|baht|bạt)(?!\w)", re.IGNORECASE), "THB"),
    (re.compile(r"(?<!\w)(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(?:TWD|SGD|AUD|CAD|HKD|RUB|IDR|MYR|PHP)(?!\w)", re.IGNORECASE), "CODE_MATCH"),
]


def detect_prices(text: str) -> list[DetectedPrice]:
    """Extract non-overlapping monetary amounts from text with high precision."""
    if not text or not any(ch.isdigit() for ch in text):
        return []

    is_vi = is_likely_vietnamese(text) or bool(re.search(r"\b(?:vnd|vnđ|triệu|nghìn|ngàn|đồng)\b", text, re.I))
    is_jp = bool(_JP_KANA_RE.search(text))
    found: list[DetectedPrice] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= os or s >= oe) for os, oe in occupied)

    def _add(s: int, e: int, amt: float | None, curr: str) -> None:
        if amt is None or amt <= 0 or _overlaps(s, e):
            return
        occupied.append((s, e))
        found.append(DetectedPrice(s, e, text[s:e], amt, curr))

    # 1. Explicit VND patterns (always safe regardless of surrounding language!)
    for m in _VN_TR_DEC_RE.finditer(text):
        major = int(m.group(1))
        frac_str = m.group(2)
        frac = int(frac_str) * (100_000 if len(frac_str) == 1 else 10_000)
        _add(m.start(), m.end(), float(major * 1_000_000 + frac), "VND")

    for m in _VN_TR_RE.finditer(text):
        val = _parse_number(m.group(1))
        if val is not None:
            _add(m.start(), m.end(), val * 1_000_000.0, "VND")

    for m in _VN_K_EXPL_RE.finditer(text):
        val = _parse_number(m.group(1))
        if val is not None:
            _add(m.start(), m.end(), val * 1_000.0, "VND")

    for m in _VN_FULL_RE.finditer(text):
        val = _parse_number(m.group(1), is_vnd_integer=True)
        if val is not None and val >= 500:
            _add(m.start(), m.end(), val, "VND")

    # Bare '150k' / '50 nghìn' ONLY when text is Vietnamese (never touch English "10k views" or "4k video"!)
    if is_vi:
        for m in _VN_K_BARE_RE.finditer(text):
            raw_num = m.group(1)
            # Skip "4k" / "2k" / "8k" video resolutions unless paired with price context
            if raw_num in ("2", "4", "8") and m.group(0).lower().endswith("k"):
                continue
            val = _parse_number(raw_num)
            if val is not None and val >= 1:
                _add(m.start(), m.end(), val * 1_000.0, "VND")

    # 2. Foreign currency patterns
    for pat, curr_tag in _FOREIGN_PATTERNS:
        for m in pat.finditer(text):
            if _overlaps(m.start(), m.end()):
                continue
            curr = curr_tag
            if curr == "YEN_OR_YUAN":
                curr = "JPY" if is_jp else "CNY"
            elif curr == "CODE_MATCH":
                code_m = re.search(r"(TWD|SGD|AUD|CAD|HKD|RUB|IDR|MYR|PHP)$", m.group(0), re.I)
                if not code_m:
                    continue
                curr = code_m.group(1).upper()
            val = _parse_number(m.group(1))
            if val is not None:
                _add(m.start(), m.end(), val, curr)

    found.sort(key=lambda p: p.start)
    return found


def format_currency(amount: float, currency: str, target_lang: str = "vi") -> str:
    """Format converted amount naturally for humans (e.g. ~38.5 CNY, ~38.5元, ~$5.75, ~1,16 triệu đ)."""
    curr = currency.upper()
    lang_base = target_lang.split("-")[0].lower()

    if curr == "VND":
        if amount >= 1_000_000:
            mil = amount / 1_000_000.0
            s = f"{mil:.2f}".rstrip("0").rstrip(".")
            if lang_base == "vi":
                return f"~{s.replace('.', ',')} triệu đ"
            return f"~{s}M VND"
        if amount >= 10_000:
            k = int(round(amount / 1_000.0))
            if lang_base == "vi":
                return f"~{k:,}k đ".replace(",", ".")
            return f"~{k}k VND"
        v = int(round(amount / 100.0) * 100) if amount >= 500 else int(round(amount))
        return f"~{v:,} đ".replace(",", ".") if lang_base == "vi" else f"~{v:,} VND"

    if curr == "CNY":
        s = f"{int(round(amount)):,}" if amount >= 100 else f"{amount:.1f}".rstrip("0").rstrip(".")
        if lang_base == "zh":
            return f"约{s}元 (CNY)"
        if lang_base == "vi":
            return f"~{s} CNY (¥)"
        return f"~{s} CNY"

    if curr == "USD":
        s = f"{int(round(amount)):,}" if amount >= 100 else f"{amount:.2f}".rstrip("0").rstrip(".")
        return f"~${s}"

    if curr == "JPY":
        return f"~¥{int(round(amount)):,}"

    if curr == "KRW":
        return f"~₩{int(round(amount)):,}"

    if curr == "EUR":
        s = f"{int(round(amount)):,}" if amount >= 100 else f"{amount:.2f}".rstrip("0").rstrip(".")
        return f"~€{s}"

    if curr == "GBP":
        s = f"{int(round(amount)):,}" if amount >= 100 else f"{amount:.2f}".rstrip("0").rstrip(".")
        return f"~£{s}"

    if curr == "THB":
        s = f"{int(round(amount)):,}" if amount >= 50 else f"{amount:.1f}".rstrip("0").rstrip(".")
        return f"~฿{s}"

    if curr in _ZERO_DECIMAL_CURRENCIES:
        return f"~{int(round(amount)):,} {curr}"
    s = f"{int(round(amount)):,}" if amount >= 100 else f"{amount:.2f}".rstrip("0").rstrip(".")
    return f"~{s} {curr}"


class CurrencyConverter:
    """Thread-safe real-time FX rate manager with zero-key live refresh & 6-hour disk cache."""

    def __init__(self, http_client: httpx.Client | None = None, cache_path: Path = RATES_CACHE_PATH) -> None:
        self._client = http_client
        self._cache_path = cache_path
        self._lock = threading.Lock()
        self._rates: dict[str, float] = dict(_FALLBACK_USD_RATES)
        self._updated_at: float = 0.0
        self._refreshing = False
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if not self._cache_path.exists():
            return
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
            rates = data.get("rates")
            ts = float(data.get("updated_at", 0.0))
            if isinstance(rates, dict) and rates.get("VND") and rates.get("CNY"):
                with self._lock:
                    for k, v in rates.items():
                        try:
                            self._rates[str(k).upper()] = float(v)
                        except Exception:
                            pass
                    self._updated_at = ts
        except Exception:
            pass

    def _save_disk_cache(self) -> None:
        try:
            with self._lock:
                payload = {"updated_at": self._updated_at, "rates": self._rates}
            self._cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def is_stale(self) -> bool:
        with self._lock:
            return (time.time() - self._updated_at) > RATES_TTL_SEC

    def refresh_async(self, force: bool = False) -> None:
        if not force and not self.is_stale():
            return
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True

        def worker() -> None:
            try:
                self.refresh_now()
            finally:
                with self._lock:
                    self._refreshing = False

        threading.Thread(target=worker, daemon=True, name="fx-rates-refresh").start()

    def refresh_now(self) -> bool:
        """Fetch live real-time rates (jsDelivr global CDN primary -> open.er-api.com backup)."""
        client = self._client or httpx.Client(timeout=httpx.Timeout(6.0, connect=3.5))
        own_client = self._client is None
        try:
            # 1. Fast global CDN (~180ms)
            try:
                r = client.get(
                    "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
                    timeout=5.0,
                )
                r.raise_for_status()
                usd_map = r.json().get("usd")
                if isinstance(usd_map, dict) and usd_map.get("vnd") and usd_map.get("cny"):
                    with self._lock:
                        for k, v in usd_map.items():
                            if len(k) == 3 and isinstance(v, (int, float)) and v > 0:
                                self._rates[k.upper()] = float(v)
                        self._rates["USD"] = 1.0
                        self._updated_at = time.time()
                    self._save_disk_cache()
                    return True
            except Exception:
                pass

            # 2. ExchangeRate-API Open Access fallback
            try:
                r2 = client.get("https://open.er-api.com/v6/latest/USD", timeout=6.0)
                r2.raise_for_status()
                rates_map = r2.json().get("rates")
                if isinstance(rates_map, dict) and rates_map.get("VND") and rates_map.get("CNY"):
                    with self._lock:
                        for k, v in rates_map.items():
                            if isinstance(v, (int, float)) and v > 0:
                                self._rates[str(k).upper()] = float(v)
                        self._rates["USD"] = 1.0
                        self._updated_at = time.time()
                    self._save_disk_cache()
                    return True
            except Exception:
                pass
            return False
        finally:
            if own_client:
                try:
                    client.close()
                except Exception:
                    pass

    def convert(self, amount: float, from_curr: str, to_curr: str) -> float | None:
        fc = from_curr.upper()
        tc = to_curr.upper()
        if fc == tc:
            return amount
        with self._lock:
            r_from = self._rates.get(fc)
            r_to = self._rates.get(tc)
        if not r_from or not r_to:
            return None
        return (amount / r_from) * r_to

    def summary_rate_line(self, ui_lang: str = "vi") -> str:
        cny_vnd = self.convert(1.0, "CNY", "VND")
        usd_vnd = self.convert(1.0, "USD", "VND")
        if not cny_vnd or not usd_vnd:
            return ""
        cny_s = f"{int(round(cny_vnd)):,}".replace(",", ".")
        usd_s = f"{int(round(usd_vnd)):,}".replace(",", ".")
        if ui_lang.split("-")[0].lower() == "vi":
            return f"Tỷ giá trực tiếp: 1 CNY ≈ {cny_s} đ · 1 USD ≈ {usd_s} đ"
        return f"Live rates: 1 CNY ≈ {cny_s} VND · 1 USD ≈ {usd_s} VND"

    def resolve_target_currency(self, configured_target: str, translation_target_lang: str) -> str:
        """Resolve which currency to convert prices into (or '' if disabled)."""
        pref = (configured_target or "auto").strip()
        if pref.lower() == "off":
            return ""
        if pref.lower() == "auto":
            return language_default_currency(translation_target_lang)
        return pref.upper()

    def build_ai_hints(
        self,
        text: str,
        configured_target: str,
        translation_target_lang: str,
        mode: str = "smart",
    ) -> str:
        """Build concise live FX conversion instructions for the AI translator prompt."""
        tgt_curr = self.resolve_target_currency(configured_target, translation_target_lang)
        if not tgt_curr:
            return ""
        prices = detect_prices(text)
        if not prices:
            return ""
        self.refresh_async()

        hints: list[str] = []
        for p in prices:
            if p.currency == tgt_curr:
                continue
            conv = self.convert(p.amount, p.currency, tgt_curr)
            if conv is None:
                continue
            formatted = format_currency(conv, tgt_curr, translation_target_lang)
            use_replace = (mode == "replace") or (mode == "smart" and p.currency == "VND" and tgt_curr != "VND")
            if use_replace:
                hints.append(f"- '{p.raw_text}' => replace directly with '{formatted}'")
            else:
                hints.append(f"- '{p.raw_text}' => keep original price and add '({formatted})' right after it")

        if not hints:
            return ""
        return "Real-time currency conversion (use exact live values naturally):\n" + "\n".join(hints)

    def prepare_for_mt(
        self,
        text: str,
        configured_target: str,
        translation_target_lang: str,
        mode: str = "smart",
    ) -> tuple[str, list[tuple[str, str]]]:
        """Convert & shield detected prices before free neural MT so values aren't distorted."""
        tgt_curr = self.resolve_target_currency(configured_target, translation_target_lang)
        if not tgt_curr:
            return text, []
        prices = detect_prices(text)
        if not prices:
            return text, []
        self.refresh_async()

        parts: list[str] = []
        restores: list[tuple[str, str]] = []
        last_idx = 0

        for idx, p in enumerate(prices):
            if p.currency == tgt_curr:
                continue
            conv = self.convert(p.amount, p.currency, tgt_curr)
            if conv is None:
                continue
            formatted = format_currency(conv, tgt_curr, translation_target_lang)
            use_replace = (mode == "replace") or (mode == "smart" and p.currency == "VND" and tgt_curr != "VND")

            parts.append(text[last_idx : p.start])
            if use_replace:
                # Emit a real readable currency value directly so Neural MT builds natural grammar around it!
                if tgt_curr == "VND":
                    parts.append(f" {formatted} ")
                else:
                    s_num = f"{int(round(conv))}" if (conv >= 100 or tgt_curr in _ZERO_DECIMAL_CURRENCIES) else f"{conv:.2f}".rstrip("0").rstrip(".")
                    parts.append(f" {s_num} {tgt_curr} ")
            else:
                token = f"SNAPCUR{idx}X"
                parts.append(f"{p.raw_text} {token} ")
                restores.append((token, f"({formatted})"))
            last_idx = p.end

        if last_idx == 0:
            return text, []
        parts.append(text[last_idx:])
        out = re.sub(r"\s{2,}", " ", "".join(parts)).strip()
        return out, restores

    @staticmethod
    def restore_after_mt(text: str, restores: Sequence[tuple[str, str]]) -> str:
        if not restores or not text:
            return text
        out = text
        for token, val in restores:
            out = re.sub(re.escape(token), val, out, flags=re.IGNORECASE)
        out = re.sub(r"\s+([,.!?;:])", r"\1", out)
        out = re.sub(r"\s{2,}", " ", out).strip()
        return out
