"""Hybrid local OCR engine with per-block bounding boxes & dark-mode enhancement."""

from __future__ import annotations

import asyncio
import colorsys
import io
import re
import threading
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from PIL import Image, ImageEnhance, ImageOps

from app.chat_parser import ChatMessage, OcrBox, parse_chat_layout


@dataclass
class OcrBlock:
    """Single detected text block in ORIGINAL image pixel coordinates."""

    x: int
    y: int
    width: int
    height: int
    text: str
    confidence: float = 1.0
    bg_rgb: tuple[int, int, int] = (15, 23, 42)
    fg_rgb: tuple[int, int, int] = (248, 250, 252)


@dataclass
class OcrResult:
    text: str
    engine: str
    confidence: float = 1.0
    blocks: list[OcrBlock] = field(default_factory=list)
    chat_messages: list[ChatMessage] = field(default_factory=list)

    @property
    def is_chat(self) -> bool:
        return bool(self.chat_messages)


_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def _smart_join_lines(lines: list[tuple[float, float, str]]) -> str:
    """Merge OCR lines cleanly into readable paragraphs."""
    cleaned = [(y, h, t.strip()) for y, h, t in lines if t and t.strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0][2]

    paragraphs: list[str] = [cleaned[0][2]]
    prev_y, prev_h, _ = cleaned[0]

    for y, h, text in cleaned[1:]:
        line_h = max(prev_h, h, 10.0)
        gap = y - (prev_y + prev_h)
        if gap > line_h * 0.75:
            paragraphs.append(text)
        else:
            last = paragraphs[-1]
            if last.endswith("-") and len(last) > 2 and last[-2].isalpha():
                paragraphs[-1] = last[:-1] + text
            elif _CJK_RE.search(last[-1:]) and _CJK_RE.search(text[:1]):
                paragraphs[-1] = last + text
            else:
                paragraphs[-1] = last + " " + text
        prev_y, prev_h = y, h

    return "\n".join(paragraphs).strip()


