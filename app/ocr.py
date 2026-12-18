"""Hybrid local OCR engine with per-block bounding boxes & dark-mode enhancement."""

from __future__ import annotations

import asyncio
from collections import deque
import colorsys
import io
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional

import cv2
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
    """First merge horizontally adjacent boxes on the same visual row, then group stacked paragraph lines."""
    if not raw_blocks:
        return []

    # Step 1: Merge boxes sitting on the SAME horizontal line (prevents red squiggles or word gaps
    # from breaking one sentence into 5–7 disconnected chunks!)
    by_y = sorted(raw_blocks, key=lambda b: (b.y, b.x))
    row_groups: list[list[OcrBlock]] = []
    for blk in by_y:
        placed_row = False
        for rgrp in reversed(row_groups[-4:]):
            r_y0 = min(b.y for b in rgrp)
            r_y1 = max(b.y + b.height for b in rgrp)
            overlap = min(r_y1, blk.y + blk.height) - max(r_y0, blk.y)
            min_h = max(1, min(r_y1 - r_y0, blk.height))
            if overlap >= 0.45 * min_h:
                rgrp.append(blk)
                placed_row = True
                break
        if not placed_row:
            row_groups.append([blk])

    row_blocks: list[OcrBlock] = []
    for rgrp in row_groups:
        rgrp.sort(key=lambda b: b.x)
        # Split horizontal clusters only if there's a very large column gap (> 4x line height)
        sub_clusters: list[list[OcrBlock]] = [[rgrp[0]]]
        for b in rgrp[1:]:
            prev = sub_clusters[-1][-1]
            h_ref = max(12, prev.height, b.height)
            if b.x - (prev.x + prev.width) <= h_ref * 3.8:
                sub_clusters[-1].append(b)
            else:
                sub_clusters.append([b])
        for sc in sub_clusters:
            x0 = min(b.x for b in sc)
            y0 = min(b.y for b in sc)
            x1 = max(b.x + b.width for b in sc)
            y1 = max(b.y + b.height for b in sc)
            text = ""
            for b in sc:
                seg = b.text.strip()
                if not seg:
                    continue
                if not text:
                    text = seg
                elif _CJK_RE.search(text[-1:]) or _CJK_RE.search(seg[:1]):
                    text += seg
                else:
                    text += " " + seg
            avg_conf = sum(b.confidence for b in sc) / len(sc)
            row_blocks.append(OcrBlock(x0, y0, max(8, x1 - x0), max(8, y1 - y0), text, avg_conf))

    # Step 2: Merge vertically stacked rows belonging to the same paragraph
    ordered = sorted(row_blocks, key=lambda b: (b.y, b.x))
    groups: list[list[OcrBlock]] = [[ordered[0]]]

    for blk in ordered[1:]:
        placed = False
        for grp in reversed(groups):
            grp_left = min(b.x for b in grp)
            grp_right = max(b.x + b.width for b in grp)
            grp_bottom = max(b.y + b.height for b in grp)
            avg_h = max(10.0, sum(b.height for b in grp) / len(grp))

            v_gap = blk.y - grp_bottom
            h_overlap = min(grp_right, blk.x + blk.width) - max(grp_left, blk.x)
            min_w = max(1, min(grp_right - grp_left, blk.width))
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
    """Enhance genuinely tiny or dark-mode snippets purely in RAM without bloating wide crops.

    Returns (prepared_image, scale_factor, border_padding_px).
    """
    img = image.convert("RGB")
    w, h = img.size
    scale = 1.0
    min_dim = min(w, h)
    # Only upscale truly tiny text strips (avoid blowing up crisp 560x54 lines to 1120px wide!)
    if min_dim < 28:
        scale = min(2.5, 900.0 / max(1, w))
    elif w < 220 and h < 42:
        scale = 2.0
    if scale > 1.05:
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    else:
        scale = 1.0

    # Boost subtle contrast for crisp strokes (helps low-contrast dark-mode UIs)
    arr = np.asarray(img.convert("L"), dtype=np.float32)
    mean_lum = float(arr.mean())
    if invert_dark and mean_lum < 115.0:
        img = ImageOps.invert(img)
        img = ImageEnhance.Contrast(img).enhance(1.35)
    elif float(arr.std()) < 38.0:
        img = ImageEnhance.Contrast(img).enhance(1.35)

    pad = 10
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


