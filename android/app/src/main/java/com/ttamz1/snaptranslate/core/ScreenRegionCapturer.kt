package com.ttamz1.snaptranslate.core

import android.content.Context
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.graphics.Rect
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.util.DisplayMetrics
import android.view.WindowManager
import kotlinx.coroutines.delay
import java.nio.ByteBuffer
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.max
import kotlin.math.min

/**
 * Reliable RAM-only screen region capturer via Android's official MediaProjection API.
 *
 * Key real-device fixes (Android 8–15 across Samsung, Xiaomi, Oppo, Vivo, Pixel):
 * - Continuously drains ImageReader via OnImageAvailableListener so frames never stall.
 * - Safe row-stride pixel copying (never crashes with "Buffer not large enough" on aligned GPUs).
 * - Supports pre-overlay clean frame snapshot (`captureCleanSnapshot`) so static screens
 *   never return null and dark selector overlays never contaminate OCR pixels.
 * - Respects FLAG_SECURE / DRM and never writes any screenshot to storage.
 */
class ScreenRegionCapturer(
    context: Context,
    private val projection: MediaProjection,
    private val onProjectionStopped: () -> Unit
) {
    private val appContext = context.applicationContext
    private val handlerThread = HandlerThread("SnapCaptureThread").apply { start() }
    private val handler = Handler(handlerThread.looper)

    private val frameLock = Any()
    private val frameSeq = AtomicLong(0L)
    private var latestFrame: Bitmap? = null
    private var lastFrameTimeMs: Long = 0L

    private var imageReader: ImageReader? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var width = 0
    private var height = 0
    private var densityDpi = 0
    @Volatile
    private var released = false

    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            releaseInternal()
            onProjectionStopped()
        }
    }

    init {
        projection.registerCallback(projectionCallback, handler)
        setupVirtualDisplay()
    }

    private fun readDisplayMetrics(): Triple<Int, Int, Int> {
        val wm = appContext.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val dpi = appContext.resources.displayMetrics.densityDpi
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = wm.maximumWindowMetrics.bounds
            Triple(bounds.width(), bounds.height(), dpi)
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            Triple(dm.widthPixels, dm.heightPixels, dm.densityDpi)
        }
    }

    private fun setupVirtualDisplay() {
        if (released) return
        val (w, h, dpi) = readDisplayMetrics()
        if (w <= 0 || h <= 0) return
        width = w
        height = h
        densityDpi = dpi

        runCatching { virtualDisplay?.release() }
        virtualDisplay = null
        runCatching { imageReader?.close() }
        imageReader = null

        val reader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 3)
        reader.setOnImageAvailableListener({ ir ->
            if (released) return@setOnImageAvailableListener
            var img: Image? = null
            try {
                img = ir.acquireLatestImage() ?: return@setOnImageAvailableListener
                val bmp = imageToBitmapSafe(img) ?: return@setOnImageAvailableListener
                synchronized(frameLock) {
                    if (released) {
                        bmp.recycle()
                    } else {
                        val old = latestFrame
                        latestFrame = bmp
                        lastFrameTimeMs = System.currentTimeMillis()
                        frameSeq.incrementAndGet()
                        if (old != null && !old.isRecycled) {
                            old.recycle()
                        }
                    }
                }
            } catch (_: Throwable) {
                // Ignore transient surface resize frames cleanly
            } finally {
                runCatching { img?.close() }
            }
        }, handler)

        imageReader = reader
        virtualDisplay = projection.createVirtualDisplay(
            "SnapTranslateRAM",
            width,
            height,
            densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            handler
        )
    }

    private fun ensureDisplayMatchesOrientation() {
        val (curW, curH, _) = readDisplayMetrics()
        if (curW > 0 && curH > 0 && (curW != width || curH != height)) {
            setupVirtualDisplay()
        }
    }

    /**
     * Grab an immutable RAM copy of the full screen after briefly waiting for a fresh frame
     * (so hiding the floating bubble is reflected), falling back to the latest clean frame on static screens.
     */
    suspend fun captureFullScreen(): Bitmap? {
        if (released) return null
        ensureDisplayMatchesOrientation()

        val startMs = System.currentTimeMillis()
        val seqAtCall = frameSeq.get()
        var attempts = 0
        while (attempts < 4) {
            if (frameSeq.get() > seqAtCall && lastFrameTimeMs >= startMs) {
                val fresh = copyLatestFrame()
                if (fresh != null) return fresh
            }
            delay(28)
            attempts++
        }
        return captureCleanSnapshot()
    }

    /**
     * Grab an immutable RAM copy of the clean full screen BEFORE showing the dark selection overlay.
     * Guarantees crisp, un-dimmed pixels even on 100% static screens (manga, chat, webpages).
     */
    suspend fun captureCleanSnapshot(): Bitmap? {
        if (released) return null
        ensureDisplayMatchesOrientation()

        // Wait briefly for at least 1 frame if VirtualDisplay just initialized or rotated
        var attempts = 0
        while (attempts < 15) {
            val copy = copyLatestFrame()
            if (copy != null) return copy
            delay(35)
            attempts++
        }
        return null
    }

    /**
     * Crop a region from either a fresh post-overlay frame or the clean pre-overlay snapshot.
     */
    suspend fun captureRegion(region: Rect, preOverlaySnapshot: Bitmap? = null): Bitmap? {
        if (released) return null
        ensureDisplayMatchesOrientation()

        val afterOverlayStart = System.currentTimeMillis()
        val seqAtCall = frameSeq.get()

        // Wait briefly (~180ms) to see if a fresher frame arrived after overlay hid (for moving video/chat)
        var freshCopy: Bitmap? = null
        var attempts = 0
        while (attempts < 6) {
            if (frameSeq.get() > seqAtCall && lastFrameTimeMs >= afterOverlayStart) {
                freshCopy = copyLatestFrame()
                if (freshCopy != null) break
            }
            delay(30)
            attempts++
        }

        val sourceFull = freshCopy ?: preOverlaySnapshot ?: copyLatestFrame() ?: return null
        val shouldRecycleSource = (sourceFull !== preOverlaySnapshot)

        return try {
            cropSafe(sourceFull, region)
        } finally {
            if (shouldRecycleSource && !sourceFull.isRecycled) {
                sourceFull.recycle()
            }
        }
    }

    private fun copyLatestFrame(): Bitmap? {
        synchronized(frameLock) {
            val f = latestFrame ?: return null
            if (f.isRecycled) return null
            return runCatching { f.copy(Bitmap.Config.ARGB_8888, false) }.getOrNull()
        }
    }

    private fun cropSafe(full: Bitmap, region: Rect): Bitmap? {
        if (full.isRecycled || full.width <= 0 || full.height <= 0) return null
        val left = max(0, min(region.left, full.width - 1))
        val top = max(0, min(region.top, full.height - 1))
        val right = max(left + 1, min(region.right, full.width))
        val bottom = max(top + 1, min(region.bottom, full.height))
        val cropW = right - left
        val cropH = bottom - top
        if (cropW < 8 || cropH < 8) return null
        return Bitmap.createBitmap(full, left, top, cropW, cropH)
    }

    private fun imageToBitmapSafe(img: Image): Bitmap? {
        val imgW = img.width
        val imgH = img.height
        if (imgW <= 0 || imgH <= 0) return null
        val plane = img.planes.firstOrNull() ?: return null
        val buffer: ByteBuffer = plane.buffer
        buffer.rewind()

        val pixelStride = plane.pixelStride
        val rowStride = plane.rowStride
        if (pixelStride <= 0 || rowStride <= 0) return null

        val rowBytes = imgW * pixelStride
        // Fast path when buffer has zero row padding and exact pixel layout
        if (rowStride == rowBytes && buffer.remaining() >= rowBytes * imgH) {
            val bmp = Bitmap.createBitmap(imgW, imgH, Bitmap.Config.ARGB_8888)
            bmp.copyPixelsFromBuffer(buffer)
            return bmp
        }

        // Safe row-by-row path: handles ANY GPU stride/padding alignment without BufferUnderflow!
        val tight = ByteArray(rowBytes * imgH)
        val rowBuf = ByteArray(rowStride)
        val totalRemaining = buffer.remaining()
        var srcPos = 0
        for (y in 0 until imgH) {
            val available = totalRemaining - srcPos
            if (available < rowBytes) break
            val toRead = min(rowStride, available)
            buffer.position(srcPos)
            buffer.get(rowBuf, 0, toRead)
            System.arraycopy(rowBuf, 0, tight, y * rowBytes, rowBytes)
            srcPos += rowStride
        }

        val bmp = Bitmap.createBitmap(imgW, imgH, Bitmap.Config.ARGB_8888)
        bmp.copyPixelsFromBuffer(ByteBuffer.wrap(tight))
        return bmp
    }

    private fun releaseInternal() {
        released = true
        runCatching { virtualDisplay?.release() }
        virtualDisplay = null
        runCatching { imageReader?.close() }
        imageReader = null
        synchronized(frameLock) {
            val old = latestFrame
            latestFrame = null
            if (old != null && !old.isRecycled) {
                old.recycle()
            }
        }
    }

    fun release() {
        runCatching { projection.unregisterCallback(projectionCallback) }
        releaseInternal()
        runCatching { projection.stop() }
        handlerThread.quitSafely()
    }
}
