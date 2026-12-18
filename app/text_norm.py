"""Smart context-aware Vietnamese shorthand/teencode & CJK chat normalizer."""

from __future__ import annotations

import json
from pathlib import Path
import re

_SHORTHAND_DATA_PATH = Path(__file__).resolve().parent / "data" / "vi_shorthand.json"

_VI_UNIQUE_DIACRITICS_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]"
)
# Tone vowels shared with European languages — only count as Vietnamese with a VI word/marker
_VI_TONE_VOWELS_RE = re.compile(r"[àáãèéìíòóõùúýÀÁÃÈÉÌÍÒÓÕÙÚÝ]")
_VI_ACCENTED_WORDS_RE = re.compile(
    r"(?<!\w)(?:gì|có|là|và|của|này|nhé|nha|chỉ|rất|mà|vì|từ|về|đó|nó|họ|tôi|mình|nhưng|còn|chưa|rồi|làm|nói|đi|lại|quá|nhiều|sao|thì|không|được|vậy)(?!\w)",
    re.IGNORECASE,
)
# Unaccented Vietnamese words that do NOT collide with common English words (never 'the', 'ban', 'day', 'may'!)
_VI_COMMON_WORDS_RE = re.compile(
    r"\b(?:khong|duoc|minh|loai|rieng|nhien|nhung|viet|dong|cho|voi|nay|kia|sao|nao|nhieu|gui|xem|thu|nhe|nha|oi|luon|chua|roi|khac|qua|rat|dep|tot|nhanh|cham|dang|cung|lam|xong|chao|cam|xin|loi|khach|hang|tien|ngay|mai|sang|chieu|toi|gio|phut|chut|nua|dau|vay|nhau|cua)\b",
    re.IGNORECASE,
)
_EN_STRONG_WORDS_RE = re.compile(
    r"\b(?:the|is|are|was|were|please|with|from|this|that|have|has|your|will|would|should|could|about|there|their|which|because|thanks|hello)\b",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _load_shorthand_data() -> tuple[re.Pattern[str], list[tuple[re.Pattern[str], str]]]:
    try:
        data = json.loads(_SHORTHAND_DATA_PATH.read_text(encoding="utf-8"))
        markers = [str(m).strip() for m in data.get("strong_markers", []) if str(m).strip()]
        exact = data.get("exact_words", {})
    except Exception:
        markers = ["mng", "hnay", "chx", "nma", "ko", "dc", "mk", "cx"]
        exact = {"ko": "không", "dc": "được", "đc": "được", "mk": "mình", "mng": "mọi người"}

    # Sort longest first so multi-char abbreviations never get partially matched
    marker_pat = re.compile(
        r"\b(?:" + "|".join(re.escape(m) for m in sorted(set(markers), key=len, reverse=True)) + r")\b",
        re.IGNORECASE,
    )
    word_rules: list[tuple[re.Pattern[str], str]] = []
    for k in sorted(exact.keys(), key=len, reverse=True):
        v = str(exact[k])
        # Use Unicode-aware boundaries so accented keys like 'đc', 'đag', 'bđầu' match cleanly
        word_rules.append((re.compile(rf"(?<!\w){re.escape(k)}(?!\w)", re.IGNORECASE), v))
    return marker_pat, word_rules


_VI_SHORTHAND_MARKERS_RE, _VI_WORD_RULES = _load_shorthand_data()

# Currency & time shorthand
_TR_DECIMAL_RE = re.compile(r"\b(\d+)\s*tr\s*(\d{1,2})\b", re.IGNORECASE)
_TR_INT_RE = re.compile(r"\b(\d+)\s*tr\b", re.IGNORECASE)
_K_PRICE_RE = re.compile(r"\b(\d{2,4})\s*k\b", re.IGNORECASE)
_TIME_HM_RE = re.compile(r"\b([01]?\d|2[0-3])h([0-5]\d)\b", re.IGNORECASE)
_TIME_H_RE = re.compile(r"\b([01]?\d|2[0-3])h(?=\s|$|[,.!?])", re.IGNORECASE)
_MIN_P_RE = re.compile(r"\b(\d{1,3})p(?=\s|$|[,.!?])", re.IGNORECASE)

# Weekday shorthand in Vietnamese context: t2..t7, cn
_WEEKDAY_RE = re.compile(
    r"\b(?:(sáng|trưa|chiều|tối|hôm|thứ|đến|từ|vào|ngày)\s+)?(t[2-7]|cn)\b",
    re.IGNORECASE,
)
_WEEKDAY_MAP = {
    "t2": "Thứ 2",
    "t3": "Thứ 3",
    "t4": "Thứ 4",
    "t5": "Thứ 5",
    "t6": "Thứ 6",
    "t7": "Thứ 7",
    "cn": "Chủ Nhật",
}

# Context-aware Vietnamese disambiguation rules (run BEFORE generic exact word table)
_VI_CONTEXT_RULES: list[tuple[re.Pattern[str], str]] = [
    # Multi-word / dotted patterns
    (re.compile(r"(?<!\w)m\.n(?!\w)", re.IGNORECASE), "mọi người"),
    (re.compile(r"(?<!\w)a/e(?!\w)", re.IGNORECASE), "anh em"),
    (re.compile(r"(?<!\w)đ/c(?!\w)", re.IGNORECASE), "địa chỉ"),
    (re.compile(r"(?<!\w)c\.ơn(?!\w)", re.IGNORECASE), "cảm ơn"),
    (re.compile(r"(?<!\w)v\.v(?!\w)", re.IGNORECASE), "vân vân"),
    (re.compile(r"\bviệt\s+nam\s+đồng\b", re.IGNORECASE), "VND"),
    (re.compile(r"\bvk\s+ck\b", re.IGNORECASE), "vợ chồng"),
    (re.compile(r"\bck\s+vk\b", re.IGNORECASE), "chồng vợ"),
    # 'bn': 'bao nhiêu' near price/quantity/question vs 'bạn' elsewhere
    (
        re.compile(
            r"\b(giá|hết|tầm|khoảng|mất|tổng|là|tới|cỡ|còn)\s+bn\b",
            re.IGNORECASE,
        ),
        r"\1 bao nhiêu",
    ),
    (
        re.compile(
            r"\bbn\s+(tiền|tuổi|người|cái|chiếc|bộ|phút|giờ|ngày|tháng|năm|lâu|lần)\b",
            re.IGNORECASE,
        ),
        r"bao nhiêu \1",
    ),
    (re.compile(r"\bbn\s*\?", re.IGNORECASE), "bao nhiêu?"),
    (re.compile(r"\bbn\b", re.IGNORECASE), "bạn"),
    # 'bh': 'bảo hành' near warranty words vs 'bao giờ' elsewhere
    (
        re.compile(
            r"\b(còn|hết|có|không|ko|k|phiếu|thẻ|chế độ|thời gian)\s+bh\b",
            re.IGNORECASE,
        ),
        r"\1 bảo hành",
    ),
    (re.compile(r"\bbh\s+(\d+\s*(?:tháng|năm|ngày))", re.IGNORECASE), r"bảo hành \1"),
    (re.compile(r"\bbh\b", re.IGNORECASE), "bao giờ"),
    # 'bt': 'biết' after negation/question/subject vs 'bình thường'
    (
        re.compile(
            r"\b(không|ko|k|chưa|chx|ai|có|có ai|đâu|sao|làm sao|mình|mk|tôi|em|anh|chị|bạn)\s+bt\b",
            re.IGNORECASE,
        ),
        r"\1 biết",
    ),
    (re.compile(r"\bbt\b", re.IGNORECASE), "bình thường"),
    # 'đk' / 'dk': 'đăng ký' near account/plan/course vs 'được'
    (
        re.compile(
            r"(?<!\w)(?:đk|dk)\s+(tài khoản|gói|khóa|lớp|học|thi|mua|nhận|thành viên|nhanh|ngay)\b",
            re.IGNORECASE,
        ),
        r"đăng ký \1",
    ),
    (re.compile(r"(?<!\w)(?:đk|dk)(?!\w)", re.IGNORECASE), "được"),
    # 'kh': 'khách hàng' near customer verbs vs 'không' before predicates
    (
        re.compile(
            r"\b(gửi|chào|chăm sóc|hỗ trợ|tư vấn|cho|bên|của|với|tìm)\s+kh\b",
            re.IGNORECASE,
        ),
        r"\1 khách hàng",
    ),
    (re.compile(r"\bkh\b", re.IGNORECASE), "không"),
    # 'ck': 'chồng' with 'ơi', else 'chuyển khoản'
    (re.compile(r"\bck\s+ơi\b", re.IGNORECASE), "chồng ơi"),
    (re.compile(r"\bck\b", re.IGNORECASE), "chuyển khoản"),
    # 'tt': 'thanh toán' vs 'thông tin'
    (
        re.compile(
            r"\b(đã|chưa|chx|cách|hình thức|chờ|mới|ms)\s+tt\b",
            re.IGNORECASE,
        ),
        r"\1 thanh toán",
    ),
    (re.compile(r"\b(gửi|xem|điền|cho|xin|cập nhật|kiểm tra|ktra)\s+tt\b", re.IGNORECASE), r"\1 thông tin"),
    # 'nc': 'nói chuyện' vs 'nước'
    (
        re.compile(
            r"\b(đang|đag|dag|muốn|vào|ra|ngồi|đi|nói|nãy|vừa|mới|chưa|ko|không|đâu|hay|thích)\s+nc\b",
            re.IGNORECASE,
        ),
        r"\1 nói chuyện",
    ),
    (re.compile(r"\b(uống|chai|ly|cốc|nấu|đun|đổ|mưa|lọc)\s+nc\b", re.IGNORECASE), r"\1 nước"),
    # 'b' -> 'bạn' in polite greeting/request context
    (
        re.compile(
            r"\b(chào|gửi|nhờ|cảm ơn|tks|cho|với|của|hỏi|nhắn|giúp)\s+b\b",
            re.IGNORECASE,
        ),
        r"\1 bạn",
    ),
    (re.compile(r"\bb\s+(ơi|nhé|nha|ạ|nhỉ|à|ktra|kiểm tra|xem|gửi|giúp|nhắn|có|đang|đã|chưa|ko|không)\b", re.IGNORECASE), r"bạn \1"),
    # 'ms' -> 'mới' (never touching '150ms' because of negative lookbehind for digit)
    (re.compile(r"(?<![\d\w])ms(?!\w)", re.IGNORECASE), "mới"),
    # 'j' -> 'gì'
    (re.compile(r"(?<!\w)j(?!\w)", re.IGNORECASE), "gì"),
    # 'r' -> 'rồi' (after Vietnamese words / end of clause)
    (re.compile(r"(?<=\s)r(?=\s|$|[,.!?])", re.IGNORECASE), "rồi"),
    # 'v' / 'z' -> 'vậy' (e.g. 'gì v?', 'lâu v', 'sao v?', 'đẹp z', 'thế v')
    (re.compile(r"(?<=\s)[vz](?=\s*(?:$|[,.!?]|nhỉ|ạ|ta|trời|tr|ơi|bạn|bn|shop|anh|chị|em))", re.IGNORECASE), "vậy"),
]

# Chinese internet/chat currency & trade shorthand (universal across all target languages)
_ZH_DOLLAR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*刀")
_ZH_PCT_BUY_RE = re.compile(r"(\d+(?:\.\d+)?%)\s*收(?=\s|$|[，。！？,.!?])")
_ZH_PRICE_BUY_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:元|块|刀|u|U|\$))\s*收(?=\s|$|[，。！？,.!?])")


