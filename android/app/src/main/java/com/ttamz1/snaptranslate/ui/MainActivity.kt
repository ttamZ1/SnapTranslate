package com.ttamz1.snaptranslate.ui

import android.Manifest
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.projection.MediaProjectionConfig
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
import com.ttamz1.snaptranslate.core.CurrencyConverter
import com.ttamz1.snaptranslate.core.TranslationClient
import com.ttamz1.snaptranslate.core.TranslationEngineConfig
import com.ttamz1.snaptranslate.databinding.ActivityMainBinding
import com.ttamz1.snaptranslate.model.AppPrefs
import com.ttamz1.snaptranslate.model.UiStrings
import com.ttamz1.snaptranslate.service.FloatingTranslateService

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private lateinit var prefs: AppPrefs
    private val testClient = TranslationClient()
    private var updatingSpinners = false
    private var onboardingStep = 0
    private var advancedExpanded = false
    private var historyExpanded = false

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
                "Đã bật bong bóng 文! Chạm 1 lần để dịch đè cả màn hình (giữ nhẹ để khoanh vùng).",
                Toast.LENGTH_SHORT
            ).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        prefs = AppPrefs(this)
        CurrencyConverter.refreshAsyncIfStale()

        requestNotificationPermissionIfNeeded()
        setupControls()
        if (!prefs.onboardingDone) {
            showOnboarding(0)
        } else {
            showHome()
        }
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

    private fun showOnboarding(step: Int) {
        onboardingStep = step
        binding.onboardingContainer.visibility = View.VISIBLE
        binding.homeContainer.visibility = View.GONE
        refreshOnboardingStep()
    }

    private fun showHome() {
        binding.onboardingContainer.visibility = View.GONE
        binding.homeContainer.visibility = View.VISIBLE
        refreshUi()
    }

    private fun refreshOnboardingStep() {
        val ui = UiStrings.of(prefs.targetLang)
        binding.btnObSkip.text = ui.btnSkip
        if (onboardingStep == 0) {
            binding.tvObTitle.text = ui.obStep1Title
            binding.tvObSub.text = ui.obStep1Sub
            binding.spinnerObLang.visibility = View.VISIBLE
            binding.btnObNext.text = ui.btnNext
        } else {
            binding.tvObTitle.text = ui.obStep2Title
            binding.tvObSub.text = ui.obStep2Body
            binding.spinnerObLang.visibility = View.GONE
            binding.btnObNext.text = ui.btnStartNow
        }
    }

    private fun setupControls() {
        val targetNames = AppPrefs.TARGET_LANGUAGES.map { it.second }
        val langIdx = AppPrefs.TARGET_LANGUAGES.indexOfFirst { it.first == prefs.targetLang }.coerceAtLeast(0)

        // Onboarding language spinner
        binding.spinnerObLang.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, targetNames
        )
        binding.spinnerObLang.setSelection(langIdx)
        binding.spinnerObLang.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (updatingSpinners) return
                val chosen = AppPrefs.TARGET_LANGUAGES[pos].first
                if (chosen != prefs.targetLang) {
                    prefs.targetLang = chosen
                    updatingSpinners = true
                    binding.spinnerTargetLang.setSelection(pos)
                    updatingSpinners = false
                    refreshOnboardingStep()
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.btnObSkip.setOnClickListener {
            prefs.onboardingDone = true
            showHome()
        }

        binding.btnObNext.setOnClickListener {
            if (onboardingStep == 0) {
                showOnboarding(1)
            } else {
                prefs.onboardingDone = true
                showHome()
            }
        }

        binding.btnShowGuide.setOnClickListener {
            showOnboarding(0)
        }

        // Collapsible sections on minimalist Home
        binding.btnToggleAdvanced.setOnClickListener {
            advancedExpanded = !advancedExpanded
            binding.advancedContent.visibility = if (advancedExpanded) View.VISIBLE else View.GONE
            val ui = UiStrings.of(prefs.targetLang)
            binding.btnToggleAdvanced.text = if (advancedExpanded) ui.advToggleOpen else ui.advToggleClosed
        }

        binding.tvHistoryHeading.setOnClickListener {
            historyExpanded = !historyExpanded
            binding.historyContainer.visibility = if (historyExpanded) View.VISIBLE else View.GONE
            binding.btnClearHistory.visibility = if (historyExpanded) View.VISIBLE else View.GONE
            if (historyExpanded) renderHistory()
        }

        // Home target language spinner
        binding.spinnerTargetLang.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, targetNames
        )
        binding.spinnerTargetLang.setSelection(langIdx)
        binding.spinnerTargetLang.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (updatingSpinners) return
                val chosen = AppPrefs.TARGET_LANGUAGES[pos].first
                if (chosen != prefs.targetLang) {
                    prefs.targetLang = chosen
                    updatingSpinners = true
                    binding.spinnerObLang.setSelection(pos)
                    updatingSpinners = false
                    refreshUi()
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        // Secondary reverse language spinner
        binding.spinnerSecondaryLang.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, targetNames
        )
        binding.spinnerSecondaryLang.setSelection(
            AppPrefs.TARGET_LANGUAGES.indexOfFirst { it.first == prefs.secondaryLang }.coerceAtLeast(0)
        )
        binding.spinnerSecondaryLang.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                prefs.secondaryLang = AppPrefs.TARGET_LANGUAGES[pos].first
                updateDynamicPairLabel()
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerEngine.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (!updatingSpinners && pos in AppPrefs.ENGINE_IDS.indices) {
                    prefs.translationEngine = AppPrefs.ENGINE_IDS[pos]
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerStyle.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (!updatingSpinners && pos in AppPrefs.STYLE_IDS.indices) {
                    prefs.translationStyle = AppPrefs.STYLE_IDS[pos]
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerCurrency.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (!updatingSpinners && pos in AppPrefs.CURRENCY_OPTIONS.indices) {
                    prefs.currencyTarget = AppPrefs.CURRENCY_OPTIONS[pos].first
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerCurrencyMode.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (!updatingSpinners && pos in AppPrefs.CURRENCY_MODE_IDS.indices) {
                    prefs.currencyMode = AppPrefs.CURRENCY_MODE_IDS[pos]
                }
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerOcrScript.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, AppPrefs.OCR_SCRIPTS.map { it.second }
        )
        binding.spinnerOcrScript.setSelection(
            AppPrefs.OCR_SCRIPTS.indexOfFirst { it.first == prefs.ocrScript }.coerceAtLeast(0)
        )
        binding.spinnerOcrScript.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                prefs.ocrScript = AppPrefs.OCR_SCRIPTS[pos].first
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.spinnerAiProvider.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                if (updatingSpinners || pos !in AppPrefs.AI_PROVIDERS.indices) return
                val spec = AppPrefs.AI_PROVIDERS[pos]
                if (spec.id != prefs.aiProvider) {
                    prefs.aiProvider = spec.id
                    binding.etAiModel.setText(spec.defaultModel)
                    if (spec.showBaseUrl && binding.etAiUrl.text.isNullOrBlank()) {
                        binding.etAiUrl.setText(spec.baseUrl)
                    }
                }
                syncAiUrlVisibility(spec.showBaseUrl)
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        binding.etAiKey.setText(prefs.aiApiKey)
        binding.etAiModel.setText(prefs.aiModel)
        binding.etAiUrl.setText(prefs.aiBaseUrl)
        binding.etGlossary.setText(prefs.glossaryText)

        binding.btnGetKey.setOnClickListener {
            val pos = binding.spinnerAiProvider.selectedItemPosition.coerceIn(0, AppPrefs.AI_PROVIDERS.lastIndex)
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(AppPrefs.AI_PROVIDERS[pos].keyUrl)))
        }

        binding.btnSaveAi.setOnClickListener {
            saveAiDraftToPrefs()
            Toast.makeText(this, UiStrings.of(prefs.targetLang).aiSavedToast, Toast.LENGTH_SHORT).show()
        }

        binding.btnTestAi.setOnClickListener {
            val draft = buildDraftEngineConfig()
            val ui = UiStrings.of(prefs.targetLang)
            binding.tvAiTestStatus.visibility = View.VISIBLE
            binding.tvAiTestStatus.setTextColor(Color.parseColor("#7DD3FC"))
            binding.tvAiTestStatus.text = ui.aiTesting
            binding.btnTestAi.isEnabled = false

            Thread {
                val (ok, msg, ms) = testClient.testAiConnection(draft, prefs.targetLang)
                runOnUiThread {
                    binding.btnTestAi.isEnabled = true
                    binding.tvAiTestStatus.visibility = View.VISIBLE
                    if (ok) {
                        binding.tvAiTestStatus.setTextColor(Color.parseColor("#4ADE80"))
                        binding.tvAiTestStatus.text = "✓ ${ms}ms · $msg"
                    } else {
                        binding.tvAiTestStatus.setTextColor(Color.parseColor("#F87171"))
                        binding.tvAiTestStatus.text = "✕ $msg"
                    }
                }
            }.start()
        }

        binding.switchInPlace.isChecked = prefs.inPlaceByDefault
        binding.switchInPlace.setOnCheckedChangeListener { _, checked -> prefs.inPlaceByDefault = checked }

        binding.switchAutoFlip.isChecked = prefs.smartAutoFlip
        binding.switchAutoFlip.setOnCheckedChangeListener { _, checked -> prefs.smartAutoFlip = checked }

        binding.btnGrantOverlay.setOnClickListener {
            startActivity(
                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))
            )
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
                Toast.makeText(this, "Hãy cấp quyền Hiển thị trên ứng dụng khác trước.", Toast.LENGTH_SHORT).show()
                startActivity(
                    Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))
                )
                return@setOnClickListener
            }

            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            val captureIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                mpm.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
            } else {
                mpm.createScreenCaptureIntent()
            }
            projectionLauncher.launch(captureIntent)
        }

        binding.btnClearHistory.setOnClickListener {
            prefs.clearHistory()
            renderHistory()
        }
    }

    private fun buildDraftEngineConfig(): TranslationEngineConfig {
        val pos = binding.spinnerAiProvider.selectedItemPosition.coerceIn(0, AppPrefs.AI_PROVIDERS.lastIndex)
        val spec = AppPrefs.AI_PROVIDERS[pos]
        return TranslationEngineConfig(
            engine = "ai",
            style = prefs.translationStyle,
            aiProviderId = spec.id,
            aiProtocol = spec.protocol,
            aiBaseUrl = if (spec.showBaseUrl && !binding.etAiUrl.text.isNullOrBlank()) {
                binding.etAiUrl.text.toString().trim()
            } else {
                spec.baseUrl
            },
            aiApiKey = binding.etAiKey.text.toString().trim(),
            aiModel = binding.etAiModel.text.toString().trim().ifBlank { spec.defaultModel },
            aiBadge = spec.shortBadge,
            requiresKey = spec.requiresKey,
            glossaryText = binding.etGlossary.text.toString(),
            currencyTarget = prefs.currencyTarget,
            currencyMode = prefs.currencyMode
        )
    }

    private fun saveAiDraftToPrefs() {
        val pos = binding.spinnerAiProvider.selectedItemPosition.coerceIn(0, AppPrefs.AI_PROVIDERS.lastIndex)
        val spec = AppPrefs.AI_PROVIDERS[pos]
        prefs.aiProvider = spec.id
        prefs.aiApiKey = binding.etAiKey.text.toString().trim()
        prefs.aiModel = binding.etAiModel.text.toString().trim().ifBlank { spec.defaultModel }
        prefs.aiBaseUrl = binding.etAiUrl.text.toString().trim()
        prefs.glossaryText = binding.etGlossary.text.toString()
        if (prefs.toEngineConfig().hasAiReady() && prefs.translationEngine in listOf("microsoft", "google")) {
            prefs.translationEngine = "auto"
            refreshUi()
        }
    }

    private fun syncAiUrlVisibility(show: Boolean) {
        val v = if (show) View.VISIBLE else View.GONE
        binding.tvLblAiUrl.visibility = v
        binding.etAiUrl.visibility = v
    }

    private fun updateDynamicPairLabel() {
        val ui = UiStrings.of(prefs.targetLang)
        val pair = "${AppPrefs.displayName(prefs.targetLang)} ⇄ ${AppPrefs.displayName(prefs.secondaryLang)}"
        binding.switchAutoFlip.text = ui.swAutoFlip.replace("{pair}", pair)
    }

    private fun refreshUi() {
        val ui = UiStrings.of(prefs.targetLang)
        val isVi = prefs.targetLang.substringBefore("-").equals("vi", ignoreCase = true)
        val hasOverlay = Settings.canDrawOverlays(this)
        val running = FloatingTranslateService.isRunning

        if (binding.onboardingContainer.visibility == View.VISIBLE) {
            refreshOnboardingStep()
        }

        binding.tvSubtitle.text = ui.subtitle
        binding.tvLblTargetLang.text = ui.lblTargetLang
        binding.tvLblSecondaryLang.text = ui.lblSecondaryLang
        binding.tvLblEngine.text = ui.lblEngine
        binding.tvLblStyle.text = ui.lblStyle
        binding.tvLblCurrency.text = ui.lblCurrency
        binding.tvLblCurrencyMode.text = ui.lblCurrencyMode
        binding.tvLblOcrScript.text = ui.lblOcrScript
        binding.switchInPlace.text = ui.swInPlace
        updateDynamicPairLabel()
        binding.btnToggleAdvanced.text = if (advancedExpanded) ui.advToggleOpen else ui.advToggleClosed

        updatingSpinners = true
        binding.spinnerEngine.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, ui.engineLabels
        )
        binding.spinnerEngine.setSelection(
            AppPrefs.ENGINE_IDS.indexOf(prefs.translationEngine).coerceAtLeast(0)
        )

        binding.spinnerStyle.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, ui.styleLabels
        )
        binding.spinnerStyle.setSelection(
            AppPrefs.STYLE_IDS.indexOf(prefs.translationStyle).coerceAtLeast(0)
        )

        val currencyLabels = AppPrefs.CURRENCY_OPTIONS.map { (code, label) ->
            when (code) {
                "auto" -> ui.currencyAutoLabel
                "off" -> ui.currencyOffLabel
                else -> label
            }
        }
        binding.spinnerCurrency.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, currencyLabels
        )
        binding.spinnerCurrency.setSelection(
            AppPrefs.CURRENCY_OPTIONS.indexOfFirst { it.first == prefs.currencyTarget }.coerceAtLeast(0)
        )

        binding.spinnerCurrencyMode.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, ui.currencyModeLabels
        )
        binding.spinnerCurrencyMode.setSelection(
            AppPrefs.CURRENCY_MODE_IDS.indexOf(prefs.currencyMode).coerceAtLeast(0)
        )

        val providerNames = AppPrefs.AI_PROVIDERS.map { if (isVi) it.nameVi else it.nameEn }
        binding.spinnerAiProvider.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, providerNames
        )
        val provIdx = AppPrefs.AI_PROVIDERS.indexOfFirst { it.id == prefs.aiProvider }.coerceAtLeast(0)
        binding.spinnerAiProvider.setSelection(provIdx)
        syncAiUrlVisibility(AppPrefs.AI_PROVIDERS[provIdx].showBaseUrl)
        updatingSpinners = false

        binding.tvLblAiProvider.text = ui.lblAiProvider
        binding.tvLblAiKey.text = ui.lblAiKey
        binding.etAiKey.hint = ui.aiKeyHint
        binding.btnGetKey.text = ui.btnGetKey
        binding.tvLblAiModel.text = ui.lblAiModel
        binding.tvLblAiUrl.text = ui.lblAiUrl
        binding.tvLblGlossary.text = ui.lblGlossary
        binding.btnTestAi.text = ui.btnTestAi
        binding.btnSaveAi.text = ui.btnSaveAi

        binding.tvHistoryHeading.text = "▸ ${ui.historyHeading}"
        binding.btnClearHistory.text = ui.btnClear
        binding.btnGrantOverlay.text = ui.btnGrantOverlay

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

        if (historyExpanded) renderHistory()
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
