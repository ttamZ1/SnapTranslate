# ✦ SnapTranslate — Khoanh vùng dịch mượt trên Windows & Android

**SnapTranslate** là bộ ứng dụng dịch màn hình mã nguồn mở (Windows PC + Android) được thiết kế để khắc phục những điểm chưa tối ưu của các công cụ hiện có: **khoanh vùng cực mượt không lưu file ảnh chụp, không cần API key, hỗ trợ dịch đè trực tiếp tại chỗ (AR Overlay), tự nhận diện bố cục khung chat (Telegram/Discord/Slack), dịch đảo thông minh Việt ⇄ Anh, OCR offline và phát âm TTS tích hợp sẵn.**

---

## Tại sao tạo SnapTranslate? (Những điểm tối ưu hơn công cụ hiện có)

| Tính năng | Pot / Capture2Text | OverTranslate / Translumo | **SnapTranslate v2.0** |
|---|:---:|:---:|:---:|
| Dùng ngay **không cần API key** | Cần cấu hình thêm cho dịch/OCR tốt | Thường cần chọn/tải thêm model | **Sẵn dùng 100% miễn phí** |
| **Không lưu ảnh chụp** (thuần RAM) | Có | Có | **Thuần RAM 100%, tự hủy ngay** |
| **Lớp phủ live không đóng băng** + bấm `Space` để đóng băng tức thì | Đóng băng màn hình | Chỉ 1 chế độ | **Cả 2 chế độ chuyển đổi bằng `Space`** |
| **Dịch đè tại chỗ (In-Place AR)** tự lấy màu nền & tương phản WCAG | Không / hạn chế | Có (chủ yếu khung chữ nhật) | **Có cả Windows (`Alt+Z`) & Android** |
| **Tự nhận diện hội thoại Chat** (Telegram/Discord/Slack: tách tên màu, reply, giờ, lọc avatar) | Không | Không | **Có (render thẻ chat phân màu đẹp)** |
| **Dịch đảo thông minh Việt ⇄ Anh** (khoanh tiếng Việt tự dịch sang Anh) | Không mặc định | Không | **Bật sẵn, hoạt động cả Windows & Android** |
| **Tự đổi phím tắt tránh trùng** khi app khác chiếm sẵn | Báo lỗi thủ công | Báo lỗi thủ công | **Tự chuyển sang phím dự phòng trống** |
| **Đa nền tảng Windows + Android** chung trải nghiệm | Chủ yếu Desktop | Chỉ Windows | **Windows Desktop + Native Android Kotlin** |

---

## Kiến trúc tổng thể

```mermaid
flowchart LR
    A["Khoanh vùng màn hình (Live / Freeze)"] --> B["Đọc pixel thuần RAM\n(mss Win32 / MediaProjection Android)"]
    B --> C{"Kiểm tra vùng bảo vệ\n(DRM / FLAG_SECURE)"}
    C -- "Khung đen" --> D["Thông báo rõ cho người dùng"]
    C -- "Hợp lệ" --> E["OCR Offline Cục Bộ\n(RapidOCR + WinRT OCR / ML Kit v2)"]
    E --> F["Phân tích bố cục\n(Chat Bubble / Khối văn bản + màu nền WCAG)"]
    F --> G["Dịch đa nguồn + Auto-Flip VI⇄EN\n(Google Translate + MyMemory + Cache)"]
    G --> H["Hiển thị mượt\n(Thẻ nổi / Dịch đè AR / Khung Live / TTS / Lịch sử)"]
```

---

## 1. Phiên bản Windows PC (`app/`, `main.py`)

### Tính năng chính
- **`Alt + X` — Khoanh vùng dịch nhanh (Thẻ nổi Fluent Glass)**: Kéo khoanh mượt trên mọi màn hình (chuẩn pixel ở mọi tỷ lệ DPI 100%/125%/150%/200% và đa màn hình).
- **`Alt + Z` — Dịch đè trực tiếp tại chỗ (In-Place AR Overlay)**: Tự đo màu nền cục bộ từng khối chữ, tính độ tương phản WCAG và vẽ bản dịch đè khít lên chữ gốc (rất hợp đọc manga, web, phần mềm nước ngoài).
- **`Alt + W` — Khung dịch trực tiếp (Live Pin Frame)**: Khung trong suốt có thể kéo/co giãn đặt lên phụ đề video hoặc hội thoại game; chỉ OCR & dịch lại khi pixel thay đổi (~0% CPU khi chữ đứng yên).
- **`Alt + C` — OCR Copy nhanh**: Khoanh vùng để lấy chữ gốc và copy ngay vào clipboard (nhanh & đa ngôn ngữ hơn PowerToys Text Extractor).
- **Nhấn `Space` khi đang khoanh**: Đóng băng/mở băng khung hình ngay trong RAM để khoanh phụ đề đang chạy mà không lưu ảnh.
- **Tự nhận diện khung Chat (Telegram, Discord, Slack)**: Tự tách tên người gửi giữ đúng màu, lọc chữ cái avatar cột trái, giữ trích dẫn reply và giờ gửi thành các thẻ hội thoại gọn gàng.
- **OCR kép offline + tăng cường nền tối**: Kết hợp **RapidOCR (PaddleOCR ONNX)** (Anh/Trung/UI) và **Windows WinRT OCR** (~30ms), tự đảo tương phản khi gặp phụ đề nền tối.
- **Phát âm TTS 1 chạm (`🔊`)**: Nghe đọc cả bản dịch lẫn văn bản gốc (hỗ trợ Tiếng Việt, Anh, Nhật, Trung, Hàn... kèm dự phòng Windows SAPI offline).
- **Lịch sử dịch cục bộ (`📜`)**: Lưu bằng SQLite tại máy (`history.db`, chỉ lưu chữ), tìm kiếm tức thì và copy 1 chạm.
- **Khởi động cùng Windows**: Bật/tắt 1 chạm trong Cài đặt (không cần quyền Admin).

