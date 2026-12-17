package com.ttamng97.snaptranslate.core

import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Rect
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.Text
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.TextRecognizer
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import com.google.mlkit.vision.text.japanese.JapaneseTextRecognizerOptions
import com.google.mlkit.vision.text.korean.KoreanTextRecognizerOptions
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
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
        val prepared = upscaleIfSmall(bitmap)
        val scaleX = bitmap.width.toFloat() / max(1, prepared.width)
        val scaleY = bitmap.height.toFloat() / max(1, prepared.height)
        try {
            return when (script) {
                "chinese" -> runRecognizer(chineseRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit ZH")
                "japanese" -> runRecognizer(japaneseRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit JA")
                "korean" -> runRecognizer(koreanRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit KO")
                "latin" -> runRecognizer(latinRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit Latin")
                else -> {
                    // Auto mode: Chinese recognizer handles BOTH Chinese & Latin/English cleanly,
                    // with Latin fallback for sharper European diacritics!
                    val primary = runRecognizer(latinRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit Auto")
                    if (primary.fullText.length >= 2) {
                        primary
                    } else {
                        val cjk = runRecognizer(chineseRecognizer, prepared, bitmap, scaleX, scaleY, "MLKit CJK")
                        if (cjk.fullText.isNotBlank()) cjk else primary
                    }
                }
            }
        } finally {
            if (prepared !== bitmap) {
                prepared.recycle()
            }
        }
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

    private fun upscaleIfSmall(src: Bitmap): Bitmap {
        val minDim = min(src.width, src.height)
        val scale = when {
            minDim < 50 -> 2.5f
            minDim < 110 -> 1.8f
            else -> 1f
        }
        if (scale <= 1f) return src
        return Bitmap.createScaledBitmap(
            src,
            (src.width * scale).toInt(),
            (src.height * scale).toInt(),
            true
        )
    }

    fun close() {
        runCatching { latinRecognizer.close() }
        runCatching { chineseRecognizer.close() }
        runCatching { japaneseRecognizer.close() }
        runCatching { koreanRecognizer.close() }
    }

    companion object {
        fun isSolidBlackFrame(bitmap: Bitmap): Boolean {
            val stepX = max(1, bitmap.width / 16)
            val stepY = max(1, bitmap.height / 16)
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
