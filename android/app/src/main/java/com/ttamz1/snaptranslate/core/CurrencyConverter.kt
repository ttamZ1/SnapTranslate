package com.ttamz1.snaptranslate.core

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale
import kotlin.math.roundToInt
import kotlin.math.roundToLong

data class DetectedPrice(
    val start: Int,
    val end: Int,
    val rawText: String,
    val amount: Double,
    val currency: String
)

/**
 * Real-time zero-key currency converter for Android (matches Windows SnapTranslate).
 * Uses jsDelivr global currency CDN + open.er-api.com fallback with 6-hour in-memory cache
 * and realistic offline baseline rates so runtime conversion has 0ms latency.
 */
object CurrencyConverter {
    private const val TTL_MS = 6L * 3600L * 1000L
    private val lock = Any()
    private var updatedAtMs: Long = 0L
    @Volatile
    private var refreshing: Boolean = false

    private val rates: MutableMap<String, Double> = mutableMapOf(
        "USD" to 1.0,
        "VND" to 26000.0,
        "CNY" to 6.75,
        "TWD" to 32.0,
        "JPY" to 158.0,
        "KRW" to 1430.0,
        "EUR" to 0.91,
        "GBP" to 0.78,
        "THB" to 33.8,
        "SGD" to 1.33,
        "AUD" to 1.54,
        "CAD" to 1.39,
        "HKD" to 7.78,
        "IDR" to 16200.0,
        "MYR" to 4.42,
        "PHP" to 58.0,
        "RUB" to 92.0,
        "UAH" to 41.5,
        "INR" to 86.0,
        "PLN" to 3.95,
        "SEK" to 10.6,
        "TRY" to 36.0,
        "BRL" to 5.8,
        "SAR" to 3.75,
        "KHR" to 4050.0,
        "LAK" to 21800.0,
        "MMK" to 2100.0,
        "BDT" to 121.0,
        "CZK" to 23.4,
        "RON" to 4.55
    )

    private val LANG_DEFAULT_CURRENCY = mapOf(
        "vi" to "VND", "en" to "USD", "zh-CN" to "CNY", "zh-TW" to "TWD",
        "ja" to "JPY", "ko" to "KRW", "th" to "THB", "id" to "IDR",
        "ms" to "MYR", "tl" to "PHP", "km" to "KHR", "lo" to "LAK",
        "my" to "MMK", "fr" to "EUR", "de" to "EUR", "es" to "EUR",
        "pt" to "BRL", "it" to "EUR", "ru" to "RUB", "uk" to "UAH",
        "pl" to "PLN", "nl" to "EUR", "sv" to "SEK", "tr" to "TRY",
        "ar" to "SAR", "hi" to "INR", "bn" to "BDT", "el" to "EUR",
        "cs" to "CZK", "ro" to "RON"
    )

    private val ZERO_DEC = setOf("VND", "JPY", "KRW", "IDR", "KHR", "LAK", "MMK")
    private val JP_KANA_RE = Regex("[\\u3040-\\u30ff]")

    private val VN_TR_DEC_RE = Regex("(?<!\\w)(\\d+)\\s*(?:tr|triệu|củ)\\s*(\\d{1,2})(?:\\s*(?:vnd|vnđ|đồng|đ))?(?!\\w)", RegexOption.IGNORE_CASE)
    private val VN_TR_RE = Regex("(?<!\\w)(\\d+(?:[.,]\\d{1,2})?)\\s*(?:tr|triệu|củ)(?:\\s*(?:vnd|vnđ|đồng|đ))?(?!\\w)", RegexOption.IGNORE_CASE)
    private val VN_K_EXPL_RE = Regex("(?<!\\w)(\\d+(?:[.,]\\d{1,2})?)\\s*(?:k|nghìn|ngàn)\\s*(?:vnd|vnđ|đồng|đ)(?!\\w)", RegexOption.IGNORE_CASE)
    private val VN_K_BARE_RE = Regex("(?<!\\w)(\\d{1,4}(?:[.,]\\d)?)\\s*(?:k|nghìn|ngàn)(?!\\w)", RegexOption.IGNORE_CASE)
    private val VN_FULL_RE = Regex("(?<!\\w)(\\d{1,3}(?:[.,]\\d{3})+|\\d{4,11})\\s*(?:vnd|vnđ|việt\\s+nam\\s+đồng|đồng|đ|₫)(?!\\w)", RegexOption.IGNORE_CASE)

