package com.ttamz1.snaptranslate.core

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.graphics.Rect
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.Text
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.TextRecognizer
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import com.google.mlkit.vision.text.japanese.JapaneseTextRecognizerOptions
import com.google.mlkit.vision.text.korean.KoreanTextRecognizerOptions
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

data class DetectedBlock(
    val rect: Rect,
    val text: String,
    val bgColor: Int,
    val fgColor: Int,
    val avgLineHeight: Int = rect.height()
)

data class OcrOutput(
    val fullText: String,
    val engineLabel: String,
    val blocks: List<DetectedBlock>
)

/** Pure geometric OCR line descriptor (unit-testable without Android Bitmap/ML Kit). */
data class RawOcrLine(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
    val text: String,
    val bgR: Int = 15,
    val bgG: Int = 23,
    val bgB: Int = 42
) {
    val width: Int get() = max(1, right - left)
    val height: Int get() = max(1, bottom - top)
}

data class GroupedOcrParagraph(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
    val text: String,
    val avgLineHeight: Int,
    val bgR: Int,
    val bgG: Int,
    val bgB: Int
)

class OcrProcessor {
    private val latinRecognizer by lazy {
        TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
    }
    private val chineseRecognizer by lazy {
        TextRecognition.getClient(ChineseTextRecognizerOptions.Builder().build())
    }
    private val japaneseRecognizer by lazy {
        TextRecognition.getClient(JapaneseTextRecognizerOptions.Builder().build())
    }
    private val koreanRecognizer by lazy {
        TextRecognition.getClient(KoreanTextRecognizerOptions.Builder().build())
    }

    suspend fun recognize(
        bitmap: Bitmap,
        script: String,
        excludeTopPx: Int = 0,
        excludeBottomPx: Int = 0
    ): OcrOutput {
        val primary = recognizePass(bitmap, script, invertDark = false, excludeTopPx, excludeBottomPx)
        if (primary.blocks.isNotEmpty() || primary.fullText.isNotBlank()) return primary

        // Dark-mode retry: invert + boost contrast if normal pass found no text on dark UI/subtitles
        val retry = recognizePass(bitmap, script, invertDark = true, excludeTopPx, excludeBottomPx)
        return if (retry.blocks.isNotEmpty() || retry.fullText.isNotBlank()) retry else primary
    }

    private suspend fun recognizePass(
        bitmap: Bitmap,
        script: String,
        invertDark: Boolean,
        excludeTopPx: Int,
        excludeBottomPx: Int
    ): OcrOutput {
        val prepared = prepareBitmap(bitmap, invertDark)
        val scaleX = bitmap.width.toFloat() / max(1, prepared.width)
        val scaleY = bitmap.height.toFloat() / max(1, prepared.height)
        try {
            return when (script) {
                "chinese" -> runRecognizer(chineseRecognizer, prepared, bitmap, scaleX, scaleY, "ZH", excludeTopPx, excludeBottomPx)
                "japanese" -> runRecognizer(japaneseRecognizer, prepared, bitmap, scaleX, scaleY, "JA", excludeTopPx, excludeBottomPx)
                "korean" -> runRecognizer(koreanRecognizer, prepared, bitmap, scaleX, scaleY, "KO", excludeTopPx, excludeBottomPx)
                "latin" -> runRecognizer(latinRecognizer, prepared, bitmap, scaleX, scaleY, "Latin", excludeTopPx, excludeBottomPx)
                else -> recognizeAutoMultiScript(prepared, bitmap, scaleX, scaleY, excludeTopPx, excludeBottomPx)
            }
        } finally {
            if (prepared !== bitmap && !prepared.isRecycled) {
                prepared.recycle()
            }
        }
    }

