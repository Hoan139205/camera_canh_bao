# Camera An Toàn Gia Đình

Ứng dụng desktop (PySide6) giám sát camera gia đình bằng AI tại chỗ, gồm **3 luồng xử lý**:

1. **Trẻ nhỏ ở khu vực nguy hiểm** – YOLO-Pose + vùng đa giác + kiểm tra người giám hộ trong bán kính an toàn.
2. **Tự động thu quần áo / đóng cửa sổ khi mưa** – đếm quần áo trong vùng giàn phơi, kết hợp cảm biến mưa MQTT hoặc phân tích độ sáng khung hình.
3. **Nhắc uống thuốc đúng giờ** – nhận diện hành vi tay chạm hộp thuốc rồi đưa lên miệng cùng cốc nước, đối chiếu lịch uống thuốc.

Ứng dụng chạy được **ngay không cần camera, video hay model** nhờ chế độ mô phỏng sinh cảnh + detection tổng hợp.

## Cài đặt và chạy

```bash
pip install -r requirements.txt      # PySide6, OpenCV, Shapely, paho-mqtt
python main.py
```

Chạy với cấu hình khác: `python main.py --config duong/dan/config.json`

Muốn nhận diện thật bằng YOLO:

```bash
pip install -r requirements-ai.txt   # ultralytics (+ torch)
# đặt weights vào thư mục models/
#   models/yolo11n-pose.pt  — pose 17 điểm khớp
#   models/yolo11n.pt       — detect vật thể
```

Đường dẫn weights cấu hình trong `config/cameras.json` → `app.models`.

## Kiểm tra nhanh (không cần GUI)

```bash
python tools/simulate.py     # chạy 3 luồng headless, in timeline cảnh báo, exit code 1 nếu sai
python tools/ui_smoke.py     # dựng cửa sổ offscreen, xác nhận mọi camera nhận khung hình
python tools/ui_smoke.py --shot   # thêm ảnh chụp snapshots/ui_preview.png
```

## Kiến trúc

```
main.py
app/
  config.py               # schema camera/ROI/tham số, đọc-ghi config/cameras.json
  core/
    types.py              # Detection, Track, Alert, Highlight, 17 keypoint COCO
    geometry.py           # ZoneShape (Shapely, có fallback), pixel <-> mét, IoU
    tracker.py            # ByteTrack-lite: 2 tầng association high/low score
    detector.py           # YoloEngine (pose + detect), phân loại child/adult
    simulator.py          # sinh cảnh mô phỏng + ground-truth detection
    sources.py            # DemoSource, OpenCVSource (file / RTSP / USB)
    worker.py             # CameraWorker (QThread): đọc frame -> AI -> track -> pipeline
    pipelines/
      child_danger.py     # luồng 1
      rain_clothes.py     # luồng 2
      medicine.py         # luồng 3
  iot/
    hardware.py           # MQTT tới ESP32/relay, nhận cảm biến mưa
    notifier.py           # Telegram (kèm ảnh), webhook, log cục bộ
  ui/
    main_window.py        # sidebar camera, lưới 2x2, panel tham số, feed cảnh báo
    video_canvas.py       # vẽ skeleton, ROI đa giác, badge trạng thái
    param_panel.py        # slider/toggle/gán giờ áp dụng ngay
    theme.py              # QSS giao diện tối
config/cameras.json       # cấu hình từng camera (tự tạo khi chạy lần đầu)
snapshots/               # ảnh sự cố + alerts.log
```

Mỗi camera chạy trong một `QThread` riêng (`CameraWorker`) và chỉ giao tiếp với UI qua signal, nên giao diện không bị đứng khi AI xử lý. Tham số trong `ParamPanel` sửa trực tiếp object `CameraConfig` dùng chung, worker đọc lại mỗi khung hình → **thay đổi có hiệu lực ngay, không cần khởi động lại**.

## Luồng dữ liệu chi tiết

### Luồng 1 – Trẻ nhỏ ở ban công / cầu thang
- Lấy trọng tâm bàn chân = trung điểm `left_ankle`/`right_ankle` (fallback đáy bbox).
- `ZoneShape.contains()` hoặc khoảng cách tới biên `< 0.5 m` → trẻ đang trong vùng nguy hiểm.
- Quy đổi pixel → mét theo chiều cao người lớn (`m/px = adult_height_m / bbox_height`), tính khoảng cách Euclidean tới mọi `adult`.
- Không có người lớn trong bán kính (mặc định 1.5 m) quá 2 giây → cảnh báo `critical`, gửi MQTT bật loa, gửi Telegram kèm ảnh. Có `cooldown_s` chống lặp.