def _sample_block_colors(
    orig_img: Image.Image, x: int, y: int, w: int, h: int
) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Sample local background color around a text box and compute WCAG contrasting text color."""
    img_w, img_h = orig_img.size
    x0 = max(0, x - 3)
    y0 = max(0, y - 3)
    x1 = min(img_w, x + w + 3)
    y1 = min(img_h, y + h + 3)
    if x1 <= x0 or y1 <= y0:
        return (15, 23, 42), (248, 250, 252)

    crop = np.asarray(orig_img.crop((x0, y0, x1, y1)), dtype=np.uint8)
    # Sample perimeter pixels of the crop to avoid foreground text strokes
    border_pixels = np.concatenate(
        [
            crop[0, :, :],
            crop[-1, :, :],
            crop[:, 0, :],
            crop[:, -1, :],
        ],
        axis=0,
    )
    med = np.median(border_pixels, axis=0)
    bg = (int(med[0]), int(med[1]), int(med[2]))

    # Relative perceived luminance -> pick crisp light or dark foreground
    lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    fg = (15, 23, 42) if lum > 142 else (248, 250, 252)
    return bg, fg


def _sample_chat_box(
    orig_img: Image.Image, x: int, y: int, w: int, h: int, text: str, score: float
) -> OcrBox:
    """Sample real foreground & background color metrics of an OCR box for chat layout detection."""
    img_w, img_h = orig_img.size
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(img_w, x + max(1, w))
    y1 = min(img_h, y + max(1, h))
    if x1 <= x0 or y1 <= y0:
        return OcrBox(float(x), float(y), float(x + w), float(y + h), text, score)

    crop = np.asarray(orig_img.crop((x0, y0, x1, y1)), dtype=np.float32)
    border = np.concatenate(
        [crop[0, :, :], crop[-1, :, :], crop[:, 0, :], crop[:, -1, :]], axis=0
    )
    bg_med = np.median(border, axis=0)
    bg_rgb = (int(bg_med[0]), int(bg_med[1]), int(bg_med[2]))

    flat = crop.reshape(-1, 3)
    dists = np.linalg.norm(flat - bg_med, axis=1)
    thresh = max(18.0, float(np.percentile(dists, 75)))
    fg_pixels = flat[dists >= thresh]
    if len(fg_pixels) == 0:
        fg_pixels = flat
    fg_med = np.median(fg_pixels, axis=0)
    fg_rgb = (int(fg_med[0]), int(fg_med[1]), int(fg_med[2]))

    _, fg_sat, _ = colorsys.rgb_to_hsv(fg_rgb[0] / 255.0, fg_rgb[1] / 255.0, fg_rgb[2] / 255.0)
    _, bg_sat, _ = colorsys.rgb_to_hsv(bg_rgb[0] / 255.0, bg_rgb[1] / 255.0, bg_rgb[2] / 255.0)
    fg_chroma = float(max(fg_rgb) - min(fg_rgb))
    bg_chroma = float(max(bg_rgb) - min(bg_rgb))
    fg_luma = 0.299 * fg_rgb[0] + 0.587 * fg_rgb[1] + 0.114 * fg_rgb[2]
    bg_luma = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]

    return OcrBox(
        x0=float(x0),
        y0=float(y0),
        x1=float(x1),
        y1=float(y1),
        text=text,
        score=score,
        fg_rgb=fg_rgb,
        bg_rgb=bg_rgb,
        fg_sat=float(fg_sat),
        bg_sat=float(bg_sat),
        fg_chroma=fg_chroma,
        bg_chroma=bg_chroma,
        fg_luma=float(fg_luma),
        bg_luma=float(bg_luma),
    )


def _merge_blocks_into_paragraphs(
    raw_blocks: list[OcrBlock], orig_img: Image.Image
) -> list[OcrBlock]:
    """Group stacked OCR lines belonging to the same paragraph/speech-bubble for clean in-place overlay."""
    if not raw_blocks:
        return []
    ordered = sorted(raw_blocks, key=lambda b: (b.y, b.x))
    groups: list[list[OcrBlock]] = [[ordered[0]]]

    for blk in ordered[1:]:
        placed = False
        for grp in reversed(groups):
            last = grp[-1]
            grp_left = min(b.x for b in grp)
            grp_right = max(b.x + b.width for b in grp)
            grp_bottom = max(b.y + b.height for b in grp)
            avg_h = max(10.0, sum(b.height for b in grp) / len(grp))

            v_gap = blk.y - grp_bottom
            h_overlap = min(grp_right, blk.x + blk.width) - max(grp_left, blk.x)
            min_w = max(1, min(grp_right - grp_left, blk.width))
            # Merge lines if close vertically and horizontally aligned/overlapping
            if -avg_h * 0.4 <= v_gap <= avg_h * 0.85 and (
                h_overlap >= -avg_h * 0.6 or abs(blk.x - grp_left) <= avg_h * 1.4
            ) and min_w > 0:
                grp.append(blk)
                placed = True
                break
        if not placed:
            groups.append([blk])

    merged: list[OcrBlock] = []
    for grp in groups:
        grp.sort(key=lambda b: (b.y, b.x))
        x0 = min(b.x for b in grp)
        y0 = min(b.y for b in grp)
        x1 = max(b.x + b.width for b in grp)
        y1 = max(b.y + b.height for b in grp)
        lines = [(float(b.y), float(b.height), b.text) for b in grp]
        text = _smart_join_lines(lines)
        avg_conf = sum(b.confidence for b in grp) / len(grp)
        bg, fg = _sample_block_colors(orig_img, x0, y0, x1 - x0, y1 - y0)
        merged.append(
            OcrBlock(
                x=x0,
                y=y0,
                width=max(12, x1 - x0),
                height=max(12, y1 - y0),
                text=text,
                confidence=avg_conf,
                bg_rgb=bg,
                fg_rgb=fg,
            )
        )
    return merged


def _preprocess_for_ocr(
    image: Image.Image, invert_dark: bool = False
) -> tuple[Image.Image, float, int]:
    """Enhance small or dark-mode snippets purely in RAM.

    Returns (prepared_image, scale_factor, border_padding_px).
    """
    img = image.convert("RGB")
    w, h = img.size
    scale = 1.0
    min_dim = min(w, h)
    if min_dim < 70:
        scale = 3.0 if min_dim < 36 else 2.0
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    elif w < 300 and h < 120:
        scale = 2.0
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)

    # Boost subtle contrast for crisp strokes (helps low-contrast dark-mode UIs)
    arr = np.asarray(img.convert("L"), dtype=np.float32)
    mean_lum = float(arr.mean())
    if invert_dark and mean_lum < 115.0:
        img = ImageOps.invert(img)
        img = ImageEnhance.Contrast(img).enhance(1.35)
    elif float(arr.std()) < 38.0:
        img = ImageEnhance.Contrast(img).enhance(1.35)

    pad = 12
    img = ImageOps.expand(img, border=pad, fill=img.getpixel((0, 0)))
    return img, scale, pad


def _to_orig_box(
    x: float, y: float, w: float, h: float, scale: float, pad: int, orig_size: tuple[int, int]
) -> tuple[int, int, int, int]:
    ow, oh = orig_size
    ox = int(round((x - pad) / scale))
    oy = int(round((y - pad) / scale))
    ow_box = int(round(w / scale))
    oh_box = int(round(h / scale))
    ox = max(0, min(ox, ow - 1))
    oy = max(0, min(oy, oh - 1))
    ow_box = max(4, min(ow_box, ow - ox))
    oh_box = max(4, min(oh_box, oh - oy))
    return ox, oy, ow_box, oh_box


class HybridOcrEngine:
    """Thread-safe local OCR supporting RapidOCR (PaddleOCR ONNX) & Windows OCR."""

    def __init__(self) -> None:
        self._rapid_lock = threading.Lock()
        self._rapid_engine = None
        self._rapid_error: Optional[str] = None
        self._winocr_langs: Optional[list[str]] = None

    def available_winocr_languages(self) -> list[str]:
        if self._winocr_langs is not None:
            return list(self._winocr_langs)
        try:
            from winrt.windows.media.ocr import OcrEngine as WinOcrEngine

            langs = [lang.language_tag for lang in WinOcrEngine.available_recognizer_languages]
            self._winocr_langs = langs
        except Exception:
            self._winocr_langs = []
        return list(self._winocr_langs)

    def _get_rapidocr(self):
        with self._rapid_lock:
            if self._rapid_engine is not None:
                return self._rapid_engine
            if self._rapid_error is not None:
                return None
            try:
                from rapidocr_onnxruntime import RapidOCR

                self._rapid_engine = RapidOCR()
                return self._rapid_engine
            except Exception as exc:
                self._rapid_error = str(exc)
                return None

    def preload_background(self) -> None:
        """Warm up RapidOCR model in background so first snip is instant."""
        threading.Thread(target=self._get_rapidocr, daemon=True, name="ocr-warmup").start()

    def recognize(
        self,
        image: Image.Image,
        preferred_engine: str = "auto",
        winocr_lang: str = "auto",
    ) -> OcrResult:
        orig_rgb = image.convert("RGB")
        prepared, scale, pad = _preprocess_for_ocr(orig_rgb, invert_dark=False)

        result = self._dispatch(orig_rgb, prepared, scale, pad, preferred_engine, winocr_lang)
        if result.text:
            return result

        # Automatic dark-background retry: invert & boost contrast if normal pass found no text
        dark_prepared, dark_scale, dark_pad = _preprocess_for_ocr(orig_rgb, invert_dark=True)
        retry = self._dispatch(
            orig_rgb, dark_prepared, dark_scale, dark_pad, preferred_engine, winocr_lang
        )
        return retry if retry.text else result

    def _dispatch(
        self,
        orig_rgb: Image.Image,
        prepared: Image.Image,
        scale: float,
        pad: int,
        preferred_engine: str,
        winocr_lang: str,
    ) -> OcrResult:
        if preferred_engine == "winocr":
            res = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            if res.text:
                return res
            fb = self._run_rapidocr(orig_rgb, prepared, scale, pad)
            return fb if fb.text else res

        if preferred_engine == "rapidocr":
            res = self._run_rapidocr(orig_rgb, prepared, scale, pad)
            if res.text:
                return res
            fb = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            return fb if fb.text else res

        if winocr_lang != "auto" and winocr_lang in self.available_winocr_languages():
            res = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            if res.text:
                return res
            fb = self._run_rapidocr(orig_rgb, prepared, scale, pad)
            return fb if fb.text else res

        rapid = self._run_rapidocr(orig_rgb, prepared, scale, pad)
        if rapid.text:
            return rapid
        win = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
        return win if win.text else rapid

    def _run_rapidocr(
        self, orig_rgb: Image.Image, prepared: Image.Image, scale: float, pad: int
    ) -> OcrResult:
        engine = self._get_rapidocr()
        if engine is None:
            return OcrResult(text="", engine="RapidOCR (unavailable)", confidence=0.0)
        try:
            arr = np.array(prepared)
            result, _ = engine(arr)
            if not result:
                return OcrResult(text="", engine="RapidOCR", confidence=0.0)

            lines: list[tuple[float, float, str]] = []
            scores: list[float] = []
            raw_blocks: list[OcrBlock] = []
            for box, text, score in result:
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                x0, y0 = float(min(xs)), float(min(ys))
                bw, bh = float(max(xs) - x0), float(max(ys) - y0)
                ox, oy, ow, oh = _to_orig_box(x0, y0, bw, bh, scale, pad, orig_rgb.size)
                txt = str(text).strip()
                if not txt:
                    continue
                lines.append((float(oy), float(oh), txt))
                scores.append(float(score))
                raw_blocks.append(OcrBlock(ox, oy, ow, oh, txt, float(score)))

            avg_conf = sum(scores) / len(scores) if scores else 0.0
            merged_text = _smart_join_lines(lines)
            blocks = _merge_blocks_into_paragraphs(raw_blocks, orig_rgb)
            chat_boxes = [
                _sample_chat_box(orig_rgb, b.x, b.y, b.width, b.height, b.text, b.confidence)
                for b in raw_blocks
            ]
            chat_msgs = parse_chat_layout(chat_boxes)
            return OcrResult(
                text=merged_text,
                engine="RapidOCR",
                confidence=avg_conf,
                blocks=blocks,
                chat_messages=chat_msgs,
            )
        except Exception:
            return OcrResult(text="", engine="RapidOCR", confidence=0.0)

    def _run_winocr(
        self,
        orig_rgb: Image.Image,
        prepared: Image.Image,
        scale: float,
        pad: int,
        lang_tag: str = "auto",
    ) -> OcrResult:
        try:
            return asyncio.run(self._run_winocr_async(orig_rgb, prepared, scale, pad, lang_tag))
        except Exception:
            return OcrResult(text="", engine="Windows OCR", confidence=0.0)

    async def _run_winocr_async(
        self,
        orig_rgb: Image.Image,
        prepared: Image.Image,
        scale: float,
        pad: int,
        lang_tag: str,
    ) -> OcrResult:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.media.ocr import OcrEngine as WinOcrEngine
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        engine = None
        if lang_tag and lang_tag != "auto":
            try:
                engine = WinOcrEngine.try_create_from_language(Language(lang_tag))
            except Exception:
                engine = None
        if engine is None:
            engine = WinOcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            avail = list(WinOcrEngine.available_recognizer_languages)
            if avail:
                engine = WinOcrEngine.try_create_from_language(avail[0])
        if engine is None:
            return OcrResult(text="", engine="Windows OCR", confidence=0.0)

        buf = io.BytesIO()
        prepared.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(png_bytes)
        await writer.store_async()
        await writer.flush_async()
        writer.detach_stream()
        stream.seek(0)

        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        ocr_res = await engine.recognize_async(bitmap)

        lines: list[tuple[float, float, str]] = []
        raw_blocks: list[OcrBlock] = []
        for line in ocr_res.lines:
            words = list(line.words)
            if words:
                x0 = min(w.bounding_rect.x for w in words)
                y0 = min(w.bounding_rect.y for w in words)
                x1 = max(w.bounding_rect.x + w.bounding_rect.width for w in words)
                y1 = max(w.bounding_rect.y + w.bounding_rect.height for w in words)
                ox, oy, ow, oh = _to_orig_box(
                    float(x0), float(y0), float(x1 - x0), float(y1 - y0), scale, pad, orig_rgb.size
                )
            else:
                ox, oy, ow, oh = 0, 0, orig_rgb.size[0], 16
            txt = line.text.strip()
            if not txt:
                continue
            lines.append((float(oy), float(oh), txt))
            raw_blocks.append(OcrBlock(ox, oy, ow, oh, txt, 0.95))

        lang_label = engine.recognizer_language.language_tag
        blocks = _merge_blocks_into_paragraphs(raw_blocks, orig_rgb)
        chat_boxes = [
            _sample_chat_box(orig_rgb, b.x, b.y, b.width, b.height, b.text, b.confidence)
            for b in raw_blocks
        ]
        chat_msgs = parse_chat_layout(chat_boxes)
        return OcrResult(
            text=_smart_join_lines(lines),
            engine=f"WinOCR ({lang_label})",
            confidence=0.95 if lines else 0.0,
            blocks=blocks,
            chat_messages=chat_msgs,
        )
