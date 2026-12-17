"""Visual layout parser for detecting chat conversations (Telegram, Discord, Slack, etc.)
from OCR bounding boxes + pixel colors, separating usernames, replies, timestamps, and messages.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass
import html
import math
import re
from statistics import median
from typing import Sequence


@dataclass
class OcrBox:
    """Single OCR detection with geometry and sampled foreground/background color."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    score: float = 1.0
    fg_rgb: tuple[int, int, int] = (240, 240, 240)
    bg_rgb: tuple[int, int, int] = (20, 20, 20)
    fg_sat: float = 0.0
    bg_sat: float = 0.0
    fg_chroma: float = 0.0
    bg_chroma: float = 0.0
    fg_luma: float = 200.0
    bg_luma: float = 20.0

    @property
    def width(self) -> float:
        return max(1.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)


@dataclass
class ChatMessage:
    """Structured chat bubble parsed from a screen capture."""

    sender: str = ""
    sender_color: str = ""
    reply_to_sender: str = ""
    reply_preview: str = ""
    body: str = ""
    timestamp: str = ""
    translated_body: str = ""
    translated_reply: str = ""
    # Exact pixel geometry in original capture coordinates for In-Place AR overlay
    # (excludes colored sender header and standalone timestamps so native usernames stay visible!)
    body_rect: tuple[float, float, float, float] | None = None
    reply_rect: tuple[float, float, float, float] | None = None
    body_bg_rgb: tuple[int, int, int] = (24, 37, 51)
    body_fg_rgb: tuple[int, int, int] = (248, 250, 252)


@dataclass
class _VisualRow:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    timestamp: str
    fg_rgb: tuple[int, int, int]
    bg_rgb: tuple[int, int, int]
    fg_sat: float
    fg_chroma: float
    height: float
    is_colored_sender: bool


_CJK_RE = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af\uff00-\uffef]")

# Standalone timestamp boxes, e.g. "2:40 CH", "edited 8:36 CH", "14:32", "9:05 AM", "✓✓ 10:12"
_TIMESTAMP_ONLY_RE = re.compile(
    r"^(?:(?:today|yesterday|hôm nay|hôm qua|今天|昨天)\s*(?:at|lúc)?\s*)?"
    r"(?:(?:edited|đã\s*chỉnh\s*sửa|đã\s*sửa|已编辑)\s*)?"
    r"(?:[✓✔↩↪←↙↳]\s*(?:\d{1,3}\s*)?)?"
    r"(\d{1,2}[:.]\d{2}(?:\s*(?:AM|PM|SA|CH))?)\s*[✓✔]*$",
    re.IGNORECASE,
)

# Timestamp merged onto the end of a message box by OCR (even when OCR drops the space
# before '8:36 CH', or includes 'edited' / reply-icon artifacts like '↩ 1' -> '6 1').
_TRAILING_TIMESTAMP_RE = re.compile(
    r"(?P<prefix>\s*(?:(?:edited|đã\s*chỉnh\s*sửa|đã\s*sửa|已编辑)\s*|[↩↪←↙↳✓✔]\s*\d{0,3}\s*|\s+[6G9cC]\s+\d{1,3}\s*))?"
    r"(?<!\d)(?P<ts>\d{1,2}:\d{2}\s*(?:AM|PM|SA|CH))\s*[✓✔]*$"
    r"|"
    r"(?P<prefix2>\s+(?:(?:edited|đã\s*chỉnh\s*sửa|đã\s*sửa|已编辑)\s*|[↩↪←↙↳✓✔]\s*\d{0,3}\s*|[6G9cC]\s+\d{1,3}\s*))?"
    r"\s+(?P<ts2>\d{1,2}:\d{2})\s*[✓✔]*$",
    re.IGNORECASE,
)

# URL / handle / non-sender patterns (colored links inside chat messages must never be treated as senders)
_URL_OR_LINK_RE = re.compile(
    r"(?:https?://|www\.|t\.me/|\.(?:com|net|org|io|cn|vn|me|gg|dev|ai)(?:/|\b))",
    re.IGNORECASE,
)
_SENTENCE_END_RE = re.compile(r"[。？！?!；;]$")


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def ensure_readable_accent_hex(rgb: tuple[int, int, int]) -> str:
    """Keep the sender's real hue from the chat app while ensuring high contrast on dark glass UI."""
    r, g, b = (max(0, min(255, int(c))) / 255.0 for c in rgb)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.15:
        return "#7DD3FC"
    s = min(0.82, max(0.48, s))
    v = max(0.90, min(1.0, v))
    rr, gg, bb = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(round(rr * 255)):02X}{int(round(gg * 255)):02X}{int(round(bb * 255)):02X}"