    /**
     * Smart Auto OCR: runs Latin + Chinese in parallel so timestamps/numbers never hijack CJK,
     * while preventing a single misread icon on an English/Vietnamese screen from switching script.
     */
    private suspend fun recognizeAutoMultiScript(
        prepared: Bitmap,
        origBitmap: Bitmap,
        scaleX: Float,
        scaleY: Float,
        excludeTopPx: Int,
        excludeBottomPx: Int
    ): OcrOutput = coroutineScope {
        val latinDeferred = async {
            runRecognizer(latinRecognizer, prepared, origBitmap, scaleX, scaleY, "Auto", excludeTopPx, excludeBottomPx)
        }
        val zhDeferred = async {
            runRecognizer(chineseRecognizer, prepared, origBitmap, scaleX, scaleY, "CJK", excludeTopPx, excludeBottomPx)
        }
        val latin = latinDeferred.await()
        val zh = zhDeferred.await()

        val zhCjkCount = CJK_IDEOGRAPH_RE.findAll(zh.fullText).count()
        val latinAlphaCount = LATIN_LETTER_RE.findAll(latin.fullText).count()
        if (zhCjkCount >= 2 || (zhCjkCount >= 1 && latinAlphaCount < 8)) {
            val ja = runRecognizer(japaneseRecognizer, prepared, origBitmap, scaleX, scaleY, "JA", excludeTopPx, excludeBottomPx)
            val jaKanaCount = KANA_RE.findAll(ja.fullText).count()
            if (jaKanaCount >= 2 || (jaKanaCount >= 1 && zhCjkCount < 4)) return@coroutineScope ja
            return@coroutineScope zh
        }

        if (latinAlphaCount < 6) {
            val koDeferred = async {
                runRecognizer(koreanRecognizer, prepared, origBitmap, scaleX, scaleY, "KO", excludeTopPx, excludeBottomPx)
            }
            val jaDeferred = async {
                runRecognizer(japaneseRecognizer, prepared, origBitmap, scaleX, scaleY, "JA", excludeTopPx, excludeBottomPx)
            }
            val ko = koDeferred.await()
            val ja = jaDeferred.await()
            if (HANGUL_RE.findAll(ko.fullText).count() >= 2) return@coroutineScope ko
            if (KANA_RE.findAll(ja.fullText).count() >= 1) return@coroutineScope ja
        }

        if (latin.blocks.isNotEmpty() || latin.fullText.isNotBlank()) latin else zh
    }

    private suspend fun runRecognizer(
        recognizer: TextRecognizer,
        prepared: Bitmap,
        origBitmap: Bitmap,
        scaleX: Float,
        scaleY: Float,
        label: String,
        excludeTopPx: Int,
        excludeBottomPx: Int
    ): OcrOutput {
        val input = InputImage.fromBitmap(prepared, 0)
        val visionText: Text? = suspendCancellableCoroutine { cont ->
            recognizer.process(input)
                .addOnSuccessListener { result ->
                    if (cont.isActive) cont.resume(result)
                }
                .addOnFailureListener {
                    if (cont.isActive) cont.resume(null)
                }
        }

        if (visionText == null || visionText.text.isBlank()) {
            return OcrOutput("", label, emptyList())
        }

        val maxY = origBitmap.height - excludeBottomPx
        val rawLines = mutableListOf<RawOcrLine>()

        for (blk in visionText.textBlocks) {
            val lineItems = blk.lines
            if (lineItems.isNotEmpty()) {
                for (ln in lineItems) {
                    val txt = ln.text.replace("\n", " ").replace(Regex("\\s+"), " ").trim()
                    val box = ln.boundingBox ?: continue
                    if (txt.isEmpty()) continue
                    val l = max(0, (box.left * scaleX).toInt())
                    val t = max(0, (box.top * scaleY).toInt())
                    val r = min(origBitmap.width, (box.right * scaleX).toInt())
                    val b = min(origBitmap.height, (box.bottom * scaleY).toInt())
                    if (r - l < 4 || b - t < 6) continue
                    val centerY = (t + b) / 2
                    if (excludeTopPx > 0 && centerY < excludeTopPx) continue
                    if (excludeBottomPx > 0 && centerY > maxY) continue

                    val rgb = sampleMedianBorderRgb(origBitmap, l, t, r, b)
                    rawLines.add(RawOcrLine(l, t, r, b, txt, rgb.first, rgb.second, rgb.third))
                }
            } else {
                val txt = blk.text.replace("\n", " ").replace(Regex("\\s+"), " ").trim()
                val box = blk.boundingBox ?: continue
                if (txt.isEmpty()) continue
                val l = max(0, (box.left * scaleX).toInt())
                val t = max(0, (box.top * scaleY).toInt())
                val r = min(origBitmap.width, (box.right * scaleX).toInt())
                val b = min(origBitmap.height, (box.bottom * scaleY).toInt())
                val centerY = (t + b) / 2
                if (excludeTopPx > 0 && centerY < excludeTopPx) continue
                if (excludeBottomPx > 0 && centerY > maxY) continue
                val rgb = sampleMedianBorderRgb(origBitmap, l, t, r, b)
                rawLines.add(RawOcrLine(l, t, r, b, txt, rgb.first, rgb.second, rgb.third))
            }
        }

        val grouped = groupLinesIntoParagraphs(rawLines, origBitmap.height)
        val blocks = grouped.mapNotNull { g ->
            if (!isTranslatableText(g.text)) return@mapNotNull null
            val rect = Rect(g.left, g.top, g.right, g.bottom)
            val (bg, fg) = sampleColorsMedian(origBitmap, rect, g.bgR, g.bgG, g.bgB)
            DetectedBlock(rect, g.text, bg, fg, g.avgLineHeight)
        }

        val joined = blocks.joinToString("\n") { it.text }
        return OcrOutput(joined, label, blocks)
    }

