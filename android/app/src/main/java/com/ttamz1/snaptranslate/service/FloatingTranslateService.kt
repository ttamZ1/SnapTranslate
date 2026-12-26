package com.ttamz1.snaptranslate.service

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.util.DisplayMetrics
import android.view.ContextThemeWrapper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import android.widget.Toast
import androidx.core.app.NotificationCompat
import com.ttamz1.snaptranslate.R
import com.ttamz1.snaptranslate.core.CurrencyConverter
import com.ttamz1.snaptranslate.core.OcrProcessor
import com.ttamz1.snaptranslate.core.ScreenRegionCapturer
import com.ttamz1.snaptranslate.core.TranslationClient
import com.ttamz1.snaptranslate.model.AppPrefs
import com.ttamz1.snaptranslate.model.UiStrings
import com.ttamz1.snaptranslate.overlay.InPlaceOverlayView
import com.ttamz1.snaptranslate.overlay.InPlaceTranslatedBlock
import com.ttamz1.snaptranslate.overlay.RegionSelectOverlayView
import com.ttamz1.snaptranslate.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale
import kotlin.math.abs
import kotlin.math.min

class FloatingTranslateService : Service() {

    private lateinit var wm: WindowManager
    private lateinit var prefs: AppPrefs
    private val ocr = OcrProcessor()
    private val translator = TranslationClient()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val mainHandler = Handler(Looper.getMainLooper())

    private var capturer: ScreenRegionCapturer? = null
    private var bubbleView: View? = null
    private var bubbleParams: WindowManager.LayoutParams? = null
    private var selectOverlay: View? = null
    private var resultCardView: View? = null
    private var inPlaceOverlay: View? = null
    private var loadingPillView: View? = null
    private var tts: TextToSpeech? = null

    private var lastInPlaceBlocks: List<InPlaceTranslatedBlock> = emptyList()
    private var lastOverlayStatus: String = ""
    private var preOverlaySnapshot: Bitmap? = null
    private var selectingBusy = false
    private val dimBubbleRunnable = Runnable {
        bubbleView?.animate()?.alpha(0.46f)?.setDuration(250)?.start()
    }

    override fun onCreate() {
        super.onCreate()
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        prefs = AppPrefs(this)
        CurrencyConverter.refreshAsyncIfStale()
        tts = TextToSpeech(this) { /* ready */ }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopSelf()
                return START_NOT_STICKY
            }

