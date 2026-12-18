<p align="center">
  <a href="README.md">English</a> · <strong>Tiếng Việt</strong>
</p>

# ✦ SnapTranslate — Khoanh vùng dịch mượt trên Windows & Android

**SnapTranslate** là bộ ứng dụng dịch màn hình mã nguồn mở (Windows PC + Android) hỗ trợ **30+ ngôn ngữ**, **Dịch AI thông minh theo ngữ cảnh** (hỗ trợ miễn phí Google Gemini / Groq / OpenRouter, DeepSeek, ChatGPT, DeepL hoặc AI chạy trên máy Ollama/LM Studio), **4 văn phong dịch**, **Từ điển riêng cho tiếng lóng/thuật ngữ**, cùng bộ dịch **Microsoft miễn phí không cần mã** vượt trội hơn Google Dịch thô — kèm dịch đè trực tiếp, nhận diện khung chat Telegram/Discord, dịch & thay thẳng ô chat (`Alt+T`), không lưu ảnh chụp.

## Hình ảnh thực tế

| Giao diện chính Windows | Cài đặt Dịch AI & Từ điển riêng |
|---|---|
| ![Giao diện chính](docs/images/demo_4_main_dashboard.png) | ![Dịch AI và Từ điển](docs/images/demo_5_ai_and_glossary.png) |

| Live Dịch Đè trên Telegram (`Alt + W`) | Tự thay thế ô chat (`Alt + T`) & Thẻ nổi (`Alt + X`) |
|---|---|
| ![Live AR Telegram](docs/images/demo_1_live_ar_telegram.png) | ![Alt+T](docs/images/demo_2_replace_and_card.png) |

---

## So sánh với các công cụ hiện có

| Tính năng | Pot / Capture2Text | OverTranslate / Translumo | **SnapTranslate v2.0** |
|---|:---:|:---:|:---:|
| Dùng ngay **không cần API key** | Cần cấu hình thêm | Thường cần tải thêm model | **Sẵn dùng 100% miễn phí** |
| **Không lưu ảnh chụp** (thuần RAM) | Có | Có | **Thuần RAM 100%, tự hủy ngay** |
| **Lớp phủ live không đóng băng** + phím `Space` đóng băng tức thì | Đóng băng màn hình | Chỉ 1 chế độ | **Cả 2 chế độ chuyển đổi bằng `Space`** |
| **Dịch đè tại chỗ (In-Place AR)** tự lấy màu nền & tương phản WCAG | Không / hạn chế | Cơ bản | **Có cả Windows (`Alt+Z`) & Android** |
| **Tự nhận diện hội thoại Chat** (Telegram/Discord/Slack: tên màu, reply, giờ, lọc avatar) | Không | Không | **Có (render thẻ chat phân màu đẹp)** |
| **Khung Live tách bảng cuộn** (không nhảy khung, không tự quét ngược) | Không | Dễ che nội dung | **Khung quét cố định + bảng dịch ghép cạnh** |
| **Dịch đảo thông minh (Smart Auto-Flip)** | Không mặc định | Không | **Bật sẵn trên cả Windows & Android** |
| **Đa nền tảng Windows + Android** | Chủ yếu Desktop | Chỉ Windows | **Windows Desktop + Native Android Kotlin** |

---

## 1. Windows PC (`app/`, `main.py`)

### Điểm nổi bật mới (Dịch chuẩn tự nhiên, không còn kiểu dịch máy cứng nhắc)
- **Dịch AI thông minh (Chuẩn như người bản xứ):** Hỗ trợ 1-click chọn **Google Gemini (Miễn phí)**, **Groq AI (Miễn phí · siêu tốc)**, **DeepSeek**, **OpenRouter**, **ChatGPT**, **DeepL**, hoặc **AI chạy ngay trên máy (Ollama / LM Studio)**. Dịch nhiều tin nhắn chat cùng lúc theo ngữ cảnh hội thoại và cho phép chọn **4 văn phong** (*Tự nhiên / Chuẩn mực / Ngắn gọn / Sát nghĩa*).
- **Miễn phí không cần mã vẫn dịch chuẩn hơn hẳn:** Mặc định dùng **Microsoft Neural + chuẩn hóa viết tắt/tiếng lóng + Từ điển riêng** (tự bảo vệ tên riêng & thuật ngữ như `Antigravity`, `slot`, `acc bug`, `25刀` → `$25`, `1tr6` → `1,6 triệu`).
- **30+ ngôn ngữ & Giao diện dễ hiểu cho mọi người:** Đổi ngôn ngữ dịch là toàn bộ phần mềm tự đổi theo, nhãn cặp dịch tự động cập nhật theo đúng ngôn ngữ đã chọn.

