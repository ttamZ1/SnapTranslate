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
import kotlin.math.max
import kotlin.math.min

data class DetectedBlock(
    val rect: Rect,
    val text: String,
    val bgColor: Int,
    val fgColor: Int
)

data class OcrOutput(
    val fullText: String,
    val engineLabel: String,
    val blocks: List<DetectedBlock>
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

    suspend fun recognize(bitmap: Bitmap, script: String): OcrOutput {
        val primary = recognizePass(bitmap, script, invertDark = false)
        if (primary.fullText.isNotBlank()) return primary

        // Dark-mode retry: invert + boost contrast if normal pass found no text on dark UI/subtitles
        val retry = recognizePass(bitmap, script, invertDark = true)
        return if (retry.fullText.isNotBlank()) retry else primary
    }

    private suspend fun recognizePass(
        bitmap: Bitmap,
        script: String,
        invertDark: Boolean
    ): OcrOutput {
        val prepared = prepareBitmap(bitmap, invertDark)
        val scaleX = bitmap.width.toFloat() / max(1, prepared.width)
        val scaleY = bitmap.height.toFloat() / max(1, prepared.height)
        try {
            return when (script) {
                "chinese" -> runRecognizer(chineseRecognizer, prepared, bitmap, scaleX, scaleY, "ZH")
                "japanese" -> runRecognizer(japaneseRecognizer, prepared, bitmap, scaleX, scaleY, "JA")
                "korean" -> runRecognizer(koreanRecognizer, prepared, bitmap, scaleX, scaleY, "KO")
                "latin" -> runRecognizer(latinRecognizer, prepared, bitmap, scaleX, scaleY, "Latin")
                else -> recognizeAutoMultiScript(prepared, bitmap, scaleX, scaleY)
            }
        } finally {
            if (prepared !== bitmap && !prepared.isRecycled) {
                prepared.recycle()
            }
        }
    }

    /**
     * Truly smart Auto OCR: runs Latin + Chinese in parallel so timestamps/numbers like "8:47"
     * never hijack Chinese/Japanese/Korean text! Probes Japanese Kana or Korean Hangul when needed.
     */
    private suspend fun recognizeAutoMultiScript(
        prepared: Bitmap,
        origBitmap: Bitmap,
        scaleX: Float,
        scaleY: Float
    ): OcrOutput = coroutineScope {
        val latinDeferred = async {
            runRecognizer(latinRecognizer, prepared, origBitmap, scaleX, scaleY, "Auto")
        }
        val zhDeferred = async {
            runRecognizer(chineseRecognizer, prepared, origBitmap, scaleX, scaleY, "CJK")
        }
        val latin = latinDeferred.await()
        val zh = zhDeferred.await()

        val zhCjkCount = CJK_IDEOGRAPH_RE.findAll(zh.fullText).count()
        if (zhCjkCount >= 1) {
            // Check quickly if it's actually Japanese (contains Hiragana/Katakana)
            val ja = runRecognizer(japaneseRecognizer, prepared, origBitmap, scaleX, scaleY, "JA")
            val jaKanaCount = KANA_RE.findAll(ja.fullText).count()
            if (jaKanaCount >= 1) return@coroutineScope ja
            return@coroutineScope zh
        }

        // If Latin looks weak/short/garbled, also probe Korean & Japanese Kana
        val latinAlphaCount = LATIN_LETTER_RE.findAll(latin.fullText).count()
        if (latinAlphaCount < 4) {
            val koDeferred = async {
                runRecognizer(koreanRecognizer, prepared, origBitmap, scaleX, scaleY, "KO")
            }
            val jaDeferred = async {
                runRecognizer(japaneseRecognizer, prepared, origBitmap, scaleX, scaleY, "JA")
            }
            val ko = koDeferred.await()
            val ja = jaDeferred.await()
            if (HANGUL_RE.containsMatchIn(ko.fullText)) return@coroutineScope ko
            if (KANA_RE.containsMatchIn(ja.fullText)) return@coroutineScope ja
        }

        if (latin.fullText.isNotBlank()) latin else zh
    }

    private suspend fun runRecognizer(
        recognizer: TextRecognizer,
        prepared: Bitmap,
        origBitmap: Bitmap,
        scaleX: Float,
        scaleY: Float,
        label: String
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

        val blocks = visionText.textBlocks.mapNotNull { blk ->
            val txt = blk.text.replace("\n", " ").replace(Regex("\\s+"), " ").trim()
            val box = blk.boundingBox ?: return@mapNotNull null
            if (txt.isEmpty()) return@mapNotNull null
            val mapped = Rect(
                max(0, (box.left * scaleX).toInt()),
                max(0, (box.top * scaleY).toInt()),
                min(origBitmap.width, (box.right * scaleX).toInt()),
                min(origBitmap.height, (box.bottom * scaleY).toInt())
            )
            val (bg, fg) = sampleColors(origBitmap, mapped)
            DetectedBlock(mapped, txt, bg, fg)
        }.sortedWith(compareBy({ it.rect.top }, { it.rect.left }))

        val joined = blocks.joinToString("\n") { it.text }.ifBlank { visionText.text.trim() }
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
        private val LATIN_LETTER_RE = Regex("[A-Za-zÀ-ỹ]")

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

        private fun sampleColors(bitmap: Bitmap, rect: Rect): Pair<Int, Int> {
            val x0 = max(0, rect.left - 2)
            val y0 = max(0, rect.top - 2)
            val x1 = min(bitmap.width - 1, rect.right + 2)
            val y1 = min(bitmap.height - 1, rect.bottom + 2)
            if (x1 <= x0 || y1 <= y0) {
                return Color.argb(240, 15, 23, 42) to Color.rgb(248, 250, 252)
            }

            var rSum = 0L
            var gSum = 0L
            var bSum = 0L
            var count = 0
            val stepX = max(1, (x1 - x0) / 10)
            val stepY = max(1, (y1 - y0) / 10)

            for (x in x0..x1 step stepX) {
                for (y in listOf(y0, y1)) {
                    val c = bitmap.getPixel(x, y)
                    rSum += Color.red(c)
                    gSum += Color.green(c)
                    bSum += Color.blue(c)
                    count++
                }
            }
            for (y in y0..y1 step stepY) {
                for (x in listOf(x0, x1)) {
                    val c = bitmap.getPixel(x, y)
                    rSum += Color.red(c)
                    gSum += Color.green(c)
                    bSum += Color.blue(c)
                    count++
                }
            }
            if (count == 0) {
                return Color.argb(240, 15, 23, 42) to Color.rgb(248, 250, 252)
            }
            val r = (rSum / count).toInt()
            val g = (gSum / count).toInt()
            val b = (bSum / count).toInt()
            val luma = 0.299 * r + 0.587 * g + 0.114 * b
            val bg = Color.argb(242, r, g, b)
            val fg = if (luma > 142.0) Color.rgb(15, 23, 42) else Color.rgb(248, 250, 252)
            return bg to fg
        }
    }
}