### Cài đặt & Chạy trên Windows
Yêu cầu: **Windows 10/11** và **Python 3.10+**.

```powershell
git clone https://github.com/ttamng97/SnapTranslate.git
cd SnapTranslate
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

- Chạy ẩn gọn dưới khay hệ thống (không hiện cửa sổ console): nháy đúp **`Run_SnapTranslate.vbs`**.
- Chạy kèm log debug: **`Run_SnapTranslate_Debug.bat`**.
- Chạy kiểm thử tự động:
  ```powershell
  .\.venv\Scripts\python.exe tests\test_core.py
  ```

---

## 2. Phiên bản Android (`android/`)

Ứng dụng gốc viết bằng **Kotlin + Material 3**, tối ưu cho Android 8.0 – Android 14+ (`minSdk 26`, `targetSdk 34`).

### Tính năng chính
- **Bong bóng dịch nổi (`文`)**: Kéo thả tự bám mép màn hình, tự mờ 46% khi không dùng để không che nội dung.
- **Quick Settings Tile**: Kéo thanh thông báo xuống bấm 1 chạm để bật/tắt bong bóng dịch bất cứ lúc nào.
- **Chụp 1 khung hình thuần RAM qua `MediaProjection`**: Tương thích chuẩn Android 14 (`foregroundServiceType="mediaProjection"`), cắt đúng vùng khoanh trong RAM rồi giải phóng `Bitmap` ngay — **không lưu bất kỳ ảnh nào vào Thư viện ảnh**.
- **OCR 100% Offline bằng Google ML Kit v2**: Tích hợp sẵn 4 bộ nhận diện ngay trên máy: **Latin (Anh/Việt/Pháp/Đức)**, **Trung (Chinese)**, **Nhật (Japanese)**, **Hàn (Korean)**.
- **2 chế độ hiển thị**:
  - **Thẻ dịch nổi Material Glass**: Hiện gọn gần vùng khoanh, có Copy, Nghe đọc (Android `TextToSpeech`), Xem văn bản gốc, nút chuyển nhanh sang Dịch đè.
  - **Dịch đè tại chỗ (In-Place AR Overlay)**: Tự lấy màu nền pixel từ khung hình RAM và vẽ bản dịch đè lên từng khối chữ gốc; chạm màn hình để đóng.
- **Dịch đảo thông minh Việt ⇄ Anh** & **Lịch sử dịch cục bộ** ngay trong giao diện chính.

### Cài đặt & Build Android
- Tải file **`.apk`** trực tiếp tại mục **Releases** (hoặc **Actions → Android APK Build**) của repository này để cài thử ngay trên điện thoại.
- Hoặc tự build bằng Android Studio / Gradle (JDK 17, Android SDK 34):
  ```bash
  cd android
  ./gradlew testDebugUnitTest assembleDebug
  ```
  File APK đầu ra: `android/app/build/outputs/apk/debug/app-debug.apk`.

---

## Quyền riêng tư & Giới hạn kỹ thuật (DRM / Chống chụp)
- **Không lưu ảnh chụp màn hình**: Cả Windows lẫn Android chỉ xử lý vùng ảnh tạm trên RAM và hủy ngay sau khi OCR xong.
- **Tôn trọng cơ chế bảo vệ hệ điều hành**: Ứng dụng chỉ dùng các API hợp lệ của hệ điều hành (`mss`/GDI trên Windows, `MediaProjection` trên Android). Các cửa sổ bật bảo vệ chống chụp hoặc DRM (`WDA_EXCLUDEFROMCAPTURE`, `FLAG_SECURE`, HDCP/Widevine như app ngân hàng, Netflix, phần mềm thi cử) sẽ trả về vùng đen và ứng dụng sẽ thông báo rõ — **không** can thiệp hay vượt qua lớp bảo vệ của hệ điều hành.

---

## Giấy phép
Phát hành theo giấy phép **MIT** — xem chi tiết tại [LICENSE](LICENSE).