### Phím tắt mặc định
- **`Alt + X`** — Khoanh vùng dịch nhanh (Thẻ nổi Fluent Glass, hỗ trợ đa màn hình & mọi tỷ lệ DPI, nhận diện tiếng Anh siêu tốc ~30ms qua WinRT OCR)
- **`Alt + T`** — **Dịch & tự thay thế trực tiếp trong ô nhập liệu** (Telegram, Discord, Zalo, trình duyệt...): Gõ tiếng Việt (hỗ trợ cả viết tắt như `1tr6`, `ko`, `đc`) rồi bấm **`Alt + T`** → dịch trong ~80ms và tự thay thế thẳng sang tiếng Anh/Trung/Nhật ngay trong ô chat để nhấn Enter gửi luôn!
- **`Alt + Z`** — Dịch đè trực tiếp tại chỗ (In-Place AR Overlay với màu nền & độ tương phản WCAG tự động)
- **`Alt + W`** — Khung dịch trực tiếp (**Live Dịch đè AR** không nhấp nháy, xuyên chuột/cuộn nhờ tách lớp `WDA_EXCLUDEFROMCAPTURE` cho chính lớp phủ của app; bấm tắt nút `Dịch đè` bất cứ lúc nào để chuyển sang bảng dịch cuộn ghép cạnh)
- **`Alt + C`** — OCR Copy nhanh vào clipboard
- **`Space`** *(khi đang khoanh)* — Đóng băng / mở băng khung hình tức thì trong RAM

### Cài đặt & chạy nhanh
```powershell
git clone https://github.com/ttamZ1/SnapTranslate.git
cd SnapTranslate
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
- Chạy ẩn dưới khay hệ thống: nháy đúp **`Run_SnapTranslate.vbs`**
- Chạy kèm log: **`Run_SnapTranslate_Debug.bat`**
- Chạy kiểm thử tự động: `.\.venv\Scripts\python.exe tests\test_core.py`

---

## 2. Android (`android/` — Kotlin + Material 3 + ML Kit Offline)
- Bong bóng dịch nổi `文` tự bám mép & tự mờ + **Quick Settings Tile**.
- Đọc 1 khung hình thuần RAM qua `MediaProjection` chuẩn Android 14 (không lưu ảnh vào Thư viện).
- Tích hợp sẵn **4 bộ OCR offline Google ML Kit v2** (Latin / Trung / Nhật / Hàn).
- Hỗ trợ **Thẻ nổi**, **Dịch đè tại chỗ (AR Overlay)**, **TTS**, **Dịch đảo thông minh** và **Lịch sử cục bộ**.
- **Tự đồng bộ ngôn ngữ giao diện app:** Đổi ngôn ngữ dịch chính sang Anh / Việt / Trung / Nhật / Hàn... là toàn bộ menu, nút bấm và cài đặt tự chuyển ngôn ngữ ngay lập tức (cả Windows lẫn Android).
- Tải file **APK** trực tiếp trong mục [Releases](https://github.com/ttamZ1/SnapTranslate/releases).

---

## Quyền riêng tư & Giới hạn DRM / Chống chụp
- **Không lưu ảnh chụp màn hình**: Cả Windows lẫn Android chỉ xử lý vùng ảnh tạm trên RAM rồi hủy ngay sau khi OCR.
- **Tôn trọng cơ chế bảo vệ của hệ điều hành**: Chỉ sử dụng API chuẩn (`mss`/GDI trên Windows, `MediaProjection` trên Android). Các cửa sổ bật DRM/HDCP hoặc cờ chống chụp (`WDA_EXCLUDEFROMCAPTURE`, `FLAG_SECURE`) sẽ trả về khung đen và ứng dụng sẽ thông báo rõ, không can thiệp hay vượt qua lớp bảo vệ của hệ điều hành.
