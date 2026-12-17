"""Lightweight zero-API-key Text-to-Speech (Google TTS audio + Windows SAPI fallback)."""

from __future__ import annotations

import ctypes
import os
import tempfile
import threading

import httpx


class TtsSpeaker:
    """Plays natural multi-language speech asynchronously without blocking UI."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._alias = "snaptranslate_tts"
        self._temp_file: str | None = None

    def stop(self) -> None:
        with self._lock:
            self._mci(f"close {self._alias}")
            if self._temp_file and os.path.exists(self._temp_file):
                try:
                    os.remove(self._temp_file)
                except OSError:
                    pass
                self._temp_file = None

    def speak(self, text: str, lang: str = "vi") -> None:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return
        threading.Thread(
            target=self._speak_worker,
            args=(cleaned[:200], lang or "en"),
            daemon=True,
            name="snap-tts",
        ).start()

    def _speak_worker(self, text: str, lang: str) -> None:
        self.stop()
        # Try crisp Google Translate TTS MP3 (supports VI, EN, JA, ZH, KO, etc. naturally)
        try:
            tl = lang.split("-")[0] if lang.lower() not in ("zh-cn", "zh-tw") else lang
            with httpx.Client(timeout=8.0, follow_redirects=True) as client:
                r = client.get(
                    "https://translate.google.com/translate_tts",
                    params={"ie": "UTF-8", "client": "tw-ob", "tl": tl, "q": text},
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                r.raise_for_status()
                if len(r.content) > 256:
                    fd, path = tempfile.mkstemp(prefix="snaptts_", suffix=".mp3")
                    os.close(fd)
                    with open(path, "wb") as f:
                        f.write(r.content)
                    with self._lock:
                        self._temp_file = path
                        self._mci(f'open "{path}" type mpegvideo alias {self._alias}')
                        self._mci(f"play {self._alias}")
                    return
        except Exception:
            pass

        # Offline fallback: Windows native SAPI Speech Synthesizer via PowerShell
        try:
            import subprocess

            safe = text.replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{safe}')"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
        except Exception:
            pass

    @staticmethod
    def _mci(cmd: str) -> None:
        try:
            ctypes.windll.winmm.mciSendStringW(cmd, None, 0, None)
        except Exception:
            pass