    private fun prepareBitmap(src: Bitmap, invertDark: Boolean): Bitmap {
        val minDim = min(src.width, src.height)
        val scale = when {
            minDim < 50 -> 2.4f
            minDim < 110 -> 1.7f
            else -> 1f
        }
        val scaled = if (scale > 1f) {
            Bitmap.createScaledBitmap(
                src,
                max(1, (src.width * scale).toInt()),
                max(1, (src.height * scale).toInt()),
                true
            )
        } else {
            src
        }

        if (!invertDark) return scaled

        val out = Bitmap.createBitmap(scaled.width, scaled.height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        val paint = Paint().apply {
            val inv = ColorMatrix(
                floatArrayOf(
                    -1.2f, 0f, 0f, 0f, 275f,
                    0f, -1.2f, 0f, 0f, 275f,
                    0f, 0f, -1.2f, 0f, 275f,
                    0f, 0f, 0f, 1f, 0f
                )
            )
            colorFilter = ColorMatrixColorFilter(inv)
        }
        canvas.drawBitmap(scaled, 0f, 0f, paint)
        if (scaled !== src && !scaled.isRecycled) {
            scaled.recycle()
        }
        return out
    }

    fun close() {
        runCatching { latinRecognizer.close() }
        runCatching { chineseRecognizer.close() }
        runCatching { japaneseRecognizer.close() }
        runCatching { koreanRecognizer.close() }
    }

    companion object {
        private val CJK_IDEOGRAPH_RE = Regex("[\\u4e00-\\u9fff]")
        private val KANA_RE = Regex("[\\u3040-\\u30ff]")
        private val HANGUL_RE = Regex("[\\uac00-\\ud7af]")
        private val CJK_OR_KANA_RE = Regex("[\\u4e00-\\u9fff\\u3040-\\u30ff]")
        private val LATIN_LETTER_RE = Regex("[A-Za-zÀ-ỹ]")
        private val ANY_LETTER_RE = Regex("[\\p{L}]")
        private val TIMESTAMP_RE = Regex("^\\s*(?:\\d{1,2}:\\d{2}(?::\\d{2})?(?:\\s*(?:AM|PM|CH|SA))?|\\d{4}[-/.]\\d{1,2}[-/.]\\d{1,2}|\\d{1,2}[-/.]\\d{1,2}(?:[-/.]\\d{2,4})?)\\s*$", RegexOption.IGNORE_CASE)
        private val SYS_STATUS_RE = Regex("^\\s*(?:5G|4G\\+?|3G|LTE|Wi-?Fi|VoLTE|HD|\\d{1,3}%|\\d+(?:\\.\\d+)?\\s*(?:KB|MB|GB|K/s|M/s))\\s*$", RegexOption.IGNORE_CASE)
        private val URL_OR_HANDLE_RE = Regex("^\\s*(?:https?://\\S+|www\\.\\S+|@[A-Za-z0-9_.-]+)\\s*$", RegexOption.IGNORE_CASE)

        /** Filter out non-translatable UI clutter (timestamps, pure numbers, icons, status badges). */
        fun isTranslatableText(raw: String): Boolean {
            val s = raw.trim()
            if (s.isEmpty()) return false
            if (TIMESTAMP_RE.matches(s)) return false
            if (SYS_STATUS_RE.matches(s)) return false
            if (URL_OR_HANDLE_RE.matches(s)) return false
            if (!ANY_LETTER_RE.containsMatchIn(s)) return false

            // Keep single CJK/Kana/Hangul characters (meaningful words), skip single Latin icon glyphs
            if (s.length == 1) {
                return CJK_OR_KANA_RE.containsMatchIn(s) || HANGUL_RE.containsMatchIn(s)
            }
            // Skip pure 2-letter ALL-CAPS avatar initials like "SU", "AL" unless meaningful CJK
            val lettersOnly = s.filter { it.isLetter() }
            if (lettersOnly.isEmpty()) return false
            if (s.length <= 2 && s.all { it in 'A'..'Z' } && s !in setOf("OK", "NO", "HI", "GO", "ON", "UP", "IN", "TO", "BY")) {
                return false
            }
            return true
        }

        private fun colorDist(a: RawOcrLine, b: RawOcrLine): Int {
            return max(abs(a.bgR - b.bgR), max(abs(a.bgG - b.bgG), abs(a.bgB - b.bgB)))
        }

        fun joinSmartText(a: String, b: String): String {
            val left = a.trimEnd()
            val right = b.trimStart()
            if (left.isEmpty()) return right
            if (right.isEmpty()) return left
            // De-hyphenate wrapped Latin words: "trans-" + "lation" -> "translation"
            if (left.endsWith("-") && left.length >= 2 && left[left.length - 2].isLetter() && right[0].isLowerCase()) {
                return left.dropLast(1) + right
            }
            val lastChar = left.last().toString()
            val firstChar = right.first().toString()
            return if (CJK_OR_KANA_RE.containsMatchIn(lastChar) || CJK_OR_KANA_RE.containsMatchIn(firstChar)) {
                left + right
            } else {
                "$left $right"
            }
        }

        /**
         * Group raw OCR lines into clean visual paragraphs/bubbles that NEVER fuse separate
         * cards, columns, headings, or different-colored chat bubbles.
         */
        fun groupLinesIntoParagraphs(
            lines: List<RawOcrLine>,
            screenHeight: Int = 2400
        ): List<GroupedOcrParagraph> {
            if (lines.isEmpty()) return emptyList()

            // Pass 1: Merge horizontally adjacent fragments sitting on the SAME line
            val sortedY = lines.sortedWith(compareBy({ it.top }, { it.left }))
            val rowBuckets = mutableListOf<MutableList<RawOcrLine>>()
            for (ln in sortedY) {
                var placed = false
                for (bucket in rowBuckets.asReversed().take(5)) {
                    val bTop = bucket.minOf { it.top }
                    val bBot = bucket.maxOf { it.bottom }
                    val overlapY = min(bBot, ln.bottom) - max(bTop, ln.top)
                    val minH = max(1, min(bBot - bTop, ln.height))
                    val maxH = max(bBot - bTop, ln.height)
                    if (overlapY >= 0.50f * minH && maxH.toFloat() / minH <= 1.48f) {
                        bucket.add(ln)
                        placed = true
                        break
                    }
                }
                if (!placed) rowBuckets.add(mutableListOf(ln))
            }

            val rows = mutableListOf<RawOcrLine>()
            for (bucket in rowBuckets) {
                bucket.sortBy { it.left }
                val clusters = mutableListOf(mutableListOf(bucket.first()))
                for (ln in bucket.drop(1)) {
                    val prev = clusters.last().last()
                    val refH = max(12, max(prev.height, ln.height))
                    val gapX = ln.left - prev.right
                    val sameBg = colorDist(prev, ln) <= 42
                    if (gapX <= refH * 1.65f && gapX >= -refH * 0.6f && sameBg) {
                        clusters.last().add(ln)
                    } else {
                        clusters.add(mutableListOf(ln))
                    }
                }
                for (cl in clusters) {
                    var txt = ""
                    for (item in cl) {
                        txt = joinSmartText(txt, item.text)
                    }
                    rows.add(
                        RawOcrLine(
                            left = cl.minOf { it.left },
                            top = cl.minOf { it.top },
                            right = cl.maxOf { it.right },
                            bottom = cl.maxOf { it.bottom },
                            text = txt,
                            bgR = cl.first().bgR,
                            bgG = cl.first().bgG,
                            bgB = cl.first().bgB
                        )
                    )
                }
            }

            // Pass 2: Group vertically stacked rows belonging to the SAME paragraph / chat bubble
            val ordered = rows.sortedWith(compareBy({ it.top }, { it.left }))
            val groups = mutableListOf<MutableList<RawOcrLine>>()
            val maxParaH = max(240, (screenHeight * 0.36f).toInt())

            for (row in ordered) {
                var targetGroup: MutableList<RawOcrLine>? = null
                for (grp in groups.asReversed()) {
                    val last = grp.last()
                    val avgH = grp.map { it.height }.average().toFloat().coerceAtLeast(10f)
                    val vGap = row.top - last.bottom
                    if (vGap < -avgH * 0.35f || vGap > avgH * 0.72f) continue

                    // Prevent merging headings with body text (different font sizes)
                    val sizeRatio = max(avgH, row.height.toFloat()) / min(avgH, row.height.toFloat()).coerceAtLeast(1f)
                    if (sizeRatio > 1.36f) continue

                    // Prevent merging two different-colored cards/bubbles
                    if (colorDist(last, row) > 36) continue

                    // Prevent mega-blocks
                    val grpTop = grp.minOf { it.top }
                    if (row.bottom - grpTop > maxParaH) continue

                    // Horizontal alignment / overlap check (must belong to same column/bubble)
                    val grpLeft = grp.minOf { it.left }
                    val grpRight = grp.maxOf { it.right }
                    val overlapX = min(grpRight, row.right) - max(grpLeft, row.left)
                    val minW = max(1, min(grpRight - grpLeft, row.width))
                    val leftAligned = abs(row.left - grpLeft) <= avgH * 1.4f
                    val centerAligned = abs(((row.left + row.right) / 2) - ((grpLeft + grpRight) / 2)) <= avgH * 1.5f
                    if (overlapX >= minW * 0.42f || (overlapX > 0 && (leftAligned || centerAligned))) {
                        targetGroup = grp
                        break
                    }
                }
                if (targetGroup != null) {
                    targetGroup.add(row)
                } else {
                    groups.add(mutableListOf(row))
                }
            }

            return groups.map { grp ->
                var merged = ""
                for (r in grp) {
                    merged = joinSmartText(merged, r.text)
                }
                val avgLineH = grp.map { it.height }.average().toInt().coerceAtLeast(12)
                GroupedOcrParagraph(
                    left = grp.minOf { it.left },
                    top = grp.minOf { it.top },
                    right = grp.maxOf { it.right },
                    bottom = grp.maxOf { it.bottom },
                    text = merged.trim(),
                    avgLineHeight = avgLineH,
                    bgR = grp.first().bgR,
                    bgG = grp.first().bgG,
                    bgB = grp.first().bgB
                )
            }.sortedWith(compareBy({ it.top }, { it.left }))
        }

        fun isSolidBlackFrame(bitmap: Bitmap): Boolean {
            if (bitmap.isRecycled || bitmap.width <= 0 || bitmap.height <= 0) return true
            val stepX = max(1, bitmap.width / 32)
            val stepY = max(1, bitmap.height / 32)
            for (y in 0 until bitmap.height step stepY) {
                for (x in 0 until bitmap.width step stepX) {
                    val p = bitmap.getPixel(x, y)
                    val maxCh = max(Color.red(p), max(Color.green(p), Color.blue(p)))
                    if (maxCh > 5) return false
                }
            }
            return true
        }

        private fun sampleMedianBorderRgb(
            bitmap: Bitmap,
            left: Int,
            top: Int,
            right: Int,
            bottom: Int
        ): Triple<Int, Int, Int> {
            val x0 = max(0, left - 3)
            val y0 = max(0, top - 3)
            val x1 = min(bitmap.width - 1, right + 3)
            val y1 = min(bitmap.height - 1, bottom + 3)
            if (x1 <= x0 || y1 <= y0) return Triple(15, 23, 42)

            val rs = IntArray(48)
            val gs = IntArray(48)
            val bs = IntArray(48)
            var count = 0

            fun addPixel(px: Int, py: Int) {
                if (count >= rs.size) return
                val c = bitmap.getPixel(px, py)
                rs[count] = Color.red(c)
                gs[count] = Color.green(c)
                bs[count] = Color.blue(c)
                count++
            }

            val stepX = max(1, (x1 - x0) / 10)
            val stepY = max(1, (y1 - y0) / 6)
            var x = x0
            while (x <= x1 && count < 32) {
                addPixel(x, y0)
                addPixel(x, y1)
                x += stepX
            }
            var y = y0
            while (y <= y1 && count < 48) {
                addPixel(x0, y)
                addPixel(x1, y)
                y += stepY
            }
            if (count == 0) return Triple(15, 23, 42)

            rs.sort(0, count)
            gs.sort(0, count)
            bs.sort(0, count)
            val mid = count / 2
            return Triple(rs[mid], gs[mid], bs[mid])
        }

        private fun sampleColorsMedian(
            bitmap: Bitmap,
            rect: Rect,
            fallbackR: Int,
            fallbackG: Int,
            fallbackB: Int
        ): Pair<Int, Int> {
            val (r, g, b) = runCatching {
                sampleMedianBorderRgb(bitmap, rect.left, rect.top, rect.right, rect.bottom)
            }.getOrDefault(Triple(fallbackR, fallbackG, fallbackB))
            val luma = 0.299 * r + 0.587 * g + 0.114 * b
            // Nearly opaque (250) so source foreign characters NEVER bleed through underneath!
            val bg = Color.argb(250, r, g, b)
            val fg = if (luma > 142.0) Color.rgb(15, 23, 42) else Color.rgb(248, 250, 252)
            return bg to fg
        }
    }
}
