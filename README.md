<p align="center">
  <strong>English</strong> · <a href="README.vi.md">Tiếng Việt</a>
</p>

# ✦ SnapTranslate — Smooth RAM-Only Screen Region Translator (Windows & Android)

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20Android%208%2B-0EA5E9?style=flat-square)
![Python](https://img.shields.io/badge/Windows-Python%203.10%2B%20%7C%20PySide6-38BDF8?style=flat-square)
![Kotlin](https://img.shields.io/badge/Android-Kotlin%20%7C%20ML%20Kit%20Offline-22C55E?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-64748B?style=flat-square)

**SnapTranslate** is a free, open-source screen region translator for **Windows PC** and **Android** with **30+ languages**, **Smart Context-Aware AI Translation** (free Google Gemini / Groq / OpenRouter, DeepSeek, ChatGPT, DeepL, or offline Ollama/LM Studio), **Personal Glossary**, and an upgraded **zero-key Microsoft Neural** default engine. Drag a smooth translucent box over any text on your screen—manga, games, videos, chat apps, PDFs, or unselectable UI—and get natural translations **without saving a single screenshot file to disk or gallery**.

## Screenshots & Demos

| Quick Welcome Setup | Minimalist Home (`Windows`) |
|---|---|
| ![Welcome Setup](docs/images/demo_6_welcome.png) | ![Main Dashboard](docs/images/demo_4_main_dashboard.png) |

| Live Translate Over Group Chat (`Alt + W`) | Instant Chat Replace (`Alt + T`) & Card (`Alt + X`) |
|---|---|
| ![Live Translate Chat](docs/images/demo_1_live_ar_telegram.png) | ![Instant Chat Replace](docs/images/demo_2_replace_and_card.png) |

| Smart AI & Personal Glossary | Native Android App (Floating Bubble) |
|---|---|
| ![Smart AI and Glossary](docs/images/demo_5_ai_and_glossary.png) | ![Android App](docs/images/demo_3_android_and_features.png) |

---

## Why SnapTranslate?

Most screen translators force awkward trade-offs: clunky API key setups, screen-freeze lag, separate boxes that cover what you're reading, or mangled chat transcripts. SnapTranslate focuses on speed, visual polish, and out-of-the-box usability:

| Feature | Pot / Capture2Text | OverTranslate / Translumo | **SnapTranslate v2.0** |
|---|:---:|:---:|:---:|
| **Zero API keys** required out of the box | Extra setup for best OCR/MT | Often requires extra models | **Ready immediately, 100% free** |
| **Pure RAM capture** (no screenshot files saved) | Yes | Yes | **100% in-RAM, discarded immediately** |
| **Non-freezing live overlay** + instant `Space` freeze | Freezes screen | Single mode | **Live by default + `Space` freeze toggle** |
| **In-Place AR Overlay** with local WCAG background color matching | No / limited | Basic boxes | **Windows (`Alt+Z`) & Android** |
| **Chat Layout Parser** (Telegram / Discord / Slack colored senders, replies, timestamps, avatar filter) | No | No | **Built-in color-coded chat cards** |
| **Docked Scrollable Live Frame** (zero viewport jump, zero self-capture loop) | No | Can overlap source | **Locked capture box + side-by-side panel** |
| **Smart Auto-Flip** (automatically reverses language when source matches target) | Off / manual | No | **Enabled on Windows & Android** |
| **Cross-platform** (Windows PC + Native Android) | Desktop-first | Windows only | **Windows Desktop + Native Android Kotlin** |

---

## Architecture Overview

```mermaid
flowchart LR
    A["Region Selection Overlay\n(Live or Space Freeze)"] --> B["Pure RAM Pixel Capture\n(Win32 mss / Android MediaProjection)"]
    B --> C{"Protected Window Check\n(DRM / FLAG_SECURE)"}
    C -- "Black Frame" --> D["Clear User Notice"]
    C -- "Normal Frame" --> E["Local Offline OCR\n(RapidOCR + WinRT OCR / ML Kit v2)"]
    E --> F["Layout & Color Analysis\n(Chat Bubbles / Per-Block WCAG Colors)"]
    F --> G["Multi-Engine Translator + Tone + Glossary\n(Smart AI: Gemini/Groq/DeepSeek/Local · DeepL · Microsoft Neural · Google)"]
    G --> H["Fluent Glass Card / In-Place AR /\nDocked Live Panel / TTS / Local History"]
```

---

## 1. Windows Desktop (`app/`, `main.py`)

### Key Features
- **Smart Context-Aware AI Translation + 4 Tones + Personal Glossary:** Works out of the box with zero API keys using **Microsoft Neural + chat slang normalization + custom glossary shielding**, or paste a free **Google Gemini / Groq / OpenRouter** key (or connect **DeepSeek / ChatGPT / DeepL / local Ollama & LM Studio**) for truly natural, native-sounding translations that understand chat slang, conversation context, and 4 tones (*Natural / Polished / Concise / Literal*).
- **Real-Time Smart Currency Conversion (Zero API Key):** Automatically converts prices inside translated sentences using live exchange rates (6-hour local cache, 0ms runtime overhead). Sending Vietnamese prices (`150k vnd`, `1tr6`, `2 củ 5`) into Chinese/English/Japanese replaces them naturally (`38.54元`, `$61.30`, `1,549円`), while reading foreign prices (`299元`, `$25`, `1,200円`) into Vietnamese appends clean live equivalents (`(~1,16 triệu đ)`, `(~653k đ)`). Pick *Auto (by target language)*, any of 15 explicit currencies (`CNY`, `USD`, `JPY`, `KRW`, `EUR`...), or *Off*.
- **30+ Languages & Auto-Synced Plain UI:** Data-driven language catalog (`app/data/languages.json`) with dynamic reverse pairs and everyday jargon-free labels across all 30 languages.
- **`Alt + X` — Instant Region Translate (Floating Fluent Card):** Smooth translucent cutout overlay across multi-monitor & mixed-DPI setups (100% / 125% / 150% / 200%) with pixel-exact Win32 coordinate mapping and **~30ms native WinRT OCR fast-path** for English.
- **`Alt + T` — Instant Input Translate & Replace (Zero-OCR Chat Reply):** Type in your native language inside **any** input box (Telegram, Discord, Slack, Gmail, Messenger, games), press `Alt + T`, and SnapTranslate translates (~150ms) and **replaces the text directly in place**—just hit Enter to send (and `Ctrl + Z` to undo anytime).
- **`Alt + Z` — In-Place AR Overlay:** Samples each text block's local background color, picks a high-contrast WCAG foreground color, and renders auto-fitted translated pills directly over the original text.
- **`Alt + W` — Smart Highlight Overlay & Live Pin Frame:** Highlight any text (`tô đen`) and press `Alt + W` for instant zero-OCR translation: on web pages / chat messages / PDFs it paints a color-matched **In-Place AR overlay** directly over your selection; inside editable inputs / Word / chat boxes it **replaces the highlighted span in place**. Press `Alt + W` with nothing highlighted to open the **flicker-free, click-through Live In-Place AR Frame** (using `WDA_EXCLUDEFROMCAPTURE` on its own overlay layer so you can scroll and click right through the translations; toggle **`Dịch đè`** off anytime for the docked scrollable side panel).
- **`Alt + C` — Fast OCR Copy:** Drag any region to extract and copy text directly to the clipboard.
- **Press `Space` while snipping:** Instantly freeze/unfreeze moving video subtitles or tooltips purely in RAM.
- **Chat Conversation Parser:** Automatically recognizes Telegram, Discord, and Slack chats—preserving colored usernames, reply quotes, and timestamps while filtering left-gutter avatar initials and `edited` tags.
- **Hybrid Offline OCR + Dark-Mode Boost:** Combines **RapidOCR (PaddleOCR ONNX)** and **Windows WinRT OCR** (~30ms) with automatic contrast enhancement / inversion for dark subtitles and terminals.
- **Built-in TTS (`🔊`), Searchable SQLite History (`📜`), Smart Auto-Flip, Auto-Synced App UI Language (switches entire interface automatically when you change your primary target language), Auto-Fallback Hotkeys, and 1-Click Windows Startup.**

### Installation & Usage (Windows 10/11)
Requirements: **Windows 10/11** and **Python 3.10+**.

```powershell
git clone https://github.com/ttamZ1/SnapTranslate.git
cd SnapTranslate
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

- **Silent Tray Launch (no console window):** double-click **`Run_SnapTranslate.vbs`**
- **Debug Console Launch:** run **`Run_SnapTranslate_Debug.bat`**
- **Run Automated Test Suite:**
  ```powershell
  .\.venv\Scripts\python.exe tests\test_core.py
  ```

> **Tip:** Right-click the **`文`** icon in the Windows System Tray to open **Settings** (customize hotkeys, target/secondary languages, OCR engine, live refresh rate, and autostart) or **History**.

---

## 2. Android App (`android/`)

A lightweight native **Kotlin + Material 3** companion app targeting Android 8.0 – Android 14+ (`minSdk 26`, `targetSdk 34`).

### Key Features
- **1-Tap Full-Screen In-Place Translation (`文` Bubble):** Tap the edge-snapping floating bubble **once** to instantly translate the **entire screen** right on top of every foreign text block—no tedious box-dragging required! Long-press `文` (or tap `✂ Crop` on the overlay bar) whenever you want to select a smaller region manually.
- **Collision-Free In-Place Overlay Layout:** Automatically subtracts notch/status-bar window offsets, filters system bar clutter & already-in-target UI labels, groups lines cleanly by paragraph/bubble color, and enforces strict neighbor-aware width/height budgets so translated blocks **never overlap adjacent paragraphs** (tap any ellipsized block `…` to view its full text in a glass card).
- **Cohesive Batch Translation + Real-Time Currency Conversion:** Translates up to 55 screen blocks cohesively in 1–2 fast batch calls (Smart AI JSON batch or zero-key Microsoft Neural batch with screen-level direction detection) plus live exchange-rate conversion.
- **Android 14 Compliant RAM-Only Capture & Offline ML Kit v2 OCR:** Uses official `MediaProjection` (`foregroundServiceType="mediaProjection"`) and bundled **Latin, Chinese, Japanese, and Korean** on-device OCR—**zero images written to device storage or gallery**.

### Download & Build (Android)
- **Quick Install:** Download the pre-built **`SnapTranslate-Android-v2.0.0.apk`** directly from [GitHub Releases](https://github.com/ttamZ1/SnapTranslate/releases).
- **Build from Source** (JDK 17 + Android SDK 34):
  ```bash
  cd android
  ./gradlew testDebugUnitTest assembleDebug
  ```
  Output APK: `android/app/build/outputs/apk/debug/app-debug.apk`.

---

## Privacy & OS Security / DRM Notice

- **Zero Saved Screenshots:** Both Windows and Android versions process region pixels strictly in volatile RAM and discard them immediately after OCR. Local history stores plain text only.
- **Respects OS Capture Protections:** SnapTranslate relies exclusively on documented OS APIs (`mss`/GDI on Windows, `MediaProjection` on Android). Windows or apps protected by DRM/HDCP or OS capture flags (`WDA_EXCLUDEFROMCAPTURE`, `FLAG_SECURE`, such as banking apps, proctoring software, or DRM streaming) will return a black frame by design, and SnapTranslate notifies the user clearly—it never hooks, injects, or bypasses OS security boundaries.

---

## License

Released under the [MIT License](LICENSE).