### Luồng 2 – Sân phơi khi mưa
- Đếm `clothes_hanging` có tâm nằm trong `drying_zone`.
- Tín hiệu mưa = cảm biến (`home/sensors/rain` qua MQTT) **hoặc** độ sáng vùng trời thấp hơn ngưỡng (mặc định 80).
- `(số quần áo > 0) AND (có mưa)` → gửi MQTT `retract` + `close_window`, cập nhật UI "Đã thu quần áo". Bật/tắt tự động ngay trên panel.

### Luồng 3 – Nhắc uống thuốc
- Lịch mặc định: Sáng 07:00–08:00, Trưa 12:00–13:00, Tối 19:00–20:00 (sửa được bằng QTimeEdit).
- `medicine_box` + `cup` phải nằm trong `medicine_zone`.
- Cổ tay của người cao tuổi chạm hộp thuốc, sau đó trong 3 giây đưa lên gần mũi/miệng → đánh dấu đã uống cho khung giờ hiện tại.
- Quá khung giờ + ân hạn (mặc định 15 phút) mà chưa uống → nhắc Telegram một lần/khung giờ/ngày.

## Giao diện

- **Sidebar trái**: chọn "Tổng quan (4 màn hình)" hoặc từng camera; đổi nguồn dữ liệu giữa **Mô phỏng / Video test (.mp4) / RTSP / USB Webcam**.
- **Khung video**: overlay khung xương 17 điểm, bbox + ID tracking, trọng tâm bàn chân, vòng bán kính an toàn và badge trạng thái realtime.
- **Vẽ vùng ROI**: bật "Vẽ vùng ROI" → chuột trái thêm đỉnh, chuột phải (hoặc double-click) khép vùng và lưu vào `config/cameras.json`, `Esc` huỷ.
- **Bảng tham số dưới video**: slider/toggle/giờ áp dụng ngay theo từng camera.
- **Panel phải**: feed cảnh báo (màu theo mức độ) và nhật ký hệ thống (nguồn, MQTT, model).

## Cấu hình MQTT và Telegram

`config/cameras.json` → `app.mqtt`:

```json
{
  "enabled": true,
  "host": "192.168.1.20",
  "port": 1883,
  "command_topic": "home/actuators/{device}/cmd",
  "sensor_topic": "home/sensors/#"
}
```

Topic lệnh ví dụ: `home/actuators/living_room_speaker/cmd` với payload
`{"action": "alarm", "duration_s": 10, "reason": "child_alone_in_danger_zone"}`;
`home/actuators/balcony_dryer/cmd` với payload
`{"action": "retract", "position": "in", "close_window": true}`.

Tên thiết bị nằm trong `params.alarm_device` / `params.retract_device` của từng camera.

Telegram: bật `app.telegram.enabled` rồi đặt biến môi trường (không ghi token vào file cấu hình):

```bash
set TELEGRAM_BOT_TOKEN=...      # Windows
set TELEGRAM_CHAT_ID=...
```

Webhook tuỳ chọn: `app.webhook_url`. Khi chưa cấu hình, cảnh báo được ghi vào `snapshots/alerts.log`.

## Giới hạn đã biết

- Phân biệt **trẻ/người lớn** dựa trên chiều cao bbox tương đối (hoặc ngưỡng theo chiều cao khung hình khi chỉ có một người), không phải model phân loại tuổi.
- Lớp `clothes_hanging`, `medicine_box`, `elderly` cần model huấn luyện riêng đặt tên lớp tương ứng; COCO chỉ có `person`, `cup`. Bảng alias tên lớp nằm ở `app/core/detector.py` (`CLASS_ALIASES`).
- Quy đổi pixel→mét giả định camera cố định, không hiệu chỉnh phối cảnh; sai số tăng khi người ở xa.
- Trạng thái "đã uống thuốc" lưu trong bộ nhớ tiến trình (reset khi khởi động lại app).
- Zalo OA chưa tích hợp, hiện hỗ trợ Telegram + webhook.
