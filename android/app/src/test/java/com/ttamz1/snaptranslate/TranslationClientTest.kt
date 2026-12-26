package com.ttamz1.snaptranslate

import com.ttamz1.snaptranslate.core.CurrencyConverter
import com.ttamz1.snaptranslate.core.OcrProcessor
import com.ttamz1.snaptranslate.core.RawOcrLine
import com.ttamz1.snaptranslate.core.TranslationClient
import com.ttamz1.snaptranslate.model.UiStrings
import com.ttamz1.snaptranslate.overlay.InPlaceOverlayView
import com.ttamz1.snaptranslate.overlay.OverlayBoxSpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TranslationClientTest {

    @Test
    fun parseMicrosoftEdgeResponseCleanly() {
        val body = """[{"detectedLanguage":{"language":"zh-Hans","score":1.0},"translations":[{"text":"Nếu Team hay, Twitter sẽ bùng nổ","to":"vi"}]}]"""
        val res = TranslationClient.parseMicrosoftEdgeResponse(body, "vi", "auto")
        assertNotNull(res)
        assertEquals("Nếu Team hay, Twitter sẽ bùng nổ", res!!.translatedText)
        assertEquals("zh-CN", res.detectedSource)
        assertEquals("Microsoft", res.provider)
    }

    @Test
    fun parseAiJsonWithThinkingBlockAndFences() {
        val raw = "<think>analyzing slang</think>\n```json\n{\"src\":\"zh-CN\",\"out\":\"Gói Team 25 đô 1 slot\",\"flipped\":false}\n```"
        val obj = TranslationClient.extractJsonObject(raw)
        assertNotNull(obj)
        assertEquals("Gói Team 25 đô 1 slot", obj!!.optString("out"))
        assertEquals("zh-CN", obj.optString("src"))
    }

    @Test
    fun normalizeSlangAndGlossaryShield() {
        assertTrue(TranslationClient.normalizeChatSlang("team 25刀一个席位").contains("$25"))
        assertTrue(TranslationClient.normalizeChatSlang("gemini vt3 220%收").contains("求购 220%"))
        assertTrue(TranslationClient.normalizeChatSlang("loại ko share giá 1tr6").contains("1,6 triệu"))
        assertEquals("gì vậy?", TranslationClient.normalizeChatSlang("gì v?"))
        assertEquals("lâu vậy", TranslationClient.normalizeChatSlang("lâu v"))
        val viChat = TranslationClient.normalizeChatSlang("mng ơi chx xong cv nma 30p nữa gửi liền nha, xl mng")
        assertTrue(viChat.contains("mọi người") && viChat.contains("chưa") && viChat.contains("công việc") && viChat.contains("30 phút") && viChat.contains("xin lỗi"))
        val enSafe = "Hello, please send me the report by 5pm in DC, latency is 150ms"
        assertEquals(enSafe, TranslationClient.normalizeChatSlang(enSafe))

        val gloss = TranslationClient.parseGlossary("反重力 = Antigravity\n席位 = slot")
        val (shielded, restores) = TranslationClient.applyGlossaryShield("只能反重力买席位", gloss, "vi")
        assertTrue(shielded.contains("SNAPGLOSS"))
        val restored = TranslationClient.restoreGlossaryShield("Chỉ dùng ${restores[0].first} mua ${restores[1].first}", restores)
        assertTrue(restored.contains("Antigravity") && restored.contains("slot"))
    }

    @Test
    fun parseClients5AutoDetectResponse() {
        val body = """[["Xin chào thế giới","en"]]"""
        val res = TranslationClient.parseClients5Response(body, "vi", "auto")
        assertNotNull(res)
        assertEquals("Xin chào thế giới", res!!.translatedText)
        assertEquals("en", res.detectedSource)
        assertEquals("vi", res.targetLang)
    }

    @Test
    fun parseClients5ExplicitSourceResponse() {
        val body = """["Xin chào thế giới"]"""
        val res = TranslationClient.parseClients5Response(body, "vi", "en")
        assertNotNull(res)
        assertEquals("Xin chào thế giới", res!!.translatedText)
        assertEquals("en", res.detectedSource)
    }

    @Test
    fun parseGtxMultiSegmentResponse() {
        val body = """[[["Dòng 1. ","Line 1. ",null,null,1],["Dòng 2.","Line 2.",null,null,1]],null,"en"]"""
        val res = TranslationClient.parseGtxResponse(body, "vi", "auto")
        assertNotNull(res)
        assertEquals("Dòng 1. Dòng 2.", res!!.translatedText)
        assertEquals("en", res.detectedSource)
    }

    @Test
    fun scriptLanguageHeuristic() {
        assertEquals("vi", TranslationClient.guessLangFromScript("Xin chào, ứng dụng dịch màn hình"))
        assertEquals("zh-CN", TranslationClient.guessLangFromScript("你好世界"))
        assertEquals("ja", TranslationClient.guessLangFromScript("こんにちは世界"))
        assertEquals("ko", TranslationClient.guessLangFromScript("안녕하세요"))
        assertEquals("en", TranslationClient.guessLangFromScript("Hello world"))
        assertEquals("zh-Hans", TranslationClient.explicitScriptHintForEdge("gemini vt3 220%收"))
    }

    @Test
    fun sameBaseLanguageMatchesRegions() {
        assertTrue(TranslationClient.sameBaseLang("zh-CN", "zh"))
        assertTrue(TranslationClient.sameBaseLang("en-US", "en"))
    }

    @Test
    fun uiStringsSwitchWithTargetLanguage() {
        assertTrue(UiStrings.of("en").btnStartBubble.contains("Start"))
        assertTrue(UiStrings.of("vi").btnStartBubble.contains("Bật"))
        assertTrue(UiStrings.of("zh-CN").btnStartBubble.contains("悬浮"))
        assertTrue(UiStrings.of("ja").btnStartBubble.contains("翻訳"))
        assertTrue(UiStrings.of("ko").btnStartBubble.contains("버블"))
    }

    @Test
    fun currencyDetectionConversionAndMtPrep() {
        val vi = CurrencyConverter.detectPrices("áo 150k vnd, xịn 1tr6, tổng 500.000đ")
        assertEquals(listOf("VND", "VND", "VND"), vi.map { it.currency })
        assertEquals(listOf(150_000L, 1_600_000L, 500_000L), vi.map { it.amount.toLong() })

        val fx = CurrencyConverter.detectPrices("外套 299元, plan $25, ramen 1,200円")
        assertEquals(listOf("CNY", "USD", "JPY"), fx.map { it.currency })

        assertTrue(CurrencyConverter.detectPrices("Watch 4k video in 150ms on 2026").isEmpty())

        val cny = CurrencyConverter.convert(150_000.0, "VND", "CNY")
        assertNotNull(cny)
        assertTrue(cny!! in 25.0..60.0)

        val (outMt, outRestores) = CurrencyConverter.prepareForMt("giá 150k vnd", "auto", "zh-CN", "smart")
        assertTrue(outMt.contains("CNY") && !outMt.contains("150k") && outRestores.isEmpty())

        val (inMt, inRestores) = CurrencyConverter.prepareForMt("外套 299元 包邮", "auto", "vi", "smart")
        assertTrue(inMt.contains("299元") && inMt.contains("SNAPCUR0X") && inRestores.size == 1)
        assertTrue(inRestores[0].second.contains("đ)"))
    }

    @Test
    fun ocrParagraphGroupingAndNoiseFiltering() {
        // CJK wrapped lines merge with ZERO bogus spaces; separate colored chat bubble stays separate
        val lines = listOf(
            RawOcrLine(40, 200, 620, 240, "今天天气", 24, 37, 51),
            RawOcrLine(40, 248, 520, 288, "非常好啊", 24, 37, 51),
            RawOcrLine(40, 305, 620, 345, "Next bubble different color", 255, 255, 255),
            // Large heading vs small body should stay separate
            RawOcrLine(40, 420, 500, 500, "Breaking News", 255, 255, 255),
            RawOcrLine(40, 512, 700, 548, "Small body paragraph here.", 255, 255, 255),
            // Two separate columns on same row should stay separate
            RawOcrLine(20, 620, 200, 660, "Home", 20, 20, 20),
            RawOcrLine(420, 620, 600, 660, "Settings", 20, 20, 20)
        )
        val grouped = OcrProcessor.groupLinesIntoParagraphs(lines, screenHeight = 2400)
        assertEquals(6, grouped.size)
        assertEquals("今天天气非常好啊", grouped[0].text)
        assertEquals("Next bubble different color", grouped[1].text)
        assertEquals("Breaking News", grouped[2].text)
        assertEquals("Small body paragraph here.", grouped[3].text)
        assertEquals("Home", grouped[4].text)
        assertEquals("Settings", grouped[5].text)

        // Latin de-hyphenation
        assertEquals("translation", OcrProcessor.joinSmartText("trans-", "lation"))

        // Noise filtering
        assertFalse(OcrProcessor.isTranslatableText("15:24"))
        assertFalse(OcrProcessor.isTranslatableText("8:07 CH"))
        assertFalse(OcrProcessor.isTranslatableText("5G"))
        assertFalse(OcrProcessor.isTranslatableText("87%"))
        assertFalse(OcrProcessor.isTranslatableText("https://example.com"))
        assertFalse(OcrProcessor.isTranslatableText("SU"))
        assertTrue(OcrProcessor.isTranslatableText("买"))
        assertTrue(OcrProcessor.isTranslatableText("Hello world"))
    }

    @Test
    fun batchParsingAndScreenLevelDirection() {
        val batchJson = """[
            {"detectedLanguage":{"language":"en","score":1.0},"translations":[{"text":"Xin chào","to":"vi"}]},
            {"detectedLanguage":{"language":"zh-Hans","score":1.0},"translations":[{"text":"Áo khoác đẹp","to":"vi"}]}
        ]"""
        val parsed = TranslationClient.parseMicrosoftEdgeBatchResponse(batchJson, "vi", "auto")
        assertNotNull(parsed)
        assertEquals(2, parsed!!.size)
        assertEquals("Xin chào", parsed[0].translatedText)
        assertEquals("zh-CN", parsed[1].detectedSource)

        // Mixed screen (Chinese + English + Vietnamese UI button): keep target='vi' and skip Vietnamese button!
        val mixed = TranslationClient.decideScreenDirection(
            texts = listOf("这件外套 299元", "Free shipping today", "Tìm kiếm", "Gửi tin nhắn"),
            targetLang = "vi",
            smartAutoFlip = true,
            secondaryLang = "en"
        )
        assertEquals("vi", mixed.effectiveTarget)
        assertFalse(mixed.autoFlipped)
        assertTrue(2 in mixed.skipIndices && 3 in mixed.skipIndices)
        assertFalse(0 in mixed.skipIndices || 1 in mixed.skipIndices)

        // Pure Vietnamese screen with auto-flip ON -> cleanly flips entire screen to English
        val pureVi = TranslationClient.decideScreenDirection(
            texts = listOf("Chào bạn hôm nay thế nào?", "Mình đang kiểm tra đơn hàng này"),
            targetLang = "vi",
            smartAutoFlip = true,
            secondaryLang = "en"
        )
        assertEquals("en", pureVi.effectiveTarget)
        assertTrue(pureVi.autoFlipped)
        assertTrue(pureVi.skipIndices.isEmpty())
    }

    @Test
    fun overlayBudgetsPreventParagraphAndColumnOverlap() {
        val specs = listOf(
            // Stacked paragraphs
            OverlayBoxSpec(40f, 100f, 960f, 160f),
            OverlayBoxSpec(40f, 180f, 960f, 240f),
            OverlayBoxSpec(40f, 260f, 960f, 320f),
            // Two side-by-side tabs on the same row
            OverlayBoxSpec(20f, 420f, 220f, 465f),
            OverlayBoxSpec(260f, 420f, 460f, 465f)
        )
        val budgets = InPlaceOverlayView.computeBlockBudgets(specs, viewW = 1080f, viewH = 2200f, gapX = 10f, gapY = 8f)
        assertEquals(5, budgets.size)
        // Paragraph 0 must NEVER overlap Paragraph 1; Paragraph 1 must NEVER overlap Paragraph 2
        assertTrue(budgets[0].top + budgets[0].maxHeight <= specs[1].top - 7f)
        assertTrue(budgets[1].top + budgets[1].maxHeight <= specs[2].top - 7f)
        // Left tab must NEVER expand over Right tab
        assertTrue(budgets[3].left + budgets[3].maxWidth <= specs[4].left - 9f)
    }
}
