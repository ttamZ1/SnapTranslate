"""Smart chat shorthand & slang normalizer before translation (Vietnamese & CJK)."""

from __future__ import annotations

import re

_VI_DIACRITICS_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]"
)
_VI_COMMON_WORDS_RE = re.compile(
    r"\b(?:khong|kh|ko|duoc|dc|minh|ban|gia|loai|dung|rieng|tuy|nhien|nhung|viet|nam|dong|cho|voi|nay|kia|sao|the|nao|bao|nhieu|gui|xem|thu|nhe|nha|oi|di|luon|chua|roi|khac|qua|rat|dep|tot|nhanh|cham|dang|cung)\b",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Currency shorthand: 1tr6 -> 1,6 triệu | 2tr -> 2 triệu | 500k -> 500 nghìn
_TR_DECIMAL_RE = re.compile(r"\b(\d+)\s*tr\s*(\d{1,2})\b", re.IGNORECASE)
_TR_INT_RE = re.compile(r"\b(\d+)\s*tr\b", re.IGNORECASE)
_K_PRICE_RE = re.compile(r"\b(\d{2,4})\s*k\b", re.IGNORECASE)

# Chinese internet/chat currency & trade shorthand (universal across all target languages)
_ZH_DOLLAR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*刀")
_ZH_PCT_BUY_RE = re.compile(r"(\d+(?:\.\d+)?%)\s*收(?=\s|$|[，。！？,.!?])")
_ZH_PRICE_BUY_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:元|块|刀|u|U|\$))\s*收(?=\s|$|[，。！？,.!?])")

_VI_WORD_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:ko|khong|k0)\b", re.IGNORECASE), "không"),
    (re.compile(r"\bk\b", re.IGNORECASE), "không"),
    (re.compile(r"\b(?:đc|dc)\b", re.IGNORECASE), "được"),
    (re.compile(r"\b(?:mng|mn)\b", re.IGNORECASE), "mọi người"),
    (re.compile(r"\bmk\b", re.IGNORECASE), "mình"),
    (re.compile(r"\bđag\b", re.IGNORECASE), "đang"),
    (re.compile(r"\bcx\b", re.IGNORECASE), "cũng"),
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
    """Expand common Vietnamese & Chinese chat shorthand so MT translates cleanly.

    Preserves code, URLs, and normal English untouched.
    """
    cleaned = text.strip()
    if not cleaned:
        return cleaned

    out = cleaned

    if _CJK_RE.search(out):
        # 25刀 -> $25 (universal USD slang in CN chat)
        out = _ZH_DOLLAR_RE.sub(r"$\1", out)
        # 220%收 -> 求购 220% (unambiguous "looking to buy / thu mua", prevents MT mistranslating as "profit")
        out = _ZH_PCT_BUY_RE.sub(r"求购 \1", out)
        out = _ZH_PRICE_BUY_RE.sub(r"求购 \1", out)
        return out

    if not is_likely_vietnamese(out):
        return out

    out = _TR_DECIMAL_RE.sub(r"\1,\2 triệu", out)
    out = _TR_INT_RE.sub(r"\1 triệu", out)
    # Only expand 50k/500k -> nghìn if it isn't "4k" resolution
    out = _K_PRICE_RE.sub(lambda m: f"{m.group(1)} nghìn" if m.group(1) != "4" else m.group(0), out)

    for pattern, repl in _VI_WORD_MAP:
        out = pattern.sub(repl, out)
    return out