class _PerceptualBoxCache:
    """Fast vectorized perceptual OCR crop cache (tolerates +-2px DBNet jitter on scroll)."""

    def __init__(self, max_entries: int = 240) -> None:
        self._max = max_entries
        self._lock = threading.Lock()
        self._vecs: deque[np.ndarray] = deque(maxlen=max_entries)
        self._ratios: deque[float] = deque(maxlen=max_entries)
        self._vals: deque[tuple[str, float]] = deque(maxlen=max_entries)

    @staticmethod
    def signature(crop_bgr: np.ndarray) -> tuple[np.ndarray, float]:
        h, w = crop_bgr.shape[:2]
        ratio = w / max(1.0, float(h))
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY) if crop_bgr.ndim == 3 else crop_bgr
        # Light 3x3 blur absorbs +-2px DBNet box boundary jitter when scrolling
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        small = cv2.resize(blurred, (24, 10), interpolation=cv2.INTER_AREA).astype(np.float32)
        return small.reshape(-1), ratio

    def lookup(self, vec: np.ndarray, ratio: float) -> tuple[str, float] | None:
        with self._lock:
            if not self._vecs:
                return None
            mat = np.asarray(self._vecs, dtype=np.float32)
            ratios = np.asarray(self._ratios, dtype=np.float32)
            ratio_ok = np.abs(ratios - ratio) <= max(0.35, ratio * 0.16)
            if not np.any(ratio_ok):
                return None
            diffs = np.mean(np.abs(mat - vec), axis=1)
            diffs = np.where(ratio_ok, diffs, 999.0)
            best_i = int(np.argmin(diffs))
            if diffs[best_i] < 6.5:
                return self._vals[best_i]
            return None

    def put(self, vec: np.ndarray, ratio: float, val: tuple[str, float]) -> None:
        with self._lock:
            self._vecs.append(vec)
            self._ratios.append(ratio)
            self._vals.append(val)


_WEIRD_OCR_NOISE_RE = re.compile(r"[åäöüÅÄÖÜøØæÆßñÑçÇ¿¡£¥§¨©ª«¬®¯°±²³µ¶¹º»¼½¾×÷—–•†‡‰‹›€˜™]")
_WEIRD_SYMBOLS_RE = re.compile(r"[%^*~`|\\<>{}\[\]]")


def _looks_like_clean_english(text: str) -> bool:
    """True when WinRT en-US OCR produced genuinely clean English (not garbled CJK/Vietnamese)."""
    s = text.strip()
    if len(s) < 4:
        return False
    # Garbled Chinese/Vietnamese under en-US WinOCR almost always injects umlauts/Scandinavian chars
    if _WEIRD_OCR_NOISE_RE.search(s):
        return False
    non_space = [c for c in s if not c.isspace()]
    if len(non_space) < 3:
        return False
    ascii_ok = sum(1 for c in non_space if 32 <= ord(c) <= 126)
    if ascii_ok / len(non_space) < 0.96:
        return False
    weird_syms = len(_WEIRD_SYMBOLS_RE.findall(s))
    if weird_syms / len(non_space) > 0.03:
        return False
    # Must contain real alphabetic words (not just timestamps / gibberish tokens)
    words = re.findall(r"[A-Za-z]{2,}", s)
    if not words:
        return False
    # Reject gibberish mixed-case/alphanumeric clusters like "E5XUE" or "10?i"
    if re.search(r"\d\?[A-Za-z]|[A-Z]\d[A-Z]{2}", s):
        return False
    return True