def _join_horizontal_texts(parts: Sequence[str]) -> str:
    """Join horizontally adjacent OCR segments on the same visual line."""
    out = ""
    for raw in parts:
        seg = raw.strip()
        if not seg:
            continue
        if not out:
            out = seg
            continue
        if _CJK_RE.search(out[-1:]) or _CJK_RE.search(seg[:1]):
            out += seg
        else:
            out += " " + seg
    return out


def _join_body_lines(lines: Sequence[str]) -> str:
    """Join multi-line message body paragraphs cleanly."""
    cleaned = [ln.strip() for ln in lines if ln and ln.strip()]
    if not cleaned:
        return ""
    out = cleaned[0]
    for nxt in cleaned[1:]:
        if out.endswith("-") and len(out) > 2 and out[-2].isalpha():
            out = out[:-1] + nxt
        elif _CJK_RE.search(out[-1:]) and _CJK_RE.search(nxt[:1]):
            out = out + nxt
        else:
            out = out + " " + nxt
    return out


def _extract_trailing_timestamp(text: str) -> tuple[str, str]:
    """Strip an inline trailing chat timestamp (and optional 'edited' / reply-icon artifact)."""
    m = _TRAILING_TIMESTAMP_RE.search(text)
    if not m:
        return text.strip(), ""
    ts = (m.group("ts") or m.group("ts2") or "").strip()
    body = text[: m.start()].strip()
    # Clean trailing "edited" / "đã chỉnh sửa" left over if split awkwardly
    body = re.sub(r"\s*(?:edited|đã\s*chỉnh\s*sửa|đã\s*sửa|已编辑)\s*$", "", body, flags=re.IGNORECASE).strip()
    if not body:
        return text.strip(), ""
    return body, ts


def _looks_like_colored_sender(
    text: str,
    fg_sat: float,
    fg_chroma: float,
    height: float,
    median_h: float,
) -> bool:
    """True when a visual row has the visual & textual signature of a chat sender name."""
    t = text.strip()
    if not t or len(t) > 48:
        return False
    if fg_sat < 0.30 or fg_chroma < 35.0:
        return False
    # Large display headings (e.g. article titles) are not chat usernames
    if height > median_h * 1.40:
        return False
    if _URL_OR_LINK_RE.search(t):
        return False
    if _SENTENCE_END_RE.search(t):
        return False
    if _TIMESTAMP_ONLY_RE.match(t):
        return False
    return True


def _find_dominant_column(boxes: Sequence[OcrBox], median_h: float) -> tuple[float, tuple[int, int, int]]:
    """Locate the main chat text left margin and bubble background color."""
    tol = max(16.0, median_h * 1.25)
    best_cluster: list[OcrBox] = []
    best_score = -1.0

    for anchor in boxes:
        cluster = [b for b in boxes if abs(b.x0 - anchor.x0) <= tol]
        # Weight by count and horizontal text span so message lines easily outvote 2-letter avatars
        score = len(cluster) * 100.0 + sum(b.width for b in cluster)
        if score > best_score:
            best_score = score
            best_cluster = cluster

    if not best_cluster:
        return 0.0, (24, 37, 51)

    main_left = float(median([b.x0 for b in best_cluster]))
    main_bg = (
        int(median([b.bg_rgb[0] for b in best_cluster])),
        int(median([b.bg_rgb[1] for b in best_cluster])),
        int(median([b.bg_rgb[2] for b in best_cluster])),
    )
    return main_left, main_bg


def _is_avatar_gutter_box(
    box: OcrBox,
    main_left: float,
    main_bg: tuple[int, int, int],
    median_h: float,
) -> bool:
    """Detect circular avatar initials (e.g. 'FC', 'TX') sitting in the left gutter."""
    if box.x1 > main_left - max(6.0, median_h * 0.40):
        return False
    txt = box.text.strip()
    if not txt or len(txt) > 3:
        return False
    if box.width > max(box.height, median_h) * 2.8:
        return False

    bg_diff = _rgb_distance(box.bg_rgb, main_bg)
    if bg_diff >= 55.0 or (box.bg_sat >= 0.30 and box.bg_chroma >= 35.0):
        return True
    if len(txt) <= 2 and txt.isalpha() and txt.isupper():
        return True
    return False


