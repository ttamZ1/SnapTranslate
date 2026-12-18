package com.ttamz1.snaptranslate.model

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

data class HistoryItem(
    val timestamp: Long,
    val sourceLang: String,
    val targetLang: String,
    val original: String,
    val translated: String
)

class AppPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("snap_translate_prefs", Context.MODE_PRIVATE)

    var targetLang: String
        get() = prefs.getString("target_lang", "vi") ?: "vi"
        set(value) = prefs.edit().putString("target_lang", value).apply()

    var secondaryLang: String
        get() = prefs.getString("secondary_lang", "en") ?: "en"
        set(value) = prefs.edit().putString("secondary_lang", value).apply()

    var ocrScript: String
        get() = prefs.getString("ocr_script", "auto") ?: "auto"
        set(value) = prefs.edit().putString("ocr_script", value).apply()

    var inPlaceByDefault: Boolean
        get() = prefs.getBoolean("in_place_default", false)
        set(value) = prefs.edit().putBoolean("in_place_default", value).apply()

    var smartAutoFlip: Boolean
        get() = prefs.getBoolean("smart_auto_flip", true)
        set(value) = prefs.edit().putBoolean("smart_auto_flip", value).apply()

    fun addHistory(sourceLang: String, targetLang: String, original: String, translated: String) {
        val cleanOrig = original.trim()
        val cleanTrans = translated.trim()
        if (cleanOrig.isEmpty() || cleanTrans.isEmpty()) return

        val list = getHistory().toMutableList()
        if (list.firstOrNull()?.original == cleanOrig && list.firstOrNull()?.targetLang == targetLang) {
            return
        }
        list.add(
            0,
            HistoryItem(
                timestamp = System.currentTimeMillis(),
                sourceLang = sourceLang,
                targetLang = targetLang,
                original = cleanOrig,
                translated = cleanTrans
            )
        )
        val trimmed = list.take(60)
        val arr = JSONArray()
        for (item in trimmed) {
            arr.put(
                JSONObject().apply {
                    put("ts", item.timestamp)
                    put("sl", item.sourceLang)
                    put("tl", item.targetLang)
                    put("orig", item.original)
                    put("trans", item.translated)
                }
            )
        }
        prefs.edit().putString("history_json", arr.toString()).apply()
    }

    fun getHistory(): List<HistoryItem> {
        val raw = prefs.getString("history_json", null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    add(
                        HistoryItem(
                            timestamp = obj.optLong("ts"),
                            sourceLang = obj.optString("sl", "auto"),
                            targetLang = obj.optString("tl", "vi"),
                            original = obj.optString("orig"),
                            translated = obj.optString("trans")
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun clearHistory() {
        prefs.edit().remove("history_json").apply()
    }

    companion object {
        val TARGET_LANGUAGES = listOf(
            "vi" to "Tiếng Việt",
            "en" to "English",
            "zh-CN" to "中文 (简体)",
            "zh-TW" to "繁體中文",
            "ja" to "日本語",
            "ko" to "한국어",
            "th" to "ไทย",
            "id" to "Bahasa Indonesia",
            "ms" to "Bahasa Melayu",
            "tl" to "Filipino",
            "km" to "ភាសាខ្មែរ",
            "lo" to "ລາວ",
            "my" to "မြန်မာ",
            "fr" to "Français",
            "de" to "Deutsch",
            "es" to "Español",
            "pt" to "Português",
            "it" to "Italiano",
            "ru" to "Русский",
            "uk" to "Українська",
            "pl" to "Polski",
            "nl" to "Nederlands",
            "sv" to "Svenska",
            "tr" to "Türkçe",
            "ar" to "العربية",
            "hi" to "हिन्दी",
            "bn" to "বাংলা",
            "el" to "Ελληνικά",
            "cs" to "Čeština",
            "ro" to "Română"
        )

        val OCR_SCRIPTS = listOf(
            "auto" to "Tự động / Auto",
            "latin" to "Latin (EN / VI / FR / DE / ES...)",
            "chinese" to "中文 (Chinese)",
            "japanese" to "日本語 (Japanese)",
            "korean" to "한국어 (Korean)"
        )

        fun displayName(code: String): String {
            return TARGET_LANGUAGES.firstOrNull { it.first == code }?.second ?: code.uppercase()
        }
    }
}
