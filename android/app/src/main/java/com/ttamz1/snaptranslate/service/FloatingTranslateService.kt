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
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.util.DisplayMetrics
import android.view.ContextThemeWrapper
import android.view.Gravity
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
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale
import kotlin.math.abs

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
    private var tts: TextToSpeech? = null

    private var lastInPlaceBlocks: List<InPlaceTranslatedBlock> = emptyList()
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
        val touchSlop = (14 * density).toInt()

        bubble.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    mainHandler.removeCallbacks(dimBubbleRunnable)
                    v.animate().alpha(1f).setDuration(100).start()
                    downX = event.rawX
                    downY = event.rawY
                    initX = params.x
                    initY = params.y
                    moved = false
                    true
                }

                MotionEvent.ACTION_MOVE -> {
                    val dx = (event.rawX - downX).toInt()
                    val dy = (event.rawY - downY).toInt()
                    if (!moved && (abs(dx) > touchSlop || abs(dy) > touchSlop)) {
                        moved = true
                    }
                    if (moved) {
                        params.x = initX + dx
                        params.y = initY + dy
                        wm.updateViewLayout(v, params)
                    }
                    true
                }

                MotionEvent.ACTION_UP -> {
                    if (!moved) {
                        openRegionSelector()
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
                    }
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

    private fun openRegionSelector() {
        if (selectingBusy) return
        selectingBusy = true
        removeOverlay(resultCardView).also { resultCardView = null }
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
        removeOverlay(selectOverlay).also { selectOverlay = null }
        recycleSnapshot()
        bubbleView?.visibility = View.INVISIBLE

        scope.launch {
            try {
                // Capture clean full-screen RAM snapshot BEFORE drawing the dark selector overlay!
                delay(45)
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
                // Allow compositor ~65ms to clear selector overlay cleanly before cropping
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

                // Show immediate visual loading feedback card right after finger lifts!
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

                if (OcrProcessor.isSolidBlackFrame(bitmap)) {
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

                val translatedBlocks = withContext(Dispatchers.IO) {
                    if (prefs.inPlaceByDefault && ocrOutput.blocks.isNotEmpty() && ocrOutput.blocks.size <= 14) {
                        ocrOutput.blocks.map { blk ->
                            async {
                                val res = translator.translate(
                                    text = blk.text,
                                    targetLang = target,
                                    smartAutoFlip = autoFlip,
                                    secondaryLang = secondary,
                                    engineConfig = engineCfg
                                )
                                Triple(blk, res, Rect(
                                    region.left + blk.rect.left,
                                    region.top + blk.rect.top,
                                    region.left + blk.rect.right,
                                    region.top + blk.rect.bottom
                                ))
                            }
                        }.awaitAll()
                    } else {
                        emptyList()
                    }
                }

                val fullTranslated: String
                val detectedSrc: String
                val finalTarget: String
                val flipped: Boolean
                val providerName: String

                if (translatedBlocks.isNotEmpty()) {
                    fullTranslated = translatedBlocks.joinToString("\n") { it.second.translatedText }
                    val first = translatedBlocks.first().second
                    detectedSrc = first.detectedSource
                    finalTarget = first.targetLang
                    flipped = first.autoFlipped
                    providerName = first.provider
                    lastInPlaceBlocks = translatedBlocks.map { (blk, res, screenRect) ->
                        InPlaceTranslatedBlock(screenRect, res.translatedText, blk.bgColor, blk.fgColor)
                    }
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
                    lastInPlaceBlocks = if (ocrOutput.blocks.size == 1) {
                        val b0 = ocrOutput.blocks.first()
                        listOf(
                            InPlaceTranslatedBlock(
                                Rect(
                                    region.left + b0.rect.left,
                                    region.top + b0.rect.top,
                                    region.left + b0.rect.right,
                                    region.top + b0.rect.bottom
                                ),
                                fullTranslated,
                                b0.bgColor,
                                b0.fgColor
                            )
                        )
                    } else {
                        emptyList()
                    }
                }

                val elapsed = System.currentTimeMillis() - t0
                prefs.addHistory(detectedSrc, finalTarget, ocrOutput.fullText, fullTranslated)

                if (prefs.inPlaceByDefault && lastInPlaceBlocks.isNotEmpty()) {
                    showInPlaceOverlay(lastInPlaceBlocks)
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

    private fun showInPlaceOverlay(blocks: List<InPlaceTranslatedBlock>) {
        removeOverlay(resultCardView).also { resultCardView = null }
        removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }

        val ui = UiStrings.of(prefs.targetLang)
        val view = InPlaceOverlayView(this, blocks, ui.inPlaceHint) {
            removeOverlay(inPlaceOverlay).also { inPlaceOverlay = null }
        }
        inPlaceOverlay = view
        wm.addView(view, fullScreenOverlayParams(focusable = true))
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
                showInPlaceOverlay(lastInPlaceBlocks)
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