def _group_into_visual_rows(boxes: Sequence[OcrBox], median_h: float) -> list[_VisualRow]:
    """Group horizontally aligned OCR boxes into visual rows (merging split sender names and timestamps)."""
    ordered = sorted(boxes, key=lambda b: (b.y0, b.x0))
    raw_groups: list[list[OcrBox]] = []

    for box in ordered:
        placed = False
        for grp in reversed(raw_groups[-4:]):
            g_y0 = min(b.y0 for b in grp)
            g_y1 = max(b.y1 for b in grp)
            overlap = min(g_y1, box.y1) - max(g_y0, box.y0)
            min_h = min(g_y1 - g_y0, box.height)
            if min_h > 0 and overlap >= 0.40 * min_h:
                grp.append(box)
                placed = True
                break
        if not placed:
            raw_groups.append([box])

    rows: list[_VisualRow] = []
    for grp in raw_groups:
        grp.sort(key=lambda b: b.x0)

        # Pull standalone timestamp box(es) off the right edge of the row
        timestamp = ""
        content_boxes: list[OcrBox] = []
        for idx, b in enumerate(grp):
            t_clean = b.text.strip()
            m_ts = _TIMESTAMP_ONLY_RE.match(t_clean)
            if m_ts and (idx > 0 or len(grp) == 1):
                timestamp = m_ts.group(1).strip()
            else:
                content_boxes.append(b)

        if not content_boxes:
            if timestamp:
                b0 = grp[0]
                rows.append(
                    _VisualRow(
                        x0=b0.x0,
                        y0=b0.y0,
                        x1=b0.x1,
                        y1=b0.y1,
                        text="",
                        timestamp=timestamp,
                        fg_rgb=b0.fg_rgb,
                        bg_rgb=b0.bg_rgb,
                        fg_sat=0.0,
                        fg_chroma=0.0,
                        height=b0.height,
                        is_colored_sender=False,
                    )
                )
            continue

        merged_text = _join_horizontal_texts([b.text for b in content_boxes])
        if not timestamp:
            merged_text, inline_ts = _extract_trailing_timestamp(merged_text)
            if inline_ts:
                timestamp = inline_ts

        # Clean minor OCR seam artifact when a split sender box starts with spurious colon before fullwidth paren
        # e.g. "富婆包养我" + "：（小奶狗）" -> keep clean if color-matched split
        if len(content_boxes) >= 2 and all(b.fg_sat >= 0.30 for b in content_boxes):
            merged_text = re.sub(r"[:：](?=[（(])", "", merged_text)

        # Weighted color summary across content boxes
        total_w = sum(b.width for b in content_boxes) or 1.0
        fg_rgb = (
            int(round(sum(b.fg_rgb[0] * b.width for b in content_boxes) / total_w)),
            int(round(sum(b.fg_rgb[1] * b.width for b in content_boxes) / total_w)),
            int(round(sum(b.fg_rgb[2] * b.width for b in content_boxes) / total_w)),
        )
        bg_rgb = (
            int(round(sum(b.bg_rgb[0] * b.width for b in content_boxes) / total_w)),
            int(round(sum(b.bg_rgb[1] * b.width for b in content_boxes) / total_w)),
            int(round(sum(b.bg_rgb[2] * b.width for b in content_boxes) / total_w)),
        )
        fg_sat = sum(b.fg_sat * b.width for b in content_boxes) / total_w
        fg_chroma = sum(b.fg_chroma * b.width for b in content_boxes) / total_w
        y0 = min(b.y0 for b in content_boxes)
        y1 = max(b.y1 for b in content_boxes)
        x0 = min(b.x0 for b in content_boxes)
        x1 = max(b.x1 for b in content_boxes)
        row_h = max(1.0, y1 - y0)

        is_sender = _looks_like_colored_sender(merged_text, fg_sat, fg_chroma, row_h, median_h)

        rows.append(
            _VisualRow(
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                text=merged_text,
                timestamp=timestamp,
                fg_rgb=fg_rgb,
                bg_rgb=bg_rgb,
                fg_sat=fg_sat,
                fg_chroma=fg_chroma,
                height=row_h,
                is_colored_sender=is_sender,
            )
        )

    rows.sort(key=lambda r: (r.y0, r.x0))
    return rows


