<p align="center">
  <a href="README.md">English</a> · <strong>Tiếng Việt</strong>
</p>

# ✦ SnapTranslate — Khoanh vùng dịch mượt trên Windows & Android

**SnapTranslate** là bộ ứng dụng dịch màn hình mã nguồn mở (Windows PC + Android) hỗ trợ **30+ ngôn ngữ**, **Dịch AI thông minh theo ngữ cảnh** (hỗ trợ miễn phí Google Gemini / Groq / OpenRouter, DeepSeek, ChatGPT, DeepL hoặc AI chạy trên máy Ollama/LM Studio), **4 văn phong dịch**, **Từ điển riêng cho tiếng lóng/thuật ngữ**, cùng bộ dịch **Microsoft miễn phí không cần mã** vượt trội hơn Google Dịch thô — kèm dịch đè trực tiếp, nhận diện khung chat Telegram/Discord, dịch & thay thẳng ô chat (`Alt+T`), không lưu ảnh chụp.

## Hình ảnh thực tế

| Chọn ngôn ngữ nhanh khi mới mở | Giao diện chính tối giản (`Windows`) |
|---|---|
| ![Màn hình chào mừng](docs/images/demo_6_welcome.png) | ![Giao diện chính](docs/images/demo_4_main_dashboard.png) |

| Dịch trực tiếp đè lên khung chat (`Alt + W`) | Thay chữ ô chat (`Alt + T`) & Thẻ dịch (`Alt + X`) |
|---|---|
| ![Dịch trực tiếp khung chat](docs/images/demo_1_live_ar_telegram.png) | ![Thay chữ ô chat](docs/images/demo_2_replace_and_card.png) |

| Cài đặt Dịch AI & Từ điển riêng | Bản Android (Bong bóng dịch nổi) |
|---|---|
| ![Dịch AI và Từ điển](docs/images/demo_5_ai_and_glossary.png) | ![Android](docs/images/demo_3_android_and_features.png) |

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
- **Miễn phí không cần mã vẫn dịch chuẩn mượt:** Mặc định dùng **Microsoft Neural + chuẩn hóa viết tắt đời thường + Từ điển riêng** để dịch tự nhiên hơn hẳn Google Dịch thô.
- **Đổi đơn vị tiền tệ tự động theo tỷ giá thực (Không cần API key):** Gõ giá VNĐ kiểu đời thường (`150k vnd`, `1tr6`, `2 củ 5`) khi dịch sang Trung / Anh / Nhật / Hàn → tự đổi thẳng sang tiền tệ nước đó theo tỷ giá thời gian thực (`38.54元`, `$61.30`, `1.549円`). Ngược lại khi đọc giá nước ngoài (`299元`, `$25`, `1.200円`) về Tiếng Việt → giữ nguyên giá gốc và tự chú thích thêm `(~1,16 triệu đ)`, `(~653k đ)`. Hỗ trợ chế độ *Tự động theo ngôn ngữ*, cố định 15 loại tiền tệ (`CNY`, `USD`, `JPY`, `KRW`, `EUR`...) hoặc *Tắt*.
- **30+ ngôn ngữ & Giao diện tối giản cho mọi người:** Lần đầu mở chỉ cần chọn ngôn ngữ chính, bấm `Tiếp theo` hoặc `Bỏ qua` là dùng được ngay.

### Phím tắt mặc định
- **`Alt + X`** — Khoanh vùng dịch nhanh (Thẻ nổi gọn đẹp, hỗ trợ đa màn hình)
- **`Alt + T`** — **Dịch & tự thay thế trực tiếp trong ô chat** (Zalo, Messenger, Telegram, Discord, Gmail...): Gõ tiếng Việt như bình thường rồi bấm **`Alt + T`** → tự đổi mượt sang tiếng Anh/Trung/Nhật ngay tại ô nhập trong ~150ms, nhấn Enter gửi luôn!
- **`Alt + Z`** — Dịch đè trực tiếp tại chỗ (In-Place AR Overlay với màu nền & độ tương phản WCAG tự động)
- **`Alt + W`** — **Dịch đè thông minh chỗ tô đen & Khung dịch trực tiếp:**
  - **Khi đang tô đen chữ:** Trên trang web / tin nhắn đọc / PDF → tự **hiện bản dịch đè lên đúng vị trí đoạn tô đen** (~120ms, không cần OCR); trong ô chat / Word / ô nhập liệu → **dịch & thay thế trực tiếp** đúng đoạn đang tô đen.
  - **Khi không tô đen gì:** Mở **Khung dịch trực tiếp (Live Dịch đè AR)** không nhấp nháy, xuyên chuột/cuộn (có thể tắt nút `Dịch đè` để chuyển sang bảng dịch cuộn ghép cạnh).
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
- **Chạm 1 lần dịch đè CẢ MÀN HÌNH:** Chạm nhẹ bong bóng nổi `文` là tự động đọc và **dịch đè toàn bộ màn hình ngay lập tức** (không cần kéo khoanh từng vùng); nhấn giữ `文` (hoặc bấm `✂ Khoanh`) nếu chỉ muốn khoanh 1 vùng nhỏ.
- **Dịch đè chống chồng chữ chuẩn xác:** Tự trừ độ lệch thanh trạng thái/tai thỏ, lọc thanh đồng hồ/pin/nút đã sẵn tiếng Việt, gom đoạn theo đúng từng bong bóng chat/khối chữ và giới hạn khung theo từng đoạn lân cận để **không bao giờ đè lên đoạn khác** (chạm đoạn có `…` để xem toàn văn trong thẻ kính).
- **Dịch theo lô chuẩn ngữ cảnh + đổi tiền tệ thời gian thực:** Gom cả màn hình dịch theo lô mượt mà (hỗ trợ cả Dịch AI & Microsoft Neural miễn phí không cần key), tránh đứt mạch và tránh tự đảo nhầm nút tiếng Việt sang tiếng Anh.
- Đọc thuần RAM qua `MediaProjection` chuẩn Android 14 (không lưu ảnh vào Thư viện), tích hợp sẵn **4 bộ OCR offline Google ML Kit v2** (Latin / Trung / Nhật / Hàn) và tự đồng bộ ngôn ngữ giao diện app.
- Tải file **APK** trực tiếp trong mục [Releases](https://github.com/ttamZ1/SnapTranslate/releases).

---

## Quyền riêng tư & Giới hạn DRM / Chống chụp
- **Không lưu ảnh chụp màn hình**: Cả Windows lẫn Android chỉ xử lý vùng ảnh tạm trên RAM rồi hủy ngay sau khi OCR.
- **Tôn trọng cơ chế bảo vệ của hệ điều hành**: Chỉ sử dụng API chuẩn (`mss`/GDI trên Windows, `MediaProjection` trên Android). Các cửa sổ bật DRM/HDCP hoặc cờ chống chụp (`WDA_EXCLUDEFROMCAPTURE`, `FLAG_SECURE`) sẽ trả về khung đen và ứng dụng sẽ thông báo rõ, không can thiệp hay vượt qua lớp bảo vệ của hệ điều hành.