def is_likely_vietnamese(text: str) -> bool:
    """Detect accented Vietnamese OR unaccented Vietnamese chat shorthand with high precision."""
    if _VI_UNIQUE_DIACRITICS_RE.search(text):
        return True
    if _VI_TONE_VOWELS_RE.search(text) and _VI_ACCENTED_WORDS_RE.search(text):
        return True
    # Protect pure English sentences (e.g. "send me the report in DC") from false triggers
    if len(_EN_STRONG_WORDS_RE.findall(text)) >= 2:
        return False
    # Ignore ALL-CAPS 2-letter English acronyms like "DC", "AD", "CV" as shorthand markers
    shorthand_hits = [
        m for m in _VI_SHORTHAND_MARKERS_RE.findall(text)
        if not (len(m) <= 2 and m.isupper())
    ]
    if len(shorthand_hits) >= 2:
        return True
    common_hits = _VI_COMMON_WORDS_RE.findall(text)
    if len(common_hits) >= 2:
        return True
    if len(shorthand_hits) >= 1 and len(common_hits) >= 1:
        return True
    return False


def _replace_weekday(match: re.Match[str]) -> str:
    prefix = match.group(1)
    code = match.group(2).lower()
    expanded = _WEEKDAY_MAP.get(code, match.group(2))
    if prefix:
        # Avoid "thứ Thứ 2"
        if prefix.lower() == "thứ" and expanded.startswith("Thứ"):
            return expanded
        return f"{prefix} {expanded}"
    # Only expand bare 'cn' / 't2' when clearly not inside an English/URL token
    return expanded


