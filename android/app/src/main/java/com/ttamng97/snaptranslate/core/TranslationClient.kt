package com.ttamng97.snaptranslate.core

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.LinkedHashMap

data class TranslationResult(
    val translatedText: String,
    val detectedSource: String,
    val targetLang: String,
    val provider: String,
    val autoFlipped: Boolean = false
)

class TranslationClient(private val cacheCapacity: Int = 150) {
    private val cacheLock = Any()
    private val cache = object : LinkedHashMap<String, TranslationResult>(cacheCapacity, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, TranslationResult>?): Boolean {
            return size > cacheCapacity
        }
    }

    fun translate(
        text: String,
        targetLang: String = "vi",
        sourceLang: String = "auto",
        smartAutoFlip: Boolean = true,
        secondaryLang: String = "en"
    ): TranslationResult {
        val cleaned = text.trim()
        if (cleaned.isEmpty()) {
            return TranslationResult("", sourceLang, targetLang, "none")
        }

        val first = translateOnce(cleaned, targetLang, sourceLang)
        if (
            smartAutoFlip &&
            sourceLang == "auto" &&
            secondaryLang.isNotBlank() &&
            !sameBaseLang(targetLang, secondaryLang) &&
            sameBaseLang(first.detectedSource, targetLang)
        ) {
            val flipped = translateOnce(cleaned, secondaryLang, first.detectedSource)
            return TranslationResult(
                translatedText = flipped.translatedText,
                detectedSource = first.detectedSource,
                targetLang = secondaryLang,
                provider = flipped.provider,
                autoFlipped = true
            )
        }
        return first
    }

    private fun translateOnce(text: String, targetLang: String, sourceLang: String): TranslationResult {
        val key = "$sourceLang|$targetLang|$text"
        synchronized(cacheLock) {
            cache[key]?.let { return it }
        }

        val result = translateGoogleClients5(text, targetLang, sourceLang)
            ?: translateGoogleGtx(text, targetLang, sourceLang)
            ?: translateMyMemory(text, targetLang, sourceLang)
            ?: throw RuntimeException("Không thể kết nối dịch vụ dịch thuật. Kiểm tra mạng Internet.")

        synchronized(cacheLock) {
            cache[key] = result
        }
        return result
    }

    private fun translateGoogleClients5(
        text: String,
        targetLang: String,
        sourceLang: String
    ): TranslationResult? {
        return try {
            val q = URLEncoder.encode(text, "UTF-8")
            val url = "https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=$sourceLang&tl=$targetLang&q=$q"
            val body = httpGet(url) ?: return null
            parseClients5Response(body, targetLang, sourceLang)
        } catch (_: Exception) {
            null
        }
    }

    private fun translateGoogleGtx(
        text: String,
        targetLang: String,
        sourceLang: String
    ): TranslationResult? {
        return try {
            val q = URLEncoder.encode(text, "UTF-8")
            val url = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=$sourceLang&tl=$targetLang&dt=t&q=$q"
            val body = httpGet(url) ?: return null
            parseGtxResponse(body, targetLang, sourceLang)
        } catch (_: Exception) {
            null
        }
    }

    private fun translateMyMemory(
        text: String,
        targetLang: String,
        sourceLang: String
    ): TranslationResult? {
        return try {
            val src = if (sourceLang == "auto") guessLangFromScript(text) else sourceLang
            val q = URLEncoder.encode(text.take(480), "UTF-8")
            val url = "https://api.mymemory.translated.net/get?q=$q&langpair=$src|$targetLang"
            val body = httpGet(url) ?: return null
            val obj = JSONObject(body)
            val translated = obj.optJSONObject("responseData")?.optString("translatedText")?.trim()
            if (translated.isNullOrEmpty()) return null
            TranslationResult(translated, src, targetLang, "MyMemory")
        } catch (_: Exception) {
            null
        }
    }

    private fun httpGet(urlString: String): String? {
        val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 6000
            readTimeout = 8000
            setRequestProperty(
                "User-Agent",
                "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36"
            )
        }
        return try {
            if (conn.responseCode in 200..299) {
                conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            } else {
                null
            }
        } finally {
            conn.disconnect()
        }
    }

    companion object {
        fun sameBaseLang(a: String, b: String): Boolean {
            return a.substringBefore("-").equals(b.substringBefore("-"), ignoreCase = true)
        }

        fun guessLangFromScript(text: String): String {
            if (Regex("[\\u3040-\\u30ff]").containsMatchIn(text)) return "ja"
            if (Regex("[\\uac00-\\ud7af]").containsMatchIn(text)) return "ko"
            if (Regex("[\\u4e00-\\u9fff]").containsMatchIn(text)) return "zh-CN"
            if (Regex("[\\u0400-\\u04ff]").containsMatchIn(text)) return "ru"
            if (Regex("[\\u0e00-\\u0e7f]").containsMatchIn(text)) return "th"
            if (Regex("[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]").containsMatchIn(text)) {
                return "vi"
            }
            return "en"
        }

        fun parseClients5Response(
            body: String,
            targetLang: String,
            sourceLang: String
        ): TranslationResult? {
            val arr = JSONArray(body)
            if (arr.length() == 0) return null
            val first = arr.get(0)
            val translated: String
            val detected: String
            when (first) {
                is JSONArray -> {
                    translated = first.optString(0).trim()
                    detected = first.optString(1).ifBlank { sourceLang }
                }
                is String -> {
                    translated = first.trim()
                    detected = sourceLang
                }
                else -> return null
            }
            if (translated.isEmpty()) return null
            return TranslationResult(translated, detected, targetLang, "Google Translate")
        }

        fun parseGtxResponse(
            body: String,
            targetLang: String,
            sourceLang: String
        ): TranslationResult? {
            val arr = JSONArray(body)
            val segments = arr.optJSONArray(0) ?: return null
            val sb = StringBuilder()
            for (i in 0 until segments.length()) {
                val seg = segments.optJSONArray(i)
                val part = seg?.optString(0) ?: continue
                sb.append(part)
            }
            val translated = sb.toString().trim()
            if (translated.isEmpty()) return null
            val detected = arr.optString(2).ifBlank { sourceLang }
            return TranslationResult(translated, detected, targetLang, "Google Translate")
        }
    }
}
