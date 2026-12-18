package com.ttamz1.snaptranslate

import com.ttamz1.snaptranslate.core.TranslationClient
import com.ttamz1.snaptranslate.model.UiStrings
import org.junit.Assert.assertEquals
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
}
