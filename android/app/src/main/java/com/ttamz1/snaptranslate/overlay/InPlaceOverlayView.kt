package com.ttamz1.snaptranslate.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import android.text.TextUtils
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import kotlin.math.max
import kotlin.math.min

data class InPlaceTranslatedBlock(
    val screenRect: Rect,
    val translatedText: String,
    val bgColor: Int,
    val fgColor: Int,
    val originalText: String = "",
    val avgLineHeight: Int = screenRect.height()
)

/** Pure geometric rect descriptor for unit-testing zero-overlap budgets without Android UI. */
data class OverlayBoxSpec(
    val left: Float,
    val top: Float,
    val right: Float,
    val bottom: Float
) {
    val width: Float get() = max(1f, right - left)
    val height: Float get() = max(1f, bottom - top)
}

data class OverlayBudget(
    val left: Float,
    val top: Float,
    val maxWidth: Float,
    val maxHeight: Float,
    val origWidth: Float,
    val origHeight: Float
)

/**
 * Full-screen transparent overlay painting crisp, color-matched, strictly non-overlapping
 * translated pills directly over source text on Android.
 *
 * Key upgrades:
 * - Subtracts exact `getLocationOnScreen` offset so notch/status-bar insets never shift pills onto lower paragraphs.
 * - Neighbor-aware width & height budgets prevent any pill from colliding with adjacent columns or paragraphs below.
 * - Adaptive font auto-fit + graceful ellipsis with tap-to-read full card for unusually dense blocks.
 * - Compact floating top bar (Close / Copy All / Region Crop) + Back key & tap-anywhere dismiss.
 */