class HybridOcrEngine:
    """Thread-safe local OCR supporting RapidOCR (PaddleOCR ONNX) & Windows OCR."""

    def __init__(self) -> None:
        self._rapid_lock = threading.Lock()
        self._rapid_det = None
        self._rapid_rec = None
        self._rapid_error: Optional[str] = None
        self._winocr_langs: Optional[list[str]] = None
        self._box_cache = _PerceptualBoxCache(max_entries=320)
        self._rec_pool = ThreadPoolExecutor(
            max_workers=min(6, max(2, os.cpu_count() or 4)),
            thread_name_prefix="ocr-rec",
        )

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
        """Return (det_engine, rec_engine) tuned for 6x faster CPU throughput:
        - det_engine: det_limit_side_len=480, intra_op=4 (~115ms vs ~466ms)
        - rec_engine: rec_batch_num=1, intra_op=1 run in parallel across 6 workers (~338ms vs ~2424ms)
        """
        with self._rapid_lock:
            if self._rapid_det is not None and self._rapid_rec is not None:
                return self._rapid_det, self._rapid_rec
            if self._rapid_error is not None:
                return None, None
            try:
                from rapidocr_onnxruntime import RapidOCR

                det_threads = min(4, max(2, (os.cpu_count() or 4) // 2))
                det_eng = RapidOCR(
                    use_cls=False,
                    det_limit_side_len=480,
                    rec_batch_num=1,
                    intra_op_num_threads=det_threads,
                )
                rec_eng = RapidOCR(
                    use_cls=False,
                    det_limit_side_len=480,
                    rec_batch_num=1,
                    intra_op_num_threads=1,
                )
                # Warmup both ONNX sessions so the very first user snip pays ZERO cold JIT penalty!
                dummy_det = np.zeros((64, 128, 3), dtype=np.uint8)
                dummy_rec = np.zeros((32, 128, 3), dtype=np.uint8)
                if hasattr(det_eng, "text_det"):
                    det_eng.text_det(dummy_det)
                if hasattr(rec_eng, "text_rec"):
                    rec_eng.text_rec([dummy_rec])
                self._rapid_det = det_eng
                self._rapid_rec = rec_eng
                return det_eng, rec_eng
            except Exception as exc:
                self._rapid_error = str(exc)
                return None, None

    def preload_background(self) -> None:
        """Warm up RapidOCR ONNX models + JIT execution buffers in background so first snip is instant."""
        threading.Thread(target=self._get_rapidocr, daemon=True, name="ocr-warmup").start()

    def recognize(
        self,
        image: Image.Image,
        preferred_engine: str = "auto",
        winocr_lang: str = "auto",
        fast_live: bool = False,
    ) -> OcrResult:
        orig_rgb = image.convert("RGB")
        if fast_live:
            # Live mode avoids extra border padding & unnecessary wide upscaling, using Perceptual Box Cache
            prepared, scale, pad = orig_rgb, 1.0, 0
            if min(orig_rgb.size) < 28:
                scale = min(2.0, 800.0 / max(1, orig_rgb.width))
                if scale > 1.05:
                    prepared = orig_rgb.resize(
                        (int(orig_rgb.width * scale), int(orig_rgb.height * scale)),
                        Image.Resampling.BILINEAR,
                    )
                else:
                    scale = 1.0
            return self._dispatch(
                orig_rgb, prepared, scale, pad, preferred_engine, winocr_lang, use_box_cache=True
            )

        prepared, scale, pad = _preprocess_for_ocr(orig_rgb, invert_dark=False)
        result = self._dispatch(
            orig_rgb, prepared, scale, pad, preferred_engine, winocr_lang, use_box_cache=True
        )
        if result.text:
            return result

        # Automatic dark-background retry: invert & boost contrast if normal pass found no text
        dark_prepared, dark_scale, dark_pad = _preprocess_for_ocr(orig_rgb, invert_dark=True)
        retry = self._dispatch(
            orig_rgb, dark_prepared, dark_scale, dark_pad, preferred_engine, winocr_lang, use_box_cache=False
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
        use_box_cache: bool = False,
    ) -> OcrResult:
        if preferred_engine == "winocr":
            res = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            if res.text:
                return res
            fb = self._run_rapidocr(orig_rgb, prepared, scale, pad, use_box_cache=use_box_cache)
            return fb if fb.text else res

        if preferred_engine == "rapidocr":
            res = self._run_rapidocr(orig_rgb, prepared, scale, pad, use_box_cache=use_box_cache)
            if res.text:
                return res
            fb = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            return fb if fb.text else res

        if winocr_lang != "auto" and winocr_lang in self.available_winocr_languages():
            res = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
            if res.text:
                return res
            fb = self._run_rapidocr(orig_rgb, prepared, scale, pad, use_box_cache=use_box_cache)
            return fb if fb.text else res

        # 30ms Ultra-Fast English Path: probe WinRT OCR quickly (skipping heavy layout/color work
        # unless the text actually passes the clean-English check!).
        win_langs = self.available_winocr_languages()
        if win_langs:
            win_fast = self._run_winocr(orig_rgb, prepared, scale, pad, "auto", require_clean_english=True)
            if win_fast.text:
                return win_fast

        rapid = self._run_rapidocr(orig_rgb, prepared, scale, pad, use_box_cache=use_box_cache)
        if rapid.text:
            return rapid
        win = self._run_winocr(orig_rgb, prepared, scale, pad, winocr_lang)
        return win if win.text else rapid

    def _run_rapidocr(
        self,
        orig_rgb: Image.Image,
        prepared: Image.Image,
        scale: float,
        pad: int,
        use_box_cache: bool = True,
    ) -> OcrResult:
        det_eng, rec_eng = self._get_rapidocr()
        if det_eng is None or rec_eng is None:
            return OcrResult(text="", engine="RapidOCR (unavailable)", confidence=0.0)
        try:
            arr_rgb = np.array(prepared)
            if hasattr(det_eng, "text_det") and hasattr(rec_eng, "text_rec"):
                bgr = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2BGR)
                dt_boxes, _ = det_eng.text_det(bgr)
                if dt_boxes is None or len(dt_boxes) == 0:
                    return OcrResult(text="", engine="RapidOCR", confidence=0.0)
                dt_boxes = det_eng.sorted_boxes(dt_boxes)
                crops = det_eng.get_crop_img_list(bgr, dt_boxes)
                rec_results: list[tuple[str, float] | None] = [None] * len(crops)
                miss_idx: list[int] = []
                miss_crops: list[np.ndarray] = []
                miss_sigs: list[tuple[np.ndarray, float]] = []

                for i, crop in enumerate(crops):
                    if use_box_cache:
                        sig = self._box_cache.signature(crop)
                        hit = self._box_cache.lookup(*sig)
                        if hit is not None:
                            rec_results[i] = hit
                            continue
                        miss_sigs.append(sig)
                    miss_idx.append(i)
                    miss_crops.append(crop)

                if miss_crops:
                    if len(miss_crops) == 1:
                        rr = rec_eng.text_rec([miss_crops[0]])[0][0]
                        fresh = [(str(rr[0]), float(rr[1]))]
                    else:
                        def _rec_one(c_img: np.ndarray) -> tuple[str, float]:
                            out_list, _ = rec_eng.text_rec([c_img])
                            rr0 = out_list[0]
                            return str(rr0[0]), float(rr0[1])

                        fresh = list(self._rec_pool.map(_rec_one, miss_crops))

                    for k, (idx, val) in enumerate(zip(miss_idx, fresh)):
                        if use_box_cache:
                            sig = miss_sigs[k]
                            self._box_cache.put(sig[0], sig[1], val)
                        rec_results[idx] = val

                result = [
                    (box, val[0], val[1])
                    for box, val in zip(dt_boxes, rec_results)
                    if val is not None and val[1] >= 0.45 and val[0].strip()
                ]
            else:
                result, _ = det_eng(arr_rgb)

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
        require_clean_english: bool = False,
    ) -> OcrResult:
        try:
            return asyncio.run(
                self._run_winocr_async(orig_rgb, prepared, scale, pad, lang_tag, require_clean_english)
            )
        except Exception:
            return OcrResult(text="", engine="Windows OCR", confidence=0.0)

    async def _run_winocr_async(
        self,
        orig_rgb: Image.Image,
        prepared: Image.Image,
        scale: float,
        pad: int,
        lang_tag: str,
        require_clean_english: bool = False,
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
        prepared.save(buf, format="BMP")
        img_bytes = buf.getvalue()

        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(img_bytes)
        await writer.store_async()
        await writer.flush_async()
        writer.detach_stream()
        stream.seek(0)

        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        ocr_res = await engine.recognize_async(bitmap)

        raw_lines_text = [ln.text.strip() for ln in ocr_res.lines if ln.text and ln.text.strip()]
        if require_clean_english:
            joined_probe = "\n".join(raw_lines_text)
            if not _looks_like_clean_english(joined_probe):
                return OcrResult(text="", engine="Windows OCR", confidence=0.0)
            ts_hits = len(re.findall(r"\b\d{1,2}:\d{2}\s*(?:AM|PM|SA|CH)?\b", joined_probe, re.I))
            if ts_hits >= 2 and len(joined_probe) < ts_hits * 32:
                return OcrResult(text="", engine="Windows OCR", confidence=0.0)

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