def normalize_for_translation(text: str) -> str:
    """Expand Vietnamese everyday/chat shorthand & CJK chat slang so translation is crystal-clear.

    Leaves English, Japanese, Korean, URLs, and code untouched.
    """
    cleaned = text.strip()
    if not cleaned:
        return cleaned

    out = cleaned

    if _CJK_RE.search(out):
        out = _ZH_DOLLAR_RE.sub(r"$\1", out)
        out = _ZH_PCT_BUY_RE.sub(r"求购 \1", out)
        out = _ZH_PRICE_BUY_RE.sub(r"求购 \1", out)
        return out

    if not is_likely_vietnamese(out):
        return out

    # 1. Currency & time expressions
    out = _TR_DECIMAL_RE.sub(r"\1,\2 triệu", out)
    out = _TR_INT_RE.sub(r"\1 triệu", out)
    out = _K_PRICE_RE.sub(lambda m: f"{m.group(1)} nghìn" if m.group(1) != "4" else m.group(0), out)
    out = _TIME_HM_RE.sub(r"\1 giờ \2", out)
    out = _TIME_H_RE.sub(r"\1 giờ", out)
    out = _MIN_P_RE.sub(r"\1 phút", out)
    out = _WEEKDAY_RE.sub(_replace_weekday, out)

    # 2. Context-aware disambiguation rules (bn, bh, bt, ck, đk, kh, tt, nc, v/z, r, j, b, ms)
    for pattern, repl in _VI_CONTEXT_RULES:
        out = pattern.sub(repl, out)

    # 3. Data-driven exact Vietnamese shorthand catalog (app/data/vi_shorthand.json)
    for pattern, repl in _VI_WORD_RULES:
        out = pattern.sub(repl, out)

    out = re.sub(r"\s{2,}", " ", out).strip()
    return out
