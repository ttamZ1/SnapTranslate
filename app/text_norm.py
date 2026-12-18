"""Smart Vietnamese chat shorthand normalizer before translation."""

from __future__ import annotations

import re

_VI_DIACRITICS_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]"
)
_VI_COMMON_WORDS_RE = re.compile(
    r"\b(?:khong|kh|ko|duoc|dc|minh|ban|gia|loai|dung|rieng|tuy|nhien|nhung|viet|nam|dong|cho|voi|nay|kia|sao|the|nao|bao|nhieu|gui|xem|thu|nhe|nha|oi|di|luon|chua|roi|khac|qua|rat|dep|tot|nhanh|cham)\b",
    re.IGNORECASE,
)

# Currency shorthand: 1tr6 -> 1,6 triệu | 2tr -> 2 triệu | 500k -> 500 nghìn
_TR_DECIMAL_RE = re.compile(r"\b(\d+)\s*tr\s*(\d{1,2})\b", re.IGNORECASE)
_TR_INT_RE = re.compile(r"\b(\d+)\s*tr\b", re.IGNORECASE)
_K_PRICE_RE = re.compile(r"\b(\d{2,4})\s*k\b", re.IGNORECASE)

_WORD_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:ko|khong|k0)\b", re.IGNORECASE), "không"),
    (re.compile(r"\bk\b", re.IGNORECASE), "không"),
    (re.compile(r"\b(?:đc|dc)\b", re.IGNORECASE), "được"),
    (re.compile(r"\b(?:mng|mn)\b", re.IGNORECASE), "mọi người"),
    (re.compile(r"\bmk\b", re.IGNORECASE), "mình"),
    (re.compile(r"\bntn\b", re.IGNORECASE), "như thế nào"),
    (re.compile(r"\bbn\b", re.IGNORECASE), "bao nhiêu"),
    (re.compile(r"\bvs\b", re.IGNORECASE), "với"),
    (re.compile(r"\bsdt\b", re.IGNORECASE), "số điện thoại"),
    (re.compile(r"\btrl\b", re.IGNORECASE), "trả lời"),
    (re.compile(r"\bsp\b", re.IGNORECASE), "sản phẩm"),
    (re.compile(r"\bvnđ\b", re.IGNORECASE), "VND"),
    (re.compile(r"\bviệt\s+nam\s+đồng\b", re.IGNORECASE), "VND"),
]


def is_likely_vietnamese(text: str) -> bool:
    if _VI_DIACRITICS_RE.search(text):
        return True
    matches = _VI_COMMON_WORDS_RE.findall(text)
    return len(matches) >= 2


def normalize_for_translation(text: str) -> str:
    """Expand common Vietnamese chat shorthand (e.g. '1tr6', 'ko', 'đc') so MT translates cleanly.

    Only applies when the input is detected as Vietnamese so English/CJK/code is untouched.
    """
    cleaned = text.strip()
    if not cleaned or not is_likely_vietnamese(cleaned):
        return cleaned

    out = _TR_DECIMAL_RE.sub(r"\1,\2 triệu", cleaned)
    out = _TR_INT_RE.sub(r"\1 triệu", out)
    # Only expand 50k/500k -> nghìn if it isn't "4k" resolution
    out = _K_PRICE_RE.sub(lambda m: f"{m.group(1)} nghìn" if m.group(1) != "4" else m.group(0), out)

    for pattern, repl in _WORD_MAP:
        out = pattern.sub(repl, out)
    return out
