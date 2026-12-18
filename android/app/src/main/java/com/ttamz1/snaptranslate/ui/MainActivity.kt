package com.ttamz1.snaptranslate.ui

import android.Manifest
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.ttamz1.snaptranslate.R
import com.ttamz1.snaptranslate.databinding.ActivityMainBinding
import com.ttamz1.snaptranslate.model.AppPrefs
import com.ttamz1.snaptranslate.model.UiStrings
import com.ttamz1.snaptranslate.service.FloatingTranslateService

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private lateinit var prefs: AppPrefs

    private val notifPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { /* proceed regardless */ }

    private val projectionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            val svc = Intent(this, FloatingTranslateService::class.java).apply {
                action = FloatingTranslateService.ACTION_START
                putExtra(FloatingTranslateService.EXTRA_RESULT_CODE, result.resultCode)
                putExtra(FloatingTranslateService.EXTRA_RESULT_DATA, result.data)
            }
            ContextCompat.startForegroundService(this, svc)
            binding.root.postDelayed({ refreshUi() }, 350)
            Toast.makeText(
                this,
                "Đã bật bong bóng 文! Bạn có thể thu nhỏ app và dịch ở bất kỳ đâu.",
                Toast.LENGTH_SHORT
            ).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        prefs = AppPrefs(this)

        requestNotificationPermissionIfNeeded()
        setupControls()
    }

    override fun onResume() {
        super.onResume()
        refreshUi()
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED
            ) {
                notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    private fun setupControls() {
        // Target language spinner
        val targetNames = AppPrefs.TARGET_LANGUAGES.map { it.second }
        binding.spinnerTargetLang.adapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            targetNames
        )
        val curTargetIdx = AppPrefs.TARGET_LANGUAGES.indexOfFirst { it.first == prefs.targetLang }
            .coerceAtLeast(0)
        binding.spinnerTargetLang.setSelection(curTargetIdx)
        binding.spinnerTargetLang.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                prefs.targetLang = AppPrefs.TARGET_LANGUAGES[pos].first
                refreshUi()
            }

            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        // OCR script spinner
        val scriptNames = AppPrefs.OCR_SCRIPTS.map { it.second }
        binding.spinnerOcrScript.adapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            scriptNames
        )
        val curScriptIdx = AppPrefs.OCR_SCRIPTS.indexOfFirst { it.first == prefs.ocrScript }
            .coerceAtLeast(0)
        binding.spinnerOcrScript.setSelection(curScriptIdx)
        binding.spinnerOcrScript.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                prefs.ocrScript = AppPrefs.OCR_SCRIPTS[pos].first
            }

            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.switchInPlace.isChecked = prefs.inPlaceByDefault
        binding.switchInPlace.setOnCheckedChangeListener { _, checked ->
            prefs.inPlaceByDefault = checked
        }

        binding.switchAutoFlip.isChecked = prefs.smartAutoFlip
        binding.switchAutoFlip.setOnCheckedChangeListener { _, checked ->
            prefs.smartAutoFlip = checked
        }

        binding.btnGrantOverlay.setOnClickListener {
            val intent = Intent(
                Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:$packageName")
            )
            startActivity(intent)
        }

        binding.btnToggleBubble.setOnClickListener {
            if (FloatingTranslateService.isRunning) {
                startService(
                    Intent(this, FloatingTranslateService::class.java).apply {
                        action = FloatingTranslateService.ACTION_STOP
                    }
                )
                binding.root.postDelayed({ refreshUi() }, 250)
                return@setOnClickListener
            }

            if (!Settings.canDrawOverlays(this)) {
                Toast.makeText(
                    this,
                    "Hãy cấp quyền Hiển thị trên ứng dụng khác trước.",
                    Toast.LENGTH_SHORT
                ).show()
                val intent = Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:$packageName")
                )
                startActivity(intent)
                return@setOnClickListener
            }

            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            projectionLauncher.launch(mpm.createScreenCaptureIntent())
        }

        binding.btnClearHistory.setOnClickListener {
            prefs.clearHistory()
            renderHistory()
        }
    }

    private fun refreshUi() {
        val ui = UiStrings.of(prefs.targetLang)
        val hasOverlay = Settings.canDrawOverlays(this)
        val running = FloatingTranslateService.isRunning

        binding.tvSubtitle.text = ui.subtitle
        binding.tvSettingsHeading.text = ui.settingsHeading
        binding.tvLblTargetLang.text = ui.lblTargetLang
        binding.tvLblOcrScript.text = ui.lblOcrScript
        val pair = "${AppPrefs.displayName(prefs.targetLang)} ⇄ ${AppPrefs.displayName(prefs.secondaryLang)}"
        binding.switchInPlace.text = ui.swInPlace
        binding.switchAutoFlip.text = ui.swAutoFlip.replace("{pair}", pair)
        binding.tvHistoryHeading.text = ui.historyHeading
        binding.btnClearHistory.text = ui.btnClear
        binding.btnGrantOverlay.text = ui.btnGrantOverlay
        binding.tvPrivacyNote.text = ui.privacyNote

        binding.tvOverlayPerm.text = if (hasOverlay) ui.permOk else ui.permMissing
        binding.tvOverlayPerm.setTextColor(
            ContextCompat.getColor(this, if (hasOverlay) R.color.status_ok else R.color.status_warn)
        )
        binding.btnGrantOverlay.visibility = if (hasOverlay) View.GONE else View.VISIBLE

        if (running) {
            binding.tvServiceStatus.text = ui.statusOn
            binding.tvServiceStatus.setTextColor(ContextCompat.getColor(this, R.color.accent_cyan))
            binding.btnToggleBubble.text = ui.btnStopBubble
        } else {
            binding.tvServiceStatus.text = ui.statusOff
            binding.tvServiceStatus.setTextColor(ContextCompat.getColor(this, R.color.text_secondary))
            binding.btnToggleBubble.text = ui.btnStartBubble
        }

        renderHistory()
    }

    private fun renderHistory() {
        val ui = UiStrings.of(prefs.targetLang)
        val container = binding.historyContainer
        container.removeAllViews()
        val items = prefs.getHistory()
        if (items.isEmpty()) {
            container.addView(
                TextView(this).apply {
                    text = ui.historyEmpty
                    setTextColor(Color.parseColor("#64748B"))
                    textSize = 13f
                    setPadding(0, 8, 0, 8)
                }
            )
            return
        }

        val density = resources.displayMetrics.density
        for (item in items.take(20)) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Color.parseColor("#1E293B"))
                val p = (10 * density).toInt()
                setPadding(p, p, p, p)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    bottomMargin = (8 * density).toInt()
                }
                setOnClickListener {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(ClipData.newPlainText("SnapTranslate", item.translated))
                    Toast.makeText(context, ui.copiedToast, Toast.LENGTH_SHORT).show()
                }
            }

            row.addView(
                TextView(this).apply {
                    text = "${item.sourceLang.uppercase()} → ${item.targetLang.uppercase()}  ·  ${ui.tapToCopy}"
                    setTextColor(Color.parseColor("#7DD3FC"))
                    textSize = 11f
                }
            )
            row.addView(
                TextView(this).apply {
                    text = item.translated
                    setTextColor(Color.parseColor("#F8FAFC"))
                    textSize = 13.5f
                    setPadding(0, (4 * density).toInt(), 0, (2 * density).toInt())
                }
            )
            row.addView(
                TextView(this).apply {
                    text = item.original
                    setTextColor(Color.parseColor("#94A3B8"))
                    textSize = 11.5f
                }
            )
            container.addView(row)
        }
    }
}
