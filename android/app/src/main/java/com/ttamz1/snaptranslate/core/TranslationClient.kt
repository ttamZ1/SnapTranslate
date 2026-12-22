package com.ttamz1.snaptranslate.core

import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStreamWriter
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

data class TranslationEngineConfig(
    val engine: String = "auto", // auto | ai | microsoft | google | deepl
    val style: String = "natural", // natural | formal | concise | literal
    val aiProviderId: String = "gemini",
    val aiProtocol: String = "gemini", // gemini | openai | deepl
    val aiBaseUrl: String = "https://generativelanguage.googleapis.com/v1beta",
    val aiApiKey: String = "",
    val aiModel: String = "gemini-2.5-flash-lite",
    val aiBadge: String = "Gemini",
    val requiresKey: Boolean = true,
    val glossaryText: String = "",
    val currencyTarget: String = "auto",
    val currencyMode: String = "smart"
) {
    fun hasAiReady(): Boolean {
        return if (requiresKey) aiApiKey.isNotBlank() else aiBaseUrl.isNotBlank()
    }
}

class TranslationClient(private val cacheCapacity: Int = 180) {
    private val cacheLock = Any()
    private val cache = object : LinkedHashMap<String, TranslationResult>(cacheCapacity, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, TranslationResult>?): Boolean {
            return size > cacheCapacity
        }
    }

    fun clearCache() {
        synchronized(cacheLock) { cache.clear() }
    }

    fun translate(
        text: String,
        targetLang: String = "vi",
        sourceLang: String = "auto",
        smartAutoFlip: Boolean = true,
        secondaryLang: String = "en",
        engineConfig: TranslationEngineConfig = TranslationEngineConfig()
    ): TranslationResult {
        val cleaned = text.trim()
        if (cleaned.isEmpty()) {
            return TranslationResult("", sourceLang, targetLang, "none")
        }

        val mode = resolveEffectiveMode(engineConfig)
        val glossary = parseGlossary(engineConfig.glossaryText)
        val sig = "$mode|${engineConfig.aiProviderId}|${engineConfig.aiModel}|${engineConfig.style}|${engineConfig.currencyTarget}|${engineConfig.currencyMode}|${glossary.hashCode()}"

        // 1. Smart AI / DeepL path (1 round-trip auto-flip!)
        if (mode == "ai" || mode == "deepl") {
            val cacheKey = "$sig|$sourceLang|$targetLang|$smartAutoFlip|$secondaryLang|$cleaned"
            synchronized(cacheLock) { cache[cacheKey]?.let { return it } }
            val aiRes = runCatching {
                translateWithAiOrDeepL(
                    cleaned, targetLang, sourceLang, smartAutoFlip, secondaryLang, engineConfig, glossary
                )
            }.getOrNull()
            if (aiRes != null) {
                synchronized(cacheLock) { cache[cacheKey] = aiRes }
                return aiRes
            }
        }

        val preferGoogle = mode == "google"
        // Single-hop local auto-flip short-circuit (2x faster VI->EN / CJK->EN on mobile!)
        if (
            smartAutoFlip &&
            sourceLang == "auto" &&
            secondaryLang.isNotBlank() &&
            !sameBaseLang(targetLang, secondaryLang)
        ) {
            val localHint = explicitScriptHintForEdge(cleaned).ifEmpty {
                if (isLikelyVietnamese(cleaned)) "vi" else ""
            }
            if (localHint.isNotEmpty() && sameBaseLang(normEdgeDetected(localHint), targetLang)) {
                val detLocal = normEdgeDetected(localHint)
                val flipped = translateOnceFree(cleaned, secondaryLang, detLocal, sig, preferGoogle, glossary, engineConfig)
                return flipped.copy(detectedSource = detLocal, autoFlipped = true)
            }
        }

        val first = translateOnceFree(cleaned, targetLang, sourceLang, sig, preferGoogle, glossary, engineConfig)
        if (
            smartAutoFlip &&
            sourceLang == "auto" &&
            secondaryLang.isNotBlank() &&
            !sameBaseLang(targetLang, secondaryLang) &&
            sameBaseLang(first.detectedSource, targetLang)
        ) {
            val flipped = translateOnceFree(cleaned, secondaryLang, first.detectedSource, sig, preferGoogle, glossary, engineConfig)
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

    fun testAiConnection(
        engineConfig: TranslationEngineConfig,
        targetLang: String = "vi"
    ): Triple<Boolean, String, Long> {
        val sample = if (targetLang.startsWith("vi")) "team 25刀一个席位" else "Hello, how is your day going?"
        val glossary = parseGlossary(engineConfig.glossaryText)
        val t0 = System.currentTimeMillis()
        return try {
            val out = translateWithAiOrDeepL(
                text = sample,
                targetLang = targetLang,
                sourceLang = "auto",
                smartAutoFlip = false,
                secondaryLang = "en",
                cfg = engineConfig,
                glossary = glossary
            )
            val ms = System.currentTimeMillis() - t0
            Triple(true, "${out.provider}: \"${out.translatedText}\"", ms)
        } catch (e: Exception) {
            val ms = System.currentTimeMillis() - t0
            Triple(false, e.message ?: "Connection failed", ms)
        }
    }

    private fun resolveEffectiveMode(cfg: TranslationEngineConfig): String {
        return when (cfg.engine.lowercase()) {
            "google" -> "google"
            "microsoft" -> "microsoft"
            "deepl" -> if (cfg.aiApiKey.isNotBlank()) "deepl" else "microsoft"
            "ai" -> if (cfg.hasAiReady()) {
                if (cfg.aiProtocol == "deepl") "deepl" else "ai"
            } else "microsoft"
            else -> if (cfg.hasAiReady()) {
                if (cfg.aiProtocol == "deepl") "deepl" else "ai"
            } else "microsoft"
        }
    }

    private fun translateOnceFree(
        text: String,
        targetLang: String,
        sourceLang: String,
        sig: String,
        preferGoogle: Boolean,
        glossary: List<Pair<String, String>>,
        cfg: TranslationEngineConfig = TranslationEngineConfig()
    ): TranslationResult {
        val key = "$sig|free|$sourceLang|$targetLang|$text"
        synchronized(cacheLock) { cache[key]?.let { return it } }

        val normalized = normalizeChatSlang(text)
        val (currPrepped, currRestores) = CurrencyConverter.prepareForMt(
            normalized, cfg.currencyTarget, targetLang, cfg.currencyMode
        )
        val (shielded, glossRestores) = applyGlossaryShield(currPrepped, glossary, targetLang)
        val restores = glossRestores + currRestores

        var raw: TranslationResult? = null
        if (!preferGoogle) {
            raw = translateMicrosoftEdge(shielded, text, targetLang, sourceLang)
        }
        if (raw == null) {
            raw = translateGoogleClients5(shielded, targetLang, sourceLang)
                ?: translateGoogleGtx(shielded, targetLang, sourceLang)
        }
        if (raw == null && preferGoogle) {
            raw = translateMicrosoftEdge(shielded, text, targetLang, sourceLang)
        }
        if (raw == null) {
            raw = translateMyMemory(shielded, targetLang, sourceLang)
        }
        val finalRaw = raw ?: throw RuntimeException("Không thể kết nối dịch vụ dịch thuật. Kiểm tra mạng Internet.")
        val result = finalRaw.copy(translatedText = restoreGlossaryShield(finalRaw.translatedText, restores))

        synchronized(cacheLock) { cache[key] = result }
        return result
    }

    private fun translateWithAiOrDeepL(
        text: String,
        targetLang: String,
        sourceLang: String,
        smartAutoFlip: Boolean,
        secondaryLang: String,
        cfg: TranslationEngineConfig,
        glossary: List<Pair<String, String>>
    ): TranslationResult {
        if (cfg.aiProtocol == "deepl") {
            return translateDeepL(text, targetLang, sourceLang, smartAutoFlip, secondaryLang, cfg)
        }

        val effTgt = if (smartAutoFlip && sourceLang == "auto" && secondaryLang.isNotBlank() && !sameBaseLang(targetLang, secondaryLang)) {
            val lh = explicitScriptHintForEdge(text).ifEmpty { if (isLikelyVietnamese(text)) "vi" else "" }
            if (lh.isNotEmpty() && sameBaseLang(normEdgeDetected(lh), targetLang)) secondaryLang else targetLang
        } else targetLang
        val currHints = CurrencyConverter.buildAiHints(text, cfg.currencyTarget, effTgt, cfg.currencyMode)
        val sysPrompt = buildAiSystemPrompt(targetLang, sourceLang, cfg.style, smartAutoFlip, secondaryLang, glossary, text, currHints)
        val rawContent = if (cfg.aiProtocol == "gemini") {
            callGemini(cfg, sysPrompt, text)
        } else {
            callOpenAiCompat(cfg, sysPrompt, text)
        }

        val parsed = extractJsonObject(rawContent)
        if (parsed != null) {
            val outText = parsed.optString("out", "").trim()
            if (outText.isNotEmpty()) {
                val det = parsed.optString("src", sourceLang).ifBlank { sourceLang }
                val flipped = parsed.optBoolean("flipped", false)
                val finalTgt = if (flipped && smartAutoFlip && secondaryLang.isNotBlank()) secondaryLang else targetLang
                return TranslationResult(outText, det, finalTgt, "AI · ${cfg.aiBadge}", flipped)
            }
        }
        val plain = stripThinkingAndFences(rawContent).trim().trim('"')
        if (plain.isEmpty()) throw RuntimeException("Empty AI translation")
        return TranslationResult(plain, sourceLang, targetLang, "AI · ${cfg.aiBadge}", false)
    }

    private fun callGemini(cfg: TranslationEngineConfig, sysPrompt: String, userText: String): String {
        if (cfg.aiApiKey.isBlank()) throw RuntimeException("Missing Gemini API key")
        val base = cfg.aiBaseUrl.trimEnd('/')
        val url = "$base/models/${cfg.aiModel}:generateContent?key=${URLEncoder.encode(cfg.aiApiKey, "UTF-8")}"
        val payload = JSONObject().apply {
            put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", sysPrompt))))
            put("contents", JSONArray().put(JSONObject().apply {
                put("role", "user")
                put("parts", JSONArray().put(JSONObject().put("text", userText)))
            }))
            put("generationConfig", JSONObject().apply {
                put("temperature", 0.15)
                put("maxOutputTokens", 1024)
                put("responseMimeType", "application/json")
            })
        }
        val respBody = httpPostJson(url, payload.toString(), emptyMap(), timeoutMs = 18000)
            ?: throw RuntimeException("Gemini API error")
        val root = JSONObject(respBody)
        val parts = root.optJSONArray("candidates")?.optJSONObject(0)
            ?.optJSONObject("content")?.optJSONArray("parts") ?: throw RuntimeException("No Gemini response")
        val sb = StringBuilder()
        for (i in 0 until parts.length()) {
            sb.append(parts.optJSONObject(i)?.optString("text") ?: "")
        }
        return sb.toString().trim()
    }

    private fun callOpenAiCompat(cfg: TranslationEngineConfig, sysPrompt: String, userText: String): String {
        val base = cfg.aiBaseUrl.trimEnd('/')
        val url = "$base/chat/completions"
        val headers = mutableMapOf<String, String>()
        if (cfg.aiApiKey.isNotBlank()) {
            headers["Authorization"] = "Bearer ${cfg.aiApiKey}"
        }
        val payload = JSONObject().apply {
            put("model", cfg.aiModel)
            put("temperature", 0.15)
            put("max_tokens", 1024)
            put("messages", JSONArray().apply {
                put(JSONObject().put("role", "system").put("content", sysPrompt))
                put(JSONObject().put("role", "user").put("content", userText))
            })
        }
        val respBody = httpPostJson(url, payload.toString(), headers, timeoutMs = 20000)
            ?: throw RuntimeException("AI server error")
        val root = JSONObject(respBody)
        return root.optJSONArray("choices")?.optJSONObject(0)
            ?.optJSONObject("message")?.optString("content", "")?.trim()
            ?: throw RuntimeException("Empty AI choices")
    }

    private fun translateDeepL(
        text: String,
        targetLang: String,
        sourceLang: String,
        smartAutoFlip: Boolean,
        secondaryLang: String,
        cfg: TranslationEngineConfig
    ): TranslationResult {
        if (cfg.aiApiKey.isBlank()) throw RuntimeException("Missing DeepL key")
        val first = callDeepLOnce(cfg.aiApiKey, text, targetLang, sourceLang, cfg.style)
        if (
            smartAutoFlip &&
            sourceLang == "auto" &&
            secondaryLang.isNotBlank() &&
            !sameBaseLang(targetLang, secondaryLang) &&
            sameBaseLang(first.detectedSource, targetLang)
        ) {
            val flipped = callDeepLOnce(cfg.aiApiKey, text, secondaryLang, first.detectedSource, cfg.style)
            return flipped.copy(detectedSource = first.detectedSource, autoFlipped = true)
        }
        return first
    }

    private fun callDeepLOnce(
        apiKey: String,
        text: String,
        targetLang: String,
        sourceLang: String,
        style: String
    ): TranslationResult {
        val url = if (apiKey.endsWith(":fx")) {
            "https://api-free.deepl.com/v2/translate"
        } else {
            "https://api.deepl.com/v2/translate"
        }
        val mappedTgt = when (targetLang) {
            "en" -> "EN-US"
            "zh-CN" -> "ZH-HANS"
            "zh-TW" -> "ZH-HANT"
            "pt" -> "PT-BR"
            else -> targetLang.substringBefore("-").uppercase()
        }
        val payload = JSONObject().apply {
            put("text", JSONArray().put(text))
            put("target_lang", mappedTgt)
            if (sourceLang.isNotBlank() && sourceLang != "auto") {
                put("source_lang", sourceLang.substringBefore("-").uppercase())
            }
            if (style == "formal") put("formality", "prefer_more")
            if (style == "natural") put("formality", "prefer_less")
        }
        val body = httpPostJson(
            url,
            payload.toString(),
            mapOf("Authorization" to "DeepL-Auth-Key $apiKey"),
            timeoutMs = 15000
        ) ?: throw RuntimeException("DeepL API error")
        val tr = JSONObject(body).optJSONArray("translations")?.optJSONObject(0)
            ?: throw RuntimeException("Invalid DeepL response")
        val out = tr.optString("text", "").trim()
        val det = tr.optString("detected_source_language", sourceLang).lowercase()
        return TranslationResult(out, det, targetLang, "DeepL")
    }

    private fun translateMicrosoftEdge(
        shieldedText: String,
        originalText: String,
        targetLang: String,
        sourceLang: String
    ): TranslationResult? {
        return try {
            val edgeTo = toEdgeLang(targetLang)
            val fromHint = if (sourceLang.isNotBlank() && sourceLang != "auto") {
                toEdgeLang(sourceLang)
            } else {
                explicitScriptHintForEdge(originalText)
            }
            val url = buildString {
                append("https://edge.microsoft.com/translate/translatetext?to=")
                append(URLEncoder.encode(edgeTo, "UTF-8"))
                append("&isEnterpriseClient=false")
                if (fromHint.isNotEmpty()) {
                    append("&from=")
                    append(URLEncoder.encode(fromHint, "UTF-8"))
                }
            }
            val body = httpPostJson(url, JSONArray().put(shieldedText).toString(), emptyMap(), timeoutMs = 8000)
                ?: return null
            parseMicrosoftEdgeResponse(body, targetLang, fromHint.ifEmpty { sourceLang })
        } catch (_: Exception) {
            null
        }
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

    private fun httpPostJson(
        urlString: String,
        jsonBody: String,
        extraHeaders: Map<String, String>,
        timeoutMs: Int = 12000
    ): String? {
        val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 6000
            readTimeout = timeoutMs
            setRequestProperty("Content-Type", "application/json; charset=UTF-8")
            setRequestProperty(
                "User-Agent",
                "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36"
            )
            extraHeaders.forEach { (k, v) -> setRequestProperty(k, v) }
        }
        return try {
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(jsonBody) }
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
        private val THINK_RE = Regex("<think>.*?</think>", setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE))
        private val FENCE_RE = Regex("^```(?:json)?\\s*|\\s*```$", RegexOption.IGNORE_CASE)
        private val VI_DIAC_RE = Regex("[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]")
        private val VI_TONE_RE = Regex("[àáãèéìíòóõùúýÀÁÃÈÉÌÍÒÓÕÙÚÝ]")
        private val VI_ACCENT_WORD_RE = Regex("(?<!\\w)(?:gì|có|là|và|của|này|nhé|nha|chỉ|rất|mà|vì|từ|về|đó|nó|họ|tôi|mình|nhưng|còn|chưa|rồi|làm|nói|đi|lại|quá|nhiều|sao|thì|không|được|vậy)(?!\\w)", RegexOption.IGNORE_CASE)
        private val VI_SHORTHAND_MARKERS_RE = Regex("\\b(?:mng|mn|hnay|hqua|hqa|ngmai|chx|nma|trc|ntn|trl|cty|sdt|sđt|stk|hsd|hdsd|ksao|xloi|bthg|bth|thgian|tgian|nhìu|nhiu|ngta|cbi|cbị|ktra|đag|dag|cug|cũg|cx|đc|dc|ko|k0|khong|hok|hông|mik|mjh|mk|tks|lun|bik|bít|rùi|ròi|đchi|cviec|vđề|vđ|kđc|kdc|kođc|tnhien|nhg|nhưg|đúg|đug|ae|ace)\\b", RegexOption.IGNORE_CASE)
        private val VI_COMMON_RE = Regex("\\b(?:khong|duoc|minh|loai|rieng|nhien|nhung|viet|dong|cho|voi|nay|kia|sao|nao|nhieu|gui|xem|thu|nhe|nha|oi|luon|chua|roi|khac|qua|rat|dep|tot|nhanh|cham|dang|cung|lam|xong|chao|cam|xin|loi|khach|hang|tien|ngay|mai|sang|chieu|toi|gio|phut|chut|nua|dau|vay|nhau|cua)\\b", RegexOption.IGNORE_CASE)
        private val EN_STRONG_RE = Regex("\\b(?:the|is|are|was|were|please|with|from|this|that|have|has|your|will|would|should|could|about|there|their|which|because|thanks|hello)\\b", RegexOption.IGNORE_CASE)
        private val CJK_RE = Regex("[\\u4e00-\\u9fff]")

        private val VI_EXACT_MAP: List<Pair<Regex, String>> = listOf(
            "kođc" to "không được", "kđc" to "không được", "kdc" to "không được",
            "khong" to "không", "ko" to "không", "k0" to "không", "kg" to "không",
            "hok" to "không", "hem" to "không", "hông" to "không", "k" to "không",
            "đc" to "được", "dc" to "được", "chx" to "chưa",
            "đag" to "đang", "dag" to "đang", "đg" to "đang", "dg" to "đang",
            "cx" to "cũng", "cug" to "cũng", "cũg" to "cũng",
            "mk" to "mình", "mik" to "mình", "mjh" to "mình", "mh" to "mình",
            "mng" to "mọi người", "mn" to "mọi người", "ae" to "anh em", "ace" to "anh chị em",
            "ngta" to "người ta", "ng" to "người", "ny" to "người yêu", "vk" to "vợ",
            "cty" to "công ty", "nv" to "nhân viên", "sp" to "sản phẩm", "dv" to "dịch vụ",
            "sl" to "số lượng", "sdt" to "số điện thoại", "sđt" to "số điện thoại",
            "đt" to "điện thoại", "đth" to "điện thoại", "đchi" to "địa chỉ", "stk" to "số tài khoản",
            "hsd" to "hạn sử dụng", "hdsd" to "hướng dẫn sử dụng", "hd" to "hướng dẫn",
            "gt" to "giới thiệu", "sd" to "sử dụng", "kt" to "kiểm tra", "ktra" to "kiểm tra",
            "cbi" to "chuẩn bị", "cbị" to "chuẩn bị", "trl" to "trả lời", "rep" to "trả lời",
            "ib" to "nhắn tin riêng", "inb" to "nhắn tin riêng", "ibox" to "nhắn tin riêng",
            "lh" to "liên hệ", "lm" to "làm", "ns" to "nói", "bik" to "biết", "bít" to "biết", "bit" to "biết",
            "bthg" to "bình thường", "bth" to "bình thường", "ntn" to "như thế nào", "tsao" to "tại sao",
            "nma" to "nhưng mà", "nmà" to "nhưng mà", "nhg" to "nhưng", "nhưg" to "nhưng",
            "tnhien" to "tuy nhiên", "vs" to "với", "trg" to "trong", "trc" to "trước",
            "hnay" to "hôm nay", "hqua" to "hôm qua", "hqa" to "hôm qua", "ngmai" to "ngày mai",
            "thgian" to "thời gian", "tgian" to "thời gian", "tg" to "thời gian",
            "cviec" to "công việc", "cv" to "công việc", "vđề" to "vấn đề", "vđ" to "vấn đề",
            "nhìu" to "nhiều", "nhiu" to "nhiều", "lun" to "luôn", "luon" to "luôn",
            "rùi" to "rồi", "ròi" to "rồi", "wa" to "quá", "wá" to "quá", "qá" to "quá",
            "zậy" to "vậy", "xl" to "xin lỗi", "xloi" to "xin lỗi", "ksao" to "không sao",
            "ks" to "không sao", "tks" to "cảm ơn", "thx" to "cảm ơn", "dth" to "dễ thương",
            "đúg" to "đúng", "đug" to "đúng", "vdu" to "ví dụ", "vd" to "ví dụ", "vv" to "vân vân",
            "bđầu" to "bắt đầu", "kthúc" to "kết thúc", "vnđ" to "VND"
        ).sortedByDescending { it.first.length }.map { (k, v) ->
            Regex("(?<!\\w)${Regex.escape(k)}(?!\\w)", RegexOption.IGNORE_CASE) to v
        }

        fun isLikelyVietnamese(text: String): Boolean {
            if (VI_DIAC_RE.containsMatchIn(text)) return true
            if (VI_TONE_RE.containsMatchIn(text) && VI_ACCENT_WORD_RE.containsMatchIn(text)) return true
            if (EN_STRONG_RE.findAll(text).count() >= 2) return false
            val markers = VI_SHORTHAND_MARKERS_RE.findAll(text)
                .map { it.value }
                .filter { !(it.length <= 2 && it == it.uppercase()) }
                .toList()
            if (markers.size >= 2) return true
            val common = VI_COMMON_RE.findAll(text).count()
            if (common >= 2) return true
            return markers.isNotEmpty() && common >= 1
        }

        fun sameBaseLang(a: String, b: String): Boolean {
            return a.substringBefore("-").equals(b.substringBefore("-"), ignoreCase = true)
        }

        fun toEdgeLang(code: String): String = when (code) {
            "zh-CN" -> "zh-Hans"
            "zh-TW" -> "zh-Hant"
            "tl" -> "fil"
            else -> code
        }

        fun normEdgeDetected(code: String): String = when (code.lowercase()) {
            "zh-hans" -> "zh-CN"
            "zh-hant" -> "zh-TW"
            "fil" -> "tl"
            else -> code
        }

        fun explicitScriptHintForEdge(text: String): String {
            if (Regex("[\\u3040-\\u30ff]").containsMatchIn(text)) return "ja"
            if (Regex("[\\uac00-\\ud7af]").containsMatchIn(text)) return "ko"
            if (CJK_RE.containsMatchIn(text)) return "zh-Hans"
            if (Regex("[\\u0e00-\\u0e7f]").containsMatchIn(text)) return "th"
            if (Regex("[\\u0400-\\u04ff]").containsMatchIn(text)) return "ru"
            if (VI_DIAC_RE.containsMatchIn(text)) return "vi"
            return ""
        }

        fun guessLangFromScript(text: String): String {
            if (Regex("[\\u3040-\\u30ff]").containsMatchIn(text)) return "ja"
            if (Regex("[\\uac00-\\ud7af]").containsMatchIn(text)) return "ko"
            if (CJK_RE.containsMatchIn(text)) return "zh-CN"
            if (Regex("[\\u0400-\\u04ff]").containsMatchIn(text)) return "ru"
            if (Regex("[\\u0e00-\\u0e7f]").containsMatchIn(text)) return "th"
            if (VI_DIAC_RE.containsMatchIn(text)) return "vi"
            return "en"
        }

        fun normalizeChatSlang(text: String): String {
            var out = text.trim()
            if (out.isEmpty()) return out
            if (CJK_RE.containsMatchIn(out)) {
                out = Regex("(\\d+(?:\\.\\d+)?)\\s*刀").replace(out) { m -> "$" + m.groupValues[1] }
                out = Regex("(\\d+(?:\\.\\d+)?%)\\s*收(?=\\s|$|[，。！？,.!?])").replace(out) { m -> "求购 " + m.groupValues[1] }
                return out
            }
            if (!isLikelyVietnamese(out)) return out

            // Currency, time & weekday shorthand
            out = Regex("\\b(\\d+)\\s*tr\\s*(\\d{1,2})\\b", RegexOption.IGNORE_CASE).replace(out, "$1,$2 triệu")
            out = Regex("\\b(\\d+)\\s*tr\\b", RegexOption.IGNORE_CASE).replace(out, "$1 triệu")
            out = Regex("\\b(\\d{2,4})\\s*k\\b", RegexOption.IGNORE_CASE).replace(out) { m ->
                if (m.groupValues[1] == "4") m.value else "${m.groupValues[1]} nghìn"
            }
            out = Regex("\\b([01]?\\d|2[0-3])h([0-5]\\d)\\b", RegexOption.IGNORE_CASE).replace(out, "$1 giờ $2")
            out = Regex("\\b([01]?\\d|2[0-3])h(?=\\s|$|[,.!?])", RegexOption.IGNORE_CASE).replace(out, "$1 giờ")
            out = Regex("\\b(\\d{1,3})p(?=\\s|$|[,.!?])", RegexOption.IGNORE_CASE).replace(out, "$1 phút")
            val wdMap = mapOf("t2" to "Thứ 2", "t3" to "Thứ 3", "t4" to "Thứ 4", "t5" to "Thứ 5", "t6" to "Thứ 6", "t7" to "Thứ 7", "cn" to "Chủ Nhật")
            out = Regex("\\b(t[2-7]|cn)\\b", RegexOption.IGNORE_CASE).replace(out) { m -> wdMap[m.value.lowercase()] ?: m.value }

            // Context-aware disambiguation
            out = Regex("(?<!\\w)m\\.n(?!\\w)", RegexOption.IGNORE_CASE).replace(out, "mọi người")
            out = Regex("(?<!\\w)a/e(?!\\w)", RegexOption.IGNORE_CASE).replace(out, "anh em")
            out = Regex("\\bviệt\\s+nam\\s+đồng\\b", RegexOption.IGNORE_CASE).replace(out, "VND")
            out = Regex("\\bvk\\s+ck\\b", RegexOption.IGNORE_CASE).replace(out, "vợ chồng")
            out = Regex("\\b(giá|hết|tầm|khoảng|mất|tổng|là|tới|cỡ|còn)\\s+bn\\b", RegexOption.IGNORE_CASE).replace(out, "$1 bao nhiêu")
            out = Regex("\\bbn\\s+(tiền|tuổi|người|cái|chiếc|bộ|phút|giờ|ngày|tháng|năm|lâu|lần)\\b", RegexOption.IGNORE_CASE).replace(out, "bao nhiêu $1")
            out = Regex("\\bbn\\s*\\?", RegexOption.IGNORE_CASE).replace(out, "bao nhiêu?")
            out = Regex("\\bbn\\b", RegexOption.IGNORE_CASE).replace(out, "bạn")
            out = Regex("\\b(còn|hết|có|không|ko|k|phiếu|thẻ|chế độ|thời gian)\\s+bh\\b", RegexOption.IGNORE_CASE).replace(out, "$1 bảo hành")
            out = Regex("\\bbh\\b", RegexOption.IGNORE_CASE).replace(out, "bao giờ")
            out = Regex("\\b(không|ko|k|chưa|chx|ai|có|đâu|sao|mình|mk|tôi|em|anh|chị|bạn)\\s+bt\\b", RegexOption.IGNORE_CASE).replace(out, "$1 biết")
            out = Regex("\\bbt\\b", RegexOption.IGNORE_CASE).replace(out, "bình thường")
            out = Regex("(?<!\\w)(?:đk|dk)\\s+(tài khoản|gói|khóa|lớp|học|thi|mua|nhận|thành viên)\\b", RegexOption.IGNORE_CASE).replace(out, "đăng ký $1")
            out = Regex("(?<!\\w)(?:đk|dk)(?!\\w)", RegexOption.IGNORE_CASE).replace(out, "được")
            out = Regex("\\b(gửi|chào|chăm sóc|hỗ trợ|tư vấn|cho|bên|của|với)\\s+kh\\b", RegexOption.IGNORE_CASE).replace(out, "$1 khách hàng")
            out = Regex("\\bkh\\b", RegexOption.IGNORE_CASE).replace(out, "không")
            out = Regex("\\bck\\s+ơi\\b", RegexOption.IGNORE_CASE).replace(out, "chồng ơi")
            out = Regex("\\bck\\b", RegexOption.IGNORE_CASE).replace(out, "chuyển khoản")
            out = Regex("\\b(đã|chưa|chx|cách|hình thức|chờ|mới|ms)\\s+tt\\b", RegexOption.IGNORE_CASE).replace(out, "$1 thanh toán")
            out = Regex("\\b(gửi|xem|điền|cho|xin|cập nhật|kiểm tra|ktra)\\s+tt\\b", RegexOption.IGNORE_CASE).replace(out, "$1 thông tin")
            out = Regex("\\b(đang|đag|dag|muốn|vào|ra|ngồi|đi|nói|đâu|vừa|mới|chưa|ko|không)\\s+nc\\b", RegexOption.IGNORE_CASE).replace(out, "$1 nói chuyện")
            out = Regex("\\b(uống|chai|ly|cốc|nấu|đun|đổ|mưa|lọc)\\s+nc\\b", RegexOption.IGNORE_CASE).replace(out, "$1 nước")
            out = Regex("\\b(chào|gửi|nhờ|cảm ơn|tks|cho|với|của|hỏi|nhắn|giúp)\\s+b\\b", RegexOption.IGNORE_CASE).replace(out, "$1 bạn")
            out = Regex("\\bb\\s+(ơi|nhé|nha|ạ|nhỉ|à|ktra|kiểm tra|xem|gửi|giúp|nhắn|có|đang|đã|chưa|ko|không)\\b", RegexOption.IGNORE_CASE).replace(out, "bạn $1")
            out = Regex("(?<![\\d\\w])ms(?!\\w)", RegexOption.IGNORE_CASE).replace(out, "mới")
            out = Regex("(?<!\\w)j(?!\\w)", RegexOption.IGNORE_CASE).replace(out, "gì")
            out = Regex("(?<=\\s)r(?=\\s|$|[,.!?])", RegexOption.IGNORE_CASE).replace(out, "rồi")
            out = Regex("(?<=\\s)[vz](?=\\s*(?:$|[,.!?]|nhỉ|ạ|ta|trời|ơi|bạn|bn|shop|anh|chị|em))", RegexOption.IGNORE_CASE).replace(out, "vậy")

            for ((re, repl) in VI_EXACT_MAP) {
                out = re.replace(out, repl)
            }
            return out.replace(Regex("\\s{2,}"), " ").trim()
        }

        fun parseGlossary(rawText: String): List<Pair<String, String>> {
            if (rawText.isBlank()) return emptyList()
            val out = mutableListOf<Pair<String, String>>()
            val seen = mutableSetOf<String>()
            val sepRe = Regex("\\s*(?:=|→|->)\\s*")
            for (line in rawText.lines()) {
                val trimmed = line.trim()
                if (trimmed.isEmpty() || trimmed.startsWith("#")) continue
                val m = sepRe.find(trimmed) ?: continue
                val src = trimmed.substring(0, m.range.first).trim()
                val tgt = trimmed.substring(m.range.last + 1).trim()
                if (src.isNotEmpty() && tgt.isNotEmpty() && seen.add(src.lowercase())) {
                    out.add(src to tgt)
                }
            }
            return out
        }

        fun applyGlossaryShield(
            text: String,
            glossary: List<Pair<String, String>>,
            targetLang: String
        ): Pair<String, List<Pair<String, String>>> {
            if (text.isEmpty() || glossary.isEmpty()) return text to emptyList()
            val lower = text.lowercase()
            val matched = glossary.sortedByDescending { it.first.length }
                .filter { lower.contains(it.first.lowercase()) }
                .take(12)
            if (matched.isEmpty()) return text to emptyList()

            var shielded = text
            val restores = mutableListOf<Pair<String, String>>()
            val targetBase = targetLang.substringBefore("-").lowercase()
            matched.forEachIndexed { idx, (src, tgt) ->
                if (VI_DIAC_RE.containsMatchIn(tgt) && targetBase != "vi") return@forEachIndexed
                val token = "SNAPGLOSS${idx}X"
                val re = if (Regex("[A-Za-z0-9_ ]+").matches(src)) {
                    Regex("\\b${Regex.escape(src)}\\b", RegexOption.IGNORE_CASE)
                } else {
                    Regex(Regex.escape(src), RegexOption.IGNORE_CASE)
                }
                if (re.containsMatchIn(shielded)) {
                    shielded = re.replace(shielded, " $token ")
                    restores.add(token to tgt)
                }
            }
            return shielded.replace(Regex("\\s{2,}"), " ").trim() to restores
        }

        fun restoreGlossaryShield(text: String, restores: List<Pair<String, String>>): String {
            if (restores.isEmpty() || text.isEmpty()) return text
            var out = text
            for ((token, tgt) in restores) {
                out = Regex(Regex.escape(token), RegexOption.IGNORE_CASE).replace(out, Regex.escapeReplacement(tgt))
            }
            return out.replace(Regex("\\s+([,.!?;:])"), "$1").replace(Regex("\\s{2,}"), " ").trim()
        }

        fun stripThinkingAndFences(raw: String): String {
            return FENCE_RE.replace(THINK_RE.replace(raw, "").trim(), "").trim()
        }

        fun extractJsonObject(raw: String): JSONObject? {
            val cleaned = stripThinkingAndFences(raw)
            if (cleaned.isEmpty()) return null
            runCatching { return JSONObject(cleaned) }
            val start = cleaned.indexOf('{')
            val end = cleaned.lastIndexOf('}')
            if (start != -1 && end > start) {
                runCatching { return JSONObject(cleaned.substring(start, end + 1)) }
            }
            return null
        }

        fun buildAiSystemPrompt(
            targetLang: String,
            sourceLang: String,
            style: String,
            smartAutoFlip: Boolean,
            secondaryLang: String,
            glossary: List<Pair<String, String>>,
            sampleText: String,
            currencyHints: String = ""
        ): String {
            val styleGuide = when (style) {
                "formal" -> "Translate into clear, polished, professional $targetLang for business or articles."
                "concise" -> "Translate into crisp, concise, natural $targetLang suitable for subtitles or screen overlay."
                "literal" -> "Translate accurately into clear $targetLang staying close to original structure."
                else -> "Translate into smooth, idiomatic, everyday $targetLang like a native speaker chatting naturally. Understand internet slang and Vietnamese texting abbreviations (ko/k=không, đc/dc=được, mk=mình, mng=mọi người, bn=bạn/bao nhiêu, chx=chưa, nma=nhưng mà, hnay=hôm nay, v=vậy, r=rồi, 7h30=7:30) by meaning—never translate word-for-word. Keep brand/app names, URLs, and @mentions natural."
            }
            val lines = mutableListOf("You are an expert bilingual translator.", styleGuide)
            if (sourceLang.isNotBlank() && sourceLang != "auto") {
                lines.add("Source language: $sourceLang.")
            }
            if (smartAutoFlip && sourceLang == "auto" && secondaryLang.isNotBlank() && !sameBaseLang(targetLang, secondaryLang)) {
                lines.add("Auto-reverse rule: If the input is ALREADY primarily in $targetLang, translate it into $secondaryLang instead and set \"flipped\": true; else false.")
            }
            val matched = glossary.filter { sampleText.contains(it.first, ignoreCase = true) }.take(12)
            if (matched.isNotEmpty()) {
                lines.add("Glossary: " + matched.joinToString("; ") { "${it.first}=>${it.second}" })
            }
            if (currencyHints.isNotBlank()) {
                lines.add(currencyHints)
            }
            lines.add("Output ONLY compact JSON: {\"src\":\"<iso>\",\"out\":\"<translation>\",\"flipped\":false}. No extra text.")
            return lines.joinToString("\n")
        }

        fun parseMicrosoftEdgeResponse(
            body: String,
            targetLang: String,
            fallbackSource: String
        ): TranslationResult? {
            val arr = JSONArray(body)
            if (arr.length() == 0) return null
            val first = arr.optJSONObject(0) ?: return null
            val trans = first.optJSONArray("translations")?.optJSONObject(0)?.optString("text")?.trim()
            if (trans.isNullOrEmpty()) return null
            val detRaw = first.optJSONObject("detectedLanguage")?.optString("language")?.ifBlank { fallbackSource }
                ?: fallbackSource
            return TranslationResult(trans, normEdgeDetected(detRaw), targetLang, "Microsoft")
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
            return TranslationResult(translated, detected, targetLang, "Google")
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
            return TranslationResult(translated, detected, targetLang, "Google")
        }
    }
}