    private val FOREIGN_PATTERNS: List<Pair<Regex, String>> = listOf(
        Regex("(?<!\\w)NT\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "TWD",
        Regex("(?<!\\w)S\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "SGD",
        Regex("(?<!\\w)A\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "AUD",
        Regex("(?<!\\w)HK\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "HKD",
        Regex("(?<!\\w)US\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "USD",
        Regex("(?<!\\w)\\$\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "USD",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:USD|đô(?:\\s*la)?|刀)(?!\\w)", RegexOption.IGNORE_CASE) to "USD",
        Regex("(?<!\\w)CN[¥￥]\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "CNY",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:CNY|RMB|元|块|人民币|tệ)(?!\\w)", RegexOption.IGNORE_CASE) to "CNY",
        Regex("(?<!\\w)JP[¥￥]\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)", RegexOption.IGNORE_CASE) to "JPY",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:JPY|円|yên)(?!\\w)", RegexOption.IGNORE_CASE) to "JPY",
        Regex("(?<!\\w)[¥￥]\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "YEN_OR_YUAN",
        Regex("(?<!\\w)₩\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "KRW",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:KRW|원|won)(?!\\w)", RegexOption.IGNORE_CASE) to "KRW",
        Regex("(?<!\\w)€\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "EUR",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:EUR|euro)(?!\\w)", RegexOption.IGNORE_CASE) to "EUR",
        Regex("(?<!\\w)£\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "GBP",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:GBP|bảng\\s*anh)(?!\\w)", RegexOption.IGNORE_CASE) to "GBP",
        Regex("(?<!\\w)฿\\s*(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)") to "THB",
        Regex("(?<!\\w)(\\d+(?:[.,]\\d{3})*(?:[.,]\\d{1,2})?)\\s*(?:THB|baht|bạt)(?!\\w)", RegexOption.IGNORE_CASE) to "THB"
    )

    fun refreshAsyncIfStale() {
        val now = System.currentTimeMillis()
        synchronized(lock) {
            if (refreshing || (now - updatedAtMs) < TTL_MS) return
            refreshing = true
        }
        Thread {
            try {
                refreshNow()
            } finally {
                synchronized(lock) { refreshing = false }
            }
        }.start()
    }

    fun refreshNow(): Boolean {
        val cdn = fetchJson("https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json")
        if (cdn != null) {
            val usdObj = cdn.optJSONObject("usd")
            if (usdObj != null && usdObj.optDouble("vnd", 0.0) > 0 && usdObj.optDouble("cny", 0.0) > 0) {
                synchronized(lock) {
                    val keys = usdObj.keys()
                    while (keys.hasNext()) {
                        val k = keys.next()
                        if (k.length == 3) {
                            val v = usdObj.optDouble(k, -1.0)
                            if (v > 0) rates[k.uppercase(Locale.US)] = v
                        }
                    }
                    rates["USD"] = 1.0
                    updatedAtMs = System.currentTimeMillis()
                }
                return true
            }
        }
        val er = fetchJson("https://open.er-api.com/v6/latest/USD")
        val erObj = er?.optJSONObject("rates")
        if (erObj != null && erObj.optDouble("VND", 0.0) > 0 && erObj.optDouble("CNY", 0.0) > 0) {
            synchronized(lock) {
                val keys = erObj.keys()
                while (keys.hasNext()) {
                    val k = keys.next()
                    val v = erObj.optDouble(k, -1.0)
                    if (v > 0) rates[k.uppercase(Locale.US)] = v
                }
                rates["USD"] = 1.0
                updatedAtMs = System.currentTimeMillis()
            }
            return true
        }
        return false
    }

    private fun fetchJson(urlString: String): JSONObject? {
        return runCatching {
            val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 4000
                readTimeout = 5000
            }
            try {
                if (conn.responseCode in 200..299) {
                    val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    JSONObject(body)
                } else null
            } finally {
                conn.disconnect()
            }
        }.getOrNull()
    }

    fun convert(amount: Double, fromCurr: String, toCurr: String): Double? {
        val fc = fromCurr.uppercase(Locale.US)
        val tc = toCurr.uppercase(Locale.US)
        if (fc == tc) return amount
        val rFrom: Double
        val rTo: Double
        synchronized(lock) {
            rFrom = rates[fc] ?: return null
            rTo = rates[tc] ?: return null
        }
        return (amount / rFrom) * rTo
    }

    fun resolveTargetCurrency(configuredTarget: String, translationTargetLang: String): String {
        val pref = configuredTarget.trim()
        if (pref.equals("off", ignoreCase = true)) return ""
        if (pref.isEmpty() || pref.equals("auto", ignoreCase = true)) {
            return LANG_DEFAULT_CURRENCY[translationTargetLang] ?: "USD"
        }
        return pref.uppercase(Locale.US)
    }

    private fun parseNum(raw: String, isVndInt: Boolean = false): Double? {
        val s = raw.trim().replace(" ", "")
        if (s.isEmpty()) return null
        if (Regex("\\d{1,3}(?:\\.\\d{3})+").matches(s)) return s.replace(".", "").toDoubleOrNull()
        if (Regex("\\d{1,3}(?:,\\d{3})+").matches(s)) return s.replace(",", "").toDoubleOrNull()
        if (isVndInt && Regex("\\d{4,}").matches(s)) return s.toDoubleOrNull()
        return s.replace(",", ".").toDoubleOrNull()
    }

    fun detectPrices(text: String): List<DetectedPrice> {
        if (text.isEmpty() || !text.any { it.isDigit() }) return emptyList()
        val isVi = TranslationClient.isLikelyVietnamese(text) ||
            Regex("\\b(?:vnd|vnđ|triệu|nghìn|ngàn|đồng)\\b", RegexOption.IGNORE_CASE).containsMatchIn(text)
        val isJp = JP_KANA_RE.containsMatchIn(text)

        val found = mutableListOf<DetectedPrice>()
        val occupied = mutableListOf<Pair<Int, Int>>()

        fun overlaps(s: Int, e: Int) = occupied.any { (os, oe) -> !(e <= os || s >= oe) }
        fun add(s: Int, e: Int, amt: Double?, curr: String) {
            if (amt == null || amt <= 0.0 || overlaps(s, e)) return
            occupied.add(s to e)
            found.add(DetectedPrice(s, e, text.substring(s, e), amt, curr))
        }

        for (m in VN_TR_DEC_RE.findAll(text)) {
            val major = m.groupValues[1].toLongOrNull() ?: continue
            val fracStr = m.groupValues[2]
            val frac = (fracStr.toLongOrNull() ?: 0L) * if (fracStr.length == 1) 100_000L else 10_000L
            add(m.range.first, m.range.last + 1, (major * 1_000_000L + frac).toDouble(), "VND")
        }
        for (m in VN_TR_RE.findAll(text)) {
            parseNum(m.groupValues[1])?.let { add(m.range.first, m.range.last + 1, it * 1_000_000.0, "VND") }
        }
        for (m in VN_K_EXPL_RE.findAll(text)) {
            parseNum(m.groupValues[1])?.let { add(m.range.first, m.range.last + 1, it * 1_000.0, "VND") }
        }
        for (m in VN_FULL_RE.findAll(text)) {
            parseNum(m.groupValues[1], isVndInt = true)?.let {
                if (it >= 500.0) add(m.range.first, m.range.last + 1, it, "VND")
            }
        }
        if (isVi) {
            for (m in VN_K_BARE_RE.findAll(text)) {
                val rawNum = m.groupValues[1]
                if (rawNum in listOf("2", "4", "8") && m.value.lowercase(Locale.US).endsWith("k")) continue
                parseNum(rawNum)?.let { if (it >= 1.0) add(m.range.first, m.range.last + 1, it * 1_000.0, "VND") }
            }
        }
        for ((pat, currTag) in FOREIGN_PATTERNS) {
            for (m in pat.findAll(text)) {
                if (overlaps(m.range.first, m.range.last + 1)) continue
                val curr = if (currTag == "YEN_OR_YUAN") {
                    if (isJp) "JPY" else "CNY"
                } else currTag
                parseNum(m.groupValues[1])?.let { add(m.range.first, m.range.last + 1, it, curr) }
            }
        }
        found.sortBy { it.start }
        return found
    }

    fun formatCurrency(amount: Double, currency: String, targetLang: String = "vi"): String {
        val curr = currency.uppercase(Locale.US)
        val langBase = targetLang.substringBefore("-").lowercase(Locale.US)
        if (curr == "VND") {
            if (amount >= 1_000_000.0) {
                val s = String.format(Locale.US, "%.2f", amount / 1_000_000.0).trimEnd('0').trimEnd('.')
                return if (langBase == "vi") "~${s.replace('.', ',')} triệu đ" else "~${s}M VND"
            }
            if (amount >= 10_000.0) {
                val k = (amount / 1_000.0).roundToLong()
                return if (langBase == "vi") "~${k}k đ" else "~${k}k VND"
            }
            val v = if (amount >= 500.0) ((amount / 100.0).roundToLong() * 100L) else amount.roundToLong()
            return if (langBase == "vi") "~$v đ" else "~$v VND"
        }
        val numStr = if (amount >= 100.0 || curr in ZERO_DEC) {
            amount.roundToLong().toString()
        } else {
            String.format(Locale.US, "%.2f", amount).trimEnd('0').trimEnd('.')
        }
        return when (curr) {
            "CNY" -> if (langBase == "zh") "约${numStr}元 (CNY)" else "~$numStr CNY"
            "USD" -> "~$$numStr"
            "JPY" -> "~¥$numStr"
            "KRW" -> "~₩$numStr"
            "EUR" -> "~€$numStr"
            "GBP" -> "~£$numStr"
            "THB" -> "~฿$numStr"
            else -> "~$numStr $curr"
        }
    }

    fun buildAiHints(text: String, configuredTarget: String, translationTargetLang: String, mode: String = "smart"): String {
        val tgtCurr = resolveTargetCurrency(configuredTarget, translationTargetLang)
        if (tgtCurr.isEmpty()) return ""
        val prices = detectPrices(text)
        if (prices.isEmpty()) return ""
        refreshAsyncIfStale()

        val hints = mutableListOf<String>()
        for (p in prices) {
            if (p.currency == tgtCurr) continue
            val conv = convert(p.amount, p.currency, tgtCurr) ?: continue
            val formatted = formatCurrency(conv, tgtCurr, translationTargetLang)
            val useReplace = (mode == "replace") || (mode == "smart" && p.currency == "VND" && tgtCurr != "VND")
            if (useReplace) {
                hints.add("- '${p.rawText}' => replace directly with '$formatted'")
            } else {
                hints.add("- '${p.rawText}' => keep original price and add '($formatted)' right after it")
            }
        }
        if (hints.isEmpty()) return ""
        return "Real-time currency conversion (use exact live values naturally):\n" + hints.joinToString("\n")
    }

    fun prepareForMt(
        text: String,
        configuredTarget: String,
        translationTargetLang: String,
        mode: String = "smart"
    ): Pair<String, List<Pair<String, String>>> {
        val tgtCurr = resolveTargetCurrency(configuredTarget, translationTargetLang)
        if (tgtCurr.isEmpty()) return text to emptyList()
        val prices = detectPrices(text)
        if (prices.isEmpty()) return text to emptyList()
        refreshAsyncIfStale()

        val sb = StringBuilder()
        val restores = mutableListOf<Pair<String, String>>()
        var lastIdx = 0

        prices.forEachIndexed { idx, p ->
            if (p.currency == tgtCurr) return@forEachIndexed
            val conv = convert(p.amount, p.currency, tgtCurr) ?: return@forEachIndexed
            val formatted = formatCurrency(conv, tgtCurr, translationTargetLang)
            val useReplace = (mode == "replace") || (mode == "smart" && p.currency == "VND" && tgtCurr != "VND")

            sb.append(text.substring(lastIdx, p.start))
            if (useReplace) {
                if (tgtCurr == "VND") {
                    sb.append(" $formatted ")
                } else {
                    val sNum = if (conv >= 100.0 || tgtCurr in ZERO_DEC) {
                        conv.roundToLong().toString()
                    } else {
                        String.format(Locale.US, "%.2f", conv).trimEnd('0').trimEnd('.')
                    }
                    sb.append(" $sNum $tgtCurr ")
                }
            } else {
                val token = "SNAPCUR${idx}X"
                sb.append("${p.rawText} $token ")
                restores.add(token to "($formatted)")
            }
            lastIdx = p.end
        }
        if (lastIdx == 0) return text to emptyList()
        sb.append(text.substring(lastIdx))
        return sb.toString().replace(Regex("\\s{2,}"), " ").trim() to restores
    }
}