def parse_chat_layout(boxes: Sequence[OcrBox]) -> list[ChatMessage]:
    """Parse OCR detections into structured ChatMessage bubbles if the snip is a chat screenshot.

    Returns an empty list for normal articles, subtitles, menus, or code so regular translation
    behavior remains untouched.
    """
    valid = [b for b in boxes if b.text and b.text.strip()]
    if len(valid) < 2:
        return []

    median_h = max(10.0, float(median([b.height for b in valid])))
    main_left, main_bg = _find_dominant_column(valid, median_h)

    # Filter out circular avatar initials in the left gutter
    filtered: list[OcrBox] = []
    avatar_count = 0
    for b in valid:
        if _is_avatar_gutter_box(b, main_left, main_bg, median_h):
            avatar_count += 1
        else:
            filtered.append(b)

    if len(filtered) < 2:
        return []

    rows = _group_into_visual_rows(filtered, median_h)
    if not rows:
        return []

    # Segment rows into chat bubbles
    bubbles: list[list[_VisualRow]] = []
    for row in rows:
        # Attach standalone timestamp row to previous bubble if close
        if not row.text and row.timestamp:
            if bubbles:
                prev_y1 = bubbles[-1][-1].y1
                if row.y0 - prev_y1 <= median_h * 1.1:
                    bubbles[-1].append(row)
            continue

        if not bubbles:
            bubbles.append([row])
            continue

        prev_bubble = bubbles[-1]
        prev_row = prev_bubble[-1]
        gap = row.y0 - prev_row.y1
        prev_has_body = any((not r.is_colored_sender and bool(r.text)) for r in prev_bubble)

        starts_new_bubble = (
            gap > median_h * 0.85
            or (row.is_colored_sender and prev_has_body)
        )
        if starts_new_bubble:
            bubbles.append([row])
        else:
            prev_bubble.append(row)

    # Convert each bubble into a ChatMessage
    messages: list[ChatMessage] = []
    for idx_grp, grp in enumerate(bubbles):
        timestamps = [r.timestamp for r in grp if r.timestamp]
        ts = timestamps[-1] if timestamps else ""
        text_rows = [r for r in grp if r.text]
        if not text_rows:
            continue

        # Skip clipped edge fragments (e.g. half-cut timestamp at very top-right of scrolled chat)
        if (
            idx_grp == 0
            and len(text_rows) == 1
            and not text_rows[0].is_colored_sender
            and text_rows[0].x0 > main_left + max(60.0, median_h * 3.0)
            and text_rows[0].height < median_h * 0.80
        ):
            continue

        sender = ""
        sender_color = ""
        reply_to_sender = ""
        reply_preview = ""
        reply_rect: tuple[float, float, float, float] | None = None
        body_rows = text_rows

        # Case A: Bubble starts with a colored sender header followed by >= 1 body row
        if text_rows[0].is_colored_sender and len(text_rows) >= 2:
            sender = text_rows[0].text
            sender_color = ensure_readable_accent_hex(text_rows[0].fg_rgb)
            rest = text_rows[1:]

            # Check for embedded reply quote: colored quoted author + quoted preview + real message below
            if len(rest) >= 3 and rest[0].is_colored_sender:
                reply_to_sender = rest[0].text
                reply_preview = rest[1].text
                reply_rect = (rest[1].x0, rest[1].y0, rest[1].x1, rest[1].y1)
                body_rows = rest[2:]
            else:
                body_rows = rest

        body = _join_body_lines([r.text for r in body_rows])
        if not body and sender:
            # Don't drop text if a colored line had no body underneath
            body = sender
            sender = ""
            sender_color = ""
            body_rows = text_rows

        if body:
            bx0 = min(r.x0 for r in body_rows)
            by0 = min(r.y0 for r in body_rows)
            bx1 = max(r.x1 for r in body_rows)
            by1 = max(r.y1 for r in body_rows)
            bg_rgb = (
                int(median([r.bg_rgb[0] for r in body_rows])),
                int(median([r.bg_rgb[1] for r in body_rows])),
                int(median([r.bg_rgb[2] for r in body_rows])),
            )
            lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
            fg_rgb = (15, 23, 42) if lum > 142 else (248, 250, 252)

            messages.append(
                ChatMessage(
                    sender=sender,
                    sender_color=sender_color,
                    reply_to_sender=reply_to_sender,
                    reply_preview=reply_preview,
                    body=body,
                    timestamp=ts,
                    body_rect=(bx0, by0, bx1, by1),
                    reply_rect=reply_rect,
                    body_bg_rgb=bg_rgb,
                    body_fg_rgb=fg_rgb,
                )
            )

    if not messages:
        return []

    # Strict validation to prevent false positives on articles / headings / UI dialogs
    named_msgs = sum(1 for m in messages if m.sender and m.body)
    timed_msgs = sum(1 for m in messages if m.timestamp)

    is_chat = (
        named_msgs >= 2
        or (named_msgs >= 1 and (timed_msgs >= 1 or avatar_count >= 1))
        or (len(messages) >= 2 and timed_msgs >= 2)
    )
    return messages if is_chat else []


