package com.ttamz1.snaptranslate

import com.ttamz1.snaptranslate.core.TranslationClient
import com.ttamz1.snaptranslate.model.UiStrings
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TranslationClientTest {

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