class InPlaceOverlayView(
    context: Context,
    private val blocks: List<InPlaceTranslatedBlock>,
    private val statusText: String,
    private val cropLabel: String = "✂",
    private val copyLabel: String = "📋",
    private val closeLabel: String = "✕",
    private val onCopyAll: () -> Unit = {},
    private val onSwitchToRegion: () -> Unit = {},
    private val onInspectBlock: (InPlaceTranslatedBlock) -> Unit = {},
    private val onDismiss: () -> Unit
) : View(context) {

    private val density = resources.displayMetrics.density
    private val sortedBlocks = blocks.sortedWith(compareBy({ it.screenRect.top }, { it.screenRect.left }))

    private data class PlacedPill(
        val block: InPlaceTranslatedBlock,
        val rect: RectF,
        val layout: StaticLayout,
        val textOffsetY: Float,
        val truncated: Boolean
    )

    private var cachedWidth = -1
    private var cachedHeight = -1
    private var cachedLocX = Int.MIN_VALUE
    private var cachedLocY = Int.MIN_VALUE
    private var placedPills: List<PlacedPill> = emptyList()

    private val barRect = RectF()
    private val btnCropRect = RectF()
    private val btnCopyRect = RectF()
    private val btnCloseRect = RectF()

    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(72, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 0.9f * density
    }
    private val truncBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(175, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 1.25f * density
    }
    private val pillBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }
    private val barBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(238, 15, 23, 42)
        style = Paint.Style.FILL
    }
    private val barStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(160, 56, 189, 248)
        style = Paint.Style.STROKE
        strokeWidth = 1.2f * density
    }
    private val btnBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(220, 30, 41, 59)
        style = Paint.Style.FILL
    }
    private val closeBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(220, 14, 165, 233)
        style = Paint.Style.FILL
    }
    private val barTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(226, 232, 240)
        textSize = 11.8f * density
        textAlign = Paint.Align.LEFT
        isFakeBoldText = true
    }
    private val btnTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(224, 242, 254)
        textSize = 12f * density
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }
    private val closeTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.rgb(8, 47, 73)
        textSize = 12.5f * density
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }

    init {
        isFocusable = true
        isFocusableInTouchMode = true
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.keyCode == KeyEvent.KEYCODE_BACK && event.action == KeyEvent.ACTION_UP) {
            onDismiss()
            return true
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_UP) {
            val x = event.x
            val y = event.y

            if (btnCloseRect.contains(x, y)) {
                onDismiss()
                return true
            }
            if (btnCopyRect.contains(x, y)) {
                onCopyAll()
                return true
            }
            if (btnCropRect.contains(x, y)) {
                onSwitchToRegion()
                return true
            }
            if (barRect.contains(x, y)) {
                return true
            }

            // Tap on a truncated pill -> expand to read full text in detail card
            val hitTruncated = placedPills.firstOrNull { it.truncated && it.rect.contains(x, y) }
            if (hitTruncated != null) {
                onInspectBlock(hitTruncated.block)
                return true
            }

            onDismiss()
            return true
        }
        return true
    }

    private fun ensureLayoutComputed() {
        val loc = IntArray(2)
        getLocationOnScreen(loc)
        val locX = loc[0]
        val locY = loc[1]
        if (width <= 0 || height <= 0) return
        if (width == cachedWidth && height == cachedHeight && locX == cachedLocX && locY == cachedLocY && placedPills.isNotEmpty()) {
            return
        }
        cachedWidth = width
        cachedHeight = height
        cachedLocX = locX
        cachedLocY = locY

        val padX = 5f * density
        val padY = 2.5f * density
        val gapX = 5f * density
        val gapY = 3.5f * density
        val edgeMargin = 4f * density
        val topSafe = max(edgeMargin, 34f * density - locY)
        val bottomSafe = height - 12f * density

        // Convert screen coordinates -> view-local coordinates (eliminating status-bar/cutout drift!)
        val specs = sortedBlocks.map { blk ->
            OverlayBoxSpec(
                left = (blk.screenRect.left - locX).toFloat(),
                top = (blk.screenRect.top - locY).toFloat(),
                right = (blk.screenRect.right - locX).toFloat(),
                bottom = (blk.screenRect.bottom - locY).toFloat()
            )
        }

        val budgets = computeBlockBudgets(
            specs = specs,
            viewW = width.toFloat(),
            viewH = bottomSafe,
            margin = edgeMargin,
            gapX = gapX,
            gapY = gapY,
            maxRightExpandPx = 72f * density
        )

        val placed = mutableListOf<PlacedPill>()
        val placedRects = mutableListOf<RectF>()

        for (i in sortedBlocks.indices) {
            val blk = sortedBlocks[i]
            val budget = budgets[i]
            val minLineH = 14f * density

            // Respect already-placed pills above that horizontally overlap this block
            var boxLeft = (budget.left - padX).coerceAtLeast(edgeMargin)
            val maxAllowedW = min(width - edgeMargin - boxLeft, budget.maxWidth + padX * 2f)
            if (maxAllowedW < 22f * density) continue

            var boxTop = max(topSafe, budget.top - padY)
            for (prev in placedRects) {
                val hOverlap = min(prev.right, boxLeft + maxAllowedW) - max(prev.left, boxLeft)
                if (hOverlap > 4f * density && prev.bottom + gapY > boxTop && prev.top < boxTop + budget.origHeight) {
                    boxTop = max(boxTop, prev.bottom + gapY)
                }
            }

            // Hard bottom ceiling stops strictly above the next paragraph below!
            val hardBottom = min(bottomSafe, budget.top + budget.maxHeight)
            val availH = hardBottom - boxTop
            if (availH < minLineH) continue

            val origBoxW = min(maxAllowedW, max(26f * density, budget.origWidth + padX * 2f))
            val isHeading = blk.avgLineHeight >= 22f * density && blk.translatedText.length <= 42
            val tp = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
                color = blk.fgColor
                isFakeBoldText = isHeading
            }

            val fitResult = buildBestFitLayout(
                text = blk.translatedText,
                paint = tp,
                origTextW = max(18, (origBoxW - padX * 2f).toInt()),
                maxTextW = max(18, (maxAllowedW - padX * 2f).toInt()),
                origH = max(minLineH, budget.origHeight + padY * 2f),
                maxH = availH,
                padY = padY,
                sourceLineHeightPx = blk.avgLineHeight.toFloat()
            )

            val sl = fitResult.layout
            val maxLineW = (0 until sl.lineCount).maxOfOrNull { sl.getLineWidth(it) } ?: 0f
            val neededW = maxLineW + padX * 2f + 2f * density
            val drawW = min(maxAllowedW, max(origBoxW, neededW))
            val drawH = min(availH, max(min(availH, budget.origHeight + padY * 2f), sl.height + padY * 2f))

            if (boxLeft + drawW > width - edgeMargin) {
                boxLeft = max(edgeMargin, width - edgeMargin - drawW)
            }
            val rect = RectF(boxLeft, boxTop, boxLeft + drawW, boxTop + drawH)
            val textOffsetY = max(padY * 0.5f, (drawH - sl.height) / 2f)

            placedRects.add(rect)
            placed.add(PlacedPill(blk, rect, sl, textOffsetY, fitResult.truncated))
        }

        placedPills = placed
        layoutTopActionBar(locY)
    }

    private fun layoutTopActionBar(locY: Int) {
        val barH = 36f * density
        val btnH = 26f * density
        val pad = 10f * density
        val gap = 6f * density

        val cropW = max(38f * density, btnTextPaint.measureText(cropLabel) + 16f * density)
        val copyW = max(34f * density, btnTextPaint.measureText(copyLabel) + 14f * density)
        val closeW = max(34f * density, closeTextPaint.measureText(closeLabel) + 16f * density)
        val labelW = min(width * 0.48f, barTextPaint.measureText(statusText))

        val totalW = min(width - 16f * density, pad + labelW + gap * 3f + cropW + copyW + closeW + pad)
        val bx = (width - totalW) / 2f
        val by = max(8f * density, 38f * density - locY)

        barRect.set(bx, by, bx + totalW, by + barH)
        val btnTop = by + (barH - btnH) / 2f

        var rx = barRect.right - pad
        btnCloseRect.set(rx - closeW, btnTop, rx, btnTop + btnH)
        rx = btnCloseRect.left - gap
        btnCopyRect.set(rx - copyW, btnTop, rx, btnTop + btnH)
        rx = btnCopyRect.left - gap
        btnCropRect.set(rx - cropW, btnTop, rx, btnTop + btnH)
    }

    override fun onDraw(canvas: Canvas) {
        ensureLayoutComputed()

        val padX = 5f * density
        val corner = 6f * density

        for (item in placedPills) {
            pillBgPaint.color = item.block.bgColor
            canvas.drawRoundRect(item.rect, corner, corner, pillBgPaint)
            canvas.drawRoundRect(
                item.rect,
                corner,
                corner,
                if (item.truncated) truncBorderPaint else borderPaint
            )

            canvas.save()
            canvas.clipRect(item.rect)
            canvas.translate(item.rect.left + padX, item.rect.top + item.textOffsetY)
            item.layout.draw(canvas)
            canvas.restore()
        }

        // Compact floating action bar at top (Close / Copy / Region Crop)
        if (!barRect.isEmpty) {
            val r = barRect.height() / 2f
            canvas.drawRoundRect(barRect, r, r, barBgPaint)
            canvas.drawRoundRect(barRect, r, r, barStrokePaint)

            val textY = barRect.centerY() + 4f * density
            val availLabelW = max(20f, btnCropRect.left - barRect.left - 16f * density)
            val ellipsizedStatus = TextUtils.ellipsize(statusText, TextPaint(barTextPaint), availLabelW, TextUtils.TruncateAt.END).toString()
            canvas.drawText(ellipsizedStatus, barRect.left + 12f * density, textY, barTextPaint)

            val btnR = btnCropRect.height() / 2f
            canvas.drawRoundRect(btnCropRect, btnR, btnR, btnBgPaint)
            canvas.drawText(cropLabel, btnCropRect.centerX(), btnCropRect.centerY() + 4f * density, btnTextPaint)

            canvas.drawRoundRect(btnCopyRect, btnR, btnR, btnBgPaint)
            canvas.drawText(copyLabel, btnCopyRect.centerX(), btnCopyRect.centerY() + 4f * density, btnTextPaint)

            canvas.drawRoundRect(btnCloseRect, btnR, btnR, closeBgPaint)
            canvas.drawText(closeLabel, btnCloseRect.centerX(), btnCloseRect.centerY() + 4.2f * density, closeTextPaint)
        }
    }

    private data class FitLayoutResult(
        val layout: StaticLayout,
        val truncated: Boolean
    )

    private fun buildBestFitLayout(
        text: String,
        paint: TextPaint,
        origTextW: Int,
        maxTextW: Int,
        origH: Float,
        maxH: Float,
        padY: Float,
        sourceLineHeightPx: Float
    ): FitLayoutResult {
        val targetInnerOrig = max(12f * density, origH - padY * 2f)
        val targetInnerMax = max(12f * density, maxH - padY * 2f)
        val estimatedSp = (sourceLineHeightPx / density * 0.72f).coerceIn(10.5f, 16.5f)
        val minSp = 8.0f

        fun makeLayout(sp: Float, widthPx: Int, maxLines: Int = Int.MAX_VALUE): StaticLayout {
            paint.textSize = sp * density
            val b = StaticLayout.Builder.obtain(text, 0, text.length, paint, max(16, widthPx))
                .setAlignment(Layout.Alignment.ALIGN_NORMAL)
                .setLineSpacing(0.5f * density, 1.02f)
                .setIncludePad(false)
            if (maxLines < Int.MAX_VALUE) {
                b.setMaxLines(max(1, maxLines))
                b.setEllipsize(TextUtils.TruncateAt.END)
            }
            return b.build()
        }

        // Pass 1: Try fitting cleanly inside the original box width & height
        var sp = estimatedSp
        while (sp >= 9.5f) {
            val sl = makeLayout(sp, origTextW)
            if (sl.height <= targetInnerOrig + 2f * density) {
                return FitLayoutResult(sl, truncated = false)
            }
            sp -= 0.8f
        }

        // Pass 2: Allow expanding cleanly into empty right/bottom space up to neighbor budget
        sp = estimatedSp
        var bestLayout: StaticLayout? = null
        while (sp >= minSp) {
            val sl = makeLayout(sp, maxTextW)
            bestLayout = sl
            if (sl.height <= targetInnerMax) {
                return FitLayoutResult(sl, truncated = false)
            }
            sp -= 0.7f
        }

        // Pass 3: Strictly clamp to maxLines inside neighbor budget with clean ellipsis (NEVER overlaps next paragraph!)
        val fallback = bestLayout ?: makeLayout(minSp, maxTextW)
        val singleLineH = max(10f * density, fallback.height.toFloat() / max(1, fallback.lineCount))
        val maxLines = max(1, (targetInnerMax / singleLineH).toInt())
        return FitLayoutResult(makeLayout(minSp, maxTextW, maxLines = maxLines), truncated = true)
    }

    companion object {
        /**
         * Compute strict neighbor-aware max width & height budgets for every block so translated
         * pills can expand gently into empty margin space without EVER colliding with another block.
         */
        fun computeBlockBudgets(
            specs: List<OverlayBoxSpec>,
            viewW: Float,
            viewH: Float,
            margin: Float = 8f,
            gapX: Float = 10f,
            gapY: Float = 8f,
            maxRightExpandPx: Float = 160f
        ): List<OverlayBudget> {
            return specs.mapIndexed { i, cur ->
                val curLeft = cur.left.coerceIn(margin, max(margin, viewW - margin - 20f))
                val curTop = cur.top.coerceIn(margin, max(margin, viewH - margin - 16f))

                // 1. Find nearest neighbor to the right on overlapping rows
                var rightLimit = viewW - margin
                for (j in specs.indices) {
                    if (j == i) continue
                    val other = specs[j]
                    val vOverlap = min(cur.bottom, other.bottom) - max(cur.top, other.top)
                    if (vOverlap > 4f && other.left >= cur.right - 8f) {
                        rightLimit = min(rightLimit, other.left - gapX)
                    }
                }
                val desiredMaxW = min(
                    rightLimit - curLeft,
                    max(cur.width, min(cur.width * 1.45f, cur.width + maxRightExpandPx))
                ).coerceAtLeast(min(cur.width, max(20f, rightLimit - curLeft)))

                // 2. Find nearest neighbor below that horizontally overlaps [curLeft, curLeft + desiredMaxW]
                var bottomLimit = viewH - margin
                val curRightExpanded = curLeft + desiredMaxW
                for (j in specs.indices) {
                    if (j == i) continue
                    val other = specs[j]
                    if (other.top < cur.top + max(6f, cur.height * 0.35f)) continue
                    val hOverlap = min(curRightExpanded, other.right) - max(curLeft, other.left)
                    if (hOverlap > 4f) {
                        bottomLimit = min(bottomLimit, other.top - gapY)
                    }
                }

                // Cap vertical growth cleanly so a single short block never stretches huge into blank page space
                val naturalCap = max(cur.height * 2.2f, cur.height + 72f)
                val maxH = min(naturalCap, max(cur.height * 0.85f, bottomLimit - curTop))
                    .coerceAtMost(max(18f, bottomLimit - curTop))
                    .coerceAtLeast(18f)

                OverlayBudget(
                    left = curLeft,
                    top = curTop,
                    maxWidth = max(20f, desiredMaxW),
                    maxHeight = maxH,
                    origWidth = cur.width,
                    origHeight = cur.height
                )
            }
        }
    }
}
