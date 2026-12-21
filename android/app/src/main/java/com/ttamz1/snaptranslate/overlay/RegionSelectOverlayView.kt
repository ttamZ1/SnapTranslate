package com.ttamz1.snaptranslate.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.Rect
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * Smooth translucent full-screen region selector with crystal-clear punched-out cutout.
 */
class RegionSelectOverlayView(
    context: Context,
    private val hintText: String,
    private val onRegionSelected: (Rect) -> Unit,
    private val onCancelled: () -> Unit
) : View(context) {

    private var dragging = false
    private var startX = 0f
    private var startY = 0f
    private var curX = 0f
    private var curY = 0f
    private var startRawX = 0f
    private var startRawY = 0f
    private var curRawX = 0f
    private var curRawY = 0f

    private val density = resources.displayMetrics.density

    private val dimPaint = Paint().apply {
        color = Color.argb(115, 9, 13, 24)
        style = Paint.Style.FILL
    }
    private val clearPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        xfermode = PorterDuffXfermode(PorterDuff.Mode.CLEAR)
    }
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(75, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 6f * density
    }
    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 2f * density
    }
    private val cornerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(224, 242, 254)
        style = Paint.Style.STROKE
        strokeWidth = 3f * density
        strokeCap = Paint.Cap.ROUND
    }
    private val pillBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(228, 15, 23, 42)
        style = Paint.Style.FILL
    }
    private val pillStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(145, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 1.2f * density
    }
    private val hudTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(226, 232, 240)
        textSize = 13f * density
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }
    private val badgeTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(125, 211, 252)
        textSize = 11.5f * density
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }

    init {
        // Software layer guarantees PorterDuff.Mode.CLEAR cuts out transparently on all Android GPUs
        setLayerType(LAYER_TYPE_SOFTWARE, null)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                dragging = true
                startX = event.x
                startY = event.y
                curX = event.x
                curY = event.y
                startRawX = event.rawX
                startRawY = event.rawY
                curRawX = event.rawX
                curRawY = event.rawY
                invalidate()
                return true
            }

            MotionEvent.ACTION_MOVE -> {
                if (dragging) {
                    curX = event.x
                    curY = event.y
                    curRawX = event.rawX
                    curRawY = event.rawY
                    invalidate()
                }
                return true
            }

            MotionEvent.ACTION_UP -> {
                if (!dragging) return true
                dragging = false
                curX = event.x
                curY = event.y
                curRawX = event.rawX
                curRawY = event.rawY

                // Use exact view-on-screen offset so notch/status-bar coordinates align 1:1 with VirtualDisplay
                val loc = IntArray(2)
                getLocationOnScreen(loc)
                val sx0 = loc[0] + min(startX, curX).toInt()
                val sy0 = loc[1] + min(startY, curY).toInt()
                val sx1 = loc[0] + max(startX, curX).toInt()
                val sy1 = loc[1] + max(startY, curY).toInt()

                val minSize = (20 * density).toInt()
                if (sx1 - sx0 >= minSize && sy1 - sy0 >= minSize) {
                    onRegionSelected(Rect(sx0, sy0, sx1, sy1))
                } else {
                    onCancelled()
                }
                return true
            }

            MotionEvent.ACTION_CANCEL -> {
                dragging = false
                onCancelled()
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun onDraw(canvas: Canvas) {
        val layer = canvas.saveLayer(0f, 0f, width.toFloat(), height.toFloat(), null)
        canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), dimPaint)

        val sel = if (dragging) {
            RectF(
                min(startX, curX),
                min(startY, curY),
                max(startX, curX),
                max(startY, curY)
            )
        } else null

        if (sel != null && sel.width() > 4f && sel.height() > 4f) {
            val radius = 8f * density
            canvas.drawRoundRect(sel, radius, radius, clearPaint)
            canvas.drawRoundRect(sel, radius, radius, glowPaint)
            canvas.drawRoundRect(sel, radius, radius, borderPaint)

            // Crisp corner brackets
            val cLen = min(16f * density, max(8f * density, min(sel.width(), sel.height()) / 3f))
            canvas.drawLine(sel.left, sel.top, sel.left + cLen, sel.top, cornerPaint)
            canvas.drawLine(sel.left, sel.top, sel.left, sel.top + cLen, cornerPaint)
            canvas.drawLine(sel.right, sel.top, sel.right - cLen, sel.top, cornerPaint)
            canvas.drawLine(sel.right, sel.top, sel.right, sel.top + cLen, cornerPaint)
            canvas.drawLine(sel.left, sel.bottom, sel.left + cLen, sel.bottom, cornerPaint)
            canvas.drawLine(sel.left, sel.bottom, sel.left, sel.bottom - cLen, cornerPaint)
            canvas.drawLine(sel.right, sel.bottom, sel.right - cLen, sel.bottom, cornerPaint)
            canvas.drawLine(sel.right, sel.bottom, sel.right, sel.bottom - cLen, cornerPaint)

            // Pixel dimension badge
            val pw = abs(curRawX - startRawX).toInt()
            val ph = abs(curRawY - startRawY).toInt()
            val badge = "$pw × $ph"
            val bw = badgeTextPaint.measureText(badge) + 18f * density
            val bh = 24f * density
            val bx = sel.left.coerceIn(8f * density, width - bw - 8f * density)
            val by = if (sel.top - bh - 10f * density > 90f * density) {
                sel.top - bh - 10f * density
            } else {
                sel.bottom + 10f * density
            }
            val bRect = RectF(bx, by, bx + bw, by + bh)
            canvas.drawRoundRect(bRect, 7f * density, 7f * density, pillBgPaint)
            canvas.drawRoundRect(bRect, 7f * density, 7f * density, pillStrokePaint)
            canvas.drawText(badge, bRect.centerX(), bRect.centerY() + 4f * density, badgeTextPaint)
        }

        canvas.restoreToCount(layer)

        // Top HUD hint pill
        val hint = hintText
        val pillW = hudTextPaint.measureText(hint) + 34f * density
        val pillH = 38f * density
        val px = (width - pillW) / 2f
        val py = 46f * density
        val pillRect = RectF(px, py, px + pillW, py + pillH)
        canvas.drawRoundRect(pillRect, pillH / 2f, pillH / 2f, pillBgPaint)
        canvas.drawRoundRect(pillRect, pillH / 2f, pillH / 2f, pillStrokePaint)
        canvas.drawText(hint, pillRect.centerX(), pillRect.centerY() + 4.5f * density, hudTextPaint)
    }
}
