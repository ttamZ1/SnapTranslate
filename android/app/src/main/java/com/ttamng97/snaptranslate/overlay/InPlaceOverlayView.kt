package com.ttamng97.snaptranslate.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import android.view.MotionEvent
import android.view.View
import kotlin.math.max
import kotlin.math.min

data class InPlaceTranslatedBlock(
    val screenRect: Rect,
    val translatedText: String,
    val bgColor: Int,
    val fgColor: Int
)

/**
 * Full-screen transparent overlay painting color-matched translated pills directly over source text.
 * Tap anywhere to dismiss cleanly.
 */
class InPlaceOverlayView(
    context: Context,
    private val blocks: List<InPlaceTranslatedBlock>,
    private val onDismiss: () -> Unit
) : View(context) {

    private val density = resources.displayMetrics.density

    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(130, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 1.2f * density
    }
    private val pillBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }
    private val hintBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(232, 15, 23, 42)
        style = Paint.Style.FILL
    }
    private val hintTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(125, 211, 252)
        textSize = 12.5f * density
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_UP) {
            onDismiss()
            return true
        }
        return true
    }

    override fun onDraw(canvas: Canvas) {
        val padX = 7f * density
        val padY = 4f * density
        val corner = 8f * density

        for (blk in blocks) {
            val boxW = max(68f * density, blk.screenRect.width() + padX * 2)
            val maxW = min(width - 16f * density, max(boxW, 130f * density))
            val availTextW = max(40, (maxW - padX * 2).toInt())

            val tp = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
                color = blk.fgColor
                isFakeBoldText = true
            }
            val layout = buildBestFitLayout(blk.translatedText, tp, availTextW, blk.screenRect.height())
            val drawW = max(boxW, min(maxW, (0 until layout.lineCount).maxOfOrNull { layout.getLineWidth(it) }?.plus(padX * 2) ?: boxW))
            val drawH = max(blk.screenRect.height().toFloat() + padY * 2, layout.height + padY * 2)

            val left = (blk.screenRect.left - padX).coerceIn(6f * density, width - drawW - 6f * density)
            val top = (blk.screenRect.top - padY).coerceIn(6f * density, height - drawH - 6f * density)
            val rect = RectF(left, top, left + drawW, top + drawH)

            pillBgPaint.color = blk.bgColor
            canvas.drawRoundRect(rect, corner, corner, pillBgPaint)
            canvas.drawRoundRect(rect, corner, corner, borderPaint)

            canvas.save()
            canvas.translate(left + padX, top + (drawH - layout.height) / 2f)
            layout.draw(canvas)
            canvas.restore()
        }

        // Compact dismiss hint at top
        val hint = "✦ Dịch đè tại chỗ · Chạm màn hình để đóng"
        val hw = hintTextPaint.measureText(hint) + 30f * density
        val hh = 34f * density
        val hx = (width - hw) / 2f
        val hy = 46f * density
        val hRect = RectF(hx, hy, hx + hw, hy + hh)
        canvas.drawRoundRect(hRect, hh / 2f, hh / 2f, hintBgPaint)
        canvas.drawRoundRect(hRect, hh / 2f, hh / 2f, borderPaint)
        canvas.drawText(hint, hRect.centerX(), hRect.centerY() + 4f * density, hintTextPaint)
    }

    private fun buildBestFitLayout(
        text: String,
        paint: TextPaint,
        widthPx: Int,
        targetHeightPx: Int
    ): StaticLayout {
        val maxSp = max(11f, min(19f, targetHeightPx / density * 0.62f))
        var sp = maxSp
        var lastLayout: StaticLayout? = null
        while (sp >= 9.5f) {
            paint.textSize = sp * density
            val sl = StaticLayout.Builder.obtain(text, 0, text.length, paint, widthPx)
                .setAlignment(Layout.Alignment.ALIGN_NORMAL)
                .setLineSpacing(2f, 1.05f)
                .build()
            lastLayout = sl
            if (sl.height <= targetHeightPx + 14f * density) {
                return sl
            }
            sp -= 1.2f
        }
        return lastLayout!!
    }
}