            ACTION_START -> {
                val resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED)
                val data: Intent? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(EXTRA_RESULT_DATA)
                }

                if (resultCode != Activity.RESULT_OK || data == null) {
                    stopSelf()
                    return START_NOT_STICKY
                }

                // Mandatory on Android 14+: enter foreground with mediaProjection type BEFORE getMediaProjection
                try {
                    startForegroundCompat()

                    val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                    val projection = mpm.getMediaProjection(resultCode, data)
                    if (projection == null) {
                        Toast.makeText(this, "Không lấy được quyền đọc màn hình.", Toast.LENGTH_SHORT).show()
                        stopSelf()
                        return START_NOT_STICKY
                    }

                    capturer?.release()
                    capturer = ScreenRegionCapturer(this, projection) {
                        mainHandler.post {
                            Toast.makeText(
                                this@FloatingTranslateService,
                                "Quyền đọc màn hình đã dừng. Hãy bật lại bong bóng trong app.",
                                Toast.LENGTH_SHORT
                            ).show()
                            stopSelf()
                        }
                    }

                    showFloatingBubble()
                    isRunning = true
                } catch (e: Throwable) {
                    Toast.makeText(
                        this,
                        "Lỗi bật bong bóng dịch: ${e.message ?: e.javaClass.simpleName}",
                        Toast.LENGTH_LONG
                    ).show()
                    stopSelf()
                    return START_NOT_STICKY
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun startForegroundCompat() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.notif_channel_name),
            NotificationManager.IMPORTANCE_LOW
        )
        nm.createNotificationChannel(channel)

        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, FloatingTranslateService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_IMMUTABLE
        )

        val notification: Notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_snap_tile)
            .setContentTitle(getString(R.string.notif_title))
            .setContentText(getString(R.string.notif_text))
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(0, "Tắt bong bóng", stopIntent)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIF_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            )
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    private fun showFloatingBubble() {
        if (bubbleView != null) return
        val density = resources.displayMetrics.density
        val sizePx = (52 * density).toInt()

        val bubble = TextView(this).apply {
            text = "文"
            textSize = 21f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            setBackgroundResource(R.drawable.bg_bubble)
            elevation = 8 * density
        }

        val dm = DisplayMetrics()
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(dm)

        val params = WindowManager.LayoutParams(
            sizePx,
            sizePx,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = dm.widthPixels - sizePx - (12 * density).toInt()
            y = (dm.heightPixels * 0.38f).toInt()
        }

        var downX = 0f
        var downY = 0f
        var initX = 0
        var initY = 0
        var moved = false
        var longPressFired = false
        val touchSlop = (14 * density).toInt()
        val longPressRunnable = Runnable {
            if (!moved) {
                longPressFired = true
                bubble.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                openRegionSelector()
            }
        }

        bubble.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    mainHandler.removeCallbacks(dimBubbleRunnable)
                    mainHandler.removeCallbacks(longPressRunnable)
                    v.animate().alpha(1f).setDuration(100).start()
                    downX = event.rawX
                    downY = event.rawY
                    initX = params.x
                    initY = params.y
                    moved = false
                    longPressFired = false
                    mainHandler.postDelayed(longPressRunnable, 460L)
                    true
                }

                MotionEvent.ACTION_MOVE -> {
                    val dx = (event.rawX - downX).toInt()
                    val dy = (event.rawY - downY).toInt()
                    if (!moved && (abs(dx) > touchSlop || abs(dy) > touchSlop)) {
                        moved = true
                        mainHandler.removeCallbacks(longPressRunnable)
                    }
                    if (moved) {
                        params.x = initX + dx
                        params.y = initY + dy
                        wm.updateViewLayout(v, params)
                    }
                    true
                }

                MotionEvent.ACTION_UP -> {
                    mainHandler.removeCallbacks(longPressRunnable)
                    if (longPressFired) {
                        true
                    } else if (!moved) {
                        if (inPlaceOverlay != null) {
                            dismissInPlaceOverlay()
                        } else {
                            translateFullScreen()
                        }
                        true
                    } else {
                        // Snap smoothly to nearest left/right screen edge
                        val snapX = if (params.x + sizePx / 2 < dm.widthPixels / 2) {
                            (10 * density).toInt()
                        } else {
                            dm.widthPixels - sizePx - (10 * density).toInt()
                        }
                        params.x = snapX
                        wm.updateViewLayout(v, params)
                        scheduleBubbleDim()
                        true
                    }
                }

                MotionEvent.ACTION_CANCEL -> {
                    mainHandler.removeCallbacks(longPressRunnable)
                    true
                }

                else -> false
            }
        }

        bubbleView = bubble
        bubbleParams = params
        wm.addView(bubble, params)
        scheduleBubbleDim()
    }

    private fun scheduleBubbleDim() {
        mainHandler.removeCallbacks(dimBubbleRunnable)
        mainHandler.postDelayed(dimBubbleRunnable, 2800)
    }

    private fun recycleSnapshot() {
        val snap = preOverlaySnapshot
        preOverlaySnapshot = null
        if (snap != null && !snap.isRecycled) {
            runCatching { snap.recycle() }
        }
    }

    private fun getSystemBarHeights(): Pair<Int, Int> {
        val statusResId = resources.getIdentifier("status_bar_height", "dimen", "android")
        val navResId = resources.getIdentifier("navigation_bar_height", "dimen", "android")
        val density = resources.displayMetrics.density
        val statusH = if (statusResId > 0) resources.getDimensionPixelSize(statusResId) else (28 * density).toInt()
        val navH = if (navResId > 0) resources.getDimensionPixelSize(navResId) else (24 * density).toInt()
        return statusH.coerceIn(0, (64 * density).toInt()) to navH.coerceIn(0, (72 * density).toInt())
    }

    private fun showLoadingPill(message: String) {
        removeOverlay(loadingPillView).also { loadingPillView = null }
        val density = resources.displayMetrics.density
        val pill = TextView(this).apply {
            text = "✦ $message"
            textSize = 13f
            setTextColor(Color.rgb(224, 242, 254))
            setPadding((16 * density).toInt(), (9 * density).toInt(), (16 * density).toInt(), (9 * density).toInt())
            background = GradientDrawable().apply {
                setColor(Color.argb(236, 15, 23, 42))
                cornerRadius = 22f * density
                setStroke((1.2f * density).toInt(), Color.argb(170, 56, 189, 248))
            }
            elevation = 8f * density
        }
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            y = (42 * density).toInt()
        }
        loadingPillView = pill
        runCatching { wm.addView(pill, params) }
    }

    private fun hideLoadingPill() {
        removeOverlay(loadingPillView).also { loadingPillView = null }
    }

    private fun dismissInPlaceOverlay() {
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
        bubbleView?.visibility = View.VISIBLE
        scheduleBubbleDim()
    }

    /**
     * 1-Tap Full-Screen Translate: captures the whole clean screen in RAM, runs line-grouped OCR
     * (excluding status/nav bar clutter), batch-translates cohesively in 1 request, and renders
     * crisp non-overlapping translations directly over every foreign block.
     */
    private fun translateFullScreen() {
        if (selectingBusy) return
        selectingBusy = true
        removeOverlay(resultCardView).also { resultCardView = null }
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
        removeOverlay(selectOverlay).also { selectOverlay = null }
        recycleSnapshot()
        bubbleView?.visibility = View.INVISIBLE

        scope.launch {
            val t0 = System.currentTimeMillis()
            val ui = UiStrings.of(prefs.targetLang)
            var bitmap: Bitmap? = null
            try {
                // Allow compositor to clear the floating bubble cleanly before grabbing screen
                delay(65)
                bitmap = withContext(Dispatchers.IO) {
                    capturer?.captureFullScreen()
                }
                if (bitmap == null) {
                    bubbleView?.visibility = View.VISIBLE
                    scheduleBubbleDim()
                    Toast.makeText(
                        this@FloatingTranslateService,
                        "Không lấy được hình màn hình. Hãy thử tắt rồi bật lại bong bóng và chọn 'Toàn màn hình'.",
                        Toast.LENGTH_LONG
                    ).show()
                    return@launch
                }

                showLoadingPill(ui.translatingFullScreen)

                if (OcrProcessor.isSolidBlackFrame(bitmap)) {
                    hideLoadingPill()
                    bubbleView?.visibility = View.VISIBLE
                    scheduleBubbleDim()
                    Toast.makeText(this@FloatingTranslateService, ui.protectedBody, Toast.LENGTH_LONG).show()
                    return@launch
                }

                val (statusH, navH) = getSystemBarHeights()
                val ocrOutput = withContext(Dispatchers.Default) {
                    ocr.recognize(
                        bitmap = bitmap,
                        script = prefs.ocrScript,
                        excludeTopPx = statusH,
                        excludeBottomPx = navH
                    )
                }

                val activeBlocks = ocrOutput.blocks.take(55)
                if (activeBlocks.isEmpty()) {
                    hideLoadingPill()
                    bubbleView?.visibility = View.VISIBLE
                    scheduleBubbleDim()
                    Toast.makeText(this@FloatingTranslateService, ui.noTextBody, Toast.LENGTH_SHORT).show()
                    return@launch
                }

                val target = prefs.targetLang
                val secondary = prefs.secondaryLang
                val autoFlip = prefs.smartAutoFlip
                val engineCfg = prefs.toEngineConfig()

                val translatedList = withContext(Dispatchers.IO) {
                    translator.translateBatch(
                        texts = activeBlocks.map { it.text },
                        targetLang = target,
                        sourceLang = "auto",
                        smartAutoFlip = autoFlip,
                        secondaryLang = secondary,
                        engineConfig = engineCfg
                    )
                }

                val overlayItems = mutableListOf<InPlaceTranslatedBlock>()
                val origLines = mutableListOf<String>()
                val transLines = mutableListOf<String>()
                var detectedSrc = "auto"
                var finalTarget = target

                for (i in activeBlocks.indices) {
                    val blk = activeBlocks[i]
                    val res = translatedList.getOrNull(i) ?: continue
                    if (res.skipped || res.translatedText.isBlank()) continue
                    if (detectedSrc == "auto" && res.detectedSource.isNotBlank() && res.detectedSource != "auto") {
                        detectedSrc = res.detectedSource
                    }
                    finalTarget = res.targetLang
                    overlayItems.add(
                        InPlaceTranslatedBlock(
                            screenRect = blk.rect,
                            translatedText = res.translatedText,
                            bgColor = blk.bgColor,
                            fgColor = blk.fgColor,
                            originalText = blk.text,
                            avgLineHeight = blk.avgLineHeight
                        )
                    )
                    origLines.add(blk.text)
                    transLines.add(res.translatedText)
                }

                hideLoadingPill()

                if (overlayItems.isEmpty()) {
                    bubbleView?.visibility = View.VISIBLE
                    scheduleBubbleDim()
                    Toast.makeText(
                        this@FloatingTranslateService,
                        "Màn hình hiện không có nội dung ngoại ngữ mới cần dịch.",
                        Toast.LENGTH_SHORT
                    ).show()
                    return@launch
                }

                val elapsed = System.currentTimeMillis() - t0
                val statusLabel = ui.overlayStatusFmt
                    .replace("{n}", overlayItems.size.toString())
                    .replace("{ms}", elapsed.toString())

                lastInPlaceBlocks = overlayItems
                lastOverlayStatus = statusLabel
                prefs.addHistory(
                    detectedSrc,
                    finalTarget,
                    origLines.take(8).joinToString("\n"),
                    transLines.take(8).joinToString("\n")
                )
                showInPlaceOverlay(overlayItems, statusLabel)
            } catch (e: Throwable) {
                hideLoadingPill()
                bubbleView?.visibility = View.VISIBLE
                scheduleBubbleDim()
                val errMsg = e.message ?: e.javaClass.simpleName
                Toast.makeText(this@FloatingTranslateService, "Lỗi dịch màn hình: $errMsg", Toast.LENGTH_LONG).show()
            } finally {
                selectingBusy = false
                if (bitmap != null && !bitmap.isRecycled) {
                    runCatching { bitmap.recycle() }
                }
            }
        }
    }

    private fun openRegionSelector() {
        if (selectingBusy) return
        selectingBusy = true
        removeOverlay(resultCardView).also { resultCardView = null }
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
        removeOverlay(selectOverlay).also { selectOverlay = null }
        hideLoadingPill()
        recycleSnapshot()
        bubbleView?.visibility = View.INVISIBLE

        scope.launch {
            try {
                // Capture clean full-screen RAM snapshot BEFORE drawing the dark selector overlay!
                delay(50)
                preOverlaySnapshot = withContext(Dispatchers.IO) {
                    capturer?.captureCleanSnapshot()
                }

                val ui = UiStrings.of(prefs.targetLang)
                val selector = RegionSelectOverlayView(
                    context = this@FloatingTranslateService,
                    hintText = ui.regionHint,
                    onRegionSelected = { rect ->
                        removeOverlay(selectOverlay).also { selectOverlay = null }
                        selectingBusy = false
                        processSelectedRegion(rect)
                    },
                    onCancelled = {
                        removeOverlay(selectOverlay).also { selectOverlay = null }
                        recycleSnapshot()
                        selectingBusy = false
                        bubbleView?.visibility = View.VISIBLE
                        scheduleBubbleDim()
                    }
                )

                val params = fullScreenOverlayParams(focusable = true)
                selectOverlay = selector
                wm.addView(selector, params)
            } catch (e: Throwable) {
                selectingBusy = false
                recycleSnapshot()
                bubbleView?.visibility = View.VISIBLE
                Toast.makeText(
                    this@FloatingTranslateService,
                    "Không mở được khung khoanh: ${e.message ?: e.javaClass.simpleName}",
                    Toast.LENGTH_SHORT
                ).show()
            }
        }
    }

    private fun processSelectedRegion(region: Rect) {
        scope.launch {
            val t0 = System.currentTimeMillis()
            val ui = UiStrings.of(prefs.targetLang)
            val snapshot = preOverlaySnapshot
            preOverlaySnapshot = null
            var bitmap: Bitmap? = null

            try {
                delay(65)

                bitmap = withContext(Dispatchers.IO) {
                    capturer?.captureRegion(region, snapshot)
                }
                bubbleView?.visibility = View.VISIBLE
                scheduleBubbleDim()

                if (bitmap == null) {
                    Toast.makeText(
                        this@FloatingTranslateService,
                        "Không lấy được hình màn hình. Hãy thử tắt rồi bật lại bong bóng và chọn 'Toàn màn hình'.",
                        Toast.LENGTH_LONG
                    ).show()
                    return@launch
                }

                if (prefs.inPlaceByDefault) {
                    showLoadingPill(ui.translatingFullScreen)
                } else {
                    showResultCard(
                        anchor = region,
                        badge = "✦ ...",
                        translated = "Đang đọc chữ và dịch...",
                        original = "",
                        detectedLang = prefs.targetLang,
                        targetLang = prefs.targetLang,
                        meta = "",
                        canInPlace = false
                    )
                }

                if (OcrProcessor.isSolidBlackFrame(bitmap)) {
                    hideLoadingPill()
                    showResultCard(
                        anchor = region,
                        badge = ui.protectedTitle,
                        translated = ui.protectedBody,
                        original = "",
                        detectedLang = prefs.targetLang,
                        targetLang = prefs.targetLang,
                        meta = "",
                        canInPlace = false
                    )
                    return@launch
                }

                val ocrOutput = withContext(Dispatchers.Default) {
                    ocr.recognize(bitmap, prefs.ocrScript)
                }

                if (ocrOutput.fullText.isBlank()) {
                    hideLoadingPill()
                    showResultCard(
                        anchor = region,
                        badge = ui.noTextTitle,
                        translated = ui.noTextBody,
                        original = "",
                        detectedLang = prefs.targetLang,
                        targetLang = prefs.targetLang,
                        meta = ocrOutput.engineLabel,
                        canInPlace = false
                    )
                    return@launch
                }

                val target = prefs.targetLang
                val secondary = prefs.secondaryLang
                val autoFlip = prefs.smartAutoFlip
                val engineCfg = prefs.toEngineConfig()
                val activeBlocks = ocrOutput.blocks.take(55)

                val fullTranslated: String
                val detectedSrc: String
                val finalTarget: String
                val flipped: Boolean
                val providerName: String

                if (activeBlocks.isNotEmpty()) {
                    val trList = withContext(Dispatchers.IO) {
                        translator.translateBatch(
                            texts = activeBlocks.map { it.text },
                            targetLang = target,
                            sourceLang = "auto",
                            smartAutoFlip = autoFlip,
                            secondaryLang = secondary,
                            engineConfig = engineCfg
                        )
                    }
                    val rendered = mutableListOf<InPlaceTranslatedBlock>()
                    val allTrans = mutableListOf<String>()
                    var det = "auto"
                    var fTgt = target
                    var isFlip = false
                    var prov = "Microsoft"

                    for (i in activeBlocks.indices) {
                        val blk = activeBlocks[i]
                        val res = trList.getOrNull(i) ?: continue
                        val txt = res.translatedText.ifBlank { blk.text }
                        allTrans.add(txt)
                        if (det == "auto" && res.detectedSource.isNotBlank() && res.detectedSource != "auto") {
                            det = res.detectedSource
                        }
                        if (res.provider.isNotBlank() && res.provider != "skip") {
                            prov = res.provider
                        }
                        fTgt = res.targetLang
                        isFlip = isFlip || res.autoFlipped
                        if (!res.skipped) {
                            rendered.add(
                                InPlaceTranslatedBlock(
                                    screenRect = Rect(
                                        region.left + blk.rect.left,
                                        region.top + blk.rect.top,
                                        region.left + blk.rect.right,
                                        region.top + blk.rect.bottom
                                    ),
                                    translatedText = txt,
                                    bgColor = blk.bgColor,
                                    fgColor = blk.fgColor,
                                    originalText = blk.text,
                                    avgLineHeight = blk.avgLineHeight
                                )
                            )
                        }
                    }

                    // If user manually cropped a block that was unchanged, still show it if needed
                    if (rendered.isEmpty() && activeBlocks.isNotEmpty()) {
                        val b0 = activeBlocks.first()
                        val r0 = trList.firstOrNull()
                        rendered.add(
                            InPlaceTranslatedBlock(
                                screenRect = Rect(
                                    region.left + b0.rect.left,
                                    region.top + b0.rect.top,
                                    region.left + b0.rect.right,
                                    region.top + b0.rect.bottom
                                ),
                                translatedText = r0?.translatedText ?: b0.text,
                                bgColor = b0.bgColor,
                                fgColor = b0.fgColor,
                                originalText = b0.text,
                                avgLineHeight = b0.avgLineHeight
                            )
                        )
                    }

                    fullTranslated = allTrans.joinToString("\n")
                    detectedSrc = det
                    finalTarget = fTgt
                    flipped = isFlip
                    providerName = prov
                    lastInPlaceBlocks = rendered
                } else {
                    val tr = withContext(Dispatchers.IO) {
                        translator.translate(
                            text = ocrOutput.fullText,
                            targetLang = target,
                            smartAutoFlip = autoFlip,
                            secondaryLang = secondary,
                            engineConfig = engineCfg
                        )
                    }
                    fullTranslated = tr.translatedText
                    detectedSrc = tr.detectedSource
                    finalTarget = tr.targetLang
                    flipped = tr.autoFlipped
                    providerName = tr.provider
                    lastInPlaceBlocks = emptyList()
                }

                hideLoadingPill()
                val elapsed = System.currentTimeMillis() - t0
                prefs.addHistory(detectedSrc, finalTarget, ocrOutput.fullText, fullTranslated)
                lastOverlayStatus = ui.overlayStatusFmt
                    .replace("{n}", lastInPlaceBlocks.size.toString())
                    .replace("{ms}", elapsed.toString())

                if (prefs.inPlaceByDefault && lastInPlaceBlocks.isNotEmpty()) {
                    bubbleView?.visibility = View.INVISIBLE
                    showInPlaceOverlay(lastInPlaceBlocks, lastOverlayStatus)
                } else {
                    val arrow = if (flipped) "⇄" else "→"
                    val badge = "${detectedSrc.uppercase()} $arrow ${finalTarget.uppercase()}" +
                        if (flipped) " · ${ui.autoFlipTag}" else ""
                    showResultCard(
                        anchor = region,
                        badge = badge,
                        translated = fullTranslated,
                        original = ocrOutput.fullText,
                        detectedLang = detectedSrc,
                        targetLang = finalTarget,
                        meta = "$providerName · ${elapsed}ms",
                        canInPlace = lastInPlaceBlocks.isNotEmpty()
                    )
                }
            } catch (e: Throwable) {
                hideLoadingPill()
                bubbleView?.visibility = View.VISIBLE
                scheduleBubbleDim()
                val errMsg = e.message ?: e.javaClass.simpleName
                runCatching {
                    showResultCard(
                        anchor = region,
                        badge = "Lỗi xử lý",
                        translated = errMsg,
                        original = "",
                        detectedLang = "vi",
                        targetLang = prefs.targetLang,
                        meta = "",
                        canInPlace = false
                    )
                }.onFailure {
                    Toast.makeText(this@FloatingTranslateService, "Lỗi dịch: $errMsg", Toast.LENGTH_LONG).show()
                }
            } finally {
                if (bitmap != null && !bitmap.isRecycled) {
                    runCatching { bitmap.recycle() }
                }
                if (snapshot != null && !snapshot.isRecycled) {
                    runCatching { snapshot.recycle() }
                }
            }
        }
    }

    private fun showInPlaceOverlay(blocks: List<InPlaceTranslatedBlock>, statusText: String = "") {
        removeOverlay(resultCardView).also { resultCardView = null }
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }

        val ui = UiStrings.of(prefs.targetLang)
        val label = statusText.ifBlank { ui.inPlaceHint }
        val view = InPlaceOverlayView(
            context = this,
            blocks = blocks,
            statusText = label,
            cropLabel = ui.btnCropRegion,
            copyLabel = "📋",
            closeLabel = "✕",
            onCopyAll = {
                val all = blocks.joinToString("\n") { it.translatedText }
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("SnapTranslate", all))
                Toast.makeText(this, ui.copiedToast, Toast.LENGTH_SHORT).show()
            },
            onSwitchToRegion = {
                removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
                openRegionSelector()
            },
            onInspectBlock = { blk ->
                showResultCard(
                    anchor = blk.screenRect,
                    badge = "✦",
                    translated = blk.translatedText,
                    original = blk.originalText,
                    detectedLang = "auto",
                    targetLang = prefs.targetLang,
                    meta = "",
                    canInPlace = false
                )
            },
            onDismiss = {
                dismissInPlaceOverlay()
            }
        )
        inPlaceOverlay = view
        wm.addView(view, fullScreenOverlayParams(focusable = true))
        view.requestFocus()
    }

    private fun showResultCard(
        anchor: Rect,
        badge: String,
        translated: String,
        original: String,
        detectedLang: String,
        targetLang: String,
        meta: String,
        canInPlace: Boolean
    ) {
        removeOverlay(resultCardView).also { resultCardView = null }

        val themedCtx = ContextThemeWrapper(this, R.style.Theme_SnapTranslate)
        val card = LayoutInflater.from(themedCtx).inflate(R.layout.overlay_result_card, null)
        val tvBadge = card.findViewById<TextView>(R.id.tvBadge)
        val tvTranslated = card.findViewById<TextView>(R.id.tvTranslated)
        val tvToggleOriginal = card.findViewById<TextView>(R.id.tvToggleOriginal)
        val tvOriginal = card.findViewById<TextView>(R.id.tvOriginal)
        val btnCopy = card.findViewById<TextView>(R.id.btnCopyTrans)
        val btnInPlace = card.findViewById<TextView>(R.id.btnInPlace)
        val btnSpeak = card.findViewById<TextView>(R.id.btnSpeak)
        val btnClose = card.findViewById<TextView>(R.id.btnCloseCard)
        val tvMeta = card.findViewById<TextView>(R.id.tvMeta)

        val ui = UiStrings.of(prefs.targetLang)
        tvBadge.text = badge
        tvTranslated.text = translated
        tvMeta.text = meta
        btnCopy.text = ui.btnCopy
        btnInPlace.text = ui.btnInPlace
        tvToggleOriginal.text = ui.showOriginal

        if (original.isBlank()) {
            tvToggleOriginal.visibility = View.GONE
            tvOriginal.visibility = View.GONE
        } else {
            tvOriginal.text = original
            tvToggleOriginal.setOnClickListener {
                val show = tvOriginal.visibility != View.VISIBLE
                tvOriginal.visibility = if (show) View.VISIBLE else View.GONE
                tvToggleOriginal.text = if (show) ui.hideOriginal else ui.showOriginal
            }
        }

        btnCopy.setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("SnapTranslate", translated))
            btnCopy.text = ui.btnCopied
            mainHandler.postDelayed({ btnCopy.text = ui.btnCopy }, 1200)
        }

        btnSpeak.setOnClickListener {
            val locale = Locale.forLanguageTag(targetLang)
            tts?.language = locale
            tts?.speak(translated, TextToSpeech.QUEUE_FLUSH, null, "snap_tts")
        }

        if (canInPlace) {
            btnInPlace.visibility = View.VISIBLE
            btnInPlace.setOnClickListener {
                bubbleView?.visibility = View.INVISIBLE
                showInPlaceOverlay(lastInPlaceBlocks, lastOverlayStatus)
            }
        } else {
            btnInPlace.visibility = View.GONE
        }

        btnClose.setOnClickListener {
            removeOverlay(resultCardView).also { resultCardView = null }
        }

        val dm = DisplayMetrics()
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(dm)
        val density = resources.displayMetrics.density
        val cardW = (dm.widthPixels - (28 * density).toInt()).coerceAtMost((420 * density).toInt())

        val placeAbove = anchor.bottom > dm.heightPixels * 0.62f
        val yPos = if (placeAbove) {
            (anchor.top - (220 * density).toInt()).coerceAtLeast((56 * density).toInt())
        } else {
            (anchor.bottom + (14 * density).toInt()).coerceAtMost(dm.heightPixels - (220 * density).toInt())
        }

        val params = WindowManager.LayoutParams(
            cardW,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            y = yPos.coerceAtLeast((48 * density).toInt())
        }

        card.setOnTouchListener { _, event ->
            if (event.action == MotionEvent.ACTION_OUTSIDE) {
                removeOverlay(resultCardView).also { resultCardView = null }
                true
            } else {
                false
            }
        }

        resultCardView = card
        wm.addView(card, params)
    }

    private fun fullScreenOverlayParams(focusable: Boolean): WindowManager.LayoutParams {
        val flags = WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
            WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
            if (focusable) 0 else WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE

        return WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            flags,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
        }
    }

    private fun removeOverlay(view: View?) {
        if (view != null) {
            runCatching { wm.removeView(view) }
        }
    }

    override fun onDestroy() {
        isRunning = false
        mainHandler.removeCallbacksAndMessages(null)
        removeOverlay(selectOverlay)
        removeOverlay(resultCardView)
        removeOverlay(inPlaceOverlay)
        removeOverlay(loadingPillView)
        removeOverlay(bubbleView)
        recycleSnapshot()
        capturer?.release()
        ocr.close()
        tts?.shutdown()
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ACTION_START = "com.ttamz1.snaptranslate.ACTION_START"
        const val ACTION_STOP = "com.ttamz1.snaptranslate.ACTION_STOP"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        private const val CHANNEL_ID = "snap_translate_bubble"
        private const val NOTIF_ID = 1001

        @Volatile
        var isRunning: Boolean = false
            private set
    }
}