def format_chat_plain(messages: Sequence[ChatMessage], translated: bool = True) -> str:
    """Clean human-readable plain text transcript (used for Copy & Original OCR view)."""
    blocks: list[str] = []
    for m in messages:
        text = (m.translated_body if translated else m.body) or m.body
        reply_text = (m.translated_reply if translated else m.reply_preview) or m.reply_preview

        header_parts: list[str] = []
        if m.sender:
            header_parts.append(m.sender)
        if m.timestamp:
            header_parts.append(f"({m.timestamp})")

        lines: list[str] = []
        if header_parts:
            lines.append(" ".join(header_parts) + ":")
        if m.reply_to_sender or reply_text:
            q_author = f"{m.reply_to_sender}: " if m.reply_to_sender else ""
            lines.append(f"  ↳ {q_author}{reply_text}".rstrip())
        lines.append(text)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks).strip()


def format_chat_html(messages: Sequence[ChatMessage], compact: bool = False) -> str:
    """Render structured, color-coded chat cards in Qt RichText HTML."""
    cards: list[str] = []
    msg_font = "13px" if compact else "14px"
    sender_font = "12px" if compact else "12.5px"
    margin_bottom = "5px" if compact else "8px"
    pad = "3px 7px 4px 8px" if compact else "5px 9px 6px 10px"

    for m in messages:
        accent = m.sender_color or "#38BDF8"
        body_html = html.escape(m.translated_body or m.body).replace("\n", "<br>")

        header_html = ""
        if m.sender or m.timestamp:
            sender_part = (
                f'<span style="color:{accent}; font-weight:700; font-size:{sender_font};">'
                f"{html.escape(m.sender)}</span>"
                if m.sender
                else '<span style="color:#64748B; font-weight:600; font-size:11px;">↳ tiếp</span>'
            )
            ts_part = (
                f'<span style="color:#64748B; font-size:11px;">&nbsp;&nbsp;'
                f"{html.escape(m.timestamp)}</span>"
                if m.timestamp
                else ""
            )
            header_html = f'<div style="margin-bottom:2px;">{sender_part}{ts_part}</div>'

        reply_html = ""
        if m.reply_to_sender or m.reply_preview:
            q_author = (
                f'<span style="color:#CBD5E1; font-weight:600;">{html.escape(m.reply_to_sender)}</span>: '
                if m.reply_to_sender
                else ""
            )
            q_text = html.escape(m.translated_reply or m.reply_preview)
            reply_html = (
                '<div style="color:#94A3B8; font-size:11.5px; margin:2px 0 4px 0;">'
                f"↳ {q_author}{q_text}</div>"
            )

        cards.append(
            f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-bottom:{margin_bottom};">'
            f"<tr>"
            f'<td width="3" style="background-color:{accent};"></td>'
            f'<td style="padding:{pad}; background-color:#162033;">'
            f"{header_html}"
            f"{reply_html}"
            f'<div style="color:#F8FAFC; font-size:{msg_font}; line-height:1.35;">{body_html}</div>'
            f"</td>"
            f"</tr>"
            f"</table>"
        )

    return "".join(cards)
